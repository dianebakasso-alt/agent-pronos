"""Le cerveau : probabilités du marché, meilleures cotes, value bets et mises.

Principe :
  1. On enlève la marge du bookmaker de référence (Pinnacle, le plus « juste »)
     pour obtenir la vraie probabilité estimée par le marché.
     S'il n'est pas là, on fait la moyenne de tous les bookmakers.
  2. On cherche la meilleure cote chez les bookmakers où tu peux jouer.
  3. Si (meilleure cote x vraie probabilité) > 1, le pari a de la valeur.
"""

NUL = "Nul"

import bookmakers
import regles


def probas_sans_marge(cotes):
    """{issue: cote} -> {issue: probabilité}, marge du bookmaker retirée."""
    brutes = {k: 1.0 / c for k, c in cotes.items() if c and c > 1.0}
    total = sum(brutes.values())
    if total <= 0:
        return {}
    return {k: v / total for k, v in brutes.items()}


def cotes_1n2(match):
    """Extrait {bookmaker: {issue: cote}} pour le marché 1N2 d'un match."""
    resultat = {}
    for bk in match.get("bookmakers", []):
        for marche in bk.get("markets", []):
            if marche.get("key") != "h2h":
                continue
            cotes = {}
            for o in marche.get("outcomes", []):
                nom = NUL if o["name"] == "Draw" else o["name"]
                cotes[nom] = float(o["price"])
            if len(cotes) == 3:  # 1, N et 2 obligatoires
                resultat[bk["key"]] = {"titre": bk.get("title", bk["key"]), "cotes": cotes}
    return resultat


def probas_marche(par_bk, reference):
    """Vraie probabilité selon le marché + source utilisée.

    `reference` : un bookmaker ou {bookmaker: poids}. Les références « sharp » (Pinnacle, Betfair Exchange)
    sont mélangées, marge retirée. Sans elles, on prend le consensus de tous les bookmakers."""
    refs = reference if isinstance(reference, dict) else {reference: 1.0}
    dispo = {k: w for k, w in refs.items() if k in par_bk}
    if dispo:
        mix, total_w = {}, sum(dispo.values())
        for k, w in dispo.items():
            for i, p in probas_sans_marge(par_bk[k]["cotes"]).items():
                mix[i] = mix.get(i, 0) + p * w / total_w
        t = sum(mix.values())
        return {i: v / t for i, v in mix.items()}, " + ".join(par_bk[k]["titre"] for k in dispo)
    toutes = [probas_sans_marge(v["cotes"]) for v in par_bk.values()]
    toutes = [p for p in toutes if p]
    if not toutes:
        return {}, None
    issues = toutes[0].keys()
    moyenne = {i: sum(p.get(i, 0) for p in toutes) / len(toutes) for i in issues}
    total = sum(moyenne.values())
    return {i: v / total for i, v in moyenne.items()}, f"consensus de {len(toutes)} bookmakers"


def meilleures_cotes(par_bk, jouables):
    """Pour chaque issue : meilleure cote chez un bookmaker jouable."""
    meilleures = {}
    for cle, v in par_bk.items():
        if jouables and cle not in jouables:
            continue
        for issue, cote in v["cotes"].items():
            if issue not in meilleures or cote > meilleures[issue]["cote"]:
                meilleures[issue] = {"cote": cote, "bookmaker": v["titre"], "cle": cle}
    return meilleures


def mise_conseillee(proba, cote, cfg):
    """Critère de Kelly fractionné, plafonné à X % de la bankroll."""
    edge = proba * cote - 1
    if edge <= 0:
        return 0.0
    kelly = edge / (cote - 1)
    pourcent = min(kelly * cfg["fraction_kelly"], cfg["mise_max_pourcent"] / 100)
    mise = cfg["bankroll_euros"] * pourcent
    return max(0.5, round(mise * 2) / 2)  # arrondi à 0,50 €


def niveau_confiance(edge, nb_bk, source_ref):
    score = 0
    score += 2 if edge >= 0.06 else 1 if edge >= 0.04 else 0
    score += 1 if nb_bk >= 8 else 0
    score += 1 if source_ref else 0
    return ["Faible", "Moyenne", "Bonne", "Bonne", "Forte"][score]


def analyser_match(match, cfg):
    """Analyse complète d'un match. Renvoie None si pas assez de données."""
    par_bk = cotes_1n2(match)
    if len(par_bk) < cfg["bookmakers_minimum"]:
        return None

    # consensus pondéré : tous les bookmakers, les plus justes (mesurés sur le carnet) comptent plus
    probas, source, desaccord = bookmakers.consensus(par_bk)
    if not probas:
        probas, source = probas_marche(par_bk, cfg.get("references") or cfg["bookmaker_reference"])
    # les deux références sont-elles d'accord ? (un écart fort = prix incertain → moins de confiance)
    refs = [k for k in (cfg.get("references") or {}) if k in par_bk]
    ecart = 0.0
    if len(refs) >= 2:
        pa, pb = probas_sans_marge(par_bk[refs[0]]["cotes"]), probas_sans_marge(par_bk[refs[1]]["cotes"])
        ecart = max(abs(pa.get(i, 0) - pb.get(i, 0)) for i in pa)
    if not probas:
        return None
    best = meilleures_cotes(par_bk, set(cfg["bookmakers_jouables"]))
    if not best:
        return None

    dom, ext = match["home_team"], match["away_team"]
    libelles = {dom: f"Victoire {dom}", NUL: "Match nul", ext: f"Victoire {ext}"}

    issues = []
    for cle in (dom, NUL, ext):
        if cle not in probas or cle not in best:
            continue
        p, c = probas[cle], best[cle]["cote"]
        edge = p * c - 1
        issues.append({
            "issue": libelles[cle],
            "court": "1" if cle == dom else "N" if cle == NUL else "2",
            "proba": p,
            "cote": c,
            "cote_juste": 1 / p,
            "bookmaker": best[cle]["bookmaker"],
            "edge": edge,
        })

    # mémoire : championnats où l'agent a perdu sur la durée → critères durcis ou pause
    ajust = cfg.get("ajustements", {}).get(match.get("sport_key"), {})
    seuil = (cfg["edge_minimum_pourcent"] + ajust.get("edge_bonus", 0)) / 100
    value = None
    candidats = [i for i in issues
                 if i["edge"] >= seuil and i["cote"] <= cfg["cote_max"]]
    if ajust.get("pause"):
        candidats = []
    if candidats:
        top = max(candidats, key=lambda i: i["edge"])
        ref_ok = bool(refs) or cfg["bookmaker_reference"] in par_bk
        if ecart > 0.04:
            ref_ok = False
        value = dict(top,
                     mise=mise_conseillee(top["proba"], top["cote"], cfg),
                     confiance=niveau_confiance(top["edge"], len(par_bk), ref_ok))

    # cotes de chaque bookmaker jouable (utile pour les combinés, qui se jouent chez un seul bookmaker)
    jouables = set(cfg["bookmakers_jouables"])
    code = {dom: "1", NUL: "N", ext: "2"}
    cotes_bk = {cle: {"titre": v["titre"], **{code[k]: c for k, c in v["cotes"].items() if k in code}}
                for cle, v in par_bk.items() if cle in jouables}

    favori = max(issues, key=lambda i: i["proba"]) if issues else None
    code_bk = {dom: "1", NUL: "N", ext: "2"}
    return {
        "desaccord_bk": round(desaccord, 3),
        "probas_bk": bookmakers.probas_par_bk(par_bk, code_bk),
        "prix_hors_norme": bookmakers.prix_hors_norme(par_bk, jouables, code_bk),
        "id": match["id"],
        "championnat": match.get("sport_title", match.get("sport_key")),
        "sport_key": match.get("sport_key"),
        "debut": match["commence_time"],
        "domicile": dom,
        "exterieur": ext,
        "nb_bookmakers": len(par_bk),
        "source_proba": source,
        "ecart_refs": round(ecart, 3),
        "issues": issues,
        "favori": favori,
        "value": value,
        "cotes_bk": cotes_bk,
    }


IA_FIABLE = False   # les « à éviter » de l'IA écartent des matchs seulement quand le carnet prouve qu'ils ont raison
ORDRE_ROI = {}      # {style de ticket: rendement réel} : les tickets qui rapportent passent devant
SANS_DONNEES = ("nations", "women", "qualifiers", "friendl", "world_cup")


def _sans_donnees(m):
    sk = (m.get("sport_key") or "").lower()
    return any(x in sk for x in SANS_DONNEES)


ZONES_FAIBLES = set()   # tranches de proba qui ratent plus que prévu (apprises du carnet)
CHAMPS_FAIBLES = set()  # championnats où l'expert perd (apprises du carnet)


PIEGE_EXCLU = False   # testé sur 2 saisons : les alertes de forme sont déjà dans les cotes -> pas d'exclusion
                      # (passe à True tout seul si le carnet montre que les favoris « piège » ratent plus que prévu)


def _jouable(m, p, court=None):
    """Ce match / cette probabilité peut-il entrer dans un combiné ?"""
    if court and regles.interdit(m, court):   # 📏 leçon apprise = règle obligatoire
        return False
    if PIEGE_EXCLU and court and (m.get("pieges") or {}).get(court):
        return False
    if (m.get("desaccord_bk") or 0) > bookmakers.DESACCORD_FORT:   # bookmakers en désaccord : match flou
        return False
    if _sans_donnees(m):                      # compétitions sans forme ni historique : hors combinés
        return False
    v = m.get("verdict_ia") or {}
    if IA_FIABLE:   # seulement si l'IA a prouvé que ses « à éviter » tombent plus souvent que prévu
        if v.get("verdict") == "eviter":
            return False
        if court and v.get("pari") in ("1", "N", "2") and v["pari"] != court:
            return False
    return m.get("champ_nom") not in CHAMPS_FAIBLES and round(int(p * 20) / 20, 2) not in ZONES_FAIBLES


