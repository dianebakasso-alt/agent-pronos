"""🎲 Le simulateur : chaque match joué 10 000 fois avant le verdict.

Pour chaque match, l'expert rejoue la rencontre minute par minute, 10 000 fois, avec :
  - les buts attendus de chaque équipe (d'après les bookmakers, puis corrigés par les vraies stats :
    buts et surtout TIRS CADRÉS marqués / concédés sur les 8 derniers matchs) ;
  - les cartons rouges (fréquence du championnat et de chaque équipe : une équipe à 10 marque moins,
    l'adversaire marque plus) ;
  - les penalties (environ 1 match sur 4, 3 sur 4 marqués) ;
  - le « jour sans » : chaque équipe peut être bien en dessous (ou au-dessus) de son niveau ce jour-là.

Honnêtement : les bookmakers comptent déjà les rouges, penalties et jours sans « en moyenne ».
Pour ne pas compter deux fois la même chose, l'expert simule chaque match deux fois avec le même
hasard : une fois avec les chiffres moyens (marché), une fois avec ce qu'il sait EN PLUS
(tirs cadrés, équipes souvent à 10…). Seule la différence entre les deux corrige la probabilité.
Le poids de cette correction est appris chaque jour sur les résultats réels (regles.py).

Ce que le simulateur donne en plus : POURQUOI un pari peut tomber (sur 100 défaites simulées
du favori, combien viennent d'un rouge, d'un penalty, d'un jour sans).
"""
import math
import random

from moteur import buts_attendus

N_SIMS = 10000
PEN_PAR_MATCH = 0.27      # penalties sifflés par match (moyenne des grands championnats)
PEN_REUSSITE = 0.77
ROUGE_DEFAUT = 0.17       # cartons rouges par match quand le championnat n'a pas la donnée
FORME_K = 10.0            # « jour sans » : forme du jour tirée au hasard, écart-type ≈ 32 %
ROUGE_EFFET = (0.68, 1.25)  # à 10 : buts de l'équipe réduite ×0,68, adversaire ×1,25 (pour le temps restant)
N_FORME = 8               # derniers matchs regardés pour chaque équipe
PRIOR = 4.0               # lissage : 4 matchs « moyens » ajoutés (évite de croire 2 bons matchs)


def _poisson(rng, lam):
    if lam <= 0:
        return 0
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= l:
            return k
        k += 1


def profil_ligue(details):
    """Moyennes du championnat : buts, tirs cadrés et rouges par match."""
    if not details:
        return None
    n = len(details)
    bd = sum(d["bd"] for d in details) / n
    be = sum(d["be"] for d in details) / n
    tirs = [d for d in details if d.get("td") is not None and d.get("te") is not None]
    rouges = [d for d in details if d.get("rd") is not None and d.get("re") is not None]
    return {
        "n": n, "bd": bd, "be": be, "buts": (bd + be) / 2,
        "tirs": (sum(d["td"] + d["te"] for d in tirs) / (2 * len(tirs))) if len(tirs) >= 30 else None,
        "rouges": (sum(d["rd"] + d["re"] for d in rouges) / len(rouges)) if len(rouges) >= 30 else ROUGE_DEFAUT,
    }


def profil_equipe(details, equipe, ligue, avant=None):
    """Attaque / défense de l'équipe par rapport à la moyenne (1 = moyenne), et ses rouges par match."""
    ms = [d for d in details if equipe in (d["dom"], d["ext"]) and (avant is None or d["date"] < avant)][-N_FORME:]
    if len(ms) < 3:
        return None
    bp = bc = tp = tc = rg = 0.0
    nt = nr = 0
    for d in ms:
        dom = d["dom"] == equipe
        bp += d["bd"] if dom else d["be"]
        bc += d["be"] if dom else d["bd"]
        if d.get("td") is not None and d.get("te") is not None:
            tp += d["td"] if dom else d["te"]
            tc += d["te"] if dom else d["td"]
            nt += 1
        if d.get("rd") is not None:
            rg += d["rd"] if dom else d["re"]
            nr += 1
    n, mb = len(ms), ligue["buts"]
    att_b = (bp + PRIOR * mb) / ((n + PRIOR) * mb)
    def_b = (bc + PRIOR * mb) / ((n + PRIOR) * mb)
    if nt >= 3 and ligue.get("tirs"):
        mt = ligue["tirs"]
        att_t = (tp + PRIOR * mt) / ((nt + PRIOR) * mt)
        def_t = (tc + PRIOR * mt) / ((nt + PRIOR) * mt)
        # les tirs cadrés disent mieux qui domine que les buts (moins de chance dedans) : 60 / 40
        att, de = 0.4 * att_b + 0.6 * att_t, 0.4 * def_b + 0.6 * def_t
    else:
        att, de = att_b, def_b
    moy_r = ligue["rouges"] / 2
    rouges = (rg + PRIOR * moy_r) / (nr + PRIOR) if nr else moy_r
    return {"att": att, "def": de, "rouges": rouges, "n": n,
            "tirs_pour": round(tp / nt, 1) if nt else None, "tirs_contre": round(tc / nt, 1) if nt else None}


