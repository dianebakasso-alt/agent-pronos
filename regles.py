"""📏 Les leçons deviennent des RÈGLES OBLIGATOIRES (recalculées à chaque passage, sur tout le carnet).

Avant : les leçons des matchs ratés étaient seulement données à l'IA comme conseils.
Maintenant, chaque matin, l'expert relit tous ses paris réglés et en tire des règles qu'il APPLIQUE :

1. Interdictions : un type de pari, un championnat, ou un type de pari dans un championnat,
   qui passe nettement moins souvent que prévu (au moins 20 paris, 8 points sous l'annoncé,
   et un écart trop grand pour être de la malchance) n'entre plus dans AUCUN ticket.
   Dès que les résultats redeviennent normaux, la règle tombe toute seule.
2. Corrections : un segment un peu trop optimiste (3 à 8 points sous l'annoncé) voit ses
   probabilités baissées d'autant avant de construire les tickets.
3. Simulation : le poids donné au simulateur (tirs cadrés, rouges, penalties, jour sans) est
   choisi chaque jour sur les vrais résultats : s'il aide, il pèse plus ; s'il trompe, il pèse 0.
4. Favori contredit : si la simulation voit l'équipe choisie nettement plus faible que la cote
   (« favori surcoté », la 1re cause des tickets perdus), le match est écarté des tickets.
   Ce seuil est vérifié chaque jour : s'il écarte des paris qui gagnent, il est assoupli.
5. Rentabilité : un ticket n'est conseillé que si chance × cote ≥ 1 avec les probabilités corrigées
   (sinon on perd de l'argent en moyenne, même en gagnant souvent).
"""
import math

N_MIN = 20          # paris réglés dans un segment avant de juger
ECART_INTERDIT = 0.08
ECART_CORRIGE = 0.03
Z_MIN = 1.6         # l'écart doit être plus grand que ce que la malchance explique (≈ 95 % unilatéral)
PRIOR = 10.0        # lissage des corrections
POIDS_SIM_DEFAUT = 0.25
POIDS_SIM_GRILLE = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
N_MIN_POIDS = 80    # paris simulés réglés avant d'apprendre le poids
SEUIL_CONTRE = 0.06  # la simulation voit l'équipe choisie au moins 6 points sous la cote → écartée

NOMS_TYPES = {"1": "Victoire à domicile", "2": "Victoire à l'extérieur", "N": "Match nul",
              "1N": "Double chance domicile (nul ou victoire)", "N2": "Double chance extérieur (nul ou victoire)",
              "plus25": "Plus de 2,5 buts", "moins25": "Moins de 2,5 buts", "btts": "Les 2 équipes marquent",
              "pas_btts": "Les 2 ne marquent pas toutes les deux", "plus15": "Plus de 1,5 but", "moins35": "Moins de 3,5 buts"}

ETAT = {"interdits": {}, "corrections": {}, "poids_sim": POIDS_SIM_DEFAUT, "seuil_contre": SEUIL_CONTRE,
        "lecons": [], "ecartes": []}


def type_jambe(j):
    return j.get("marche") or j.get("court")


def _jambes_reglees(carnet):
    """Chaque pari une seule fois (un même pari peut être dans plusieurs tickets)."""
    vus = {}
    for p in carnet:
        for j in p["jambes"]:
            t = type_jambe(j)
            if t and j.get("ok") in (True, False) and j.get("proba"):
                vus[(j["id"], t)] = j
    # on juge par rapport à la probabilité du marché (avant corrections) : sinon une correction
    # qui marche se supprimerait elle-même le lendemain
    return [dict(j, proba=j.get("p_marche") or j["proba"]) for j in vus.values()]


def _segments(j):
    t, ch = type_jambe(j), j.get("championnat") or "?"
    return [("type", t), ("champ", ch), ("type_champ", f"{t}|{ch}")]


def _libelle(genre, cle):
    if genre == "type":
        return NOMS_TYPES.get(cle, cle)
    if genre == "champ":
        return f"tous les paris en {cle}"
    t, ch = cle.split("|", 1)
    return f"{NOMS_TYPES.get(t, t)} en {ch}"


def _brier(js, w):
    s = 0.0
    for j in js:
        p = min(0.99, max(0.01, j["p_marche"] + w * j["sim_d1"]))
        s += (p - (1.0 if j["ok"] else 0.0)) ** 2
    return s / len(js)


