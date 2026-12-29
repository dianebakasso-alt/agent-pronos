"""Agent Pronos — lance l'analyse du jour et fabrique le site.

Utilisation :
  python agent.py           -> vraie analyse (clé ODDS_API_KEY nécessaire)
  python agent.py --demo    -> données fictives, pour voir le site sans clé
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import memoire
import expert
import analyste
import selection
import autopsie
import direct
import moteur
import bookmakers
import force
import pieges
import prudence
import regles
import simulation
import crible
import chasseur
import archive
import caractere
import stats
import strategie
import site_web

ICI = Path(__file__).parent
DATA = ICI / "data"
CHANCES_MIN = 0.60   # 27/12 : paris prioritaires (📄) : équipe donnée à 60 % ou plus
PRIX_JUSTE_MIN = 1.00   # 29/12 : à jouer seulement si cote × chances Pinnacle ≥ 1 (cote au moins égale au prix juste)
HISTORIQUE = DATA / "historique.json"
API = "https://api.the-odds-api.com/v4"


# ---------------------------------------------------------------- outils
def charger_config():
    return json.loads((ICI / "config.json").read_text(encoding="utf-8"))


def http_json(url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8")), dict(r.headers)


# ---------------------------------------------------------------- budget IA (plafond mensuel strict)
BUDGET = {"mois": "", "depense": 0.0, "run": 0.0, "max": 4.0, "prix": {}, "appels": 0, "bloque": 0}


def charger_budget(cfg, maintenant):
    import calendar
    mois, jour = maintenant.strftime("%Y-%m"), maintenant.strftime("%Y-%m-%d")
    b = {}
    try:
        b = json.loads((DATA / "ia_budget.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    mx = float(cfg.get("budget_ia_mois_euros", 4))
    mx = float((cfg.get("budget_ia_mois_exception") or {}).get(mois, mx))   # plafond relevé pour un mois précis (demandé)
    BUDGET.update(mois=mois, depense=b.get("depense", 0.0) if b.get("mois") == mois else 0.0, run=0.0,
                  max=mx, prix=cfg.get("prix_ia", {}), appels=0, bloque=0, jour=jour,
                  depense_jour=b.get("depense_jour", 0.0) if b.get("jour") == jour else 0.0,
                  # plafond du jour : le budget du mois réparti sur tous les jours (les relances du jour comptent)
                  max_jour=round(mx / calendar.monthrange(maintenant.year, maintenant.month)[1], 4))
    # exception pour un jour précis (demandée par l'utilisatrice) : le plafond du mois reste la limite
    exc = (cfg.get("budget_ia_jour_exception") or {}).get(jour)
    if exc:
        BUDGET["max_jour"] = float(exc)


def sauver_budget():
    (DATA / "ia_budget.json").write_text(json.dumps({"mois": BUDGET["mois"], "depense": round(BUDGET["depense"] + BUDGET["run"], 4),
        "jour": BUDGET.get("jour"), "depense_jour": round(BUDGET.get("depense_jour", 0) + BUDGET["run"], 4),
        "plafond": BUDGET["max"], "plafond_jour": BUDGET.get("max_jour"),
        "appels_dernier_passage": BUDGET["appels"], "bloques": BUDGET["bloque"]},
        ensure_ascii=False, indent=1), encoding="utf-8")


def ia_post(url, data=None, headers=None, timeout=60):
    """Appel à l'IA, refusé si le plafond du mois est atteint ; le coût estimé est compté."""
    if BUDGET["depense"] + BUDGET["run"] >= BUDGET["max"]:
        BUDGET["bloque"] += 1
        raise RuntimeError(f"plafond IA du mois atteint ({BUDGET['max']:.2f} €)")
    if BUDGET.get("max_jour") and BUDGET.get("depense_jour", 0) + BUDGET["run"] >= BUDGET["max_jour"]:
        BUDGET["bloque"] += 1
        raise RuntimeError(f"plafond IA du jour atteint ({BUDGET['max_jour']:.2f} €)")
    d, h = http_json(url, data, headers, timeout)
    u, p = d.get("usage") or {}, BUDGET["prix"]
    cout = (u.get("input_tokens", 0) * p.get("entree_million", 1.0) + u.get("output_tokens", 0) * p.get("sortie_million", 5.0)) / 1e6 \
        + (u.get("server_tool_use") or {}).get("web_search_requests", 0) * p.get("recherche", 0.01)
    BUDGET["run"] += cout
    BUDGET["appels"] += 1
    return d, h


class OddsAPI:
    def __init__(self, cle):
        self.cle = cle
        self.credits_restants = None
        self.credits_utilises = 0

    def get(self, chemin, **params):
        params["apiKey"] = self.cle
        url = f"{API}{chemin}?{urllib.parse.urlencode(params)}"
        data, h = http_json(url)
        h = {k.lower(): v for k, v in h.items()}
        if "x-requests-remaining" in h:
            self.credits_restants = int(float(h["x-requests-remaining"]))
        self.credits_utilises += int(float(h.get("x-requests-last", 0) or 0))
        return data


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- collecte
NB_JOURS = 7


def fin_fenetre(maintenant):
    """Jusqu'à la fin du 7e jour (heure de Paris) : toute la semaine qui vient."""
    local = maintenant.astimezone(site_web.PARIS)
    fin = (local + timedelta(days=NB_JOURS)).replace(hour=0, minute=0, second=0, microsecond=0)
    return fin.astimezone(timezone.utc)


def jour_de(m):
    return datetime.fromisoformat(m["debut"].replace("Z", "+00:00")).astimezone(site_web.PARIS).strftime("%Y-%m-%d")


COTES_BUDGET = DATA / "cotes_budget.json"
SECOURS = {"actif": False}


