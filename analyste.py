"""L'analyste : un deuxième avis, avec du bon sens, sur chaque ticket du jour (gratuit, sans IA).

L'expert fabrique les tickets. L'analyste les relit comme un parieur expérimenté et dit pour chacun :
  👍 « Je joue »   🤏 « Petite mise »   ✋ « Je passe », avec ses raisons en clair.

Il ne juge que sur ce que le carnet a prouvé (7 semaines, plus de 1 500 paris) :
- Le prix : chance × cote. Un ticket qui rend plus de 1,05 € par euro misé est un bon ticket.
- Une série noire n'est PAS une raison de couper si elle est normale pour la cote :
  un ticket à 10 % de chances perd 13 fois de suite environ 1 fois sur 4.
- L'avis de l'IA sur chaque match : « éviter » = on ne joue pas ce match.
- Les paris « beaucoup de buts » passent moins souvent qu'annoncé : trop de ces paris = ticket fragile.
- Ne pas mettre ses œufs dans le même panier : deux tickets « je joue » sur les mêmes matchs tombent ensemble.
Ce qui ne prédit rien dans le carnet n'est pas utilisé, ce serait du bruit : alerte « match piège »,
favori à l'extérieur, note de force contraire, rendement passé du type de ticket (testé : aucun effet),
prix « un peu bas » d'un combiné (testé : ces tickets ont quand même rapporté).
Rejoué sur le carnet avant de le mettre en service (voir le bilan dans data/analyste.json).

Chaque avis est noté dans le carnet (champ « analyste ») : on saura s'il a vraiment du flair.
"""
import json
from datetime import datetime, timedelta

PRIX_BON = 1.05
JOURS_RECENTS = 14
AVIS = {"joue": ("👍", "Je joue"), "petit": ("🤏", "Petite mise"), "passe": ("✋", "Je passe")}
NOMS = {"prudent": "Prudent", "equilibre": "Équilibré", "gros": "Gros gain", "mixte": "Mixte",
        "mixte_gros": "Mixte gros gain", "buts": "Buts", "systeme": "Système 2 sur 3", "verifie": "Vérifié"}
BILAN = {}   # rempli par bilan() : le flair de l'analyste mesuré sur le carnet