def _meilleur_combine(analyses, cfg, n_max, p_min, edge_min, chance_min=0.0,
                      tri=None, critere=None, n_min=2, p_max=1.0, nul=True):
    """Meilleur ticket chez un seul bookmaker.
    tri     : ordre de préférence des matchs (par défaut : valeur x chance)
    critere : ce qu'on maximise entre bookmakers (par défaut : l'avantage)"""
    tri = tri or (lambda o: -o["edge"] * o["proba"])
    critere = critere or (lambda c: c["edge"])
    meilleur = None
    for bk in cfg["bookmakers_jouables"]:
        jambes = []
        for m in analyses:
            cotes = m.get("cotes_bk", {}).get(bk)
            if not cotes:
                continue
            options = []
            for i in m["issues"]:
                c = cotes.get(i["court"])
                if not c or c > cfg["cote_max"] or i["proba"] < p_min or i["proba"] > p_max \
                        or (not nul and i["court"] == "N") or not _jouable(m, i["proba"], i["court"]):
                    continue
                edge = i["proba"] * c - 1
                if edge > edge_min:
                    options.append({"match": m, "issue": i["issue"], "court": i["court"],
                                    "cote": c, "proba": i["proba"], "edge": edge})
            if options:
                jambes.append(max(options, key=lambda o: o["edge"]))
        # les plus sûres d'abord parmi celles qui ont de la valeur, puis on retire
        # des matchs tant que le ticket a trop peu de chances de passer
        jambes.sort(key=tri)
        jambes = jambes[:n_max]
        while len(jambes) > n_min and _prod(j["proba"] for j in jambes) < chance_min:
            jambes.remove(min(jambes, key=lambda o: o["proba"]))
        if len(jambes) < n_min or _prod(j["proba"] for j in jambes) < chance_min:
            continue
        cote, proba = 1.0, 1.0
        for j in jambes:
            cote *= j["cote"]
            proba *= j["proba"]
        edge = proba * cote - 1
        titre = jambes[0]["match"]["cotes_bk"][bk]["titre"]
        c = {"bookmaker": titre, "jambes": jambes, "cote": cote, "proba": proba, "edge": edge}
        if meilleur is None or critere(c) > critere(meilleur):
            meilleur = c
    return meilleur


def _prod(xs):
    r = 1.0
    for x in xs:
        r *= x
    return r


def combine_du_jour(analyses, cfg):
    """Ticket combiné chez UN seul bookmaker jouable.

    1) Combiné conseillé : chaque match a un avantage chez ce bookmaker, donc le ticket aussi.
    2) Sinon, le combiné le moins coûteux (2 matchs, favoris raisonnables), marqué « non conseillé ».
    """
    c = _meilleur_combine(analyses, cfg, cfg.get("combine_max_matchs", 3), cfg.get("combine_proba_min", 0.40), 0,
                          cfg.get("combine_chance_min", 0.15))
    if c:
        c["conseille"] = True
        return c
    c = _meilleur_combine(analyses, cfg, 2, 0.45, -1)
    if c:
        c["conseille"] = False
    return c


STYLES = {
    "prudent": {"nom": "Prudent", "emoji": "🛡️", "desc": "2 matchs, des favoris : la meilleure chance de passer."},
    "equilibre": {"nom": "Équilibré", "emoji": "⚖️", "desc": "Le meilleur rapport valeur / chance du jour."},
    "gros": {"nom": "Gros gain", "emoji": "🚀", "desc": "3 matchs bien choisis (équipes à 40-58 %, surtout à domicile) : cote 6 à 10, environ 1 chance sur 10."},
    "verifie": {"nom": "Vérifié par l'IA", "emoji": "🔎",
                "desc": "Seulement des matchs où l'IA a lu toute l'actu (blessés, compos, forme, enjeu) et dit « je le joue »."},
}


def ticket_verifie(analyses, cfg, n_max=4):
    """🔎 Le ticket conseillé par l'expert renseigné : uniquement les paris que l'IA a vérifiés et validés (« jouer »)."""
    jambes = []
    for m in analyses:
        v = m.get("verdict_ia") or {}
        if v.get("verdict") != "jouer" or v.get("pari") not in ("1", "N", "2"):
            continue
        i = next((x for x in m["issues"] if x["court"] == v["pari"]), None)
        if i and i["proba"] >= 0.30 and not regles.interdit(m, i["court"]):
            jambes.append({"match": m, "issue": i["issue"], "court": i["court"], "cote": i["cote"],
                           "proba": i["proba"], "edge": i["proba"] * i["cote"] - 1, "bk": i.get("bookmaker")})
    if len(jambes) < 2:
        return None
    jambes = sorted(jambes, key=lambda j: -j["proba"])[:n_max]
    # le bookmaker jouable qui propose tous ces matchs au meilleur prix
    meilleur = None
    for bk in cfg["bookmakers_jouables"]:
        cotes = [(j["match"].get("cotes_bk", {}).get(bk) or {}).get(j["court"]) for j in jambes]
        if all(cotes):
            titre = jambes[0]["match"]["cotes_bk"][bk]["titre"]
            if meilleur is None or _prod(cotes) > meilleur[1]:
                meilleur = (titre, _prod(cotes), cotes)
    if meilleur:
        for j, c in zip(jambes, meilleur[2]):
            j["cote"] = c
        bk = meilleur[0]
    else:
        bk = "meilleure cote du marché"
    cote, proba = _prod(j["cote"] for j in jambes), _prod(j["proba"] for j in jambes)
    c = {"bookmaker": bk, "jambes": jambes, "cote": cote, "proba": proba, "edge": proba * cote - 1,
         "conseille": True, "style": "verifie"}
    c.update(STYLES["verifie"])
    return c


def combines_experts(analyses, cfg):
    """Trois tickets au choix : prudent, équilibré, gros gain.
    Chacun : un seul bookmaker, chaque match avec un avantage positif ; sinon repli « non conseillé »."""
    def prudent(edge_min):
        return _meilleur_combine(analyses, cfg, 2, 0.48, edge_min, 0.28,
                                 tri=lambda o: -o["proba"], critere=lambda c: (c["proba"], c["edge"]))

    def gros(edge_min):
        # appris du carnet (800 paris) : les équipes données entre 40 et 58 % gagnent plus souvent que prévu
        # (surtout à domicile), les outsiders sous 38 % et les nuls non. 3 matchs : ~10 % de chances, cote 7 à 10.
        return _meilleur_combine(analyses, cfg, GROS_JAMBES, 0.40, edge_min, 0.07, n_min=3, p_max=0.58, nul=False,
                                 tri=_tri_gros, critere=lambda c: (c["edge"] > 0, c["proba"] * c["cote"]))

    out = {}
    for style, fn in (("prudent", prudent), ("gros", gros)):
        c = fn(0)
        if c:
            c["conseille"] = True
        else:
            c = fn(-1)
            if c:
                c["conseille"] = False
        out[style] = c
    out["equilibre"] = combine_du_jour(analyses, cfg)

    # pas deux fois le même ticket
    vus, resultat = set(), []
    for style in ("prudent", "equilibre", "gros"):
        c = out[style]
        if not c:
            continue
        cle = (c["bookmaker"], tuple(sorted((j["match"]["id"], j["court"]) for j in c["jambes"])))
        if cle in vus:
            continue
        vus.add(cle)
        c["style"] = style
        c.update({k: v for k, v in STYLES[style].items()})
        resultat.append(c)

    # 🚀 d'autres gros gains, chacun sur des matchs différents : plusieurs chances de toucher
    if out["gros"]:
        pris = {j["match"]["id"] for j in out["gros"]["jambes"]}
        for num in range(2, GROS_MAX + 1):
            reste = [m for m in analyses if m["id"] not in pris]
            c, ok = None, True
            for edge_min in (0, -1):
                c = _meilleur_combine(reste, cfg, GROS_JAMBES, 0.40, edge_min, 0.07, n_min=3, p_max=0.58, nul=False,
                                      tri=_tri_gros, critere=lambda c: (c["edge"] > 0, c["proba"] * c["cote"]))
                if c:
                    ok = edge_min == 0
                    break
            if not c:
                break
            c["conseille"] = ok
            c["style"], c["num"] = "gros", num
            c.update({k: v for k, v in STYLES["gros"].items()})
            c["nom"] = f"Gros gain n°{num}"
            c["desc"] = "Autres matchs que les autres tickets Gros gain : une chance de plus de toucher."
            pris |= {j["match"]["id"] for j in c["jambes"]}
            resultat.append(c)
    return resultat


def _tri_gros(o):
    """Matchs visés : environ 46 % de chances (cote ~2,1), domicile préféré, avantage bienvenu."""
    return abs(o["proba"] - 0.46) - (0.03 if o["court"] == "1" else 0) - o["edge"] * 0.3


GROS_JAMBES = 3   # matchs par Gros gain (4 matchs = 5 % de chances, 3 matchs = environ 10 %)
GROS_MAX = 3   # tickets Gros gain et Mixte gros gain par jour (matchs tous différents)


def variante(c):
    """Identifiant du ticket : « gros », puis « gros-2 », « gros-3 »…"""
    return c["style"] + (f"-{c['num']}" if c.get("num", 1) > 1 else "")


# ---------------------------------------------------------------- les buts (sans crédit en plus)
# On retrouve combien de buts le marché attend de chaque équipe (loi de Poisson) à partir
# des probabilités 1-N-2 du marché, puis on en déduit Plus/Moins de buts, Les deux marquent, etc.
from math import exp, factorial