def apprendre(carnet):
    """Recalcule toutes les règles à partir du carnet. Renvoie l'état (aussi gardé dans ETAT)."""
    js = _jambes_reglees(carnet)
    g = {}
    for j in js:
        for seg in _segments(j):
            s = g.setdefault(seg, [0, 0, 0.0, 0.0])
            s[0] += 1
            s[1] += 1 if j["ok"] else 0
            s[2] += j["proba"]
            s[3] += j["proba"] * (1 - j["proba"])
    interdits, corrections, lecons = {}, {}, []
    for (genre, cle), (n, ok, sp, var) in sorted(g.items(), key=lambda x: -x[1][0]):
        if n < N_MIN:
            continue
        reel, annonce = ok / n, sp / n
        ecart = annonce - reel
        z = (sp - ok) / math.sqrt(var) if var > 0 else 0
        info = {"n": n, "reel": round(reel, 3), "annonce": round(annonce, 3), "z": round(z, 2)}
        if ecart >= ECART_INTERDIT and z >= Z_MIN:
            interdits[f"{genre}:{cle}"] = info
            lecons.append(f"⛔ Interdit dans les tickets : {_libelle(genre, cle)} "
                          f"(passé {reel:.0%} du temps pour {annonce:.0%} annoncé, sur {n} paris).")
        elif ecart >= ECART_CORRIGE and z >= 1.0:
            f = round((ok + PRIOR * annonce) / (sp + PRIOR * annonce), 3)
            corrections[f"{genre}:{cle}"] = dict(info, facteur=f)
            lecons.append(f"🔧 Corrigé : {_libelle(genre, cle)} annoncé trop haut "
                          f"({reel:.0%} réels pour {annonce:.0%}), probabilités baissées de {(1 - f) * 100:.0f} %.")

    # le simulateur : quel poids lui donner ? celui qui aurait le mieux prédit les paris déjà joués
    sims = [j for j in js if j.get("sim_d1") is not None and j.get("p_marche") is not None]
    poids, seuil = POIDS_SIM_DEFAUT, SEUIL_CONTRE
    if len(sims) >= N_MIN_POIDS:
        poids = min(POIDS_SIM_GRILLE, key=lambda w: (_brier(sims, w), w))
        lecons.append(f"🎲 Simulateur : poids {poids:.0%} (le plus juste sur {len(sims)} paris simulés déjà réglés).")
        # règle « favori contredit » : les paris que la simulation aurait écartés ratent-ils vraiment plus ?
        contre = [j for j in sims if j["sim_d1"] * max(poids, 0.25) <= -SEUIL_CONTRE]
        if len(contre) >= 25:
            reel = sum(1 for j in contre if j["ok"]) / len(contre)
            annonce = sum(j["proba"] for j in contre) / len(contre)
            if reel >= annonce:   # elle a écarté des paris qui gagnaient : on assouplit
                seuil = SEUIL_CONTRE * 2
                lecons.append(f"🎲 Les favoris contredits par la simulation ont gagné normalement ({reel:.0%} pour "
                              f"{annonce:.0%}) : règle assouplie.")
            else:
                lecons.append(f"🎲 Les favoris contredits par la simulation ratent bien plus ({reel:.0%} pour "
                              f"{annonce:.0%}, {len(contre)} paris) : règle gardée.")
    else:
        lecons.append(f"🎲 Simulateur : poids de départ {poids:.0%} ({len(sims)} paris simulés réglés, "
                      f"il en faut {N_MIN_POIDS} pour qu'il s'ajuste tout seul).")
    ETAT.update(interdits=interdits, corrections=corrections, poids_sim=poids, seuil_contre=seuil, lecons=lecons,
                n_paris=len(js), ecartes=[])
    return ETAT


def _cles(m, t):
    ch = m.get("champ_nom") or "?"
    return [f"type:{t}", f"champ:{ch}", f"type_champ:{t}|{ch}"]


def interdit(m, t):
    """Ce pari (type t : '1', 'N', '2', 'plus25', 'btts'…) est-il interdit dans les tickets ? Renvoie la raison ou None."""
    raison = None
    for k in _cles(m, t):
        if k in ETAT["interdits"]:
            x = ETAT["interdits"][k]
            raison = f"règle apprise : passe {x['reel']:.0%} pour {x['annonce']:.0%} annoncé ({x['n']} paris)"
            break
    s = m.get("sim")
    if not raison and s and t in ("1", "N", "2"):
        d = max(ETAT["poids_sim"], 0.25) * (s.get("d1") or {}).get(t, 0)
        if d <= -ETAT["seuil_contre"]:
            raison = f"la simulation le voit {abs(d) * 100:.0f} points sous la cote (favori surcoté)"
    if raison:
        nom = f"{m.get('domicile')} - {m.get('exterieur')} : {NOMS_TYPES.get(t, t)}"
        if not any(e["pari"] == nom for e in ETAT["ecartes"]):
            ETAT["ecartes"].append({"pari": nom, "raison": raison})
    return raison


def facteur(m, t):
    f = 1.0
    for k in _cles(m, t):
        c = ETAT["corrections"].get(k)
        if c:
            f = min(f, c["facteur"])
    return f


def appliquer(analyses):
    """Corrige les probabilités de chaque match (simulation + corrections apprises), avant les tickets.
    La probabilité du marché reste gardée dans « proba_marche »."""
    w = ETAT["poids_sim"]
    for m in analyses:
        s = m.get("sim") or {}
        d1 = s.get("d1") or {}
        for i in m.get("issues", []):
            pm = i.setdefault("proba_marche", i["proba"])
            p = (pm + w * d1.get(i["court"], 0)) * facteur(m, i["court"])
            i["proba"] = min(0.97, max(0.02, p))
            i["edge"] = i["proba"] * i["cote"] - 1
            i["cote_juste"] = 1 / i["proba"]
        b = m.get("buts")
        if b and d1:
            for k in ("plus15", "plus25", "plus35", "btts"):
                if k in b:
                    b.setdefault(k + "_marche", b[k])
                    b[k] = min(0.97, max(0.03, b[k + "_marche"] + w * d1.get(k, 0)))
        if m.get("issues"):
            m["favori"] = max(m["issues"], key=lambda i: i["proba"])


def rentabilite(combos, retour_min=1.0):
    """Un ticket n'est conseillé que s'il rapporte en moyenne (chance corrigée × cote ≥ retour_min)."""
    for c in combos:
        if not c.get("proba") or not c.get("cote") or c.get("estime"):
            continue
        r = c["proba"] * c["cote"]
        c["retour"] = round(r, 3)
        if r < retour_min and c.get("conseille"):
            c["conseille"] = False
            c["desc"] = (f"💸 Pas rentable : rend environ {r:.2f} € pour 1 € misé en moyenne. ".replace(".", ",", 1)
                         + c.get("desc", ""))
    return combos


def resume():
    return {k: ETAT[k] for k in ("interdits", "corrections", "poids_sim", "seuil_contre", "lecons", "ecartes", "n_paris")
            if k in ETAT}