def _f(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


def _seg(ps):
    r = [p for p in ps if p["statut"] in ("gagné", "perdu")]
    mises = sum(p["mise"] for p in r)
    gains = sum(p["gain"] for p in r)
    return {"n": len(r), "gagnes": sum(p["statut"] == "gagné" for p in r),
            "attendus": sum(p["proba"] for p in r), "roi": gains / mises if mises else None}


def _ecart_buts_plus(carnet):
    """Réussite réelle moins réussite annoncée des paris « plus de 2,5 / les 2 marquent »."""
    vus, n, ok, att = set(), 0, 0, 0.0
    for p in carnet:
        for j in p["jambes"]:
            if j.get("ok") is None or not j.get("proba") or "buts_plus" not in j.get("traits", []):
                continue
            k = (j["id"], j.get("marche"))
            if k in vus:
                continue
            vus.add(k)
            n, ok, att = n + 1, ok + bool(j["ok"]), att + j["proba"]
    return (ok / n, att / n) if n >= 40 else None


def _nom_match(m):
    return f"{m['domicile']}–{m['exterieur']}"


def _retour(c):
    cote = c.get("cote_cible") if c.get("estime") else c.get("cote")
    return (c.get("proba") or 0) * (cote or 0) if cote and c.get("proba") else None


def _juger_un(c, carnet, recents, buts_plus):
    score, pour, contre = 0, [], []
    style = c.get("style")
    # 1. le prix : un bon prix est un vrai signal (+37 % sur le carnet). Un prix « trop bas » ne l'est pas
    #    pour les combinés (les chances de l'expert sont plutôt prudentes) : on ne pénalise pas.
    r = _retour(c)
    if r is not None and r >= PRIX_BON:
        score += 1
        pour.append(f"le prix paie le risque (≈ {_f(r)} € rendus pour 1 € misé)")
    # 2. le passé récent du type de ticket : on ne panique pas sur une série noire normale
    #    (testé : même une série « anormale » n'a pas prédit la suite, ces tickets sont repartis)
    sr = _seg([p for p in recents if p["cat"] == style])
    if sr["n"] >= 6 and sr["gagnes"] == 0:
        pour.append(f"0 sur {sr['n']} ces derniers jours, mais à cette cote c'est une série noire normale : pas de panique")
    # 3. l'avis de l'IA, match par match
    confirme = 0
    for j in c["jambes"]:
        v = j["match"].get("verdict_ia") or {}
        if v.get("verdict") == "eviter":
            score -= 3
            contre.append(f"l'IA dit d'éviter {_nom_match(j['match'])}")
        elif v.get("verdict") == "prudence" and j.get("court") and v.get("pari") and v["pari"] != j["court"]:
            score -= 2
            contre.append(f"l'IA voit l'autre issue sur {_nom_match(j['match'])}")
        elif v.get("verdict") == "jouer" and (not j.get("court") or v.get("pari") in (None, j["court"])):
            confirme += 1
    if confirme:
        score += 1
        pour.append(f"l'IA confirme {confirme} match{'s' if confirme > 1 else ''} sur {len(c['jambes'])}")
    # 4. trop de paris « beaucoup de buts »
    nb = sum(1 for j in c["jambes"] if j.get("type") == "buts" and str(j.get("marche", "")).startswith(("plus", "btts")))
    if nb >= 2 and buts_plus and buts_plus[0] < buts_plus[1] - 0.04:
        score -= 2
        contre.append(f"{nb} paris « beaucoup de buts » : ils passent {buts_plus[0] * 100:.0f} % du temps "
                      f"au lieu des {buts_plus[1] * 100:.0f} % annoncés")
    avis = "passe" if score <= -2 else "petit" if score < 0 else "joue"
    return {"avis": avis, "score": score, "pour": pour, "contre": contre}


def juger(combos, carnet, maintenant=None):
    """Donne l'avis de l'analyste sur chaque ticket (c["analyste"]). Un « Je passe » retire le conseil."""
    maintenant = maintenant or datetime.now()
    lim = (maintenant - timedelta(days=JOURS_RECENTS)).date().isoformat()
    recents = [p for p in carnet if p.get("jour", "") >= lim]
    buts_plus = _ecart_buts_plus(carnet)
    for c in combos:
        if c:
            c["analyste"] = _juger_un(c, carnet, recents, buts_plus)
    # 5. pas deux tickets « je joue » sur le même match (le Système reprend volontairement le Gros gain n°1)
    pris = {}
    for c in sorted((c for c in combos if c and c["analyste"]["avis"] == "joue"),
                    key=lambda c: (-c["analyste"]["score"], -(_retour(c) or 0))):
        cles = {j["match"]["id"] for j in c["jambes"]}
        double = [pris[k] for k in cles if k in pris and {c.get("style"), pris[k][0]} != {"systeme", "gros"}]
        if double:
            c["analyste"]["avis"] = "petit"
            c["analyste"]["contre"].append(f"mêmes matchs que le ticket {double[0][1]} : s'ils ratent, les deux tombent")
            continue
        for k in cles:
            pris.setdefault(k, (c.get("style"), NOMS.get(c.get("style"), c.get("style"))))
    for c in combos:
        if c and c["analyste"]["avis"] == "passe" and c.get("conseille"):
            c["conseille"] = False
    return combos


def phrase(a):
    """L'avis en une phrase, pour le site et le résumé du matin."""
    e, t = AVIS[a["avis"]]
    raisons = (a["contre"] if a["avis"] != "joue" else a["pour"]) or a["pour"] or a["contre"]
    txt = f"{e} {t}"
    if not raisons:
        raisons = ["rien de solide pour ou contre, ticket correct sans plus"]
    if raisons:
        txt += " : " + " ; ".join(raisons[:2]) + "."
    return txt


def bilan(carnet):
    """Le flair de l'analyste : rendement des tickets selon son avis (une fois les matchs joués)."""
    BILAN.clear()
    for k in AVIS:
        s = _seg([p for p in carnet if p.get("analyste") == k])
        if s["n"]:
            BILAN[k] = s
    return BILAN


def resume(jours_combos, jour, chemin):
    """data/analyste.json : les avis du jour, pour le résumé du matin."""
    out = {"jour": jour, "tickets": [{"ticket": NOMS.get(c.get("style"), c.get("style")) + (f" n°{c['num']}" if c.get("num", 1) > 1 else ""),
                                      "cote": round(c.get("cote_cible") if c.get("estime") else c.get("cote") or 0, 2),
                                      "avis": c["analyste"]["avis"], "phrase": phrase(c["analyste"])}
                                     for c in jours_combos if c and c.get("analyste")],
           "bilan": {k: {"n": s["n"], "gagnes": s["gagnes"], "roi": round(s["roi"], 3) if s["roi"] is not None else None}
                     for k, s in BILAN.items()}}
    chemin.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
