"""Le carnet de l'expert : chaque prono qu'il donne est noté, puis réglé tout seul.

But : savoir, chiffres à l'appui, si l'expert gagne de l'argent sur la durée.
- Chaque prono = mise fictive de 10 € (même mise partout, pour comparer honnêtement).
- On note : le prono de chaque match du jour, les value bets et tous les tickets d'experts.
- Les scores viennent du tableau public d'ESPN : aucun crédit consommé.
"""
import json
from datetime import datetime, timedelta

import direct
import site_web

MISE = 10.0
CATEGORIES = {
    "match": ("🎯", "Prono de chaque match"),
    "value": ("💎", "Value bets"),
    "prudent": ("🛡️", "Combiné Prudent"),
    "equilibre": ("⚖️", "Combiné Équilibré"),
    "gros": ("🚀", "Combiné Gros gain"),
    "buts": ("⚽", "Combiné Buts"),
    "mixte": ("🔀", "Combiné Mixte"),
    "mixte_gros": ("💥", "Mixte gros gain"),
    "systeme": ("🎯", "Système 2 sur 3"),
    "maison": ("🏠", "Pari maison (test)"),
    "bonprix": ("💰", "Bon prix"),
    "voyage": ("🧳", "Outsider en voyage (test)"),
    "verifie": ("🔎", "Vérifié par l'IA"),
    "jour": ("📌", "Ticket du jour"),
    "semaine": ("🔭", "Ticket de la semaine"),
    "rebond": ("🔄", "Rebond"),
    "foule": ("🎯", "Contre la foule"),
    "prudence": ("🛡️", "IA prudence (nul ou équipe)"),
    "prudence_combi": ("🧱", "Combiné IA prudence"),
    "prudence_gros": ("🚀", "Gros combiné IA prudence"),
}
SEUIL_JUGER = 50  # en dessous, c'est trop tôt pour conclure


