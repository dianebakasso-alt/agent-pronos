"""API-Football (formule gratuite : 100 requêtes par jour) : blessés, suspendus, entraîneurs, meilleurs buteurs.

La clé vient du secret GitHub API_FOOTBALL_KEY (jamais écrite dans le dépôt, qui est public).
On ne vise que les matchs qui comptent (paris maison, combinés du jour) et on garde en cache
ce qui change peu (entraîneurs, meilleurs buteurs) pour tenir dans les 100 requêtes.
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://v3.football.api-sports.io"
MAX_PAR_JOUR = 90            # on garde 10 requêtes de marge
CACHE = Path(__file__).parent / "data" / "apifootball_cache.json"
ETAT = {"restantes": None, "faites": 0, "erreurs": []}
PAUSE = 6.5                  # formule gratuite : 10 requêtes par minute au plus
_DERNIER = [0.0]


def cle():
    return os.environ.get("API_FOOTBALL_KEY", "").strip()


def _charger():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _sauver(c):
    CACHE.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")


def _get(chemin, **params):
    c = _charger()
    jour = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    compte = c.setdefault("compteur", {})
    if compte.get("jour") != jour:
        compte.update({"jour": jour, "n": 0})
    if compte["n"] >= MAX_PAR_JOUR:
        raise RuntimeError("quota API-Football du jour atteint")
    import time
    import urllib.error
    url = f"{BASE}/{chemin}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"x-apisports-key": cle(), "User-Agent": "prono-malin"})
    for essai in range(2):
        attente = PAUSE - (time.time() - _DERNIER[0])
        if attente > 0:
            time.sleep(attente)
        try:
            _DERNIER[0] = time.time()
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8"))
                ETAT["restantes"] = r.headers.get("x-ratelimit-requests-remaining")
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 and essai == 0:   # trop vite : on attend une minute et on réessaie une fois
                time.sleep(61)
                continue
            raise
    compte["n"] += 1
    ETAT["faites"] += 1
    _sauver(c)
    err = data.get("errors")
    if err:
        ETAT["erreurs"].append(str(err)[:200])
        raise RuntimeError(f"API-Football : {err}")
    return data.get("response") or []


def _norm(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    for x in (" fc", "fc ", " cf", "afc ", " sc", "ac ", " united", " city", ".", "-"):
        s = s.replace(x, " ")
    return " ".join(s.split())


def _meme(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    ma, mb = set(a.split()), set(b.split())
    return bool(ma & mb and len(ma & mb) >= min(len(ma), len(mb)))


def fixtures(jour):
    """Tous les matchs d'un jour (1 requête, gardée en cache pour la journée)."""
    c = _charger()
    k = f"fixtures:{jour}"
    if k in c.get("jours", {}):
        return c["jours"][k]
    rep = _get("fixtures", date=jour, timezone="Europe/Paris")
    res = [{"id": f["fixture"]["id"], "date": f["fixture"]["date"], "ligue": f["league"]["id"], "saison": f["league"]["season"],
            "dom": f["teams"]["home"]["name"], "dom_id": f["teams"]["home"]["id"],
            "ext": f["teams"]["away"]["name"], "ext_id": f["teams"]["away"]["id"]} for f in rep]
    c = _charger()
    c.setdefault("jours", {})[k] = res
    # on oublie les vieux jours
    for vieux in [x for x in c["jours"] if x < f"fixtures:{(datetime.now(timezone.utc) - timedelta(days=3)):%Y-%m-%d}"]:
        del c["jours"][vieux]
    _sauver(c)
    return res


def _cache_semaine(cle_c, fonction):
    c = _charger()
    e = c.setdefault("semaine", {}).get(cle_c)
    if e and e.get("quand", "") > (datetime.now(timezone.utc) - timedelta(days=7)).isoformat():
        return e["val"]
    val = fonction()
    c = _charger()
    c.setdefault("semaine", {})[cle_c] = {"quand": datetime.now(timezone.utc).isoformat(), "val": val}
    _sauver(c)
    return val