def quota_du_jour(api, cfg, maintenant):
    """Répartit les crédits restants du mois sur les jours restants (les relances du même jour comptent)."""
    import calendar
    jour = maintenant.astimezone(site_web.PARIS).strftime("%Y-%m-%d")
    reste = api.credits_restants if api.credits_restants is not None else 9999
    b = memoire.charger(COTES_BUDGET, {})
    nb_jours = calendar.monthrange(maintenant.year, maintenant.month)[1] - maintenant.day + 1
    if b.get("jour") != jour:
        b = {"jour": jour, "alloue": min(cfg["credits_max_par_jour"], reste // max(1, nb_jours)), "utilise": 0}
    else:   # 25/12 : un plafond relevé dans la config compte dès le passage suivant (sans dépasser la part du jour)
        b["alloue"] = max(b["alloue"], min(cfg["credits_max_par_jour"], (reste + b.get("utilise", 0)) // max(1, nb_jours)))
    cap = max(0, min(b["alloue"] - b["utilise"], reste))
    b["prevu"] = cap
    COTES_BUDGET.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
    return cap


def noter_credits(n):
    b = memoire.charger(COTES_BUDGET, {})
    if b:
        b["utilise"] = b.get("utilise", 0) + n
        COTES_BUDGET.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")


def choisir_championnats(api, cfg, maintenant):
    """Liste les championnats de foot qui ont des matchs bientôt (gratuit)."""
    sports = api.get("/sports")
    cap = quota_du_jour(api, cfg, maintenant)
    print(f"    quota cotes : {cap} championnat(s) aujourd'hui ({api.credits_restants} crédits restants ce mois-ci)")
    if cap <= 0:
        return []
    foot = [s["key"] for s in sports
            if s.get("group") == "Soccer" and s.get("active") and not s.get("has_outrights")]
    prio = cfg["championnats_prioritaires"]
    # compétitions sans forme ni historique (sélections, féminines, amicaux) : pas de crédits dessus
    foot = [k for k in foot if not moteur._sans_donnees({"sport_key": k})]
    # les crédits vont d'abord aux championnats où l'expert gagne vraiment (carnet), puis aux prioritaires
    try:
        _, det = expert.specialites(expert.charger(DATA / "carnet.json"))
    except Exception:
        det = {}

    def interet(k):
        s = det.get(site_web.championnat(k, "")[1]) or {}
        if s.get("n", 0) >= 15 and s.get("roi") is not None:
            return s["roi"]
        return 0.0 if k in prio else -0.05
    foot.sort(key=lambda k: (-interet(k), prio.index(k) if k in prio else len(prio), k))
    print("    ordre des championnats : " + ", ".join(f"{site_web.championnat(k, '')[1]} {interet(k) * 100:+.0f} %" for k in foot[:8]))

    # 💡 crédits malins : la liste des matchs est gratuite, seules les cotes coûtent.
    # On paie d'abord les championnats qui jouent dans les 48 h et dont les cotes sont vieilles,
    # puis ceux qu'on n'a encore jamais lus ; les cotes encore fraîches restent en cache.
    fin = fin_fenetre(maintenant)
    cache = memoire.charger(DATA / "cotes_cache.json", {})
    par_ligue = cache.get("par_ligue") or {}
    candidats = []
    for rang, cle in enumerate(foot[:45]):
        try:
            evts = api.get(f"/sports/{cle}/events", commenceTimeFrom=iso(maintenant), commenceTimeTo=iso(fin))
        except Exception as e:
            print(f"  ! {cle}: {e}")
            continue
        if not evts:
            continue
        debuts = [datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")) for ev in evts]
        n48 = sum(d <= maintenant + timedelta(hours=48) for d in debuts)
        info = par_ligue.get(cle) or {}
        age = ((maintenant - datetime.fromisoformat(info["maj"])).total_seconds() / 3600) if info.get("maj") else 1e9
        if info.get("betclic") == 0 and info.get("n", 0) >= 3:
            if age < 24 * 7:
                continue   # aucun match chez ton bookmaker la dernière fois : on ne repaie pas avant une semaine
            palier = 3     # 25/12 : on revérifie chaque semaine (Betclic ajoute parfois le championnat), en dernier
        elif n48 and age > 20:
            palier = 0   # matchs bientôt, cotes vieilles d'hier : à rafraîchir
        elif age > 1e8:
            palier = 1   # jamais lu : nouveaux matchs à découvrir
        elif age > 72:
            palier = 2   # matchs plus tard, cotes vieilles de 3 jours
        else:
            continue     # cotes encore fraîches : on garde le cache, crédit économisé
        candidats.append((palier, rang, cle, n48, len(evts)))
    candidats.sort()
    retenus = [c[2] for c in candidats[:cap]]
    print("    crédits malins : " + ", ".join(f"{site_web.championnat(c[2], '')[1] or c[2]} (palier {c[0]}, {c[3]} matchs sous 48 h)"
                                           for c in candidats[:cap]))
    return retenus


def recuperer_matchs(api, cfg, championnats, maintenant):
    fin = fin_fenetre(maintenant)
    matchs = []
    import time
    for cle in championnats:
        time.sleep(1.2)   # la source des cotes refuse les appels trop rapprochés (erreur 429)
        try:
            matchs += api.get(f"/sports/{cle}/odds",
                              bookmakers=",".join(cfg["bookmakers_interroges"][:10]),
                              markets="h2h", oddsFormat="decimal",
                              commenceTimeFrom=iso(maintenant), commenceTimeTo=iso(fin))
        except Exception as e:
            print(f"  ! cotes {cle}: {e}")
    return matchs


# ---------------------------------------------------------------- avis des experts (IA)
CONSIGNE_IA = """Tu es un pronostiqueur football expérimenté et prudent.
Match : {dom} - {ext} ({champ}), coup d'envoi {debut} UTC.
Pari envisagé : {issue} à la cote {cote:.2f} (probabilité du marché {proba:.0%}).
{stats}
{memoire}

Cherche sur le web les infos les plus récentes : compositions probables, blessés et suspendus,
déclarations des coachs, forme récente, contexte (enjeu, calendrier chargé, ambiance),
et ce que disent les pronostiqueurs et la presse locale.
Cherche surtout les SIGNAUX DE SURPRISE qui font tomber les favoris : fatigue (match européen ou de coupe
3 jours avant ou après), rotation annoncée, cadres absents, série sans victoire à domicile, adversaire qui
remonte (nouvel entraîneur, série positive), match sans enjeu pour le favori. Un favori n'est jamais « sûr ».

Réponds UNIQUEMENT avec ce JSON, en français :
{{"avis": "confirme" | "prudence" | "eviter",
  "resume": "2 phrases maximum",
  "points": ["3 à 5 faits courts et vérifiés"],
  "a_retenir": {{"{dom}": ["faits durables utiles pour les prochains matchs"], "{ext}": ["..."]}}}}
"a_retenir" = seulement des faits qui resteront vrais quelques semaines (blessure longue, suspension,
crise, changement d'entraîneur, série en cours). Liste vide si rien de durable.
"confirme" = rien ne contredit le pari. "prudence" = signal mitigé. "eviter" = info importante contre le pari
(ex. joueur clé absent que la cote n'a peut-être pas encore intégré)."""

PROFOND = """

ANALYSE APPROFONDIE : ce match fait partie de la sélection de la semaine, l'expert le suit jusqu'au jour J.
Creuse davantage que d'habitude : blessés ET leur importance réelle dans l'équipe, rotation probable
(match de coupe ou d'Europe avant/après), enjeu au classement pour chacun, série en cours,
déplacement, météo, arbitre, et ce qui a changé depuis hier. Sois exigeant : au moindre doute sérieux, « prudence » ;
une info qui retourne le match, « eviter »."""


LECONS_TXT = ""
ERREURS_IA = []


def _err(e):
    detail = ""
    try:
        detail = e.read().decode()[:300] if hasattr(e, "read") else ""
    except Exception:
        pass
    txt = f"{getattr(e, 'code', '')} {e} {detail}".strip()[:400]
    ERREURS_IA.append(txt)
    return txt


IA_DEBUG = []   # les dernières réponses brutes (pour comprendre un échec sans repayer)


def _ia_json(corps, timeout=240):
    """Appel à l'IA avec recherche web ; laisse finir les tours « en pause » (2 fois max) ; renvoie le JSON."""
    entetes = {"x-api-key": CLE_IA_COURANTE[0], "anthropic-version": "2023-06-01", "content-type": "application/json"}
    # le modèle réfléchit avant de répondre (environ 5 000 jetons) : assez de place pour réfléchir ET répondre
    corps = dict(corps, max_tokens=max(corps.get("max_tokens", 0), 16000))
    data, _ = ia_post("https://api.anthropic.com/v1/messages", data=json.dumps(corps).encode(), headers=entetes, timeout=timeout)
    tours = 0
    while data.get("stop_reason") == "pause_turn" and tours < 2:
        tours += 1
        corps = dict(corps, messages=corps["messages"] + [{"role": "assistant", "content": data.get("content", [])}])
        data, _ = ia_post("https://api.anthropic.com/v1/messages", data=json.dumps(corps).encode(), headers=entetes, timeout=timeout)
    txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    IA_DEBUG.append({"arret": data.get("stop_reason"), "pauses": tours, "longueur": len(txt), "fin": txt[-600:],
                     "usage": data.get("usage")})
    debut, fin = txt.find("{"), txt.rfind("}")
    if debut < 0 or fin < debut:
        raise ValueError(f"réponse sans JSON (arrêt : {data.get('stop_reason')}, {len(txt)} car.) {txt[:120]!r}")
    try:
        return json.loads(txt[debut: fin + 1])
    except ValueError:
        sauve = _sauver_verdicts(txt)
        if sauve:
            return sauve
        raise


def _sauver_verdicts(txt):
    """Réponse coupée ou mal formée : on récupère un par un les verdicts complets."""
    d = json.JSONDecoder()
    k = txt.find("[", txt.find('"verdicts"'))
    if k < 0:
        return None
    out = []
    while True:
        k = txt.find("{", k)
        if k < 0:
            break
        try:
            v, fin = d.raw_decode(txt, k)
        except ValueError:
            k += 1
            continue
        if isinstance(v, dict) and "verdict" in v:
            out.append(v)
        k = fin
    return {"verdicts": out} if out else None


CLE_IA_COURANTE = [""]


def appel_ia(texte, cfg, cle_ia, max_uses=3, max_tokens=6000, timeout=240):
    CLE_IA_COURANTE[0] = cle_ia
    corps = {"model": cfg["modele_ia"], "max_tokens": max_tokens,
             "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": max_uses}],
             "messages": [{"role": "user", "content": texte}]}
    return _ia_json(corps, timeout)


CONSIGNE_JOUR = """Tu es un pronostiqueur football expert, exigeant et honnête. Voici les matchs du jour.
Pour CHAQUE match, cherche sur le web l'actu récente (blessés, suspendus, rotation, forme, enjeu, fatigue)
puis donne TON verdict : est-ce qu'il y a un bon pari 1-N-2 à jouer, oui ou non ?

{matchs}

{lecons}

Réponds UNIQUEMENT avec ce JSON, en français :
{{"verdicts": [{{"n": numéro du match (un nombre), "verdict": "jouer" | "prudence" | "eviter",
  "pari": "1" | "N" | "2" | "aucun", "raison": "1 à 2 phrases concrètes, avec les faits trouvés",
  "absents_1": nombre de TITULAIRES HABITUELS de l'équipe qui reçoit absents (blessés, suspendus) — 0 si aucun ou inconnu,
  "absents_2": même chose pour l'équipe qui se déplace}}]}}
Pour absents_1 / absents_2 : compte seulement les vrais titulaires confirmés absents pour CE match, pas les remplaçants ni les incertains.
"jouer" = tu le jouerais vraiment, l'actu et la forme vont dans le sens du pari.
"prudence" = jouable mais avec un vrai doute. "eviter" = pas bon : piège, actu défavorable ou match trop ouvert (pari "aucun").
Sois sévère : les favoris à petite cote perdent souvent, ne dis « jouer » que si tu y crois vraiment."""


ALERTES_ROUGES = {"serie_noire": "série noire (3 défaites sur 5)", "fragile_domicile": "aucune victoire récente à domicile",
                  "bas_contre_haut": "bas du classement contre haut", "absences_cles": "joueur clé absent"}


def _resultats_carnet(carnet):
    res = {}
    for p in carnet:
        for j in p["jambes"]:
            sc = j.get("score")
            if sc and sc != "annulé" and "-" in sc:
                h, a = map(int, sc.split("-"))
                res[j["id"]] = {"res": "1" if h > a else "2" if a > h else "N", "score": sc}
    return res


def _alertes_txt(m):
    """Note de force + alertes « match piège » à donner à l'IA (gratuit, calculé avant)."""
    # la note de force n'est PAS donnée à l'IA : testée sur 4 000 matchs, elle est moins fiable que les cotes,
    # et l'IA avait tendance à s'appuyer dessus pour contredire le marché
    t = ""
    pg = m.get("pieges") or {}
    for c, nom in (("1", m["domicile"]), ("2", m["exterieur"])):
        if pg.get(c):
            t += f" Alertes pour {nom} : " + " ; ".join(pg[c]) + "."
    return (t + " " + _atouts_txt(m)).strip()


def _atouts_txt(m):
    """🏰✈️ / 🛣️ / ⚖️ atouts et pièges testés sur 6 saisons (sondes 4 et 5, 21/12/2026), donnés à l'IA pour qu'elle
    les combine avec l'actu (gratuit, calculé avant). Ce sont des tendances, pas des certitudes."""
    try:
        pr = {i.get("court"): i.get("proba") or 0 for i in m.get("issues") or []}
        st = m.get("stats") or {}
        t = []
        am = moteur.atouts_maison(m)
        if "voyageur" in am and 0.45 <= pr.get("1", 0) <= 0.55:
            t.append(f"atout testé pour la victoire de {m['domicile']} : forteresse à domicile + {am['voyageur'].split(' : ', 1)[-1]} "
                     f"(sur 6 saisons : 56 % gagnés au lieu de 51 %, +4,7 %)")
        if "bete_noire" in am:
            t.append(f"atout faible pour {m['domicile']} : {am['bete_noire']} (un peu mieux que la moyenne)")
        for c in ("2", "N"):
            for k, v in moteur.atouts_extra(m, c).items():
                if k not in ("route_forte", "face_nul"):
                    continue
                t.append(f"atout testé pour la victoire de {m['exterieur']} : {v} (sur 6 saisons : 71,5 % gagnés au lieu de 67 %, +5,3 %)"
                         if k == "route_forte" else
                         f"atout testé pour le match nul : {v} (sur 6 saisons : 31 % de nuls au lieu de 28 %, +1,5 %)")
        fd = (st.get("domicile") or {}).get("forme") or []
        fe = (st.get("exterieur") or {}).get("forme") or []
        if len(fd) >= 4 and fd[-4:] == ["V"] * 4 and 0.45 <= pr.get("1", 0) <= 0.55:
            t.append(f"piège testé : {m['domicile']} reste sur 4 victoires de suite, sa cote est souvent trop basse "
                     f"(sur 6 saisons : 49 % gagnés, −10 %)")
        if fd.count("N") >= 2 and fe.count("N") >= 2 and 0.24 <= pr.get("N", 0) <= 0.34:
            t.append("piège testé pour le match nul : les deux équipes font souvent nul, la cote du nul est trop basse (−8 %)")
        return ("Atouts et pièges (tendances sur 6 saisons, à combiner avec l'actu) : " + " ; ".join(t) + ".") if t else ""
    except Exception:
        return ""


def _verdicts_paquet(matchs, cfg, cle_ia):
    lignes = []
    for k, m in enumerate(matchs, 1):
        cotes = " / ".join(f'{i["court"]} {i["cote"]:.2f}' for i in m["issues"])
        st = stats.resume_texte(m.get("stats"), m["domicile"], m["exterieur"]) + " " + _alertes_txt(m)
        deja = (m.get("avis") or {}).get("resume")
        lignes.append(f"{k}. {m['domicile']} - {m['exterieur']} ({m['championnat']}, {m['debut'][:16]} UTC). "
                      f"Cotes 1/N/2 : {cotes}. {st}" + (f" Déjà noté : {deja}" if deja else ""))
    res = appel_ia(CONSIGNE_JOUR.format(matchs="\n".join(lignes) + f"\n\nIMPORTANT : donne exactement {len(matchs)} verdicts, "
                        f"un pour chaque numéro de 1 à {len(matchs)}, même si tu n'as rien trouvé sur un match (dis-le dans la raison).",
                        lecons=LECONS_TXT), cfg, cle_ia,
                   max_uses=min(len(matchs) + 1, 5), max_tokens=5000, timeout=300)
    if len(res.get("verdicts", [])) < len(matchs):
        print(f"  ! IA verdicts : {len(res.get('verdicts', []))} reçus pour {len(matchs)} matchs")
    out = {}
    for v in res.get("verdicts", []):
        m = None
        try:
            m = matchs[int(str(v.get("n")).strip(". ")) - 1]
        except Exception:
            txt = str(v.get("n", "")) + " " + str(v.get("match", ""))
            m = next((x for x in matchs if x["domicile"].lower() in txt.lower()), None)
        if m is None:
            continue
        r = str(v.get("raison", "")).lower()
        if any(x in r for x in ("pas pu récupérer", "pas pu trouver", "aucune actualité", "n'ai trouvé aucune", "recherche a échoué")):
            continue   # l'IA n'a rien trouvé : ce n'est pas un vrai « à éviter », le match reste « pas vérifié »
        if v.get("verdict") in ("jouer", "prudence", "eviter"):
            out[m["id"]] = {"verdict": v["verdict"], "pari": v.get("pari") if v.get("pari") in ("1", "N", "2") else None,
                            "raison": str(v.get("raison", ""))[:300]}
            for c in ("1", "2"):   # 🩹 27/12 : faits concrets (titulaires absents), seuls à pouvoir bloquer un pari
                try:
                    out[m["id"]][f"absents_{c}"] = max(0, min(11, int(v.get(f"absents_{c}") or 0)))
                except (TypeError, ValueError):
                    pass
    return out


TAILLE_PAQUET = 6
MAX_VERDICTS = 36


def verdicts_du_jour(matchs, cfg, cle_ia):
    """L'IA donne son verdict sur chaque match du jour, par paquets de 6 (réponse complète, pas tronquée)."""
    out = {}
    for k in range(0, min(len(matchs), MAX_VERDICTS), TAILLE_PAQUET):
        paquet = matchs[k:k + TAILLE_PAQUET]
        try:
            out.update(_verdicts_paquet(paquet, cfg, cle_ia))
        except Exception as e:
            print(f"  ! IA verdicts (paquet {k // TAILLE_PAQUET + 1}) : {_err(e)}")
    return out


def avis_expert(m, v, cfg, cle_ia, profond=False):
    corps = {
        "model": cfg["modele_ia"],
        "max_tokens": 6000,
        "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 7 if profond else 4}],
        "messages": [{"role": "user", "content": CONSIGNE_IA.format(
            dom=m["domicile"], ext=m["exterieur"], champ=m["championnat"], debut=m["debut"],
            issue=v["issue"], cote=v["cote"], proba=v["proba"],
            stats=stats.resume_texte(m.get("stats"), m["domicile"], m["exterieur"]) + " " + _alertes_txt(m),
            memoire=m.get("_memoire", "") + ("\n" + LECONS_TXT if LECONS_TXT else "")) + (PROFOND if profond else "")}],
    }
    CLE_IA_COURANTE[0] = cle_ia
    avis = _ia_json(corps, 180)
    if avis.get("avis") not in ("confirme", "prudence", "eviter"):
        avis["avis"] = "prudence"
    return avis


# ---------------------------------------------------------------- historique / bilan
def charger_historique():
    if HISTORIQUE.exists():
        return json.loads(HISTORIQUE.read_text(encoding="utf-8"))
    return []


def enregistrer_paris(historique, analyses):
    deja = {h["id"] for h in historique}
    for m in analyses:
        v = m["value"]
        if not v or m["id"] in deja:
            continue
        avis = (m.get("avis") or {}).get("avis")
        historique.append({
            "championnat": site_web.championnat(m["sport_key"], m["championnat"])[1], "proba": round(v["proba"], 4), "edge": round(v["edge"], 4),
            "avis": avis, "joue": avis != "eviter",
            "id": m["id"], "sport_key": m["sport_key"], "date": m["debut"],
            "match": f'{m["domicile"]} - {m["exterieur"]}',
            "domicile": m["domicile"], "exterieur": m["exterieur"],
            "pari": v["issue"], "court": v["court"], "cote": v["cote"],
            "mise": v["mise"], "bookmaker": v["bookmaker"], "statut": "en attente", "gain": 0,
        })


COMBINES = DATA / "combines.json"


def _termine(date_iso, maintenant):
    return datetime.fromisoformat(date_iso.replace("Z", "+00:00")) < maintenant - timedelta(hours=3)


def _resultat(s, dom, ext):
    if not s or not s.get("completed") or not s.get("scores"):
        return None, None
    buts = {x["name"]: int(x["score"]) for x in s["scores"]}
    d, e = buts.get(dom), buts.get(ext)
    if d is None or e is None:
        return None, None
    return ("1" if d > e else "2" if e > d else "N"), f"{d}-{e}"


def regler_depuis_carnet(historique, combines):
    """Règle les anciens paris avec les scores déjà trouvés (gratuitement) pour le carnet de l'expert."""
    res = {}
    for p in memoire.charger(DATA / "carnet.json", []):
        for j in p["jambes"]:
            if j.get("score") and "-" in j["score"]:
                d, x = map(int, j["score"].split("-"))
                res[j["id"]] = ("1" if d > x else "2" if x > d else "N", j["score"])
    for h in historique:
        if h["statut"] == "en attente" and h["id"] in res:
            h["res"], h["score"] = res[h["id"]]
            ok = h["res"] == h["court"]
            h["statut"], h["gain"] = ("gagné", round(h["mise"] * (h["cote"] - 1), 2)) if ok else ("perdu", -h["mise"])
    for c in combines:
        if c["statut"] != "en attente":
            continue
        for j in c["jambes"]:
            if not j.get("res") and j.get("id") in res:
                j["res"], j["score"] = res[j["id"]]
                j["ok"] = j["res"] == j["court"]
        if any(j.get("ok") is False for j in c["jambes"]):
            c["statut"], c["gain"] = "perdu", -c["mise"]
        elif all(j.get("ok") for j in c["jambes"]):
            c["statut"], c["gain"] = "gagné", round(c["mise"] * (c["cote"] - 1), 2)


def regler_paris(api, historique, combines, maintenant):
    """Va chercher les scores des paris et combinés terminés (2 crédits par championnat)."""
    simples = [h for h in historique if h["statut"] == "en attente" and _termine(h["date"], maintenant)]
    jambes = [j for c in combines if c["statut"] == "en attente" for j in c["jambes"]
              if not j.get("res") and _termine(j["date"], maintenant)]
    cles = {h["sport_key"] for h in simples} | {j["sport_key"] for j in jambes}
    scores = {}
    for cle in cles:
        try:
            scores.update({s["id"]: s for s in api.get(f"/sports/{cle}/scores", daysFrom=3)})
        except Exception as e:
            print(f"  ! scores {cle}: {e}")
    for h in simples:
        res, score = _resultat(scores.get(h["id"]), h["domicile"], h["exterieur"])
        if not res:
            continue
        h["score"], h["res"] = score, res
        if res == h["court"]:
            h["statut"], h["gain"] = "gagné", round(h["mise"] * (h["cote"] - 1), 2)
        else:
            h["statut"], h["gain"] = "perdu", -h["mise"]
    for j in jambes:
        res, score = _resultat(scores.get(j["id"]), j["domicile"], j["exterieur"])
        if res:
            j["res"], j["score"], j["ok"] = res, score, res == j["court"]
    for c in combines:
        if c["statut"] != "en attente":
            continue
        if any(j.get("ok") is False for j in c["jambes"]):
            c["statut"], c["gain"] = "perdu", -c["mise"]
        elif all(j.get("ok") for j in c["jambes"]):
            c["statut"], c["gain"] = "gagné", round(c["mise"] * (c["cote"] - 1), 2)


def enregistrer_combine(combines, combine, maintenant):
    """Garde le combiné du jour (un par jour, celui du matin), mise fictive de 10 €."""
    if not combine:
        return
    jour = maintenant.astimezone(site_web.PARIS).strftime("%Y-%m-%d")
    du_jour = [c for c in combines if c["jour"] == jour]
    if du_jour:
        c = du_jour[0]
        commence = any(datetime.fromisoformat(j["date"].replace("Z", "+00:00")) <= maintenant for j in c["jambes"])
        if commence or c["statut"] != "en attente":
            return
        combines.remove(c)
    combines.append({
        "jour": jour, "bookmaker": combine["bookmaker"], "cote": round(combine["cote"], 2),
        "proba": round(combine["proba"], 4), "conseille": combine["conseille"], "mise": 10,
        "statut": "en attente", "gain": 0,
        "jambes": [{"id": j["match"]["id"], "sport_key": j["match"]["sport_key"], "date": j["match"]["debut"],
                    "domicile": j["match"]["domicile"], "exterieur": j["match"]["exterieur"],
                    "pari": j["issue"], "court": j["court"], "cote": j["cote"]} for j in combine["jambes"]],
    })


def bilan_combines(combines):
    def calc(cs):
        r = [c for c in cs if c["statut"] in ("gagné", "perdu")]
        mises = sum(c["mise"] for c in r)
        gains = sum(c["gain"] for c in r)
        return {"nb": len(r), "gagnes": sum(c["statut"] == "gagné" for c in r),
                "benefice": round(gains, 2), "roi": gains / mises if mises else None}
    return {"tous": calc(combines), "conseilles": calc([c for c in combines if c["conseille"]]),
            "en_attente": sum(c["statut"] == "en attente" for c in combines)}


def bilan(historique):
    historique = [h for h in historique if h.get("joue", True)]
    regles = [h for h in historique if h["statut"] in ("gagné", "perdu")]
    mises = sum(h["mise"] for h in regles)
    gains = sum(h["gain"] for h in regles)
    return {
        "nb": len(regles),
        "gagnes": sum(h["statut"] == "gagné" for h in regles),
        "en_attente": sum(h["statut"] == "en attente" for h in historique),
        "mises": round(mises, 2),
        "benefice": round(gains, 2),
        "roi": (gains / mises) if mises else None,
    }


# ---------------------------------------------------------------- programme principal
def d_stats(a):
    import demo as d
    return d.stats_fictives(a)


def main():
    demo = "--demo" in sys.argv
    cfg = charger_config()
    maintenant = datetime.now(timezone.utc)
    DATA.mkdir(exist_ok=True)

    if demo:
        import demo as d
        matchs = d.matchs_fictifs(maintenant)
        historique = d.historique_fictif(maintenant)
        combines = d.combines_fictifs(maintenant)
        appris = memoire.apprendre(historique, combines)
        api = None
    else:
        cle = os.environ.get("ODDS_API_KEY")
        if not cle:
            sys.exit("Il manque la clé ODDS_API_KEY (voir le guide).")
        api = OddsAPI(cle)
        historique = charger_historique()
        combines = json.loads(COMBINES.read_text(encoding="utf-8")) if COMBINES.exists() else []
        print("1/4 Règlement des paris passés (scores ESPN du carnet, sans crédit)…")
        regler_depuis_carnet(historique, combines)
        appris = memoire.apprendre(historique, combines)
        cfg["ajustements"] = appris["ajustements"]
        (DATA / "memoire.json").write_text(json.dumps(appris, ensure_ascii=False, indent=1), encoding="utf-8")
        print("    " + " | ".join(appris["lecons"]))
        print("2/4 Recherche des championnats avec des matchs…")
        champs = choisir_championnats(api, cfg, maintenant)
        print(f"    {len(champs)} championnats retenus")
        print("3/4 Récupération des cotes…")
        avant = api.credits_utilises
        matchs = recuperer_matchs(api, cfg, champs, maintenant) if champs else []
        noter_credits(api.credits_utilises - avant)
        # cache : les championnats non récupérés aujourd'hui gardent leurs dernières cotes connues
        cache = memoire.charger(DATA / "cotes_cache.json", {})
        frais = {m["sport_key"] for m in matchs}
        anciens = [m for m in cache.get("matchs", []) if m.get("sport_key") not in frais
                   and datetime.fromisoformat(m["commence_time"].replace("Z", "+00:00")) > maintenant]
        if anciens:
            print(f"    {len(anciens)} matchs repris du cache (cotes d'un passage précédent)")
        matchs = matchs + anciens
        if not matchs:
            # mode secours : quota de cotes vide → cotes gratuites publiées par ESPN (un seul bookmaker)
            print("    Mode secours : cotes ESPN (gratuites)")
            jl = {}
            matchs = direct.cotes_espn(maintenant, journal=jl)
            (DATA / "secours_journal.json").write_text(json.dumps(jl, ensure_ascii=False, indent=1), encoding="utf-8")
            if matchs:
                SECOURS["actif"] = True
                cfg["bookmakers_minimum"] = 1
                cfg["bookmakers_jouables"] = list(cfg["bookmakers_jouables"]) + ["espn"]
            print(f"    {len(matchs)} matchs avec cotes ESPN")
        if not SECOURS["actif"]:
            pl = cache.get("par_ligue") or {}
            for cle in frais:   # date de lecture et présence de ton bookmaker, par championnat
                ms = [m for m in matchs if m.get("sport_key") == cle]
                pl[cle] = {"maj": maintenant.isoformat(), "n": len(ms),
                           "betclic": sum(1 for m in ms if any(b.get("key") in cfg["bookmakers_jouables"] for b in m.get("bookmakers", [])))}
            (DATA / "cotes_cache.json").write_text(json.dumps({"maj": maintenant.isoformat(), "matchs": matchs, "par_ligue": pl},
                                                              ensure_ascii=False), encoding="utf-8")

    if not demo:   # justesse mesurée de chaque bookmaker (passages précédents) : poids du consensus
        bookmakers.charger(DATA / "bookmakers.json")
    analyses = [a for a in (moteur.analyser_match(m, cfg) for m in matchs) if a]
    _esp = {m["id"]: m["_espn"] for m in matchs if m.get("_espn")}
    for a in analyses:
        if a["id"] in _esp:
            a["espn"] = _esp[a["id"]]
    analyses.sort(key=lambda a: a["debut"])
    values = sorted([a for a in analyses if a["value"]], key=lambda a: -a["value"]["edge"])
    print(f"    {len(analyses)} matchs analysés, {len(values)} value bets")

    print("    Forme et stats des équipes…")
    st = stats.Stats(maintenant)
    for a in analyses:
        if demo:
            a["stats"] = d_stats(a)
        else:
            try:
                a["stats"] = st.pour_match(a)
            except Exception as e:
                print(f"  ! stats {a['domicile']}: {e}")
    if not demo:
        try:
            jd = direct.relier(analyses, maintenant)
            (DATA / "espn_journal.json").write_text(json.dumps(jd, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"    direct : {jd['relies']} matchs reliés aux scores en direct")
        except Exception as e:
            print(f"  ! direct : {e}")
            jd = {}
        # fatigue (gratuit) : match de coupe d'Europe 3 jours avant ou après
        try:
            europe = direct.matchs_europeens(maintenant)
            nf = direct.marquer_fatigue(analyses, europe)
            jd.update(europe=len(europe), fatigue=nf)
            (DATA / "espn_journal.json").write_text(json.dumps(jd, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"    fatigue : {nf} matchs avec une équipe qui joue en Europe à 3 jours")
        except Exception as e:
            print(f"  ! fatigue : {e}")
        (DATA / "stats_journal.json").write_text(json.dumps(st.journal, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"    stats : {st.journal['equipes_trouvees']} équipes trouvées, {len(st.journal['equipes_manquees'])} manquées")

    # note de force maison (Elo, gratuit) puis alertes « match piège »
    fo = force.Force()
    nf = 0
    for a in analyses:
        try:
            s_ = a.get("stats") or {}
            if not demo and s_.get("noms"):
                a["force"] = fo.pour_match(st.resultats(a.get("sport_key", "")), a.get("sport_key"),
                                           s_["noms"][0], s_["noms"][1], a["issues"])
                nf += bool(a.get("force"))
        except Exception as e:
            print(f"  ! force {a['domicile']}: {e}")
    try:
        cp = memoire.charger(DATA / "compos.json", {})
        for a in analyses:
            if a["id"] in (cp.get("matchs") or {}):
                a["compos"] = cp["matchs"][a["id"]]
    except Exception as e:
        print(f"  ! compos : {e}")
    npg = 0
    try:
        npg = pieges.marquer(analyses)
        # si le carnet prouve que les favoris « piège » ratent plus que prévu, on les écarte des combinés
        moteur.PIEGE_EXCLU = autopsie.ajustements(expert.charger(DATA / "carnet.json")).get("piege", {}).get("ajust", 0) < 0 \
            if not demo else False
    except Exception as e:
        print(f"  ! pièges : {e}")
    print(f"    force : {nf} matchs notés · pièges : {npg} favoris en alerte")
    if not demo:   # les paris de buts sont corrigés d'après leurs vrais résultats (gratuit)
        try:
            _c = expert.charger(DATA / "carnet.json")
            moteur.CALIB_BUTS = expert.calib_buts(_c)
            moteur.BUTS_FAIBLES = expert.zones_faibles_buts(_c)
            print(f"    paris de buts évités : {sorted(moteur.BUTS_FAIBLES)}")
            moteur.ZONES_FAIBLES = expert.zones_faibles(_c)
            moteur.CHAMPS_FAIBLES = {k for k, v in expert.specialites(_c)[0].items() if v < 0}
            print(f"    calibrage buts : {moteur.CALIB_BUTS} · zones évitées : {sorted(moteur.ZONES_FAIBLES)}"
                  f" · championnats évités : {sorted(moteur.CHAMPS_FAIBLES)}")
        except Exception as e:
            print(f"  ! calibrage buts : {e}")
    for a in analyses:
        a["buts"] = moteur.analyser_buts(a)
        a["champ_nom"] = site_web.championnat(a.get("sport_key", ""), a.get("championnat", ""))[1]

    # 📏 les leçons deviennent des règles obligatoires, puis 🎲 chaque match est simulé 10 000 fois
    try:
        if not demo:
            regles.apprendre(expert.charger(DATA / "carnet.json"))
        for l in regles.ETAT["lecons"]:
            print("    " + l)
    except Exception as e:
        print(f"  ! règles apprises : {e}")
    ns = 0
    for a in analyses:
        try:
            a["sim"] = simulation.simuler(a, ({} if demo else st.details).get(a.get("sport_key", "")))
            ns += bool(a["sim"])
        except Exception as e:
            print(f"  ! simulation {a['domicile']}: {e}")
    try:
        regles.appliquer(analyses)
        print(f"    simulation : {ns} matchs joués {simulation.N_SIMS} fois · poids du simulateur "
              f"{regles.ETAT['poids_sim']:.0%} · {len(regles.ETAT['interdits'])} interdictions, "
              f"{len(regles.ETAT['corrections'])} corrections")
    except Exception as e:
        print(f"  ! corrections : {e}")
    if demo and analyses:
        analyses[0]["fatigue"] = {"2": f"{analyses[0]['exterieur']} joue en Ligue des champions il y a 2 jours"}

    # matchs du jour déjà commencés : la source des cotes ne les donne plus après le coup d'envoi,
    # on les reprend du passage précédent pour les afficher et les suivre en direct (jamais conseillés)
    if not demo:
        fichier_jour = DATA / "aujourdhui.json"
        jour_local = maintenant.astimezone(site_web.PARIS).strftime("%Y-%m-%d")
        avant = memoire.charger(fichier_jour, {})
        presents = {a["id"] for a in analyses}
        if avant.get("jour") == jour_local:
            for a in avant.get("matchs", []):
                if a["id"] not in presents and datetime.fromisoformat(a["debut"].replace("Z", "+00:00")) <= maintenant:
                    a.update({"value": None, "deja_commence": True})
                    analyses.append(a)
            analyses.sort(key=lambda a: a["debut"])
        garder = [{k: v for k, v in a.items() if k not in ("avis", "_memoire", "favori")}
                  for a in analyses if jour_de(a) == jour_local]
        fichier_jour.write_text(json.dumps({"jour": jour_local, "matchs": garder}, ensure_ascii=False, default=str), encoding="utf-8")

    # aujourd'hui et demain : chacun ses paris et ses combinés
    local = maintenant.astimezone(site_web.PARIS)
    auj = local.strftime("%Y-%m-%d")
    jours = []
    for k in range(NB_JOURS):
        cle = (local + timedelta(days=k)).strftime("%Y-%m-%d")
        quand = "aujourd'hui" if k == 0 else "demain" if k == 1 else site_web.nom_jour(cle)
        an_j = [a for a in analyses if jour_de(a) == cle]
        jouables = [a for a in an_j if not a.get("deja_commence")]
        jours.append({"cle": cle, "quand": quand, "analyses": an_j,
                      "values": [a for a in values if jour_de(a) == cle],
                      "combos": moteur.diversifier(moteur.combines_experts(jouables, cfg) + moteur.combines_buts(jouables)),
                      "buts": moteur.pronos_buts(jouables)})
    if not demo:
        (DATA / "semaine.json").write_text(json.dumps([{"jour": j["cle"], "matchs": len(j["analyses"]),
            "value_bets": len(j["values"]), "combines": [(c["style"], c["conseille"], round(c["cote"], 2), round(c["proba"], 3)) for c in j["combos"]]}
            for j in jours], ensure_ascii=False, indent=1), encoding="utf-8")
    for j in jours:   # 🎯 système 2 sur 3 sur les matchs du meilleur Gros gain
        sy = moteur.systeme_2_3(j["combos"])
        if sy:
            j["combos"].append(sy)
    an_auj = jours[0]["analyses"]
    combine = moteur.combine_du_jour(an_auj, cfg)        # le combiné suivi dans le bilan (aujourd'hui)
    combos = [c for j in jours for c in j["combos"]]

    # le carnet de l'expert (réglé tôt) : ce qu'il a appris de ses résultats oriente la sélection
    global LECONS_TXT
    if demo:
        import demo as d
        carnet = d.carnet_fictif(maintenant)
        lecons = d.lecons_fictives(maintenant)
    else:
        carnet = expert.charger(DATA / "carnet.json")
        try:
            expert.regler(carnet, maintenant)
        except Exception as e:
            print(f"  ! carnet réglement : {e}")
        try:   # cotes ESPN des matchs à venir : matin puis dernière lecture avant le match (cote de clôture)
            print(f"    cotes de clôture suivies : {expert.suivre_cotes(carnet, maintenant)} paris")
        except Exception as e:
            print(f"  ! suivi des cotes : {e}")
        try:   # mémoire par bookmaker : qui s'est le moins trompé sur les matchs joués ?
            fb = bookmakers.mesurer(carnet)
            (DATA / "bookmakers.json").write_text(json.dumps({"maj": maintenant.isoformat(), "bookmakers": fb},
                                                             ensure_ascii=False, indent=1), encoding="utf-8")
            if fb:
                top = sorted(fb.items(), key=lambda x: x[1]["relatif"])[:3]
                print("    bookmakers les plus justes (mêmes matchs) : " + ", ".join(f"{k} ({v['relatif'] * 1000:+.1f}, {v['n']} matchs)" for k, v in top))
        except Exception as e:
            print(f"  ! mémoire bookmakers : {e}")
        lecons = autopsie.charger(DATA / "lecons.json")
        try:   # autopsie gratuite de chaque pari perdu (faits du match ESPN : rouges, penalties, tirs…)
            print(f"    autopsies gratuites : {autopsie.autopsies_gratuites(carnet, lecons, maintenant)}")
        except Exception as e:
            print(f"  ! autopsies gratuites : {e}")
    if not demo:
        try:   # ordre des tickets par rendement réel, et confiance dans les « à éviter » de l'IA
            moteur.ORDRE_ROI = expert.roi_par_style(carnet)
            d_ia = expert.duel_ia(memoire.charger(DATA / "verdicts_hist.json", {}), _resultats_carnet(carnet))
            ev = d_ia.get("eviter") or {}
            moteur.IA_FIABLE = bool(ev.get("n", 0) >= 30 and ev["reel"] < ev["attendu"] - 0.03)
            print(f"    tickets par rendement : {moteur.ORDRE_ROI} · « à éviter » de l'IA "
                  f"{'appliqués' if moteur.IA_FIABLE else 'affichés seulement'} "
                  f"({ev.get('n', 0)} favoris écartés, {(ev.get('reel') or 0) * 100:.0f} % gagnés pour {(ev.get('attendu') or 0) * 100:.0f} % prévus)")
        except Exception as e:
            print(f"  ! ordre / fiabilité IA : {e}")
    selection.AJUST = autopsie.ajustements(carnet)
    selection.SPECIALITE, spec_detail = expert.specialites(carnet)
    if not demo:
        charger_budget(cfg, maintenant)
    LECONS_TXT = autopsie.texte_lecons(lecons)

    # la sélection de la semaine : les matchs où l'expert a le plus confiance, suivis jusqu'au jour J
    sel = {"matchs": {}} if demo else selection.charger(DATA / "selection.json")
    focus = selection.mettre_a_jour(sel, [a for a in analyses if not a.get("deja_commence")], maintenant)
    jouables_auj = [a for a in jours[0]["analyses"] if not a.get("deja_commence")]
    jour_ia = auj
    if not jouables_auj:   # 25/12 : aucun match aujourd'hui → l'IA lit le prochain jour qui a des matchs (gardé pour ce jour-là)
        for j in jours[1:]:
            jj = [a for a in j["analyses"] if not a.get("deja_commence")]
            if jj:
                jouables_auj, jour_ia = jj, j["cle"]
                print(f"    IA : pas de match aujourd'hui, elle lit les matchs du {j['cle']}")
                break
    avis_jour, verdicts = {}, {}

    # l'IA vérifie l'actu des paris simples, puis des matchs des combinés (équilibré d'abord)
    # priorité à aujourd'hui, puis demain
    ordre = sorted([c for c in combos if not c.get("estime")],
                   key=lambda c: (jour_de(c["jambes"][0]["match"]) != auj,
                                  {"equilibre": 0, "prudent": 1, "gros": 2}.get(c["style"], 3)))
    taches, vus = [], set()
    for m in sorted(values, key=lambda m: jour_de(m) != auj):
        taches.append((m, m["value"], m)); vus.add((m["id"], m["value"]["court"]))
    for c in ordre:
        for j in c["jambes"]:
            if (j["match"]["id"], j["court"]) not in vus:
                taches.append((j["match"], j, j)); vus.add((j["match"]["id"], j["court"]))
    # puis l'affiche du jour (le match le plus suivi) si elle n'est pas déjà vérifiée
    an_jour = [a for a in jours[0]["analyses"] if not a.get("deja_commence")]
    if an_jour:
        choc = max(an_jour, key=lambda m: (m["nb_bookmakers"], -abs(m["issues"][0]["proba"] - m["issues"][-1]["proba"])))
        fav = max(choc["issues"], key=lambda i: i["proba"])
        if (choc["id"], fav["court"]) not in vus and not choc.get("value"):
            taches.insert(min(len(taches), 3), (choc, fav, choc))
    taches = taches[: cfg["analyse_ia_max_matchs"]]

    actu = memoire.charger(DATA / "memoire_actu.json", {})
    for m, v, cible in taches:
        m["_memoire"] = memoire.texte_memoire(actu, m["domicile"], m["exterieur"], maintenant)
    cle_ia = os.environ.get("ANTHROPIC_API_KEY")
    ia = {"etat": "eteinte", "ok": 0, "erreur": None, "souvenirs": sum(1 for m, _, _ in taches if m["_memoire"])}
    if cfg.get("analyse_ia") and (taches or focus or jouables_auj or autopsie.a_autopsier(carnet, maintenant)):
        if demo:
            import demo as d
            for m, v, cible in taches:
                cible["avis"] = d.avis_fictif({"value": {"edge": v.get("edge", 0)}})
            for m in focus:
                selection.noter_avis(sel, m["id"], d.avis_fictif({"value": {"edge": 0.05}}), maintenant)
            verdicts = d.verdicts_fictifs(jouables_auj)
            ia["etat"], ia["ok"] = "active", len(taches)
        elif cle_ia:
            print("4/4 Vérification des infos et avis d'experts par l'IA…")
            echecs = 0
            for j in autopsie.a_autopsier(carnet, maintenant):
                try:
                    autopsie.noter_autopsie(carnet, lecons, j, appel_ia(autopsie.consigne(j), cfg, cle_ia, max_uses=2, max_tokens=3000), maintenant)
                    ia["ok"] += 1
                    echecs = 0
                except Exception as e:
                    print(f"  ! autopsie {j['domicile']}: {_err(e)}")
                    echecs += 1
                    if echecs >= 2 or isinstance(e, RuntimeError):   # disjoncteur : on ne paie pas des échecs en série
                        break
            LECONS_TXT = autopsie.texte_lecons(lecons)
            for m in focus[: cfg.get("analyse_profonde_max", 6)]:
                s = sel["matchs"][m["id"]]
                v = {"issue": s["issue"], "cote": s["cote"], "proba": s["proba"], "court": s["court"]}
                m["_memoire"] = memoire.texte_memoire(actu, m["domicile"], m["exterieur"], maintenant)
                try:
                    a = avis_expert(m, v, cfg, cle_ia, profond=True)
                    selection.noter_avis(sel, m["id"], a, maintenant)
                    memoire.retenir(actu, a.get("a_retenir"), maintenant)
                    ia["ok"] += 1
                except Exception as e:
                    print(f"  ! IA sélection {m['domicile']}: {_err(e)}")
            # le ticket du jour : ses matchs sont aussi analysés en profondeur
            deja = {x["id"] for x in focus}
            tk0 = selection.ticket_du_jour(jouables_auj, cfg["bookmakers_jouables"])
            # analyse approfondie du ticket du jour : coupée (coûteuse, et le ticket du jour est en pause)
            for s in ((tk0 or {}).get("jambes", [])[:2] if cfg.get("analyse_profonde_max", 0) > 0 else []):
                if s["id"] in deja:
                    continue
                m = next(a for a in analyses if a["id"] == s["id"])
                m["_memoire"] = memoire.texte_memoire(actu, m["domicile"], m["exterieur"], maintenant)
                try:
                    a = avis_expert(m, s, cfg, cle_ia, profond=True)
                    avis_jour[m["id"]] = a
                    memoire.retenir(actu, a.get("a_retenir"), maintenant)
                    ia["ok"] += 1
                except Exception as e:
                    print(f"  ! IA ticket du jour {m['domicile']}: {_err(e)}")
            # le verdict de l'IA sur chaque match du jour (un seul appel)
            try:
                for a in jouables_auj:
                    if a["id"] in avis_jour and not a.get("avis"):
                        a["avis"] = avis_jour[a["id"]]
                # économie : l'IA ne juge que les matchs qui comptent (ticket du jour, contre la foule, meilleurs candidats)
                # ordre : les matchs des combinés du jour (ceux que tu joues), le ticket du jour, contre la foule,
                # les meilleurs candidats, puis les favoris les plus nets
                ids_auj = {a["id"] for a in jouables_auj}
                # tous les matchs des combinés d'abord (les plus rentables en premier) : l'IA confirme ou signale un doute
                # 🤝 d'abord les matchs où Pinnacle dit qu'une équipe gagne (le duo Pinnacle + IA), les plus nets en premier
                # tour à tour : un favori du duo, un pari maison, un pari bonus… (le budget IA couvre ~6 matchs par jour)
                _duo = [m["id"] for _, _, m in moteur.duo_candidats(jouables_auj)]
                _mai = [m["id"] for p, c, m in moteur.duo_candidats(jouables_auj) if c == "1" and p <= 0.56]
                _bo = [m["id"] for k in ("rembourse", "freebet") for _, m, _ in moteur.bonus_options(jouables_auj, n=2).get(k, [])]
                ordre = [x for t in __import__("itertools").zip_longest(_duo, _mai, _bo) for x in t if x]
                # 🏰✈️ 🛣️ ⚖️ les matchs avec un atout testé passent devant : l'IA les vérifie en premier (21/12)
                _at = [a["id"] for a in jouables_auj if _atouts_txt(a) and "atout testé" in _atouts_txt(a)]
                ordre = _at + [x for x in ordre if x not in _at]
                ordre += [j["match"]["id"] for c in sorted(jours[0].get("combos") or [],
                                                          key=lambda c: -moteur.ORDRE_ROI.get(c.get("style"), 0))
                         if c.get("style") != "verifie" for j in c["jambes"]]
                ordre += [s["id"] for s in (tk0 or {}).get("jambes", [])]
                ordre += [a["id"] for a in jouables_auj if selection.contre_la_foule(a)]
                cands = [(selection.candidat(a), a["id"]) for a in jouables_auj]
                ordre += [i for n, i in sorted(((c["note"], i) for c, i in cands if c), reverse=True)]
                ordre += [a["id"] for a in sorted(jouables_auj, key=lambda a: -max(i["proba"] for i in a["issues"]))]
                try:   # matchs déjà vérifiés aujourd'hui : on ne repaie pas pour eux
                    _fv = json.loads((DATA / "verdicts_jour.json").read_text(encoding="utf-8"))
                    deja_v = set(_fv.get("v", {})) if _fv.get("jour") == jour_ia else set()
                except Exception:
                    deja_v = set()
                prio = set()
                for i in ordre:
                    if len(prio) >= cfg.get("verdicts_max", 8):
                        break
                    if i in ids_auj and i not in deja_v:
                        prio.add(i)
                choisis = [a for a in jouables_auj if a["id"] in prio][: cfg.get("verdicts_max", 8)]
                verdicts = verdicts_du_jour(sorted(choisis, key=lambda a: a["debut"]), cfg, cle_ia) if choisis else {}
                ia["ok"] += 1 if verdicts else 0
            except Exception as e:
                print(f"  ! IA verdicts du jour : {_err(e)}")
            # les verdicts déjà payés aujourd'hui sont gardés : un nouveau passage bloqué par le plafond ne les efface pas
            try:
                fv = DATA / "verdicts_jour.json"
                anciens = json.loads(fv.read_text(encoding="utf-8")) if fv.exists() else {}
                garde = anciens.get("v", {}) if anciens.get("jour") == jour_ia else {}
                garde.update(verdicts)
                verdicts = garde
                fv.write_text(json.dumps({"jour": jour_ia, "v": verdicts}, ensure_ascii=False, indent=1), encoding="utf-8")
                # historique : pour mesurer qui voit le plus juste, l'IA ou les bookmakers
                fh = DATA / "verdicts_hist.json"
                hist = json.loads(fh.read_text(encoding="utf-8")) if fh.exists() else {}
                par_id = {x["id"]: x for x in analyses}
                for mid, v in verdicts.items():
                    m = par_id.get(mid)
                    if m and mid not in hist:
                        hist[mid] = {"jour": auj, "domicile": m["domicile"], "exterieur": m["exterieur"],
                                     "verdict": v.get("verdict"), "pari": v.get("pari"),
                                     "marche": {i["court"]: round(i["proba"], 4) for i in m["issues"]},
                                     "cotes": {i["court"]: i["cote"] for i in m["issues"]}}
                fh.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception as e:
                print(f"  ! verdicts gardés : {e}")
            for m, v, cible in taches:
                try:
                    cible["avis"] = avis_expert(m, v, cfg, cle_ia)
                    memoire.retenir(actu, cible["avis"].get("a_retenir"), maintenant)
                    ia["ok"] += 1
                except Exception as e:
                    detail = e.read().decode()[:200] if hasattr(e, "read") else str(e)[:200]
                    print(f"  ! IA {m['domicile']}: {_err(e)} {detail}")
                    ia["erreur"] = f"{getattr(e, 'code', '')} {detail}".strip()
            ia["etat"] = "active" if ia["ok"] else "erreur"
            (DATA / "memoire_actu.json").write_text(json.dumps(actu, ensure_ascii=False, indent=1), encoding="utf-8")
            (DATA / "ia_debug.json").write_text(json.dumps(IA_DEBUG[-8:], ensure_ascii=False, indent=1), encoding="utf-8")
    elif cfg.get("analyse_ia") and cle_ia:
        ia["etat"] = "rien"
    # un même pari analysé une fois : on recopie l'avis partout où il apparaît
    avis_par_pari = {}
    for m, v, cible in taches:
        if cible.get("avis"):
            avis_par_pari[(m["id"], v["court"])] = cible["avis"]
    for c in combos + ([combine] if combine else []):
        for j in c["jambes"]:
            j.setdefault("avis", avis_par_pari.get((j["match"]["id"], j.get("court"))))

    if not demo:
        enregistrer_paris(historique, [v for v in values if jour_de(v) == auj])
        enregistrer_combine(combines, combine, maintenant)
        HISTORIQUE.write_text(json.dumps(historique, ensure_ascii=False, indent=1), encoding="utf-8")
        COMBINES.write_text(json.dumps(combines, ensure_ascii=False, indent=1), encoding="utf-8")

    ticket_semaine = selection.ticket(sel, analyses, cfg["bookmakers_jouables"])
    # chaque jour : un ticket du jour et l'avis de l'expert sur chaque match
    avis_connus = {k: s["avis"] for k, s in sel["matchs"].items() if s.get("avis")}
    avis_connus.update(avis_jour)
    for a in analyses:
        v = verdicts.get(a["id"])
        if v:
            a["verdict_ia"] = v
            avis_connus.setdefault(a["id"], {"avis": {"jouer": "confirme", "prudence": "prudence", "eviter": "eviter"}[v["verdict"]],
                                             "resume": v["raison"]})
    for a in analyses:
        if a["id"] in avis_connus and not a.get("avis"):
            a["avis"] = avis_connus[a["id"]]
    # les combinés du jour sont refaits avec les avis de l'IA : aucun match qu'elle dit d'éviter
    if verdicts:
        jq = [a for a in jours[0]["analyses"] if not a.get("deja_commence")]
        tv = moteur.ticket_verifie(jq, cfg)
        jours[0]["combos"] = moteur.valider_par_ia(moteur.diversifier(([tv] if tv else []) + moteur.combines_experts(jq, cfg)
                                                                      + moteur.combines_buts(jq)))
        sy = moteur.systeme_2_3(jours[0]["combos"])
        if sy:
            jours[0]["combos"].append(sy)
        print(f"    combinés refaits avec {len(verdicts)} avis de l'IA")
    if not demo:   # classement + derniers matchs (ESPN, gratuit) pour les paris maison possibles
        n_ie = 0
        for a in analyses:
            i1 = next((x for x in a["issues"] if x["court"] == "1"), None)
            if a.get("espn") and not a.get("deja_commence") and i1 and 0.43 <= i1["proba"] <= 0.57 and n_ie < 60:
                try:
                    a["espn_infos"] = direct.infos_match(a)
                    n_ie += 1
                except Exception as e:
                    print(f"  ! infos ESPN {a['domicile']}: {e}")
        print(f"    classement et forme ESPN : {n_ie} matchs")
        try:   # API-Football (clé dans les secrets GitHub) : blessés, suspendus, joueurs clés absents, entraîneurs
            import apifootball
            if apifootball.cle():
                cibles = {a["id"] for a in analyses if a.get("espn_infos")}
                for j in jours[:2]:
                    cibles |= {jb["match"]["id"] for c in (j.get("combos") or []) for jb in c["jambes"]}
                n_af = apifootball.enrichir(analyses, cibles)
                print(f"    API-Football : {n_af} matchs enrichis, {apifootball.ETAT['faites']} requêtes "
                      f"(restantes aujourd'hui : {apifootball.ETAT['restantes']})"
                      + (f" · erreurs : {apifootball.ETAT['erreurs'][:3]}" if apifootball.ETAT["erreurs"] else ""))
        except Exception as e:
            print(f"  ! API-Football : {e}")
    MEMOIRE_CRIBLE = site_web.MEMOIRE_CRIBLE = crible.memoire(carnet)   # 📚 les leçons du carnet pour le crible
    if not demo:   # 📚 archive ESPN de tous les matchs joués : la forme récente des équipes (gratuit)
        try:
            print(f"  Archive des résultats : {archive.maj()}")
            moteur._ARCHIVE.clear()
        except Exception as e:
            print(f"  ! Archive des résultats : {e}")
        try:   # 💪 caractère des équipes : domine sans marquer, répond vite, tue le match… (fiches ESPN, gratuit)
            print(f"  Caractère des équipes : {caractere.maj([a for j in jours for a in j['analyses']], carnet, moteur.archive_index())}")
        except Exception as e:
            print(f"  ! Caractère des équipes : {e}")
    for j in jours:
        for a in j["analyses"]:
            try:
                a["caractere"] = caractere.pour_match(moteur.archive_index(), caractere.trouver(moteur.archive_index(), a), a.get("debut"))
            except Exception:
                a["caractere"] = None
    # ✅ 25/12 : le chasseur contrôle ses propres choix (les paris écartés auraient-ils gagné ?) ; une alerte de l'appli
    # qui écarte surtout des gagnants, preuve solide, est levée toute seule (jamais une règle de l'utilisatrice)
    try:
        CONTROLE = chasseur.controle_ecartes(carnet)
    except Exception as ex:
        print(f"  ! contrôle du chasseur : {ex}")
        CONTROLE = {}
    ALERTES = chasseur.alertes_actives(ALERTES_ROUGES, CONTROLE)
    if len(ALERTES) < len(ALERTES_ROUGES):
        print(f"  ✅ alertes levées (elles écartaient surtout des gagnants) : {sorted(set(ALERTES_ROUGES) - set(ALERTES))}")
    for j in jours:
        jj = [a for a in j["analyses"] if not a.get("deja_commence")]
        j["foule"] = sorted(((a, f) for a in jj if (f := selection.contre_la_foule(a))), key=lambda x: -x[1]["edge"])[:3]
        j["ticket"] = selection.ticket_du_jour(jj, cfg["bookmakers_jouables"], avis_connus)
        j["pronos"] = {a["id"]: selection.avis_match(a) for a in j["analyses"]}
        j["maison_reglage"] = moteur.maison_reglage(carnet)   # 🏠 cote minimum mesurée sur le carnet
        j["maison_fautes"] = moteur.maison_fautes(carnet)       # 🕵️ les signaux qui font perdre (appris sur le carnet)
        j["maison_pin"] = moteur.maison_pinnacle(carnet)        # 📌 règle Pinnacle : cote juste corrigée, mesurée sur le carnet
        j["maison"] = moteur.pari_maison(j["analyses"], cote_mini=None,
                                         fautes=j["maison_fautes"], pin=j["maison_pin"],
                                         hist=moteur.historique_scores(carnet))      # 🏠 test fictif
        # 🛑 le plus rentable seulement : un pari maison avec une alerte rouge (série noire, aucune victoire
        # à domicile, bas contre haut, joueur clé absent) n'est plus « à jouer » ; il reste suivi en fictif
        for x in j["maison"]:
            al = [ALERTES_ROUGES[t] for t in autopsie.traits_jambe({"court": "1", "cote": x["cote"], "proba": x["proba"]}, x["match"])
                  if t in ALERTES_ROUGES]
            if al:   # 🔍 à étudier, pas écarté (19/12) : le chasseur de fautes n'écarte que ce qui est prouvé
                x["a_etudier"] = list(dict.fromkeys((x.get("a_etudier") or []) + al))
        # 🤝 Pinnacle dit qui gagne + l'IA d'accord ; ✋ 26/12 : l'IA qui dit « éviter » ne bloque plus (sauf si ça fait perdre)
        j["duo"] = moteur.duo(j["analyses"], malgre_ia=(CONTROLE.get("malgre_ia") or {}).get("active", True))
        for x in j["duo"]:   # 🛑 + les alertes rouges (série noire, aucune victoire à domicile…) : le crible avait vu juste le 18/12
            al = [ALERTES[t] for t in autopsie.traits_jambe({"court": x["court"], "cote": x["cote"], "proba": x["proba"]}, x["match"])
                  if t in ALERTES]
            if al:
                x["faute"] = al
                if x["prix_ok"]:
                    x["prix_ok"] = False
            # 🕵️⭐ chasseur de fautes (25/12) : faute prouvée = écarté · bon signal prouvé = en tête
            moteur.juger_signaux(x, j["maison_fautes"], [t for t in moteur.traits_pari(
                x["match"], x["court"], x["cote"], x["proba"], moteur.atouts_extra(x["match"], x["court"]))
                if t not in ALERTES_ROUGES], x["court"])
        j["duo"].sort(key=lambda x: (not x["prix_ok"], -len(x.get("bons") or [])))
        j["bonprix"] = moteur.bons_prix(j["analyses"])        # 💰 cotes au-dessus de la cote juste
        # 🔎 crible Betclic branché sur la mémoire du carnet + les mêmes alertes que le pari maison
        try:
            j["crible"] = crible.calculer(j["analyses"], MEMOIRE_CRIBLE, ALERTES, j.get("maison_fautes"), j.get("maison"))
            j["crible_jouer"] = crible.a_jouer(j["crible"])
        except Exception as ex:
            print(f"  ! crible : {ex}")
            j["crible"], j["crible_jouer"] = [], []
        j["bonus"] = moteur.bonus_duo(j["analyses"], j.get("maison_fautes"))          # 🎁🤝 bonus de bienvenue : Pinnacle + l'IA d'accord
        try:   # ⛔ championnats en pause (21/12, durci le 27/12) : l'appli ne joue que les championnats qu'elle sait jouer
            pause = expert.championnats_en_pause(carnet)
            jouables = expert.championnats_jouables(carnet)
            j["champ_pause"] = pause
            j["champ_jouables"] = jouables
            (DATA / "championnats.json").write_text(json.dumps(
                {"jour": datetime.now(site_web.PARIS).strftime("%Y-%m-%d"), "regle": f"jouable = au moins {expert.CHAMP_N_MIN} paris réglés et rentabilité positive",
                 "jouables": jouables, "pause": dict(sorted(pause.items(), key=lambda t: -t[1]["roi"]))},
                ensure_ascii=False, indent=1), encoding="utf-8")

            def _ch(x):
                return site_web.championnat(x["match"].get("sport_key", ""), x["match"].get("championnat", ""))[1]
            bonus_l = [b for b in (j.get("bonus") or {}).values() if b]
            for x in (j.get("maison") or []) + (j.get("duo") or []) + (j.get("crible") or []) + bonus_l:
                c = _ch(x)
                if c in jouables:
                    continue
                b = pause.get(c)
                txt = (f"championnat en pause : {b['gagnes']} gagnés sur {b['n']} ({b['roi'] * 100:+.0f} %) dans le carnet"
                       if b and b["n"] >= expert.CHAMP_N_MIN else
                       f"championnat en pause : pas encore assez de paris ({b['n'] if b else 0} sur {expert.CHAMP_N_MIN})")
                x["faute"] = list(x.get("faute") or []) + [txt]
                x["prix_ok"] = False
                if "jouer" in x:
                    x["jouer"] = False
            # 💶 PRIX JUSTE (29/12/2026, demandé par l'utilisatrice : « que des améliorations ») :
            # sur 118 paris réglés, la cote prise ne valait en moyenne que 92 % du prix juste de Pinnacle (−12,7 % réel).
            # Un pari maison / duo / crible n'est « à jouer » que si sa cote atteint le prix juste de Pinnacle
            # (cote × chances Pinnacle ≥ PRIX_JUSTE_MIN). Sans cote Pinnacle, on ne le joue pas. Le bonus n'est pas touché.
            for x in (j.get("maison") or []) + (j.get("duo") or []) + (j.get("crible") or []):
                pp = moteur._pin_issue(x["match"], x.get("court", "1"))
                if pp and x.get("cote") and x["cote"] * pp >= PRIX_JUSTE_MIN - 1e-9:
                    continue
                txt = (f"prix trop bas : cote {x['cote']:.2f} sous le prix juste Pinnacle {PRIX_JUSTE_MIN / pp:.2f}"
                       if pp else "prix trop bas : pas de cote Pinnacle pour vérifier le prix")
                x["faute"] = list(x.get("faute") or []) + [txt]
                x["prix_ok"] = False
                if "jouer" in x:
                    x["jouer"] = False
            # 📄 Règle de l'utilisatrice (27/12/2026) : les paris sur une équipe donnée à 60 % ou plus
            # (8 sur 10 gagnés dans les bons championnats du carnet) sont PRIORITAIRES : en tête, rien n'est retiré.
            for nom in ("maison", "duo", "crible"):
                lst = j.get(nom) or []
                for x in lst:
                    x["papier"] = (x.get("proba") or 0) >= CHANCES_MIN
                lst.sort(key=lambda x: (not x.get("prix_ok", x.get("jouer", False)), not x.get("papier"),
                                        -len(x.get("bons") or [])))
            j["crible_jouer"] = crible.a_jouer(j.get("crible") or [])
        except Exception as ex:
            print(f"  ! championnats en pause : {ex}")
        try:   # 💰 cagnotte d'essai (27/12) : vrais résultats, sans argent réel, feu vert quand ça rapporte
            j["cagnotte"] = expert.cagnotte(carnet)
            j["cagnotte_17"] = expert.cagnotte(carnet, depuis="2026-12-17")   # si elle avait démarré le 17/12
            (DATA / "cagnotte.json").write_text(json.dumps({"cagnotte": j["cagnotte"], "depuis_17_12": j["cagnotte_17"]},
                                                           ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as ex:
            print(f"  ! cagnotte : {ex}")
        try:   # 🛣️ route forte / ⚖️ face-à-face nul (21/12) : simple information suivie, ne change pas les paris à jouer
            for x in (j.get("maison") or []) + (j.get("duo") or []) + (j.get("crible") or []) + [b for b in (j.get("bonus") or {}).values() if b]:
                ex = moteur.atouts_extra(x["match"], x["court"])
                if ex:
                    x["atouts"] = {**(x.get("atouts") or {}), **ex}
        except Exception as ex:
            print(f"  ! atouts : {ex}")
        try:   # 🧳 outsider en voyage (27/12) : piste en test, notée au carnet pour un bilan réel (pas « à jouer »)
            jou = expert.championnats_jouables(carnet)
            j["voyage"] = []
            for m in j["analyses"]:
                if m.get("deja_commence") or moteur._sans_donnees(m):
                    continue
                ex = moteur.atouts_extra(m, "2")
                if "outsider_ext" not in ex:
                    continue
                i2 = next(i for i in m["issues"] if i["court"] == "2")
                ch = site_web.championnat(m.get("sport_key", ""), m.get("championnat", ""))[1]
                j["voyage"].append({"match": m, "court": "2", "issue": i2["issue"], "cote": i2["cote"], "proba": i2["proba"],
                                    "bookmaker": i2.get("bookmaker"), "atouts": ex, "jouable": ch in jou})
            j["voyage"].sort(key=lambda x: (not x["jouable"], -x["proba"]))
        except Exception as ex:
            print(f"  ! outsider en voyage : {ex}")
            j["voyage"] = []
        j["prudence"] = prudence.du_jour(j["analyses"], cfg)   # IA prudence : nul ou équipe, noté sur 10
        j["prudence_combi"] = prudence.combine(j["prudence"])   # 2 doubles chances chez un seul bookmaker
        j["prudence_gros"] = prudence.gros_combine(j["prudence"])   # grosse cote : 3 à 6 doubles chances
    try:   # 🕵️ tout ce que le chasseur a trouvé ce matin (site + résumé du matin)
        jours[0]["chasseur"] = chasseur.ecrire(DATA / "chasseur.json" if not demo else Path(os.devnull), carnet, maintenant,
                                               jours[0].get("maison_fautes"), CONTROLE)
        for j in jours[1:]:
            j["chasseur"] = jours[0]["chasseur"]
    except Exception as ex:
        print(f"  ! chasseur.json : {ex}")
    if not demo:
        (DATA / "selection.json").write_text(json.dumps(sel, ensure_ascii=False, indent=1), encoding="utf-8")

    # 🧐 l'analyste relit chaque ticket avec du bon sens : je joue / petite mise / je passe
    for j in jours:
        analyste.juger(j["combos"], carnet, maintenant)
    # le carnet de l'expert : chaque prono noté puis réglé tout seul (scores ESPN, sans crédit)
    if not demo:
        expert.noter(carnet, auj, jours[0]["analyses"], jours[0]["values"], jours[0]["combos"], maintenant,
                     semaine=ticket_semaine, analyses_semaine=analyses)
        expert.noter_ticket(carnet, f"jour:{auj}", "jour", auj, jours[0].get("ticket"), analyses, maintenant)
        for j in jours:   # pari maison et bons prix : suivis dans le carnet (fictif)
            expert.noter_simples(carnet, "maison", j["cle"], j.get("maison") or [], maintenant)
            expert.noter_simples(carnet, "duo", j["cle"], j.get("duo") or [], maintenant)
            expert.noter_simples(carnet, "bonus", j["cle"], [b for b in (j.get("bonus") or {}).values() if b], maintenant)
            expert.noter_simples(carnet, "bonprix", j["cle"], j.get("bonprix") or [], maintenant)
            expert.noter_simples(carnet, "crible", j["cle"], j.get("crible_jouer") or [], maintenant)
            expert.noter_simples(carnet, "voyage", j["cle"], j.get("voyage") or [], maintenant)
            expert.retirer_crible(carnet, j["cle"], j.get("crible_jouer") or [], j.get("crible") or [], maintenant)
        try:   # 1re lecture des cotes ESPN pour les pronos qu'on vient de noter
            expert.suivre_cotes(carnet, maintenant)
        except Exception as e:
            print(f"  ! suivi des cotes : {e}")
        # les « rebonds » du jour : suivis à part pour savoir si la méthode rapporte
        for a in jours[0]["analyses"]:
            c = selection.candidat(a)
            if c and c.get("rebond"):
                expert.noter_ticket(carnet, f"rebond:{a['id']}", "rebond", auj,
                                    {"jambes": [{"id": a["id"], "debut": a["debut"], "domicile": a["domicile"], "exterieur": a["exterieur"],
                                                 "court": c["court"], "issue": c["issue"], "proba": c["proba"], "cote_t": c["cote"], "rebond": True}],
                                     "cote": c["cote"], "proba": c["proba"]}, analyses, maintenant)
        for a, f in jours[0].get("foule", []):
            expert.noter_ticket(carnet, f"foule:{a['id']}", "foule", auj,
                                {"jambes": [{"id": a["id"], "debut": a["debut"], "domicile": a["domicile"], "exterieur": a["exterieur"],
                                             "court": f["court"], "issue": f["issue"], "proba": f["proba"], "cote_t": f["cote"]}],
                                 "cote": f["cote"], "proba": f["proba"]}, analyses, maintenant)
        expert.noter_prudence(carnet, auj, jours[0].get("prudence") or [], analyses, maintenant)
        expert.noter_ticket(carnet, f"prudence_combi:{auj}", "prudence_combi", auj, jours[0].get("prudence_combi"), analyses, maintenant)
        expert.noter_ticket(carnet, f"prudence_gros:{auj}", "prudence_gros", auj, jours[0].get("prudence_gros"), analyses, maintenant)
        autopsie.enrichir(carnet, analyses)
        (DATA / "lecons.json").write_text(json.dumps(lecons, ensure_ascii=False, indent=1), encoding="utf-8")
        (DATA / "carnet.json").write_text(json.dumps(carnet, ensure_ascii=False, indent=1), encoding="utf-8")
    analyste.bilan(carnet)
    if not demo:
        analyste.resume(jours[0]["combos"], auj, DATA / "analyste.json")
    # l'expert apprend de ses résultats : un type de ticket qui perd sur la durée n'est plus conseillé
    en_pause = expert.pauses(carnet)
    for j in jours:
        for c in j["combos"]:
            s = en_pause.get(c.get("style"))
            if s:
                c["conseille"] = False if c.get("conseille") is not None else None
                c["desc"] = f"⛔ En pause : ce type de ticket perd sur la durée ({s['roi'] * 100:+.0f} % sur {s['n']} tickets). " + c["desc"]
        expert.trier_conseils(j["combos"], cfg.get("retour_attendu_min", expert.RETOUR_MIN),
                              cfg.get("tickets_conseilles_max", expert.MAX_CONSEILLES))
        regles.rentabilite(j["combos"], cfg.get("retour_rentable_min", 1.0))   # 💸 seulement les tickets rentables
        if "jour" in en_pause:
            j["ticket"] = None
    if "semaine" in en_pause:
        ticket_semaine = None   # toujours noté en fictif dans le carnet, mais plus affiché
    # 📏 le verdict final de chaque ticket du jour (après règles, pauses et rentabilité), pour le résumé du matin
    if not demo:
        try:
            def _jb(x):
                m = x["match"]
                t = x.get("marche") or x.get("court")
                sim = m.get("sim") or {}
                return {"id": m["id"], "match": f"{m['domicile']} - {m['exterieur']}", "debut": m["debut"],
                        "pari": x.get("issue"), "proba": round(x["proba"], 3),
                        "proba_marche": next((round(i["proba_marche"], 3) for i in m["issues"]
                                              if i["court"] == t and i.get("proba_marche")), None),
                        "pourquoi_perdre": (sim.get("pourquoi") or {}).get(t)}
            verdicts_tickets = [{"style": c.get("style"), "nom": c.get("nom"), "num": c.get("num", 1),
                                 "cote": round(c["cote"], 2), "chance": round(c["proba"], 3),
                                 "retour": round(c["proba"] * c["cote"], 3), "conseille": bool(c.get("conseille")),
                                 "raison": c.get("desc", ""), "jambes": [_jb(x) for x in c["jambes"]]}
                                for c in jours[0]["combos"] if c.get("jambes") and c.get("proba") and c.get("cote")]
            (DATA / "regles.json").write_text(json.dumps(dict(regles.resume(), jour=auj, maj=maintenant.isoformat(),
                                                              tickets_du_jour=verdicts_tickets),
                                                         ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        except Exception as ex:
            print(f"  ! regles.json : {ex}")
    if appris is not None:
        appris.setdefault("lecons", [])
        appris["lecons"] = list(regles.ETAT["lecons"]) + [l for l in appris["lecons"] if l not in regles.ETAT["lecons"]]
    # ♟️ le stratège (L'Art de la guerre) : bataille du jour, plan de mises, favoris sûrs. Ne change aucun ticket.
    try:
        jours[0]["strategie"] = strategie.preparer(jours[0]["combos"], jours[0].get("prudence"), carnet, auj, maintenant, cfg,
                                                   None if demo else DATA / "strategie.json",
                                                   jours_suivants=[(j["cle"], j["combos"]) for j in jours[1:]])
        print("  " + jours[0]["strategie"]["phrase"])
    except Exception as ex:
        print(f"  ! stratège : {ex}")
    res_carnet = {}
    for p in carnet:
        for j in p["jambes"]:
            if j.get("score") and "-" in j["score"]:
                dd, xx = map(int, j["score"].split("-"))
                res_carnet[j["id"]] = {"res": "1" if dd > xx else "2" if xx > dd else "N", "score": j["score"]}

    infos = {
        "expert": expert.tableau(carnet),
        "ia_fiable": moteur.IA_FIABLE,
        "auteur": cfg.get("auteur", ""),
        "bookmakers": {k: dict(x, poids=round(bookmakers.poids(k), 2)) for k, x in bookmakers.FIABILITE.items()} if not demo else {},
        "duel_ia": expert.duel_ia(memoire.charger(DATA / "verdicts_hist.json", {}), res_carnet) if not demo else None,
        "lecons": lecons[-8:], "ajust": selection.AJUST, "specialites": spec_detail, "specialite_ajust": selection.SPECIALITE,
        "budget_ia": None if demo else {"depense": round(BUDGET["depense"] + BUDGET["run"], 2), "plafond": BUDGET["max"]},
        "semaine": {"ticket": ticket_semaine, "suivis": sorted(sel["matchs"].values(), key=lambda s: s["debut"])},
        "genere": maintenant,
        "secours": SECOURS["actif"],
        "demo": demo,
        "credits_restants": api.credits_restants if api else None,
        "credits_utilises": api.credits_utilises if api else None,
        "bankroll": cfg["bankroll_euros"],
        "prudence_note_min": float(cfg.get("prudence_note_min", 7)),
        "prudence_calib": expert.calib_prudence(carnet),
        "prudence_pause": en_pause.get("prudence"),
        "prudence_combi_pause": en_pause.get("prudence_combi"),
        "prudence_gros_pause": en_pause.get("prudence_gros"),
        "ia": ia,
        "combines": combines,
        "bilan_combines": bilan_combines(combines),
        "appris": appris,
        "jours": jours,
        "memoire_equipes": len(actu),
        "resultats": {**res_carnet, **{h["id"]: {"res": h["res"], "score": h.get("score", "")} for h in historique if h.get("res")},
                      **{j["id"]: {"res": j["res"], "score": j.get("score", "")}
                         for c in combines for j in c["jambes"] if j.get("res") and j.get("id")}},
    }
    if not demo:
        sauver_budget()
        (DATA / "ia_journal.json").write_text(json.dumps({"quand": maintenant.isoformat(), "etat": ia.get("etat"), "ok": ia.get("ok"),
            "erreurs": ERREURS_IA[:20]}, ensure_ascii=False, indent=1), encoding="utf-8")
    site_web.generer(ICI / "site" / "index.html", analyses, values, historique, bilan(historique), infos, combos)
    print("Site généré : site/index.html")


if __name__ == "__main__":
    main()