def _dt(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _jambe(m, court=None, marche=None, pari="", cote=None, proba=None):
    j = {"id": m["id"], "date": m["debut"], "domicile": m["domicile"], "exterieur": m["exterieur"],
         "championnat": site_web.championnat(m.get("sport_key", ""), m.get("championnat", ""))[1],
         "pari": pari, "cote": round(cote, 2) if cote else None, "proba": round(proba, 4) if proba else None}
    if court:
        j["court"] = court
    if marche:
        j["marche"] = marche
    if m.get("espn"):
        j["espn"] = m["espn"]
    # 📏🎲 pour que l'expert apprenne : probabilité du marché et correction du simulateur pour CE pari
    try:
        d1 = (m.get("sim") or {}).get("d1") or {}
        if court:
            i = next((x for x in m.get("issues", []) if x["court"] == court), None)
            if i and i.get("proba_marche"):
                j["p_marche"] = round(i["proba_marche"], 4)
            if court in d1:
                j["sim_d1"] = d1[court]
        elif marche:
            b, base = m.get("buts") or {}, {"moins25": "plus25", "pas_btts": "btts", "moins35": "plus35"}.get(marche, marche)
            signe = -1 if marche in ("moins25", "pas_btts", "moins35") else 1
            if b.get(base + "_marche") is not None:
                j["p_marche"] = round(b[base + "_marche"] if signe > 0 else 1 - b[base + "_marche"], 4)
            if base in d1:
                j["sim_d1"] = round(signe * d1[base], 4)
    except Exception:
        pass
    return j


def _prono(cle, jour, cat, jambes, cote, proba, estime=False, conseille=None, analyste=None):
    p = {"cle": cle, "jour": jour, "cat": cat, "jambes": jambes, "cote": round(cote, 2), "proba": round(proba, 4),
         "estime": estime, "conseille": conseille, "mise": MISE, "statut": "en attente", "gain": 0.0}
    if analyste:   # l'avis de l'analyste (joue / petit / passe) : pour mesurer son flair
        p["analyste"] = analyste
    return p


def noter(carnet, jour, analyses, values, combos, maintenant, semaine=None, analyses_semaine=None):
    """Ajoute (ou remplace tant que rien n'a commencé) les pronos du jour."""
    nouveaux = []
    for m in analyses:
        if m.get("deja_commence") or not m.get("issues"):
            continue
        i = max(m["issues"], key=lambda x: x["proba"])
        jb = _jambe(m, court=i["court"], pari=i["issue"], cote=i["cote"], proba=i["proba"])
        if m.get("probas_bk"):   # mémoire par bookmaker : qui se trompe le moins ?
            jb["bk_p"] = m["probas_bk"]
        if m.get("force"):   # pour le duel : la note de force maison contre les bookmakers
            jb["force_p"] = m["force"]["p"]
            jb["marche_p"] = {x["court"]: round(x["proba"], 4) for x in m["issues"]}
        nouveaux.append(_prono(f"match:{m['id']}", jour, "match", [jb], i["cote"], i["proba"]))
    for m in values:
        v = m["value"]
        if m.get("deja_commence"):
            continue
        nouveaux.append(_prono(f"value:{m['id']}", jour, "value",
                               [_jambe(m, court=v["court"], pari=v["issue"], cote=v["cote"], proba=v["proba"])],
                               v["cote"], v["proba"], conseille=(m.get("avis") or {}).get("avis") != "eviter"))
    for c in combos:
        jb = []
        for j in c["jambes"]:
            if j.get("type") == "buts":
                jb.append(_jambe(j["match"], marche=j["marche"], pari=j["issue"], proba=j["proba"]))
            else:
                jb.append(_jambe(j["match"], court=j["court"], pari=j["issue"], cote=j.get("cote"), proba=j["proba"]))
        cote = c["cote_cible"] if c.get("estime") else c["cote"]
        num = f":{c['num']}" if c.get("num", 1) > 1 else ""
        nouveaux.append(_prono(f"{c['style']}:{jour}{num}", jour, c["style"], jb, cote, c["proba"],
                               estime=bool(c.get("estime")), conseille=c.get("conseille"),
                               analyste=(c.get("analyste") or {}).get("avis")))

    if semaine:
        sem = maintenant.isocalendar()
        jb = []
        for s in semaine["jambes"]:
            m = {"id": s["id"], "debut": s["debut"], "domicile": s["domicile"], "exterieur": s["exterieur"],
                 "sport_key": s.get("sport_key"), "championnat": s.get("championnat", "")}
            esp = next((a.get("espn") for a in analyses_semaine if a["id"] == s["id"]), None) if analyses_semaine else None
            if esp:
                m["espn"] = esp
            jb.append(_jambe(m, court=s["court"], pari=s["issue"], cote=s["cote_t"], proba=s["proba"]))
        nouveaux.append(_prono(f"semaine:{sem[0]}-{sem[1]}", jour, "semaine", jb, semaine["cote"], semaine["proba"],
                               conseille=True))

    par_cle = {p["cle"]: p for p in carnet}
    for n in nouveaux:
        ancien = par_cle.get(n["cle"])
        if ancien:
            fige = ancien["statut"] != "en attente" or any(_dt(j["date"]) <= maintenant for j in ancien["jambes"])
            if fige:
                continue
            # on garde les cotes ESPN déjà lues (matin) pour les mêmes paris
            garde = {(j["id"], j.get("court")): j for j in ancien["jambes"]}
            for j in n["jambes"]:
                a = garde.get((j["id"], j.get("court")))
                if a:
                    for k in ("p_espn_matin", "p_espn_matin_quand", "p_espn_tard", "p_espn_tard_quand"):
                        if k in a:
                            j[k] = a[k]
            carnet.remove(ancien)
        carnet.append(n)
        par_cle[n["cle"]] = n
    # un ticket d'expert qui a disparu avant de commencer (plus proposé) n'est plus suivi
    cles_jour = {n["cle"] for n in nouveaux}
    for p in [p for p in carnet if p["jour"] == jour and p["cle"] not in cles_jour and p["statut"] == "en attente"
              and p["cat"] not in ("semaine", "maison", "bonprix", "voyage")]:
        if all(_dt(j["date"]) > maintenant for j in p["jambes"]):
            carnet.remove(p)
    return carnet


# ---------------------------------------------------------------- règlement (ESPN, gratuit)
def _clv(j, ev):
    """L'expert a-t-il pris le pari avant que le marché bouge dans son sens ?
    On compare la chance donnée par les cotes ESPN le matin (au moment du prono) et à la dernière
    lecture avant le match (passage de l'après-midi). clv > 0 : la cote a baissé après le prono = bon signe."""
    if "clv" in j or not j.get("court") or j["court"] not in ("1", "N", "2"):
        return
    if j.get("p_espn_matin") and j.get("p_espn_tard") and j.get("p_espn_tard_quand", "") > j.get("p_espn_matin_quand", ""):
        j["clv"] = round(j["p_espn_tard"] - j["p_espn_matin"], 4)


def suivre_cotes(carnet, maintenant):
    """Lit (gratuitement) les cotes ESPN des matchs pas encore commencés : la 1re lecture est « le matin »,
    la dernière avant le coup d'envoi est « la clôture » (pour savoir si le marché donne raison à l'expert)."""
    import direct
    groupes = {}
    for p in carnet:
        if p["statut"] != "en attente":
            continue
        for j in p["jambes"]:
            esp = j.get("espn") or {}
            if esp.get("id") and j.get("court") in ("1", "N", "2") and _dt(j["date"]) > maintenant:
                groupes.setdefault((esp["ligue"], _dt(j["date"]).strftime("%Y%m%d")), []).append(j)
    lus = 0
    for (lig, jour), js in list(groupes.items())[:30]:
        try:
            evs = {str(ev["id"]): ev for ev in direct._get(f"{direct.BASE}/{lig}/scoreboard?dates={jour}").get("events", [])}
        except Exception:
            continue
        for j in js:
            ev = evs.get(str(j["espn"]["id"]))
            c = direct._cotes_ev(ev) if ev else None
            if not c:
                continue
            inv = {"1": 1 / c[0], "N": 1 / c[1], "2": 1 / c[2]}
            pr = round(inv[j["court"]] / sum(inv.values()), 4)
            quand = maintenant.isoformat()
            if "p_espn_matin" not in j:
                j["p_espn_matin"], j["p_espn_matin_quand"] = pr, quand
            else:
                j["p_espn_tard"], j["p_espn_tard_quand"] = pr, quand
            lus += 1
    return lus


def clv_stats(carnet):
    """Bat-on la cote de clôture ? Moyenne et part des paris où la proba a monté après le prono."""
    vus, xs = set(), []
    for p in carnet:
        for j in p["jambes"]:
            k = (j["id"], j.get("court"))
            if "clv" in j and k not in vus:
                vus.add(k)
                xs.append(j["clv"])
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "moyenne": round(sum(xs) / len(xs), 4), "positifs": round(sum(x > 0 for x in xs) / len(xs), 3)}


def roi_par_style(carnet, n_min=15):
    """{catégorie: rendement} pour les catégories avec assez de tickets réglés."""
    out = {}
    for k in CATEGORIES:
        s = _seg([p for p in carnet if p["cat"] == k and p["statut"] in ("gagné", "perdu")])
        if s["n"] >= n_min and s["roi"] is not None:
            out[k] = round(s["roi"], 3)
    return out