def _poisson(k, lam):
    return exp(-lam) * lam ** k / factorial(k)


def _grille(lh, la, n=10):
    ph = [_poisson(i, lh) for i in range(n)]
    pa = [_poisson(j, la) for j in range(n)]
    g = [[ph[i] * pa[j] for j in range(n)] for i in range(n)]
    # petit correctif de Dixon-Coles : les scores serrés (0-0, 1-1) sont un peu plus fréquents
    rho = -0.06
    g[0][0] *= 1 - lh * la * rho
    g[0][1] *= 1 + lh * rho
    g[1][0] *= 1 + la * rho
    g[1][1] *= 1 - rho
    s = sum(map(sum, g))
    return [[x / s for x in ligne] for ligne in g]


def _probas_1n2(g):
    n = len(g)
    p1 = sum(g[i][j] for i in range(n) for j in range(n) if i > j)
    pn = sum(g[i][i] for i in range(n))
    return p1, pn, 1 - p1 - pn


def buts_attendus(p1, p2):
    """Trouve (buts domicile, buts extérieur) qui reproduisent le mieux les probas du marché."""
    best, err = (1.3, 1.1), 9.0
    pas = 0.4
    for _ in range(6):  # recherche de plus en plus fine
        cx, cy = best
        for i in range(-5, 6):
            for j in range(-5, 6):
                lh, la = cx + i * pas, cy + j * pas
                if not (0.15 <= lh <= 4.5 and 0.15 <= la <= 4.5):
                    continue
                q1, _, q2 = _probas_1n2(_grille(lh, la))
                e = (q1 - p1) ** 2 + (q2 - p2) ** 2
                if e < err:
                    best, err = (lh, la), e
        pas /= 3
    return best


def _cote(p):
    return round(1 / p, 2) if p > 0.01 else None


def analyser_buts(m):
    """Marchés de buts calculés pour un match analysé."""
    pr = {i["court"]: i["proba"] for i in m["issues"]}
    if not {"1", "N", "2"} <= set(pr):
        return None
    lh, la = buts_attendus(pr["1"], pr["2"])
    g = _grille(lh, la)
    n = len(g)
    tot = lambda cond: sum(g[i][j] for i in range(n) for j in range(n) if cond(i, j))
    marches = {
        "plus15": tot(lambda i, j: i + j >= 2), "plus25": tot(lambda i, j: i + j >= 3),
        "plus35": tot(lambda i, j: i + j >= 4), "btts": tot(lambda i, j: i >= 1 and j >= 1),
        "dom_marque": tot(lambda i, j: i >= 1), "ext_marque": tot(lambda i, j: j >= 1),
    }
    scores = sorted(((g[i][j], f"{i}-{j}") for i in range(6) for j in range(6)), reverse=True)[:3]
    return {"lh": lh, "la": la, "total": lh + la, **marches,
            "scores": [(s, p) for p, s in scores]}


LIBELLES_BUTS = {
    "plus15": "Plus de 1,5 but", "moins15": "Moins de 1,5 but",
    "plus25": "Plus de 2,5 buts", "moins25": "Moins de 2,5 buts",
    "plus35": "Plus de 3,5 buts", "moins35": "Moins de 3,5 buts",
    "btts": "Les 2 équipes marquent", "pas_btts": "Les 2 ne marquent pas",
}


CALIB_BUTS = {}   # {marché: facteur} appris du carnet : corrige les paris de buts trop optimistes


BUTS_FAIBLES = set()   # {(marché, tranche)} : paris de buts qui ratent plus que prévu (appris du carnet)


def _cal(k, p):
    return p * CALIB_BUTS.get(k, 1.0)


def _buts_ok(k, p_brut):
    return (k, round(int(p_brut * 20) / 20, 2)) not in BUTS_FAIBLES


def systeme_2_3(combos):
    """🎯 Système 2 sur 3 : les 3 matchs du meilleur Gros gain, joués en 3 doubles.
    On gagne dès que 2 matchs sur 3 passent (et le maximum si les 3 passent)."""
    g = next((c for c in combos if c.get("style") == "gros" and len(c["jambes"]) == 3), None)
    if not g:
        return None
    jb = g["jambes"]
    p = [j["proba"] for j in jb]
    p3 = p[0] * p[1] * p[2]
    p2 = sum(p[i] * p[k] * (1 - p[l]) for i, k, l in ((0, 1, 2), (0, 2, 1), (1, 2, 0)))
    doubles = [jb[i]["cote"] * jb[k]["cote"] for i, k in ((0, 1), (0, 2), (1, 2))]
    # retour pour 1 € par double (3 € au total) : moyenne des cas « 2 passent », et « les 3 passent »
    ret2 = sum(doubles[d] * p[i] * p[k] * (1 - p[l]) for d, (i, k, l) in enumerate(((0, 1, 2), (0, 2, 1), (1, 2, 0)))) / p2 if p2 else 0
    c = {"style": "systeme", "nom": "Système 2 sur 3", "emoji": "🎯", "bookmaker": g["bookmaker"],
         "desc": "Les 3 matchs du Gros gain n°1, en 3 doubles : tu gagnes dès que 2 matchs sur 3 passent.",
         "jambes": jb, "proba": p2 + p3, "p3": p3, "doubles": doubles, "retour2": ret2, "retour3": sum(doubles),
         "cote": (p2 * ret2 + p3 * sum(doubles)) / 3 / (p2 + p3) if (p2 + p3) else 0,
         "edge": (p2 * ret2 + p3 * sum(doubles)) / 3 - 1, "conseille": False}
    return c


def valider_par_ia(combos):
    """Un ticket dont chaque match a été vérifié et validé par l'IA (« jouer ») devient « conseillé »."""
    for c in combos:
        vs = [((j["match"].get("verdict_ia") or {}).get("verdict"), (j["match"].get("verdict_ia") or {}).get("pari"), j.get("court"))
              for j in c["jambes"]]
        if vs and all(v == "jouer" and (court is None or pari == court) for v, pari, court in vs):
            c["conseille"] = True
            c["valide_ia"] = True
    return combos


def diversifier(combos, max_par_jambe=2):
    """Un même pari ne doit pas faire tomber tous les tickets du jour : 2 tickets maximum par pari.
    Les tickets sont gardés par ordre d'intérêt (gros gains d'abord)."""
    ordre = {"verifie": -1, "mixte_gros": 0, "gros": 1, "equilibre": 2, "prudent": 3, "mixte": 4, "buts": 5}
    vus, garde = {}, []
    cle_tri = (lambda c: (-ORDRE_ROI.get(c["style"], 0), c.get("num", 1))) if ORDRE_ROI else \
        (lambda c: (ordre.get(c["style"], 9), c.get("num", 1)))
    for c in sorted(combos, key=cle_tri):
        cles = [(j["match"]["id"], j.get("marche") or j.get("court")) for j in c["jambes"]]
        if any(vus.get(k, 0) >= max_par_jambe for k in cles):
            continue
        for k in cles:
            vus[k] = vus.get(k, 0) + 1
        garde.append(c)
    return sorted(garde, key=cle_tri)


def pronos_buts(analyses, n=4):
    """Les pronos de buts les plus nets du jour (proba élevée), avec la cote juste à chercher."""
    choix = []
    for m in analyses:
        b = m.get("buts")
        if not b:
            continue
        options = [("plus25", b["plus25"]), ("moins25", 1 - b["plus25"]), ("btts", b["btts"]),
                   ("pas_btts", 1 - b["btts"]), ("plus15", b["plus15"]), ("moins35", 1 - b["plus35"])]
        options = [(k, _cal(k, p)) for k, p in options if _buts_ok(k, p)]
        # on évite les paris « trop sûrs » à cote ridicule : entre 55 % et 80 %
        options = [(k, p) for k, p in options if 0.55 <= p <= 0.80]
        if not options:
            continue
        # préférence aux marchés les plus parlants (2,5 buts et BTTS) quand ils sont nets
        k, p = max(options, key=lambda o: o[1] + (0.25 if o[0] in ("plus25", "moins25", "btts", "pas_btts") else 0))
        choix.append({"match": m, "marche": k, "libelle": LIBELLES_BUTS[k], "proba": p,
                      "principal": k in ("plus25", "moins25", "btts", "pas_btts"),
                      "cote_juste": _cote(p), "cote_cible": round(1.05 / p, 2)})
    choix.sort(key=lambda c: (not c["principal"], -c["proba"]))
    vus, res = set(), []
    for c in choix:
        if c["match"]["id"] not in vus:
            vus.add(c["match"]["id"]); res.append(c)
    return res[:n]


# ---------------------------------------------------------------- combinés avec des paris de buts
def _jambe_buts(m):
    """Le pari de buts le plus net d'un match (2,5 buts ou les 2 marquent), ou None."""
    b = m.get("buts")
    if not b or m.get("champ_nom") in CHAMPS_FAIBLES:
        return None
    options = [("plus25", b["plus25"]), ("moins25", 1 - b["plus25"]), ("btts", b["btts"]), ("pas_btts", 1 - b["btts"])]
    options = [(k, _cal(k, p)) for k, p in options if _buts_ok(k, p)]
    options = [(k, p) for k, p in options if 0.56 <= p <= 0.85 and not regles.interdit(m, k)]
    if not options:
        return None
    k, p = max(options, key=lambda o: o[1])
    return {"match": m, "type": "buts", "marche": k, "issue": LIBELLES_BUTS[k], "proba": p, "cote": 1 / p}


