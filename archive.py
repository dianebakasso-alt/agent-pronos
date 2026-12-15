"""📚 Archive des résultats : tous les matchs des championnats suivis (ESPN, gratuit), pas seulement ceux du carnet.

Sert à mesurer la forme récente de chaque équipe sur ses vrais derniers matchs (toutes compétitions),
même quand l'appli n'a jamais parié sur ces matchs. Une requête par championnat et par mois, tout est gardé
dans data/resultats.json ; ensuite seuls les derniers jours sont relus.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

import direct

FICHIER = Path(__file__).parent / "data" / "resultats.json"
DEBUT_SAISON = "2026-07-15"


def charger():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except Exception:
        return {"maj": None, "matchs": {}, "erreurs": {}}


def _lire(ev, slug):
    c = (ev.get("competitions") or [{}])[0]
    eq = {x.get("homeAway"): x for x in c.get("competitors") or []}
    h, a = eq.get("home") or {}, eq.get("away") or {}
    if not h.get("team") or not a.get("team"):
        return None
    fini = ((ev.get("status") or {}).get("type") or {}).get("completed")
    sc = f'{int(float(h.get("score") or 0))}-{int(float(a.get("score") or 0))}' if fini else None
    return {"d": ev.get("date"), "l": slug, "h": str(h["team"].get("id")), "a": str(a["team"].get("id")),
            "hn": h["team"].get("displayName"), "an": a["team"].get("displayName"), "s": sc}


def maj(maintenant=None, jours_avant=8):
    """Relit ESPN : depuis le début de saison la première fois, puis les 5 derniers jours ; et la semaine à venir
    (pour connaître les équipes des prochains matchs). Ne plante jamais l'appli."""
    maintenant = maintenant or datetime.utcnow()
    arch = charger()
    if arch.get("maj"):
        d0 = datetime.strptime(arch["maj"][:10], "%Y-%m-%d") - timedelta(days=5)
    else:
        d0 = datetime.strptime(DEBUT_SAISON, "%Y-%m-%d")
    fin = maintenant + timedelta(days=jours_avant)
    arch["erreurs"] = {}
    nb = 0
    for slug in sorted(set(direct.LIGUES_ESPN.values())):
        a = d0
        while a <= fin:
            b = min(a + timedelta(days=30), fin)
            try:
                evs = direct._get(f"{direct.BASE}/{slug}/scoreboard?dates={a:%Y%m%d}-{b:%Y%m%d}&limit=1000").get("events", [])
                for ev in evs:
                    x = _lire(ev, slug)
                    if x:
                        arch["matchs"][str(ev["id"])] = x
                        nb += 1
            except Exception as e:
                arch["erreurs"][slug] = str(e)[:120]
            a = b + timedelta(days=1)
    arch["maj"] = maintenant.strftime("%Y-%m-%d %H:%M")
    FICHIER.write_text(json.dumps(arch, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {"lus": nb, "total": len(arch["matchs"]), "erreurs": len(arch["erreurs"])}


def index(arch=None):
    """{id équipe ESPN: [(date, points), …] du plus ancien au plus récent} et les matchs par id."""
    arch = arch or charger()
    par = {}
    for x in arch.get("matchs", {}).values():
        if not x.get("s") or not x.get("d"):
            continue
        g, p = map(int, x["s"].split("-"))
        par.setdefault(x["h"], []).append((x["d"][:16], 3 if g > p else 1 if g == p else 0))
        par.setdefault(x["a"], []).append((x["d"][:16], 3 if p > g else 1 if g == p else 0))
    for v in par.values():
        v.sort()
    return {"equipes": par, "matchs": arch.get("matchs", {})}


def forme(idx, equipe_id, avant, n=6, n_min=3):
    """Points par match sur les n derniers matchs joués avant la date."""
    pts = [p for d, p in idx["equipes"].get(str(equipe_id), []) if d < avant[:16]][-n:]
    return {"pts": round(sum(pts) / len(pts), 2), "n": len(pts)} if len(pts) >= n_min else None


def sonde():
    """Essaie plusieurs formats de requête ESPN (diagnostic)."""
    import gzip, urllib.request, urllib.error
    for q in ["all/scoreboard?dates=20261213", "all/scoreboard?dates=20261213&limit=900",
              "fra.1/teams/160/schedule", "fra.1/teams/160/schedule?season=2026",
              "fra.1/scoreboard?dates=20261213&limit=900"]:
        url = f"{direct.BASE}/{q}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 prono-malin", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read().decode("utf-8"))
                ev = d.get("events", [])
                print(q, "OK", len(ev), sorted({(x.get("league") or {}).get("slug", "") for x in ev} | {str(len(d.get("leagues", [])))})[:12],
                      ev[0].get("date") if ev else "", ev[-1].get("date") if ev else "")
        except urllib.error.HTTPError as e:
            b = e.read()
            try:
                b = gzip.decompress(b)
            except Exception:
                pass
            print(q, "HTTP", e.code, b[:200])


if __name__ == "__main__":
    import sys
    print(sonde() if "sonde" in sys.argv else maj())