def _score_espn(ev):
    comp = (ev.get("competitions") or [{}])[0]
    st = (comp.get("status") or ev.get("status") or {}).get("type", {})
    if not st.get("completed"):
        return None
    sc = {}
    for c in comp.get("competitors", []):
        try:
            sc[c.get("homeAway")] = int(float(c.get("score", 0) if not isinstance(c.get("score"), dict) else c["score"].get("value", 0)))
        except (TypeError, ValueError):
            return None
    if "home" not in sc or "away" not in sc:
        return None
    if "postponed" in (st.get("name") or "").lower() or "cancel" in (st.get("name") or "").lower():
        return "annule"
    return sc["home"], sc["away"]


def _gagne(j, d, x):
    if "court" in j:
        res = "1" if d > x else "2" if x > d else "N"
        return res in j["court"]   # « 1N » / « N2 » : double chance (IA prudence)
    t = d + x
    return {
        "plus15": t >= 2, "moins15": t <= 1, "plus25": t >= 3, "moins25": t <= 2,
        "plus35": t >= 4, "moins35": t <= 3, "btts": d >= 1 and x >= 1, "pas_btts": not (d >= 1 and x >= 1),
    }.get(j.get("marche"))


def regler(carnet, maintenant):
    a_regler = [j for p in carnet if p["statut"] == "en attente" for j in p["jambes"]
                if "ok" not in j and _dt(j["date"]) < maintenant - timedelta(hours=2, minutes=15)]
    besoins = {}
    for j in a_regler:
        if not j.get("espn") and direct.SLUG_PAR_NOM.get(j.get("championnat")):
            # pas de lien ESPN au moment du prono : on retrouve le match par les noms des équipes
            slug, jour = direct.SLUG_PAR_NOM[j["championnat"]], _dt(j["date"]).strftime("%Y%m%d")
            try:
                for ev in direct._get(f"{direct.BASE}/{slug}/scoreboard?dates={jour}").get("events", []):
                    eq = {c.get("homeAway"): (c.get("team") or {}).get("displayName", "")
                          for c in (ev.get("competitions") or [{}])[0].get("competitors", [])}
                    if direct._meme_equipe(j["domicile"], [eq.get("home")]) and direct._meme_equipe(j["exterieur"], [eq.get("away")]):
                        j["espn"] = {"ligue": slug, "id": str(ev["id"])}
                        break
            except Exception as ex:
                print(f"  ! carnet {slug} {jour}: {ex}")
        if j.get("espn"):
            jour = _dt(j["date"]).strftime("%Y%m%d")
            besoins.setdefault((j["espn"]["ligue"], jour), []).append(j)
    for (ligue, jour), jambes in besoins.items():
        evs = {}
        for d in {jour, (datetime.strptime(jour, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")}:
            try:
                for ev in direct._get(f"{direct.BASE}/{ligue}/scoreboard?dates={d}").get("events", []):
                    evs[str(ev["id"])] = ev
            except Exception as e:
                print(f"  ! carnet {ligue} {d}: {e}")
        for j in jambes:
            ev = evs.get(str(j["espn"]["id"]))
            sc = _score_espn(ev) if ev else None
            if sc == "annule":
                j["ok"], j["score"] = None, "annulé"
            elif sc:
                j["score"] = f"{sc[0]}-{sc[1]}"
                j["ok"] = _gagne(j, *sc)
                _clv(j, ev)
    for p in carnet:
        if p["statut"] != "en attente":
            continue
        jb = p["jambes"]
        if p["cat"] == "systeme":   # 3 doubles : gagné dès que 2 matchs sur 3 passent
            if all("ok" in j for j in jb):
                mise_d = p["mise"] / 3
                ret = sum(mise_d * (jb[i]["cote"] or 1) * (jb[k]["cote"] or 1)
                          for i, k in ((0, 1), (0, 2), (1, 2)) if jb[i]["ok"] and jb[k]["ok"])
                p["gain"] = round(ret - p["mise"], 2)
                p["statut"] = "gagné" if ret > 0 else "perdu"
            elif sum(j.get("ok") is False for j in jb) >= 2:
                p["statut"], p["gain"] = "perdu", -p["mise"]
            continue
        if any(j.get("ok") is False for j in jb):
            p["statut"], p["gain"] = "perdu", -p["mise"]
        elif all("ok" in j for j in jb):
            valides = [j for j in jb if j["ok"]]
            if not valides:
                p["statut"], p["gain"] = "annulé", 0.0
            else:
                p["statut"], p["gain"] = "gagné", round(p["mise"] * (p["cote"] - 1), 2)
        elif all(_dt(j["date"]) < maintenant - timedelta(days=4) for j in jb if "ok" not in j):
            p["statut"], p["gain"] = "annulé", 0.0   # score introuvable : on ne le compte pas
    return carnet


# ---------------------------------------------------------------- tableau de bord
def _seg(ps):
    r = [p for p in ps if p["statut"] in ("gagné", "perdu")]
    mises = sum(p["mise"] for p in r)
    gains = sum(p["gain"] for p in r)
    return {"n": len(r), "gagnes": sum(p["statut"] == "gagné" for p in r),
            "attendus": round(sum(p["proba"] for p in r), 1),
            "benefice": round(gains, 2), "mises": mises, "roi": gains / mises if mises else None}


def duel_ia(hist, resultats):
    """🤖 L'IA (qui lit l'actu) contre les bookmakers, sur les matchs joués.
    - « jouer » : ses paris passent-ils plus souvent que ce que disent les cotes ?
    - désaccords : quand elle ne choisit pas le favori des bookmakers, qui a raison ?
    - « éviter » : le favori des bookmakers tombe-t-il plus souvent que prévu ?"""
    d = {"jouer": [0, 0, 0.0, 0.0], "prudence": [0, 0, 0.0, 0.0], "eviter_fav": [0, 0, 0.0],
         "desaccord": {"n": 0, "ia": 0, "bk": 0, "aucun": 0}, "exemples": []}
    for mid, h in hist.items():
        r = resultats.get(mid)
        if not r:
            continue
        mk = h.get("marche") or {}
        if not mk:
            continue
        fav = max(mk, key=mk.get)
        res = r["res"]
        if h.get("verdict") in ("jouer", "prudence") and h.get("pari") in mk:
            s = d[h["verdict"]]
            ok = res == h["pari"]
            s[0] += 1; s[1] += ok; s[2] += mk[h["pari"]]
            s[3] += ((h.get("cotes") or {}).get(h["pari"], 1 / mk[h["pari"]]) - 1) if ok else -1
            if h["pari"] != fav:
                dd = d["desaccord"]
                dd["n"] += 1
                qui = "ia" if res == h["pari"] else "bk" if res == fav else "aucun"
                dd[qui] += 1
                d["exemples"].append({"jour": h["jour"], "match": f"{h['domicile']} – {h['exterieur']}", "score": r["score"], "qui": qui})
        elif h.get("verdict") == "eviter":
            s = d["eviter_fav"]
            s[0] += 1; s[1] += res == fav; s[2] += mk[fav]
    out = {}
    for k in ("jouer", "prudence"):
        n, ok, att, gain = d[k]
        out[k] = {"n": n, "reel": ok / n if n else None, "attendu": att / n if n else None, "roi": gain / n if n else None}
    n, ok, att = d["eviter_fav"]
    out["eviter"] = {"n": n, "reel": ok / n if n else None, "attendu": att / n if n else None}
    out["desaccord"] = d["desaccord"]
    out["exemples"] = sorted(d["exemples"], key=lambda x: x["jour"])[-6:][::-1]
    # qui croire ? l'IA seulement si ses « jouer » battent les cotes sur au moins 15 matchs
    j = out["jouer"]
    out["meilleur"] = ("ia" if j["n"] >= 15 and j["reel"] > j["attendu"] + 0.03 else
                       "bk" if j["n"] >= 15 and j["reel"] < j["attendu"] - 0.03 else "egal")
    return out


def duel(carnet):
    """Note de force maison contre bookmakers, sur les matchs réellement joués."""
    d = {"n": 0, "brier_force": 0.0, "brier_bk": 0.0, "desaccords": 0, "force_raison": 0, "bk_raison": 0, "aucun": 0, "exemples": []}
    vus = set()
    for p in carnet:
        if p["cat"] != "match" or p["statut"] not in ("gagné", "perdu"):
            continue
        j = p["jambes"][0]
        if not j.get("force_p") or not j.get("marche_p") or not j.get("score") or j["id"] in vus:
            continue
        vus.add(j["id"])
        h, a = map(int, j["score"].split("-"))
        res = "1" if h > a else "2" if a > h else "N"
        fp, mp = j["force_p"], j["marche_p"]
        d["n"] += 1
        d["brier_force"] += sum((fp.get(k, 0) - (k == res)) ** 2 for k in "1N2")
        d["brier_bk"] += sum((mp.get(k, 0) - (k == res)) ** 2 for k in "1N2")
        ff, fb = max(fp, key=fp.get), max(mp, key=mp.get)
        if ff != fb:
            d["desaccords"] += 1
            qui = "force_raison" if res == ff else "bk_raison" if res == fb else "aucun"
            d[qui] += 1
            d["exemples"].append({"match": f"{j['domicile']} – {j['exterieur']}", "score": j["score"], "jour": p["jour"],
                                  "force": ff, "bk": fb, "gagnant": qui})
    if d["n"]:
        d["brier_force"] = round(d["brier_force"] / d["n"], 4)
        d["brier_bk"] = round(d["brier_bk"] / d["n"], 4)
    d["exemples"] = sorted(d["exemples"], key=lambda x: x["jour"])[-6:][::-1]
    return d


def tableau(carnet):
    regles = sorted([p for p in carnet if p["statut"] in ("gagné", "perdu")],
                    key=lambda p: max(j["date"] for j in p["jambes"]))
    courbe, cumul = [], 0.0
    for p in regles:
        cumul += p["gain"]
        courbe.append(round(cumul, 2))
    par_cat = {k: _seg([p for p in carnet if p["cat"] == k]) for k in CATEGORIES}
    sur7 = [p for p in regles if p["jour"] >= (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")]
    return {
        "total": _seg(carnet), "sept_jours": _seg(sur7), "par_cat": par_cat, "courbe": courbe[-200:],
        "en_attente": sum(p["statut"] == "en attente" for p in carnet),
        "duel": duel(carnet),
        "clv": clv_stats(carnet),
        "roi_style": roi_par_style(carnet),
        "maison_atouts": maison_par_atout(carnet),
        "atouts_extra": atouts_extra_bilan(carnet),
        "comparatif": comparatif(carnet),
        "derniers": [p for p in reversed(regles)][:12],
    }


def charger(chemin):
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except Exception:
        return []


def noter_ticket(carnet, cle, cat, jour, tk, analyses, maintenant):
    """Note un ticket (du jour) dans le carnet ; remplacé tant qu'aucun match n'a commencé."""
    if not tk:
        return
    par_id = {a["id"]: a for a in analyses}
    jb = []
    for s in tk["jambes"]:
        m = dict(par_id.get(s["id"]) or {"id": s["id"], "debut": s["debut"], "domicile": s["domicile"],
                                          "exterieur": s["exterieur"], "sport_key": s.get("sport_key"), "championnat": s.get("championnat", "")})
        jb.append(_jambe(m, court=s["court"], pari=s["issue"], cote=s["cote_t"], proba=s["proba"]))
        if s.get("rebond"):
            jb[-1]["rebond"] = True
    nouveau = _prono(cle, jour, cat, jb, tk["cote"], tk["proba"], conseille=True)
    ancien = next((p for p in carnet if p["cle"] == cle), None)
    if ancien:
        if ancien["statut"] != "en attente" or any(_dt(j["date"]) <= maintenant for j in ancien["jambes"]):
            return
        carnet.remove(ancien)
    carnet.append(nouveau)


def noter_prudence(carnet, jour, picks, analyses, maintenant):
    """Chaque pari de l'IA prudence au-dessus de la note limite : noté puis réglé comme les autres."""
    for r in picks:
        if not r.get("jouable"):
            continue
        cote = r.get("cote") or r["cote_juste"]
        cle = f"prudence:{r['id']}"
        noter_ticket(carnet, cle, "prudence", jour,
                     {"jambes": [{"id": r["id"], "debut": r["debut"], "domicile": r["domicile"], "exterieur": r["exterieur"],
                                  "sport_key": r.get("sport_key"), "championnat": r.get("championnat", ""),
                                  "court": r["court"], "issue": r["issue"], "proba": r["proba"], "cote_t": cote}],
                      "cote": cote, "proba": r["proba"]}, analyses, maintenant)
        p = next((p for p in carnet if p["cle"] == cle), None)
        if p and p["statut"] == "en attente" and "note" not in p:
            p["note"] = r["note"]


TRANCHES_PRUDENCE = [(9.0, 10.1, "9 à 10"), (8.0, 9.0, "8 à 9"), (7.0, 8.0, "7 à 8"), (0.0, 7.0, "moins de 7")]


def calib_prudence(carnet):
    """La note tient-elle ses promesses ? Par tranche de note : gagnés réels contre gagnés attendus."""
    regles = [p for p in carnet if p["cat"] == "prudence" and p["statut"] in ("gagné", "perdu") and "note" in p]
    out = []
    for bas, haut, nom in TRANCHES_PRUDENCE:
        ps = [p for p in regles if bas <= p["note"] < haut]
        if ps:
            out.append({"tranche": nom, **_seg(ps)})
    return {"tranches": out, "total": _seg([p for p in carnet if p["cat"] == "prudence"])}


MIN_PAUSE, ROI_PAUSE = 15, 0.0


def pauses(carnet):
    """Les types de pronos qui perdent : l'expert arrête de les conseiller.
    Règle : à partir de 15 tickets réglés, tout type dont le rendement est négatif est mis en pause
    (dès 3 tickets s'il n'en a gagné aucun). Ils restent notés en fictif : un type qui repasse
    en positif est de nouveau conseillé tout seul."""
    out = {}
    for k in CATEGORIES:
        s = _seg([p for p in carnet if p["cat"] == k])
        if s["roi"] is None:
            continue
        if (s["n"] >= MIN_PAUSE and s["roi"] < ROI_PAUSE) or (s["n"] >= 3 and s["gagnes"] == 0):
            out[k] = s
    return out


RETOUR_MIN, MAX_CONSEILLES = 0.85, 3


def retour_attendu(c):
    """Chance × cote : ce qu'un ticket rend en moyenne pour 1 € misé (1 = on récupère sa mise)."""
    return (c.get("proba") or 0) * (c.get("cote") or 0) if c.get("proba") and c.get("cote") else None


def trier_conseils(combos, retour_min=RETOUR_MIN, max_conseilles=MAX_CONSEILLES):
    """Moins de tickets, de meilleure qualité.
    1. Un ticket qui rend moins de 0,85 € par euro misé (d'après les propres chances de l'expert)
       n'est plus conseillé : sur le carnet, ces tickets ont perdu 23 % (gagnés ≈ attendus, ce n'est pas la malchance).
    2. Au plus 3 tickets conseillés par jour : ceux au meilleur retour attendu. Les autres restent affichés
       et notés en fictif, mais marqués « non conseillé »."""
    for c in combos:
        r = retour_attendu(c)
        if r is not None and r < retour_min and c.get("conseille") is not False:
            c["conseille"] = False
            r_txt = f"{r:.2f}".replace(".", ",")
            c["desc"] = f"📉 Rapport trop faible : rend environ {r_txt} € pour 1 € misé en moyenne. " + c.get("desc", "")
    ok = sorted((c for c in combos if c.get("conseille")), key=lambda c: -(retour_attendu(c) or 0))
    for c in ok[max_conseilles:]:
        c["conseille"] = False
        c["desc"] = f"✂️ Pas dans les {max_conseilles} meilleurs tickets du jour. " + c.get("desc", "")
    return combos


def zones_faibles(carnet, n_min=25, marge=0.03):
    """Tranches de probabilité (par 5 %) où les favoris gagnent nettement moins que prévu.
    Ex. les favoris « 55-60 % » passent 51 % du temps : l'expert les évite dans ses combinés."""
    g = {}
    for p in carnet:
        if p["cat"] != "match" or p["statut"] not in ("gagné", "perdu"):
            continue
        z = int(p["proba"] * 20) / 20
        s = g.setdefault(z, [0, 0, 0.0])
        s[0] += 1
        s[1] += p["statut"] == "gagné"
        s[2] += p["proba"]
    return {round(z, 2) for z, (n, ok, sp) in g.items() if n >= n_min and ok / n < sp / n - marge}


def zones_faibles_buts(carnet, n_min=10, marge=0.05):
    """Paris de buts par tranche de proba (5 %) qui passent nettement moins que prévu.
    Leçon des tickets ratés de peu : « plus de 2,5 buts » annoncé 65-75 % ne passait que 46-62 % du temps."""
    vus = {}
    for p in carnet:
        for j in p["jambes"]:
            if j.get("marche") and j.get("ok") is not None and j.get("proba"):
                vus[(j["id"], j["marche"])] = j
    g = {}
    for (_, k), j in vus.items():
        s = g.setdefault((k, round(int(j["proba"] * 20) / 20, 2)), [0, 0, 0.0])
        s[0] += 1
        s[1] += 1 if j["ok"] else 0
        s[2] += j["proba"]
    return {z for z, (n, ok, sp) in g.items() if n >= n_min and ok / n < sp / n - marge}


def calib_buts(carnet, prior=5.0):
    """Paris de buts : réussite réelle / réussite annoncée, par marché (lissé vers 1).
    Ex. « moins de 2,5 buts » annoncé à 66 % mais passé 45 % du temps → ses probabilités sont baissées."""
    vus = {}
    for p in carnet:
        for j in p["jambes"]:
            if j.get("marche") and j.get("ok") is not None and j.get("proba"):
                vus[(j["id"], j["marche"])] = j
    g = {}
    for (_, k), j in vus.items():
        s = g.setdefault(k, [0, 0.0])
        s[0] += 1 if j["ok"] else 0
        s[1] += j["proba"]
    return {k: round(min(1.05, (ok + prior) / (sp + prior)), 3) for k, (ok, sp) in g.items()}


def specialites(carnet, n_min=15):
    """Bonus/malus par championnat selon les pronos de match réellement réglés."""
    g = {}
    for p in carnet:
        if p["cat"] != "match" or p["statut"] not in ("gagné", "perdu"):
            continue
        g.setdefault(p["jambes"][0].get("championnat"), []).append(p)
    out, detail = {}, {}
    for ch, ps in g.items():
        s = _seg(ps)
        detail[ch] = s
        if s["n"] >= n_min and s["roi"] is not None:
            if s["roi"] < -0.08:
                out[ch] = -0.06
            elif s["roi"] > 0.05:
                out[ch] = 0.02
    return out, detail


def retirer_crible(carnet, jour, jouer, tous, maintenant):
    """🔎 25/12 : un pari du crible déjà inscrit qui n'est plus « à jouer » au dernier passage (faute prouvée,
    désaccord Pinnacle + IA, championnat en pause…) est retiré jusqu'au coup d'envoi, avec la raison."""
    cle = lambda x: f"crible:{x['match']['id']}:{x['court']}"
    vus = {cle(x) for x in jouer}
    raisons = {cle(x): list(x.get("alertes") or []) for x in tous}
    for p in carnet:
        if (p.get("cat") == "crible" and p.get("jour") == jour and p.get("statut") == "en attente"
                and p["cle"] not in vus and p.get("prix_ok", True) and _dt(p["jambes"][0]["date"]) > maintenant):
            p["prix_ok"] = False
            p["faute"] = raisons.get(p["cle"]) or ["n'est plus à jouer au dernier passage"]
            p["maj_prix"] = maintenant.isoformat(timespec="minutes")


def noter_simples(carnet, cat, jour, paris, maintenant):
    """Pari maison / bons prix : chaque pari simple noté une fois (gardé même s'il disparaît ensuite)."""
    cles = {p["cle"] for p in carnet}
    par_cle = {p["cle"]: p for p in carnet}
    for x in paris:
        m = x["match"]
        cle = f"{cat}:{m['id']}:{x['court']}"
        if cle in cles and "duo" in x and _dt(m["debut"]) > maintenant:
            p = par_cle[cle]   # 🤝 duo : l'avis de l'IA peut arriver plus tard dans la journée
            if p.get("statut") == "en attente":
                p["prix_ok"], p["duo"] = x.get("prix_ok", x.get("jouer", True)), x["duo"]
                p["faute"], p["a_etudier"] = list(x.get("faute") or []), list(x.get("a_etudier") or [])
                p["bons"] = list(x.get("bons") or [])   # ⭐ bons signaux prouvés (25/12)
                p["papier"] = bool(x.get("papier"))      # 📄 prioritaire : équipe donnée à 60 % ou plus (27/12)
                p["cote"] = p["jambes"][0]["cote"] = round(x["cote"], 2)
                if x.get("atouts"):   # 🛣️ / ⚖️ : ajoutés le 21/12, aussi sur les paris déjà notés
                    p["jambes"][0]["atouts"] = sorted(set(p["jambes"][0].get("atouts") or []) | set(x["atouts"]))
                for k in ("p_pinnacle", "cote_min_pin"):
                    if k in x:
                        p[k] = x[k]
                p["faute"] = list(x.get("faute") or [])   # pourquoi il n'est pas à jouer (alertes)
                p["a_etudier"] = list(x.get("a_etudier") or [])
                p["maj_prix"] = maintenant.isoformat(timespec="minutes")
            continue
        if cle in cles and "cote_min_pin" in x and _dt(m["debut"]) > maintenant:
            # 📌 règle Pinnacle appliquée tout de suite : un pari maison pas encore commencé suit le dernier prix
            # (cote Betclic du moment, cote minimum Pinnacle, à jouer ou non) jusqu'au coup d'envoi
            p = par_cle[cle]
            if p.get("statut") == "en attente":
                p["cote"] = round(x["cote"], 2)
                p["jambes"][0]["cote"] = round(x["cote"], 2)
                p["prix_ok"], p["cote_min_pin"], p["p_pinnacle"] = x["prix_ok"], x["cote_min_pin"], x["p_pinnacle"]
                p["maj_prix"] = maintenant.isoformat(timespec="minutes")
            continue
        if cle in cles or _dt(m["debut"]) <= maintenant:
            continue
        jb = _jambe(m, court=x["court"], pari=x["issue"], cote=x["cote"], proba=x["proba"])
        if x.get("atouts"):   # 🏰 forteresse / 🏰✈️ double atout / 🎯 bête noire : suivis pour savoir s'ils comptent vraiment
            jb["atouts"] = sorted(x["atouts"])
        carnet.append(_prono(cle, jour, cat, [jb], x["cote"], x["proba"]))
        cles.add(cle)
        par_cle[cle] = carnet[-1]   # pas de doublon (ex. le même pari conseillé pour deux bonus)
        if "prix_ok" in x or "jouer" in x:   # à jouer ou non (le crible dit « jouer ») : toujours noté, pour un suivi propre
            carnet[-1]["prix_ok"] = x.get("prix_ok", x.get("jouer"))
        for k in ("p_pinnacle", "cote_min_pin", "duo", "bonus_type", "faute", "a_etudier", "bons", "papier"):   # 📌 règle Pinnacle / 🤝 duo / 🎁 bonus
            if k in x:
                carnet[-1][k] = x[k]
    if cat == "maison" and any("cote_min_pin" in x for x in paris):
        # 📌 règle Pinnacle : un pari maison à venir qui n'a plus de prix Pinnacle vérifiable n'est plus « à jouer »
        vus = {f"{cat}:{x['match']['id']}:{x['court']}" for x in paris}
        for p in carnet:
            if (p.get("cat") == cat and p.get("jour") == jour and p.get("statut") == "en attente" and p["cle"] not in vus
                    and "cote_min_pin" not in p and p.get("prix_ok", True) and _dt(p["jambes"][0]["date"]) > maintenant):
                p["prix_ok"] = False
                p["maj_prix"] = maintenant.isoformat(timespec="minutes")


def maison_par_atout(carnet):
    """Pari maison : résultats avec et sans forteresse / double atout / bête noire."""
    g = {}
    for p in carnet:
        if p["cat"] != "maison" or p["statut"] not in ("gagné", "perdu"):
            continue
        at = p["jambes"][0].get("atouts") or []
        for k in (["avec_atout"] if at else ["sans_atout"]) + at:
            s = g.setdefault(k, [0, 0, 0.0])
            s[0] += 1
            s[1] += p["statut"] == "gagné"
            s[2] += p["gain"]
    return {k: {"n": n, "gagnes": ok, "roi": round(gain / (10 * n), 3)} for k, (n, ok, gain) in g.items()}


CHAMP_N_MIN = 15   # 27/12 : en dessous, l'appli ne « sait » pas encore jouer ce championnat


def bilan_championnats(carnet):
    """📊 Bilan réel par championnat : tous les paris simples réglés du carnet (toutes catégories sauf bonus),
    un seul compte par match et pari, rentabilité = (cote − 1) si gagné, −1 si perdu."""
    vus = {}
    for p in carnet:
        if p.get("cat") == "bonus" or p.get("statut") not in ("gagné", "perdu") or len(p.get("jambes") or []) != 1:
            continue
        j = p["jambes"][0]
        vus.setdefault((j.get("domicile"), j.get("exterieur"), (j.get("date") or "")[:10], j.get("court")), p)
    g = {}
    for p in vus.values():
        s = g.setdefault(p["jambes"][0].get("championnat") or "?", [0, 0, 0.0])
        s[0] += 1
        s[1] += p["statut"] == "gagné"
        s[2] += (p["cote"] - 1) if p["statut"] == "gagné" else -1
    return {k: {"n": n, "gagnes": ok, "roi": round(r / n, 3)} for k, (n, ok, r) in g.items() if k != "?"}


def championnats_jouables(carnet, n_min=CHAMP_N_MIN):
    """🏆 Règle de l'utilisatrice (27/12/2026) : l'appli ne joue que ce qu'elle sait jouer.
    Un championnat est jouable s'il a au moins n_min paris réglés et une rentabilité positive.
    Classés du plus rentable au moins rentable (le premier est le meilleur à parier)."""
    b = bilan_championnats(carnet)
    return dict(sorted(((k, v) for k, v in b.items() if v["n"] >= n_min and v["roi"] > 0), key=lambda t: -t[1]["roi"]))


def championnats_en_pause(carnet, n_min=CHAMP_N_MIN):
    """⛔ Règles de l'utilisatrice (21/12 puis 27/12/2026) : là où l'appli perd, elle arrête et s'améliore avant d'y revenir.
    Un championnat au bilan négatif (ou nul), ou avec moins de n_min paris réglés, est en pause : aucun pari à jouer.
    Les matchs restent notés dans le carnet : dès que son bilan repasse positif, il revient tout seul.
    (Un championnat jamais vu n'est pas listé ici mais il est en pause lui aussi : voir championnats_jouables.)"""
    b = bilan_championnats(carnet)
    return {k: {**v, "raison": "fait perdre" if v["n"] >= n_min else "pas encore assez de paris"}
            for k, v in b.items() if not (v["n"] >= n_min and v["roi"] > 0)}


def atouts_extra_bilan(carnet):
    """🛣️ route forte et ⚖️ face-à-face nul : résultats réels (duo, crible, bonus ; un seul compte par match et pari)."""
    vus = {}
    for p in carnet:
        if p["cat"] not in ("maison", "duo", "crible", "bonus", "voyage") or p["statut"] not in ("gagné", "perdu") or len(p["jambes"]) != 1:
            continue
        j = p["jambes"][0]
        for k in j.get("atouts") or []:
            if k in ("route_forte", "face_nul", "solide", "outsider_ext", "defense_fer", "attaque_route", "passoire"):
                vus.setdefault((k, j.get("domicile"), j.get("exterieur"), j.get("date", "")[:10], j.get("court")), p)
    g = {}
    for (k, *_), p in vus.items():
        s = g.setdefault(k, [0, 0, 0.0])
        s[0] += 1
        s[1] += p["statut"] == "gagné"
        s[2] += (p["cote"] - 1) if p["statut"] == "gagné" else -1
    return {k: {"n": n, "gagnes": ok, "roi": round(r / n, 3)} for k, (n, ok, r) in g.items()}


def comparatif(carnet, semaines=6):
    """Mon appli contre le pari le plus simple (toujours le favori des bookmakers), semaine par semaine."""
    from datetime import date, timedelta as td
    regles = [p for p in carnet if p.get("statut") in ("gagné", "perdu")]
    groupes = {"favori": lambda p: p["cat"] == "match",
               "appli": lambda p: p["cat"] not in ("match", "value", "foule", "rebond"),
               "maison": lambda p: p["cat"] == "maison"}
    auj = date.today()
    debut_sem = auj - td(days=auj.weekday())
    lignes = []
    for k in range(semaines):
        d0 = debut_sem - td(weeks=k)
        d1 = d0 + td(days=7)
        ps = [p for p in regles if d0.isoformat() <= p["jour"] < d1.isoformat()]
        if not ps:
            continue
        lig = {"semaine": d0.isoformat()}
        for g, f in groupes.items():
            s = [p for p in ps if f(p)]
            lig[g] = {"n": len(s), "roi": round(sum(p["gain"] for p in s) / sum(p["mise"] for p in s), 3) if s else None}
        lignes.append(lig)
    total = {}
    for g, f in groupes.items():
        s = [p for p in regles if f(p) and p["jour"] >= (debut_sem - td(weeks=semaines - 1)).isoformat()]
        total[g] = {"n": len(s), "roi": round(sum(p["gain"] for p in s) / sum(p["mise"] for p in s), 3) if s else None}
    return {"semaines": lignes, "total": total}

CAGNOTTE = {"depart": "2026-12-27", "capital": 100.0, "mise": 2.0, "n_min": 30, "roi_min": 0.05}


def cagnotte(carnet, depuis=None, cfg=CAGNOTTE):
    """💰 Règle de l'utilisatrice (27/12/2026) : une cagnotte d'essai, sans argent réel, avec les VRAIS résultats.
    Chaque pari que l'appli dit « à jouer » (maison, crible, duo : prix_ok true, catégorie pas en pause ce jour-là)
    est misé 2 € sur une cagnotte de départ de 100 €. Quand la cagnotte a au moins 30 paris réglés et rapporte
    au moins +5 %, l'appli donne le feu vert pour miser en vrai ; si elle repasse sous ce niveau, le feu redevient rouge."""
    depuis = depuis or cfg["depart"]
    regles = sorted((p for p in carnet if p.get("statut") in ("gagné", "perdu") and len(p.get("jambes") or []) == 1),
                    key=lambda p: p["jambes"][0].get("date") or "")
    vus, hist_cat, lignes = set(), {}, []
    for p in regles:
        c, j = p.get("cat"), p["jambes"][0]
        jour = (j.get("date") or "")[:10]
        s = hist_cat.get(c) or [0, 0.0]
        cat_ok = s[0] == 0 or s[1] > 0   # 22/12 : une catégorie au bilan négatif est en pause
        k = (j.get("domicile"), j.get("exterieur"), jour, j.get("court"))
        if (c in ("maison", "crible", "duo") and p.get("prix_ok") and cat_ok and jour >= depuis and k not in vus):
            vus.add(k)
            g = (p["cote"] - 1) * cfg["mise"] if p["statut"] == "gagné" else -cfg["mise"]
            lignes.append({"jour": jour, "match": f'{j.get("domicile")} – {j.get("exterieur")}', "pari": j.get("pari"),
                           "cote": p["cote"], "statut": p["statut"], "gain": round(g, 2)})
        s[0] += 1
        s[1] += (p["cote"] - 1) if p["statut"] == "gagné" else -1
        hist_cat[c] = s
    n = len(lignes)
    gain = round(sum(x["gain"] for x in lignes), 2)
    roi = gain / (n * cfg["mise"]) if n else 0.0
    vert = n >= cfg["n_min"] and roi >= cfg["roi_min"]
    if vert:
        avis = f"✅ Feu vert : {n} paris, {roi * 100:+.1f} %. Tu peux commencer à miser en vrai, petites mises."
    elif n < cfg["n_min"]:
        avis = f"⏳ Encore {cfg['n_min'] - n} paris réglés avant de juger (il en faut {cfg['n_min']})."
    else:
        avis = f"🔴 Pas encore : {roi * 100:+.1f} % sur {n} paris (il faut +{cfg['roi_min'] * 100:.0f} % ou plus)."
    return {"depuis": depuis, "capital": cfg["capital"], "solde": round(cfg["capital"] + gain, 2), "gain": gain,
            "n": n, "gagnes": sum(x["statut"] == "gagné" for x in lignes), "roi": round(roi, 3), "feu_vert": vert,
            "avis": avis, "derniers": lignes[-10:][::-1]}