def _ticket_estime(style, jambes, cfg_marge=1.05):
    proba = _prod(j["proba"] for j in jambes)
    juste = _prod(1 / j["proba"] for j in jambes)
    return {"style": style, **STYLES_BUTS[style], "jambes": jambes, "proba": proba, "cote": juste * cfg_marge,
            "cote_juste": juste, "cote_cible": juste * cfg_marge, "edge": 0.0, "conseille": None,
            "estime": True, "bookmaker": "ton bookmaker"}


STYLES_BUTS = {
    "buts": {"nom": "Buts", "emoji": "⚽", "desc": "2 à 3 paris de buts sur des matchs différents."},
    "mixte": {"nom": "Mixte", "emoji": "🔀", "desc": "Un favori + des paris de buts sur d'autres matchs."},
    "mixte_gros": {"nom": "Mixte gros gain", "emoji": "💥",
                   "desc": "2 favoris solides + des paris de buts sur d'autres matchs : grosse cote (6 à 12), sans pari loterie."},
}


def combines_buts(analyses):
    """Tickets avec des paris de buts. Les cotes des bookmakers ne sont pas connues pour ces paris :
    on donne la cote juste du ticket et la cote minimum à accepter (+5 %)."""
    jambes_buts = sorted(filter(None, (_jambe_buts(m) for m in analyses)), key=lambda j: -j["proba"])
    tickets = []

    # ⚽ combiné buts : les 3 plus nets, on retire le moins sûr si le ticket passe moins de 25 % du temps
    jb = jambes_buts[:3]
    while len(jb) > 2 and _prod(j["proba"] for j in jb) < 0.25:
        jb.pop()
    if len(jb) >= 2:
        tickets.append(_ticket_estime("buts", jb))

    # 🔀 mixte : le favori le plus sûr + 1 à 2 paris de buts sur d'autres matchs
    favoris = []
    for m in analyses:
        i = max(m["issues"], key=lambda x: x["proba"])
        if 0.55 <= i["proba"] <= 0.85 and _jouable(m, i["proba"], i["court"]):
            favoris.append({"match": m, "type": "1n2", "court": i["court"], "issue": i["issue"],
                            "proba": i["proba"], "cote": i["cote"], "bk": i["bookmaker"]})
    if favoris:
        fav = max(favoris, key=lambda f: f["proba"])
        autres = [j for j in jambes_buts if j["match"]["id"] != fav["match"]["id"]]
        jm = [fav] + autres[:2]
        while len(jm) > 2 and _prod(j["proba"] for j in jm) < 0.22:
            jm.pop()
        if len(jm) >= 2:
            tickets.append(_ticket_estime("mixte", jm))

    # 💥 mixte gros gain : 2 favoris solides (pas de petite cote, pas d'équipe fatiguée)
    #    + 2 à 3 paris de buts nets sur d'autres matchs, jusqu'à une cote de 6 à 12.
    #    Jusqu'à GROS_MAX tickets, chacun sur des matchs différents.
    solides = []
    for m in analyses:
        i = max(m["issues"], key=lambda x: x["proba"])
        if i["court"] != "N" and 0.50 <= i["proba"] <= 0.78 and i["cote"] >= 1.30 and _jouable(m, i["proba"], i["court"]) \
                and not (m.get("fatigue") or {}).get(i["court"]):
            solides.append({"match": m, "type": "1n2", "court": i["court"], "issue": i["issue"],
                            "proba": i["proba"], "cote": i["cote"], "bk": i["bookmaker"]})
    solides.sort(key=lambda f: -(f["proba"] + f.get("cote", 0) * 0.02))
    pris = set()
    for num in range(1, GROS_MAX + 1):
        fav2 = [f for f in solides if f["match"]["id"] not in pris][:2]
        if len(fav2) < 2:
            break
        deja = pris | {f["match"]["id"] for f in fav2}
        buts = [j for j in jambes_buts if j["match"]["id"] not in deja and j["proba"] <= 0.85]
        jg = list(fav2)
        for j in buts:
            if _prod(1 / x["proba"] for x in jg) >= 6 or len(jg) >= 5:
                break
            jg.append(j)
        cote = _prod(1 / x["proba"] for x in jg) * 1.05
        if not (len(jg) >= 4 and cote >= 5 and _prod(x["proba"] for x in jg) >= 0.07):
            break
        t = _ticket_estime("mixte_gros", jg)
        if num > 1:
            t["num"] = num
            t["nom"] = f"Mixte gros gain n°{num}"
            t["desc"] = "Autres matchs que les autres tickets Mixte gros gain : une chance de plus de toucher."
        tickets.append(t)
        pris |= {x["match"]["id"] for x in jg}
    return tickets


# ---------------------------------------------------------------- nouvelles pistes (déc. 2026)
MAISON_COTE_MINI = 1.80


def maison_reglage(carnet, p_min=0.45, p_max=0.55, n_min=100):
    """🏠 Le pari maison rejoué sur le carnet : combien de fois l'équipe qui reçoit gagne vraiment.
    L'avantage de la méthode, c'est qu'elle gagne plus souvent que ce qu'annoncent les bookmakers.
    Mais il ne paie que si la cote est assez haute : cote minimum = 1 / taux de réussite réel,
    arrondie aux 5 centimes au-dessus (1,80 en décembre 2026 : +9 % au-dessus, −5 % en dessous)."""
    from math import ceil
    rej = [p for p in carnet if p.get("cat") == "match" and p.get("statut") in ("gagné", "perdu") and p.get("jambes")
           and p["jambes"][0].get("court") == "1" and p_min <= (p.get("proba") or 0) <= p_max]

    def seg(ps):
        m = sum(p["mise"] for p in ps)
        return {"n": len(ps), "gagnes": sum(p["statut"] == "gagné" for p in ps),
                "roi": sum(p["gain"] for p in ps) / m if m else None}
    r = seg(rej)
    cote_mini = MAISON_COTE_MINI
    if r["n"] >= n_min and r["gagnes"]:
        cote_mini = ceil(round(1 / (r["gagnes"] / r["n"]), 4) / 0.05) * 0.05
    vrais = [p for p in carnet if p.get("cat") == "maison" and p.get("statut") in ("gagné", "perdu")]
    bon = lambda p: p.get("prix_ok", p["cote"] >= cote_mini - 1e-9)
    dernier = max((p["jour"] for p in vrais), default=None)
    return {"cote_mini": round(cote_mini, 2), "rejoue": r,
            "rejoue_ok": seg([p for p in rej if p["cote"] >= cote_mini - 1e-9]),
            "rejoue_bas": seg([p for p in rej if p["cote"] < cote_mini - 1e-9]),
            "suivi": seg(vrais), "suivi_ok": seg([p for p in vrais if bon(p)]),
            "dernier_jour": dernier,
            "dernier": seg([p for p in vrais if p["jour"] == dernier]) if dernier else None}


def maison_pinnacle(carnet, p_min=0.45, p_max=0.55, n0=200, bornes=(0.95, 1.08)):
    """📌 La règle Pinnacle du pari maison (18/12/2026).
    Pinnacle est le bookmaker le plus juste : sa probabilité (marge retirée) sert de référence.
    Le pari maison repose sur une idée : l'équipe qui reçoit, donnée entre 45 et 55 %, gagne un peu plus souvent
    que ce qu'annonce le marché. On le mesure sur le carnet (matchs avec Pinnacle et score connu) et on corrige
    Pinnacle d'autant, mais prudemment : la mesure est « tirée » vers 1 tant qu'il y a peu de matchs (n0 matchs
    fictifs sans écart), et bornée. Elle se recalcule chaque matin.
    Cote minimum d'un pari = 1 / (proba Pinnacle x facteur). En dessous, le pari perd de l'argent sur la durée."""
    vus = {}
    for p in carnet:
        for j in p.get("jambes") or []:
            pin = (j.get("bk_p") or {}).get("pinnacle") or {}
            sc = j.get("score")
            if "1" in pin and sc and p_min <= pin["1"] <= p_max:
                try:
                    a, b = (int(v) for v in str(sc).split("-")[:2])
                except ValueError:
                    continue
                vus[j["id"]] = (pin["1"], a > b)
    n = len(vus)
    annonce = sum(v[0] for v in vus.values()) / n if n else None
    reel = sum(v[1] for v in vus.values()) / n if n else None
    brut = reel / annonce if n and annonce else 1.0
    facteur = 1 + (brut - 1) * n / (n + n0)
    facteur = min(max(facteur, bornes[0]), bornes[1])
    return {"n": n, "annonce": annonce, "reel": reel, "brut": round(brut, 3), "facteur": round(facteur, 3)}


def duo_candidats(analyses, p_min=0.50):
    """🤝 Les matchs où Pinnacle dit qu'une équipe gagne (au moins p_min de chances, marge retirée) : (proba, court, match)."""
    out = []
    for m in analyses:
        if m.get("deja_commence") or _sans_donnees(m):
            continue
        pin = (m.get("probas_bk") or {}).get("pinnacle") or {}
        c = max(("1", "2"), key=lambda k: pin.get(k, 0))
        if pin.get(c, 0) >= p_min:
            out.append((pin[c], c, m))
    return sorted(out, key=lambda t: -t[0])


ABSENTS_VETO = 3   # 27/12 : l'IA ne bloque un pari que si l'équipe jouée a au moins 3 titulaires absents


def veto_ia(v, court):
    """🩹 Règle de l'utilisatrice (27/12/2026) : l'IA explique le match mais ne bloque plus un pari sur une impression
    (« prudence », « éviter » : sur 336 matchs, ses avis ne départageaient pas mieux que les cotes, « jouer » faisait
    même moins bien qu'« éviter »). Elle ne bloque que sur un FAIT CONCRET : au moins 3 titulaires de l'équipe jouée absents.
    Renvoie la raison du blocage, ou None."""
    if court not in ("1", "2") or not v:
        return None
    n = v.get(f"absents_{court}") or 0
    return f"{n} titulaires absents selon l'IA" if n >= ABSENTS_VETO else None