def entraineur(team_id):
    def f():
        rep = _get("coachs", team=team_id)
        for co in rep:
            for car in co.get("career") or []:
                if (car.get("team") or {}).get("id") == team_id and not car.get("end"):
                    return co.get("name")
        return rep[0].get("name") if rep else None
    return _cache_semaine(f"coach:{team_id}", f)


def joueurs_cles(ligue, saison):
    """Les meilleurs buteurs et passeurs de la ligue (2 requêtes par semaine et par ligue)."""
    def f():
        out = {}
        for chemin, role in (("players/topscorers", "buteur"), ("players/topassists", "passeur")):
            for r in _get(chemin, league=ligue, season=saison)[:20]:
                pl, st = r["player"], (r.get("statistics") or [{}])[0]
                out[str(pl["id"])] = {"nom": pl["name"], "role": role, "equipe": (st.get("team") or {}).get("id"),
                                      "buts": (st.get("goals") or {}).get("total"), "passes": (st.get("goals") or {}).get("assists")}
        return out
    return _cache_semaine(f"cles:{ligue}:{saison}", f)


def enrichir(analyses, cibles, max_matchs=25):
    """Ajoute m['apif'] aux matchs ciblés : blessés et suspendus par équipe, joueurs clés absents, entraîneurs."""
    if not cle():
        return 0
    par_jour = {}
    faits = 0
    for m in analyses:
        if m["id"] not in cibles or faits >= max_matchs:
            continue
        try:
            jour = datetime.fromisoformat(m["debut"].replace("Z", "+00:00")).astimezone(
                timezone(timedelta(hours=1))).strftime("%Y-%m-%d")
            auj = datetime.now(timezone(timedelta(hours=1))).date()
            if jour not in (auj.isoformat(), (auj + timedelta(days=1)).isoformat()):
                continue   # la formule gratuite ne donne que d'hier à demain
            if jour not in par_jour:
                par_jour[jour] = fixtures(jour)
            fx = next((f for f in par_jour[jour] if _meme(f["dom"], m["domicile"]) and _meme(f["ext"], m["exterieur"])), None)
            if not fx:
                continue
            bl = _get("injuries", fixture=fx["id"])
            # joueurs clés : la formule gratuite n'ouvre pas les classements de buteurs de la saison en cours,
            # on prend donc les meilleurs buteurs / passeurs de l'équipe donnés par ESPN (gratuit)
            ie = m.get("espn_infos") or {}
            out = {"fixture": fx["id"], "blesses": {"1": [], "2": []}, "cles_absents": {"1": [], "2": []}, "coach": {}}
            for b in bl:
                court = "1" if b["team"]["id"] == fx["dom_id"] else "2"
                p = b["player"]
                out["blesses"][court].append({"nom": p.get("name"), "type": p.get("type"), "raison": p.get("reason")})
                nom_f = _norm(p.get("name") or "").split()
                for ld in (ie.get(court) or {}).get("leaders") or []:
                    nom_l = _norm(ld["nom"]).split()
                    if nom_f and nom_l and nom_f[-1] == nom_l[-1] and (len(nom_f[0]) <= 2 or nom_f[0][0] == nom_l[0][0]):
                        txt = f"{ld['nom']} ({ld.get('stat') or 'leader'} : {ld.get('valeur') or '?'})"
                        if txt not in out["cles_absents"][court]:
                            out["cles_absents"][court].append(txt)
                        break
            for court, tid in (("1", fx["dom_id"]), ("2", fx["ext_id"])):
                try:
                    out["coach"][court] = entraineur(tid)
                except Exception as e:
                    ETAT["erreurs"].append(f"entraîneur : {e}"[:200])
            m["apif"] = out
            faits += 1
        except RuntimeError as e:
            ETAT["erreurs"].append(str(e)[:200])
            if "quota" in str(e):
                break
        except Exception as e:
            ETAT["erreurs"].append(f"{m['domicile']} : {e}"[:200])
    return faits