def _jouer(rng, lh, la, r_dom, r_ext, n):
    """n matchs simulés. Renvoie les compteurs utiles."""
    c = {"1": 0, "N": 0, "2": 0, "plus25": 0, "btts": 0, "plus15": 0, "plus35": 0}
    # pourquoi le résultat tourne : chaque issue perdue, avec ce qui s'est passé
    causes = {k: {"rouge": 0, "penalty": 0, "jour_sans": 0, "perdu": 0} for k in ("1", "N", "2")}
    pen_part = PEN_PAR_MATCH * PEN_REUSSITE
    tot = lh + la
    pd = lh / tot if tot > 0 else 0.5
    # les penalties font partie des buts attendus : on les retire du jeu et on les rejoue à part
    lh0, la0 = max(0.05, lh - pen_part * pd), max(0.05, la - pen_part * (1 - pd))
    for _ in range(n):
        fd, fe = rng.gammavariate(FORME_K, 1 / FORME_K), rng.gammavariate(FORME_K, 1 / FORME_K)
        # cartons rouges : minute du premier rouge de chaque équipe (s'il y en a)
        md = rng.uniform(1, 90) if rng.random() < 1 - math.exp(-r_dom) else None
        me = rng.uniform(1, 90) if rng.random() < 1 - math.exp(-r_ext) else None
        bornes = sorted({0.0, 90.0, *(x for x in (md, me) if x is not None)})
        gd = ge = 0
        for a, b in zip(bornes, bornes[1:]):
            mid = (a + b) / 2
            kd = ke = 1.0
            if md is not None and mid > md:
                kd *= ROUGE_EFFET[0]; ke *= ROUGE_EFFET[1]
            if me is not None and mid > me:
                ke *= ROUGE_EFFET[0]; kd *= ROUGE_EFFET[1]
            f = (b - a) / 90
            gd += _poisson(rng, lh0 * fd * kd * f)
            ge += _poisson(rng, la0 * fe * ke * f)
        pen_d = pen_e = 0
        for _p in range(_poisson(rng, PEN_PAR_MATCH)):
            if rng.random() < PEN_REUSSITE:
                if rng.random() < pd:
                    pen_d += 1
                else:
                    pen_e += 1
        gd += pen_d
        ge += pen_e
        res = "1" if gd > ge else "2" if ge > gd else "N"
        c[res] += 1
        t = gd + ge
        c["plus15"] += t >= 2
        c["plus25"] += t >= 3
        c["plus35"] += t >= 4
        c["btts"] += gd >= 1 and ge >= 1
        for k in ("1", "2"):
            if res != k:
                x = causes[k]
                x["perdu"] += 1
                moi_rouge = md if k == "1" else me
                x["rouge"] += moi_rouge is not None
                x["penalty"] += (pen_e if k == "1" else pen_d) > 0
                x["jour_sans"] += (fd if k == "1" else fe) < 0.75
    return c, causes


def simuler(m, details, n=N_SIMS):
    """Simule un match analysé. Renvoie None si pas de quoi simuler.
    d1 = ce que les stats changent aux probabilités (poids 100 %) : le poids réel est appris (regles.py)."""
    pr = {i["court"]: i.get("proba_marche", i["proba"]) for i in m["issues"]}
    if not {"1", "N", "2"} <= set(pr):
        return None
    lh_m, la_m = buts_attendus(pr["1"], pr["2"])
    ligue = profil_ligue(details) if details else None
    noms = (m.get("stats") or {}).get("noms") or [None, None]
    pd = profil_equipe(details, noms[0], ligue) if ligue and noms[0] else None
    pe = profil_equipe(details, noms[1], ligue) if ligue and noms[1] else None
    r_moy = (ligue or {}).get("rouges", ROUGE_DEFAUT) / 2
    if pd and pe:
        # les stats seules : moyenne du championnat × attaque de l'un × défense de l'autre
        lh_s = ligue["bd"] * pd["att"] * pe["def"]
        la_s = ligue["be"] * pe["att"] * pd["def"]
        r_d, r_e = pd["rouges"], pe["rouges"]
    else:
        lh_s, la_s, r_d, r_e = lh_m, la_m, r_moy, r_moy
    graine = int.from_bytes(str(m["id"]).encode()[:8].ljust(8, b"0"), "little")
    ca, causes = _jouer(random.Random(graine), lh_m, la_m, r_moy, r_moy, n)
    cb, causes_b = _jouer(random.Random(graine), lh_s, la_s, r_d, r_e, n)
    pa = {k: v / n for k, v in ca.items()}
    pb = {k: v / n for k, v in cb.items()}
    d1 = {k: round(pb[k] - pa[k], 4) for k in pa}
    pourquoi = {}
    for k, x in causes_b.items():
        if k in ("1", "2") and x["perdu"]:
            pourquoi[k] = {"rouge": round(x["rouge"] / x["perdu"], 3), "penalty": round(x["penalty"] / x["perdu"], 3),
                           "jour_sans": round(x["jour_sans"] / x["perdu"], 3)}
    return {"n": n, "d1": d1, "p_brut": {k: round(v, 4) for k, v in pb.items()},
            "buts": [round(lh_s, 2), round(la_s, 2)], "buts_marche": [round(lh_m, 2), round(la_m, 2)],
            "stats": bool(pd and pe), "pourquoi": pourquoi,
            "tirs": {"dom": [pd["tirs_pour"], pd["tirs_contre"]] if pd else None,
                     "ext": [pe["tirs_pour"], pe["tirs_contre"]] if pe else None}}