def duo(analyses, p_min=0.50, fort=0.60, malgre_ia=False):
    """🤝 Le duo Pinnacle + IA (18/12/2026) : Pinnacle dit qui gagne, l'IA lit l'actu et dit si elle est d'accord.
    À jouer seulement quand les deux sont d'accord sur la même équipe :
    - Pinnacle lui donne au moins 50 % de chances (⭐ confiance forte à partir de 60 % si l'IA dit « jouer ») ;
    - l'IA dit « jouer » ou « prudence » sur cette même équipe. « Éviter », une autre équipe ou pas d'avis = pas à jouer.
    La cote n'entre pas dans la décision (elle est notée pour le suivi).
    ✋ Règle de l'utilisatrice (26/12/2026) : malgre_ia=True → quand l'IA dit « éviter », le pari est joué quand même
    (confiance « malgre_ia ») : ces paris avaient gagné 8 fois sur 8. Si l'IA choisit une autre équipe, on ne joue toujours
    pas. Le chasseur (chasseur.malgre_ia) remet l'ancienne règle tout seul si ce cas se met à faire perdre."""
    out = []
    for p, c, m in duo_candidats(analyses, p_min):
        i = next((x for x in m["issues"] if x["court"] == c), None)
        if not i:
            continue
        v = m.get("verdict_ia") or {}
        # 🩹 27/12 : Pinnacle décide ; l'IA explique et ne bloque que sur un fait concret (titulaires absents)
        veto = veto_ia(v, c)
        if veto:
            accord, conf = "non", None
        else:
            accord = "oui"
            conf = ("forte" if p >= fort else "moyenne") if v else "pinnacle_seul"
        out.append({"match": m, "court": c, "issue": i["issue"], "cote": i["cote"], "proba": p,
                    "bookmaker": i.get("bookmaker"), "prix_ok": accord == "oui",
                    "duo": {"accord": accord, "confiance": conf, "p_pinnacle": round(p, 4),
                            "ia": v.get("verdict"), "ia_pari": v.get("pari"), "raison": v.get("raison"),
                            **({"pourquoi": veto} if veto else {})}})
    rang = {"oui": 0, "attente": 1, "non": 2}
    return sorted(out, key=lambda x: (rang[x["duo"]["accord"]], x["duo"]["confiance"] != "forte", -x["proba"]))


def accord_duo(m, court, p_min=0.50, fort=0.60, exiger_pin=True, pas_contre=False):
    """🤝 Pinnacle et l'IA sont-ils d'accord sur cette issue ? (« oui » / « non » / « attente » + confiance)
    pas_contre=True (pari maison, crible : ce qui est rentable) : on joue s'ils ne sont PAS contre.
    Pinnacle est d'accord si cette issue est son favori (sa plus grosse chance) ; l'IA est d'accord si elle dit
    « jouer » ou « prudence » sur cette issue. L'un des deux contre (autre favori, « éviter », autre issue) = on ne joue pas.
    L'IA pas encore passée : Pinnacle seul décide (« Pinnacle seul »)."""
    pins = (m.get("probas_bk") or {}).get("pinnacle") or {}
    pin = pins.get(court)
    v = m.get("verdict_ia") or {}
    d = {"p_pinnacle": round(pin, 4) if pin else None, "ia": v.get("verdict"), "ia_pari": v.get("pari"),
         "raison": v.get("raison"), "confiance": None}
    if pas_contre:
        if not pin:
            d["accord"], d["pourquoi"] = "non", "pas de cote Pinnacle"
        elif pin < max(pins.values()) - 1e-9:
            d["accord"], d["pourquoi"] = "non", "Pinnacle voit une autre issue devant"
        elif veto_ia(v, court):   # 🩹 27/12 : seul un fait concret de l'IA bloque
            d["accord"], d["pourquoi"] = "non", veto_ia(v, court)
        else:
            d["accord"] = "oui"
            d["confiance"] = "forte" if v else "pinnacle_seul"
        return d
    if exiger_pin and (not pin or pin < p_min):
        d["accord"] = "non"
        d["pourquoi"] = "Pinnacle ne la donne pas gagnante" if pin else "pas de cote Pinnacle"
    elif veto_ia(v, court):   # 🩹 27/12 : seul un fait concret de l'IA bloque
        d["accord"], d["pourquoi"] = "non", veto_ia(v, court)
    else:
        d["accord"] = "oui"
        d["confiance"] = ("forte" if (pin and pin >= fort) else "moyenne") if v else "pinnacle_seul"
    return d


FAUTES_SURVEILLEES = {
    "piege": "alerte « match piège »",
    "force_pour": "favori confirmé par la note de force",
    "force_contre": "favori contredit par la note de force",
    "doute_ia": "doute de l'IA sur le match",
    "petite_cote": "cote trop petite",
    "serie_noire": "a perdu 3 de ses 5 derniers matchs",
    "fragile_domicile": "aucune victoire sur ses derniers matchs à domicile",
    "bas_contre_haut": "équipe du bas du classement contre une du haut",
    "absences_cles": "un joueur clé (meilleur buteur ou passeur) absent",
    "forme_contre": "l'équipe qui reçoit a de moins bons résultats récents que l'adversaire",
    # 💪 caractère des équipes (fiches ESPN) : en observation, écartés seulement si la preuve est solide
    "dom_sterile": "l'équipe qui reçoit domine mais marque peu",
    "dom_rattrapee": "l'équipe qui reçoit se fait souvent rattraper quand elle mène",
    "dom_tueuse": "l'équipe qui reçoit tue le match quand elle mène",
    "dom_accuse": "l'équipe qui reçoit accuse le coup quand elle encaisse",
    "ext_repond": "l'adversaire répond vite quand il encaisse",
    "ext_sterile": "l'adversaire domine mais marque peu",
}
FAUTE_N_MIN, FAUTE_SE = 40, 2.5
# 🧠 19/12 : « ne pas refaire les mêmes fautes ». Une faute vue sur les paris maison (preuve ≥ 2) est aussi
# écartée si TOUT l'historique (tous les paris simples depuis le début) la confirme aussi (preuve ≥ 2, ≥ 100 paris).
# Les deux preuves ensemble, chacune visible sur les deux moitiés de la période : une coïncidence est très peu probable.
FAUTE_SE_MAISON, FAUTE_N_LARGE, FAUTE_SE_LARGE = 2.0, 100, 2.0
# ⭐ 25/12 : le chasseur travaille dans les deux sens. Un signal qui fait GAGNER (même preuve, à l'envers) est un
# « bon signal prouvé » : ses paris passent en tête. Les atouts (forteresse, double atout, route forte…) sont aussi
# vérifiés sur le carnet : prouvés gagnants ils sont mis en avant, prouvés perdants ils sont écartés comme une faute.
SIGNAUX_ATOUTS = {
    "forteresse": "🏰 forteresse à domicile",
    "voyageur": "🏰✈️ double atout",
    "bete_noire": "🎯 bête noire",
    "route_forte": "🛣️ route forte",
    "face_nul": "⚖️ face-à-face nul",
}
# un signal vu seulement sur tout l'historique (pas sur le pari maison rejoué) : preuve plus exigeante
FAUTE_SE_SEUL = 2.5
# 🔗 25/12 : deux signaux ensemble. Beaucoup de paires sont testées à la fois : preuve encore plus exigeante.
FAUTE_SE_PAIRE = 3.0
# 🔭 25/12 : « bientôt prouvé » = déjà 1,5 fois le hasard, dans le même sens sur les deux moitiés (pour le voir venir)
FAUTE_SE_BIENTOT, FAUTE_N_BIENTOT = 1.5, 20


def historique_scores(carnet):
    """📈 Tous les matchs joués du carnet (une seule fois chacun), du plus ancien au plus récent."""
    vus = {}
    for p in carnet:
        for j in p.get("jambes") or []:
            s = str(j.get("score") or "")
            if j.get("id") and j.get("date") and j.get("domicile") and len(s.split("-")) == 2 \
                    and all(x.isdigit() for x in s.split("-")):
                vus[j["id"]] = j
    return sorted(vus.values(), key=lambda j: j["date"][:16])


def forme_carnet(hist, equipe, avant, n=6, n_min=3):
    """📈 Points par match (3 victoire, 1 nul) de l'équipe sur ses n derniers matchs du carnet avant la date."""
    pts = []
    for j in hist:
        if j["date"][:16] >= avant[:16]:
            break
        a, b = map(int, j["score"].split("-"))
        if j["domicile"] == equipe:
            pts.append(3 if a > b else 1 if a == b else 0)
        elif j["exterieur"] == equipe:
            pts.append(3 if b > a else 1 if a == b else 0)
    pts = pts[-n:]
    return {"pts": round(sum(pts) / len(pts), 2), "n": len(pts)} if len(pts) >= n_min else None


_ARCHIVE = {}


def archive_index():
    """📚 L'archive ESPN de tous les matchs joués (chargée une fois)."""
    if "idx" not in _ARCHIVE:
        try:
            import archive
            _ARCHIVE["idx"] = archive.index()
        except Exception:
            _ARCHIVE["idx"] = {"equipes": {}, "matchs": {}}
    return _ARCHIVE["idx"]


def _traits_caractere(espn, avant, car=None):
    """💪 Les signaux « caractère » d'un match (domine sans marquer, se fait rattraper…), calculés avant le match."""
    try:
        import caractere
        if car is None:
            car = caractere.pour_match(archive_index(), espn, avant)
        return caractere.traits(car)
    except Exception:
        return []


def forme_comparee(hist, dom, ext, avant, espn=None):
    """📈 Qui est en meilleure forme récente ? « forme_pour » si l'équipe qui reçoit a pris plus de points par match.
    D'abord sur l'archive ESPN (tous les vrais matchs des deux équipes, toutes compétitions) ;
    sinon sur les seuls matchs du carnet."""
    if not avant:
        return None
    fd = fe = None
    src = "carnet"
    ev = archive_index()["matchs"].get(str((espn or {}).get("id"))) if espn else None
    if ev:
        import archive
        idx = archive_index()
        fd, fe, src = archive.forme(idx, ev["h"], avant), archive.forme(idx, ev["a"], avant), "espn"
    if (not fd or not fe) and hist:
        fd, fe, src = forme_carnet(hist, dom, avant), forme_carnet(hist, ext, avant), "carnet"
    if not fd or not fe:
        return None
    return {"dom": fd, "ext": fe, "source": src, "trait": "forme_pour" if fd["pts"] > fe["pts"] else "forme_contre"}


def fautes_historique(carnet):
    """🧠 Les fautes sur TOUT l'historique : chaque pari simple réglé (victoire ou nul), toutes catégories,
    compté une fois par match et par pari, rendement AVEC le signal contre SANS. Confirmée si au moins
    100 paris, perte d'argent, écart ≥ 2 fois le hasard et visible sur les deux moitiés de la période."""
    vus = {}
    for p in carnet:
        if p.get("statut") not in ("gagné", "perdu") or len(p.get("jambes") or []) != 1 or not p.get("cote"):
            continue
        j = p["jambes"][0]
        if j.get("court") not in ("1", "N", "2"):
            continue
        vus.setdefault((j.get("id") or (j.get("domicile"), (j.get("date") or "")[:10]), j.get("court")), p)
    ps = sorted(vus.values(), key=lambda p: p.get("jour") or "")
    r = lambda p: (p["cote"] - 1) if p["statut"] == "gagné" else -1.0

    def seg(x):
        v = [r(p) for p in x]
        n = len(v)
        moy = sum(v) / n if n else 0.0
        var = sum((a - moy) ** 2 for a in v) / (n - 1) if n > 1 else 1.0
        return n, moy, var
    moitie = len(ps) // 2
    a_le = lambda p, t: t in (p["jambes"][0].get("traits") or []) or t in (p["jambes"][0].get("atouts") or [])
    out = {}
    for t in list(FAUTES_SURVEILLEES) + list(SIGNAUX_ATOUTS):
        a = [p for p in ps if a_le(p, t)]
        s = [p for p in ps if not a_le(p, t)]
        (na, ma, va), (ns, ms, vs) = seg(a), seg(s)
        if na < 2 or ns < 2:
            continue
        se = (va / na + vs / ns) ** 0.5
        moities = [(seg([p for p in h if a_le(p, t)]), seg([p for p in h if not a_le(p, t)])) for h in (ps[:moitie], ps[moitie:])]
        deux = all(x[0][0] and x[0][1] < x[1][1] for x in moities)
        deux_bon = all(x[0][0] and x[0][1] > x[1][1] for x in moities)
        preuve = (ms - ma) / se if se else 0.0
        out[t] = {"n": na, "gagnes": sum(p["statut"] == "gagné" for p in a), "roi": round(ma, 3), "roi_sans": round(ms, 3),
                  "preuve": round(preuve, 1), "deux_moities": deux, "deux_moities_bon": deux_bon,
                  "actif": na >= FAUTE_N_LARGE and ma < 0 and preuve >= FAUTE_SE_LARGE and deux,
                  "bon": na >= FAUTE_N_LARGE and ma > 0 and -preuve >= FAUTE_SE_LARGE and deux_bon}
    return out


def maison_fautes(carnet, p_min=0.45, p_max=0.55):
    """🕵️ Le chasseur de fautes du pari maison : quels signaux d'avant-match font vraiment perdre ?
    Rejoué sur le carnet, pour chaque signal : rendement des paris AVEC contre SANS.
    Un signal n'est écarté automatiquement que si la preuve est solide (sinon on écarterait des gagnants) :
    - au moins 40 paris avec ce signal, et ils perdent de l'argent ;
    - l'écart avec les autres dépasse 2,5 fois l'erreur due au hasard (plusieurs signaux sont testés à la fois) ;
    - l'écart se voit sur les deux moitiés de la période (pas un coup de malchance d'une semaine).
    Sinon il reste « en observation ». La liste est recalculée chaque matin : l'appli apprend toute seule."""
    rej = sorted((p for p in carnet if p.get("cat") == "match" and p.get("statut") in ("gagné", "perdu") and p.get("jambes")
                  and p["jambes"][0].get("court") == "1" and p_min <= (p.get("proba") or 0) <= p_max),
                 key=lambda p: p["jour"])
    hist = historique_scores(carnet)
    traits = {}
    for p in rej:   # 📈 la forme récente se recalcule sur le carnet : elle compte aussi pour les anciens paris
        j = p["jambes"][0]
        fc = forme_comparee(hist, j["domicile"], j["exterieur"], j["date"], j.get("espn"))
        traits[id(p)] = list(j.get("traits") or []) + ([fc["trait"]] if fc else []) + _traits_caractere(j.get("espn"), j["date"]) \
            + list(j.get("atouts") or [])

    def seg(ps):
        x = [p["gain"] / p["mise"] for p in ps if p.get("mise")]
        n = len(x)
        moy = sum(x) / n if n else 0.0
        var = sum((v - moy) ** 2 for v in x) / (n - 1) if n > 1 else 1.0
        return {"n": n, "gagnes": sum(p["statut"] == "gagné" for p in ps), "roi": moy, "var": var}
    moitie = len(rej) // 2
    large = fautes_historique(carnet)
    out = {}
    for t, nom in {**FAUTES_SURVEILLEES, **SIGNAUX_ATOUTS}.items():
        a = [p for p in rej if t in traits[id(p)]]
        s = [p for p in rej if t not in traits[id(p)]]
        sa, ss = seg(a), seg(s)
        lg = large.get(t)
        if not sa["n"] or not ss["n"]:
            if lg and lg["n"] >= FAUTE_N_LARGE:   # ⭐ vu seulement sur tout l'historique (ex. route forte, nul) : preuve plus forte
                actif = lg["actif"] and lg["preuve"] >= FAUTE_SE_SEUL
                bon = lg["bon"] and -lg["preuve"] >= FAUTE_SE_SEUL
                out[t] = {"nom": nom, "n": lg["n"], "gagnes": lg["gagnes"], "roi": lg["roi"], "roi_sans": lg["roi_sans"],
                          "preuve": lg["preuve"], "deux_moities": lg["deux_moities"],
                          "deux_moities_bon": lg.get("deux_moities_bon", False), "actif": actif, "bon": bon,
                          "historique": lg, "seul_historique": True}
            continue
        se = (sa["var"] / sa["n"] + ss["var"] / ss["n"]) ** 0.5
        ecart = ss["roi"] - sa["roi"]
        moities = [(seg([p for p in h if t in traits[id(p)]]), seg([p for p in h if t not in traits[id(p)]]))
                   for h in (rej[:moitie], rej[moitie:])]
        deux = all(x[0]["n"] and x[0]["roi"] < x[1]["roi"] for x in moities)
        deux_bon = all(x[0]["n"] and x[0]["roi"] > x[1]["roi"] for x in moities)
        actif = sa["n"] >= FAUTE_N_MIN and sa["roi"] < 0 and ecart >= FAUTE_SE * se and deux
        confirme = bool(lg and lg["actif"])
        if not actif and confirme and sa["n"] >= FAUTE_N_MIN and sa["roi"] < 0 and deux and se \
                and ecart >= FAUTE_SE_MAISON * se:
            actif = True
        # ⭐ le miroir : un signal qui fait gagner, avec exactement la même exigence de preuve
        bon = sa["n"] >= FAUTE_N_MIN and sa["roi"] > 0 and -ecart >= FAUTE_SE * se and deux_bon
        if not bon and lg and lg.get("bon") and sa["n"] >= FAUTE_N_MIN and sa["roi"] > 0 and deux_bon and se \
                and -ecart >= FAUTE_SE_MAISON * se:
            bon = True
        out[t] = {"nom": nom, "n": sa["n"], "gagnes": sa["gagnes"], "roi": round(sa["roi"], 3),
                  "roi_sans": round(ss["roi"], 3), "preuve": round(ecart / se, 1) if se else 0.0,
                  "deux_moities": deux, "deux_moities_bon": deux_bon, "actif": actif, "bon": bon and not actif,
                  "historique": lg}
    # 🔗 signaux combinés : deux signaux ensemble peuvent faire perdre (ou gagner) alors que chacun seul ne le prouve pas
    simples = [t for t, v in out.items() if not v.get("seul_historique") and v["n"] >= FAUTE_N_MIN]
    for i, t1 in enumerate(simples):
        for t2 in simples[i + 1:]:
            avec = lambda p: t1 in traits[id(p)] and t2 in traits[id(p)]
            a = [p for p in rej if avec(p)]
            if len(a) < FAUTE_N_MIN:
                continue
            sa, ss = seg(a), seg([p for p in rej if not avec(p)])
            if not ss["n"]:
                continue
            se = (sa["var"] / sa["n"] + ss["var"] / ss["n"]) ** 0.5
            ecart = ss["roi"] - sa["roi"]
            moities = [(seg([p for p in h if avec(p)]), seg([p for p in h if not avec(p)])) for h in (rej[:moitie], rej[moitie:])]
            deux = all(x[0]["n"] and x[0]["roi"] < x[1]["roi"] for x in moities)
            deux_bon = all(x[0]["n"] and x[0]["roi"] > x[1]["roi"] for x in moities)
            actif = sa["roi"] < 0 and ecart >= FAUTE_SE_PAIRE * se and deux
            bon = sa["roi"] > 0 and -ecart >= FAUTE_SE_PAIRE * se and deux_bon and not actif
            out[f"{t1}+{t2}"] = {"nom": f'{out[t1]["nom"]} + {out[t2]["nom"]}', "n": sa["n"], "gagnes": sa["gagnes"],
                                 "roi": round(sa["roi"], 3), "roi_sans": round(ss["roi"], 3),
                                 "preuve": round(ecart / se, 1) if se else 0.0, "deux_moities": deux,
                                 "deux_moities_bon": deux_bon, "actif": actif, "bon": bon, "historique": None,
                                 "paire": True}
    # 🔭 bientôt prouvé : pas encore assez sûr, mais ça se dessine (dans le résumé du matin, pour le voir venir)
    for v in out.values():
        v["bientot"] = None
        if not v["actif"] and not v["bon"] and v["n"] >= FAUTE_N_BIENTOT:
            seuil = FAUTE_SE_PAIRE if v.get("paire") else FAUTE_SE
            if v["roi"] < 0 and v["preuve"] >= FAUTE_SE_BIENTOT and v["deux_moities"]:
                v["bientot"] = "faute"
            elif v["roi"] > 0 and -v["preuve"] >= FAUTE_SE_BIENTOT and v.get("deux_moities_bon"):
                v["bientot"] = "bon"
            if v["bientot"]:
                v["seuil"] = seuil
    return out


def juger_signaux(x, fautes, traits, court):
    """🕵️⭐ Le chasseur de fautes appliqué à un pari, quelle que soit sa catégorie (maison, crible, duo, bonus) :
    - un signal prouvé PERDANT l'écarte (x["faute"], plus à jouer) ;
    - un signal prouvé GAGNANT le met en avant (x["bons"]).
    Les preuves du pari maison portent sur la victoire à domicile : pour un autre pari (extérieur, nul),
    il faut aussi que tout l'historique (tous types de paris) confirme le signal."""
    if not fautes:
        return x
    ok = lambda f, k: f.get(k) and (court == "1" or f.get("seul_historique") or (f.get("historique") or {}).get(
        "actif" if k == "actif" else "bon"))
    tr = list(dict.fromkeys(traits))
    tr += [k for k in fautes if "+" in k and all(t in tr for t in k.split("+"))]   # 🔗 signaux combinés présents
    f = [fautes[t]["nom"] for t in tr if fautes.get(t) and ok(fautes[t], "actif")]
    b = [fautes[t]["nom"] for t in tr if fautes.get(t) and ok(fautes[t], "bon")]
    if f:
        x["faute"] = list(dict.fromkeys(list(x.get("faute") or []) + f))
        x["prix_ok"] = False
        if "jouer" in x:
            x["jouer"] = False
    if b:
        x["bons"] = b
    return x


def traits_pari(m, court, cote, proba, atouts=None, hist=None):
    """Les signaux d'avant-match d'un pari (ceux que le chasseur de fautes vérifie sur le carnet)."""
    import autopsie
    tr = autopsie.traits_jambe({"court": court, "cote": cote, "proba": proba}, m)
    if court == "1":   # forme comparée et caractère : mesurés du point de vue de l'équipe qui reçoit
        fc = forme_comparee(hist, m["domicile"], m["exterieur"], m.get("debut"), m.get("espn")) if hist is not None else None
        tr += ([fc["trait"]] if fc else []) + _traits_caractere(m.get("espn"), m.get("debut"), m.get("caractere"))
    return tr + list(atouts or [])


def pari_maison(analyses, p_min=0.45, p_max=0.55, cote_mini=None, fautes=None, hist=None, pin=None):
    """🏠 Le pari maison : l'équipe à domicile donnée entre 45 et 55 %.
    Seule piste restée positive avant ET après le 24/11 (+5,6 % sur 221 paris) : en test fictif.
    Avec cote_mini : chaque pari dit si son prix suffit (prix_ok), les bons prix d'abord.
    Avec hist : la forme récente des deux équipes, pour information. Testée le 15/12 sur les 236 paris rejoués
    (archive ESPN de 20 000 matchs) : elle ne départage pas les paris (déjà comptée dans les cotes), donc pas de tri ;
    le chasseur de fautes la surveille quand même."""
    out = []
    for m in analyses:
        if m.get("deja_commence") or _sans_donnees(m):
            continue
        i = next((x for x in m["issues"] if x["court"] == "1"), None)
        if i and p_min <= i["proba"] <= p_max and i.get("cote"):
            x = {"match": m, "court": "1", "issue": i["issue"], "cote": i["cote"], "proba": i["proba"],
                 "bookmaker": i.get("bookmaker"), "edge": i["proba"] * i["cote"] - 1,
                 "prix_ok": cote_mini is None or i["cote"] >= cote_mini - 1e-9, "atouts": atouts_maison(m),
                 "forme": forme_comparee(hist, m["domicile"], m["exterieur"], m.get("debut"), m.get("espn"))}
            etude = []   # 🔍 à étudier (19/12) : signaux montrés avec leur passé, sans écarter le pari
            if fautes is not None:   # 🕵️ seules les fautes PROUVÉES par le chasseur de fautes écartent le pari
                import autopsie
                tr = autopsie.traits_jambe({"court": "1", "cote": i["cote"], "proba": i["proba"]}, m) \
                    + ([x["forme"]["trait"]] if x["forme"] else []) \
                    + _traits_caractere(m.get("espn"), m.get("debut"), m.get("caractere"))
                tr += list(x["atouts"] or [])
                juger_signaux(x, fautes, tr, "1")   # 🕵️ faute prouvée = écarté · ⭐ bon signal prouvé = en tête
                for t in dict.fromkeys(tr):
                    fa = fautes.get(t)
                    if fa and not fa.get("actif") and not fa.get("bon") and t in FAUTES_SURVEILLEES:
                        etude.append(_passe_signal(fa))
                try:   # 🔬 l'analyse avant de lâcher le pari : bookmakers d'accord, actu, caractère jugé par le bilan
                    import caractere
                    an = caractere.analyse_pari(m, "1", i["proba"], i["cote"])
                    x["analyse"] = an
                    if an["verdict"] != "jouer":
                        etude += [c for c in an["contre"] if c not in etude]
                except Exception:
                    pass
            if pin is not None:   # 📌 prix juste de Pinnacle (pour info)
                pp = ((m.get("probas_bk") or {}).get("pinnacle") or {}).get("1")
                if pp:
                    x["p_pinnacle"] = round(pp, 4)
                    x["cote_min_pin"] = round(1 / (pp * pin["facteur"]), 2)
                    x["prix_pin_ok"] = x["cote"] >= x["cote_min_pin"] - 1e-9
                # 🤝 Pinnacle + IA : un désaccord est à étudier (le carnet dira s'il faut l'écouter), pas une exclusion
                x["duo"] = accord_duo(m, "1", pas_contre=True)
                if x["duo"]["accord"] != "oui":
                    d = x["duo"]
                    txt = f"désaccord Pinnacle + IA : {d.get('pourquoi') or 'désaccord'}"
                    if d.get("ia") and fautes and fautes.get("doute_ia"):
                        txt += " — " + _passe_signal(fautes["doute_ia"], court=True)
                    etude.insert(0, txt)
            if etude:
                x["a_etudier"] = etude
            out.append(x)
    return sorted(out, key=lambda x: (not x["prix_ok"], -len(x.get("bons") or []), -len(x["atouts"]), -x["edge"],
                                      x["match"]["debut"]))


def _passe_signal(fa, court=False):
    """« match piège : par le passé 22 passés sur 37 (+9 %) »"""
    t = f'par le passé {fa["gagnes"]} passés sur {fa["n"]} ({fa["roi"] * 100:+.0f} %)'
    return t if court else f'{fa["nom"]} : {t}'


def atouts_maison(m):
    """🏰 forteresse : invaincue à domicile sur ses derniers matchs (sa « dignité » chez elle).
    ✈️ double atout : forteresse + l'adversaire n'a gagné aucun de ses derniers matchs à l'extérieur.
    🎯 bête noire : elle bat toujours cet adversaire (face-à-face récents, jamais perdu)."""
    st = m.get("stats") or {}
    out = {}
    fl = (st.get("domicile") or {}).get("forme_lieu") or []
    ie = (m.get("espn_infos") or {}).get("1") or {}
    if not fl and len(ie.get("forme_dom") or []) >= 3:
        fl = ie["forme_dom"]
    if len(fl) >= 4 and "D" not in fl:
        out["forteresse"] = f"invaincu à domicile sur ses {len(fl)} derniers matchs ({''.join(fl)})"
    fe = (st.get("exterieur") or {}).get("forme_lieu") or []
    if "forteresse" in out and len(fe) >= 4 and "V" not in fe:
        # ✈️ double atout : forteresse + adversaire qui ne gagne jamais en déplacement
        # (testé sur 6 saisons, sonde 4 : 56 % gagnés, +4,7 % sur 273 paris maison, mieux 5 saisons sur 6)
        out["voyageur"] = (f"double atout : {m['exterieur']} n'a gagné aucun de ses {len(fe)} derniers matchs "
                           f"à l'extérieur ({''.join(fe)})")
    fa = st.get("face") or {}
    if fa.get("n", 0) >= 3 and fa.get("v_ext", 0) == 0 and fa.get("v_dom", 0) >= fa["n"] - 1:
        out["bete_noire"] = (f"{m['exterieur']} est sa bête noire : {fa['v_dom']} victoire(s) et {fa.get('nuls', 0)} nul(s) "
                             f"sur les {fa['n']} derniers face-à-face")
    return out


def atouts_extra(m, court):
    """Atouts testés sur 6 saisons (sonde 5, 21/12/2026), suivis en simple information :
    🛣️ route forte : l'équipe qui se déplace est favorite (55-75 %) et invaincue sur ses derniers matchs à l'extérieur
       (600 matchs : 71,5 % gagnés, +5,3 %, mieux 4 saisons sur 6) ;
    ⚖️ face-à-face nul : match nul à 24-34 %, match équilibré et souvent nul dans les face-à-face récents
       (955 matchs : 31 % de nuls, +1,5 %, mieux 6 saisons sur 6) ;
    🛡️ équipe solide (27/12) : l'équipe jouée n'a perdu aucun de ses derniers matchs (au moins 4). Suivi pour voir
       s'il fait gagner (sur le carnet au 27/12 : 168 gagnés sur 285, −5,5 %, les bookmakers le voient déjà) ;
    🧳 outsider en voyage (27/12) : l'équipe qui se déplace est donnée à 35-50 %, cote 2 ou plus
       (carnet au 27/12 : 123 gagnés sur 266, +3,8 %, positif avant et après le 20/11 ; +14 % dans les bons championnats)."""
    st = m.get("stats") or {}
    pr = {i.get("court"): i.get("proba") for i in m.get("issues") or []}
    out = {}
    if court == "2" and 0.55 <= (pr.get("2") or 0) <= 0.75:
        fe = (st.get("exterieur") or {}).get("forme_lieu") or []
        if len(fe) >= 4 and "D" not in fe:
            out["route_forte"] = f"{m['exterieur']} invaincu à l'extérieur sur ses {len(fe)} derniers matchs ({''.join(fe)})"
    if court in ("1", "2"):   # 🛡️ équipe solide (27/12, demandé par l'utilisatrice) : invaincue sur ses derniers matchs
        moi = "domicile" if court == "1" else "exterieur"
        fo = (st.get(moi) or {}).get("forme") or []
        if len(fo) >= 4 and "D" not in fo:
            out["solide"] = f"{m[moi]} invaincu sur ses {len(fo)} derniers matchs ({''.join(fo)})"
    # 🔬 Sonde 7 (27/12, 6 saisons, 17 championnats) : seuls atouts « buts » positifs au moins 4 saisons sur 6
    sd, se = st.get("domicile") or {}, st.get("exterieur") or {}
    if court == "1" and 0.50 <= (pr.get("1") or 0) <= 0.80 and sd.get("buts_contre") is not None and sd["buts_contre"] <= 0.8:
        out["defense_fer"] = f"{m['domicile']} encaisse très peu ({sd['buts_contre']:.1f} but par match)"
    if court == "2" and 0.50 <= (pr.get("2") or 0) < 0.60 and se.get("buts_pour") is not None and se["buts_pour"] >= 2.0:
        out["attaque_route"] = f"{m['exterieur']} marque beaucoup ({se['buts_pour']:.1f} buts par match)"
    if court == "2" and 0.60 <= (pr.get("2") or 0) <= 0.80 and sd.get("buts_contre") is not None and sd["buts_contre"] >= 1.7:
        out["passoire"] = f"{m['domicile']} encaisse beaucoup ({sd['buts_contre']:.1f} buts par match)"
    if court == "2":   # 🧳 outsider en voyage (27/12) : seul atout positif avant ET après le 20/11 sur le carnet
        i2 = next((i for i in m.get("issues") or [] if i.get("court") == "2"), None)
        if i2 and 0.35 <= (i2.get("proba") or 0) < 0.50 and (i2.get("cote") or 0) >= 2.0:
            out["outsider_ext"] = f"{m['exterieur']} se déplace en outsider ({i2['proba'] * 100:.0f} % de chances, cote {i2['cote']:.2f})"
    if court == "N":
        p1, pn, p2 = pr.get("1"), pr.get("N"), pr.get("2")
        fa = st.get("face") or {}
        if p1 and pn and p2 and 0.24 <= pn <= 0.34 and abs(p1 - p2) <= 0.08 and fa.get("n", 0) >= 3 and fa.get("nuls", 0) >= 2:
            out["face_nul"] = f"match équilibré et {fa['nuls']} nuls sur les {fa['n']} derniers face-à-face"
    return out


def bons_prix(analyses, edge_min=0.03, edge_max=0.12, cote_max=6.0, nb_min=5):
    """💰 Les cotes d'un bookmaker français nettement au-dessus de la cote juste (consensus des bookmakers,
    Pinnacle en tête). Au-delà de +12 %, c'est presque toujours une cote pas à jour ou une erreur : écarté."""
    out = []
    for m in analyses:
        if m.get("deja_commence") or _sans_donnees(m) or m.get("nb_bookmakers", 0) < nb_min:
            continue
        for i in m["issues"]:
            if i.get("cote") and edge_min <= i["edge"] <= edge_max and i["cote"] <= cote_max:
                out.append({"match": m, "court": i["court"], "issue": i["issue"], "cote": i["cote"], "proba": i["proba"],
                            "bookmaker": i.get("bookmaker"), "edge": i["edge"], "cote_juste": 1 / i["proba"]})
    return sorted(out, key=lambda x: -x["edge"])


def bonus_conseils(analyses):
    """🎁 Où jouer un bonus de bienvenue :
    - freebet (la mise n'est pas rendue) : on garde en moyenne proba × (cote − 1) de sa valeur → viser une cote de 3 à 7 au juste prix ;
    - premier pari remboursé en freebet si perdu : un pari à cote 2,5 à 4 au juste prix."""
    opts = []
    for m in analyses:
        if m.get("deja_commence") or _sans_donnees(m) or m.get("nb_bookmakers", 0) < 5:
            continue
        for i in m["issues"]:
            if i.get("cote"):
                opts.append((m, i))

    def choisir(cmin, cmax, valeur):
        c = [(valeur(i), m, i) for m, i in opts if cmin <= i["cote"] <= cmax and -0.08 < i["edge"] <= 0.12]
        if not c:
            return None
        v, m, i = max(c, key=lambda x: x[0])
        return {"match": m, "issue": i["issue"], "court": i["court"], "cote": i["cote"], "bookmaker": i.get("bookmaker"),
                "proba": i["proba"], "valeur": v}
    freebet = choisir(3.0, 7.0, lambda i: i["proba"] * (i["cote"] - 1))
    # remboursé en freebet (valeur ~ 70 % de la mise) si perdu
    rembourse = choisir(2.5, 4.0, lambda i: i["proba"] * (i["cote"] - 1) - (1 - i["proba"]) * 0.30)
    return {"freebet": freebet, "rembourse": rembourse}


BONUS_BANDES = {"rembourse": (2.5, 4.0), "freebet": (3.0, 7.0)}


def _pin_issue(m, court):
    return ((m.get("probas_bk") or {}).get("pinnacle") or {}).get(court)


def bonus_options(analyses, n=2):
    """🎁 Les meilleurs paris pour chaque bonus, chances lues chez Pinnacle (le plus fiable) : {type: [(valeur, match, issue)]}."""
    out = {}
    for k, (cmin, cmax) in BONUS_BANDES.items():
        c = []
        for m in analyses:
            if m.get("deja_commence") or _sans_donnees(m) or m.get("nb_bookmakers", 0) < 5:
                continue
            for i in m["issues"]:
                p = _pin_issue(m, i["court"])
                if p and i.get("cote") and cmin <= i["cote"] <= cmax and -0.08 < p * i["cote"] - 1 <= 0.12:
                    v = p * (i["cote"] - 1) - ((1 - p) * 0.30 if k == "rembourse" else 0)
                    c.append((v, m, i))
        out[k] = sorted(c, key=lambda t: -t[0])[:n] if n else sorted(c, key=lambda t: -t[0])
    return out


def bonus_duo(analyses, fautes=None):
    """🎁🤝 Bonus de bienvenue avec le duo Pinnacle + IA (18/12) : chances de Pinnacle, et l'IA doit être d'accord
    sur la même issue (« jouer » ou « prudence »). Le pari d'accord le plus rentable passe en premier ;
    sans accord, on montre le meilleur pari selon Pinnacle en disant que l'IA n'a pas confirmé."""
    res = {}
    for k, opts in bonus_options(analyses, n=0).items():
        if not opts:
            res[k] = None
            continue
        avec = []
        for v, m, i in opts:
            x = {"prix_ok": True}
            if fautes:   # 🕵️⭐ 25/12 : une faute prouvée écarte l'option, un bon signal prouvé la fait passer devant
                juger_signaux(x, fautes, traits_pari(m, i["court"], i["cote"], i["proba"],
                                                     atouts_extra(m, i["court"])), i["court"])
            avec.append((v, m, i, accord_duo(m, i["court"], exiger_pin=False), x))
        ok = sorted((t for t in avec if t[3]["accord"] == "oui" and t[4]["prix_ok"]), key=lambda t: -len(t[4].get("bons") or []))
        propres = [t for t in avec if t[4]["prix_ok"]]
        v, m, i, d, x = (ok or propres or avec)[0]
        res[k] = {"match": m, "issue": i["issue"], "court": i["court"], "cote": i["cote"], "bookmaker": i.get("bookmaker"),
                  "proba": d["p_pinnacle"] or i["proba"], "valeur": v, "duo": d, "bonus_type": k,
                  "prix_ok": d["accord"] == "oui" and x["prix_ok"]}
        for c in ("faute", "bons"):
            if x.get(c):
                res[k][c] = x[c]
    return res
