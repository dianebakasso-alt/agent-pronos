"""🔎 Le crible Betclic, branché sur la mémoire (15/12/2026).

Pour chaque match du jour, chaque pari (1, N, 2) est jugé avec trois choses à la fois :
1. 📚 la mémoire : sur le carnet (tous les paris simples déjà réglés), combien de fois ce genre de pari
   est vraiment passé (même type, même niveau de chances) et ce que donne ce championnat ;
2. 🏦 les bookmakers : la probabilité de départ est le consensus pondéré des bookmakers ;
3. 💶 la cote Betclic : chance corrigée par la mémoire × cote Betclic ≥ 1 = rentable.
Les mêmes alertes rouges que le pari maison (série noire, joueur clé absent…), les règles apprises
(championnats ou types interdits) et l'avis « à éviter » de l'IA écartent le pari : pas d'incohérence
entre le crible et le reste de l'appli.
"""

SEUIL_SUR = 0.40          # en dessous : coup risqué, rangé à part
RETOUR_MIN = 1.00         # chance corrigée × cote Betclic
PRESQUE = 0.97
TYPES = ("1", "N", "2")
NOM_TYPE = {"1": "victoire à domicile", "N": "match nul", "2": "victoire à l'extérieur"}


def _tranche(p):
    for b in (0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85):
        if p < b:
            return b
    return 1.0


def _lib_tranche(b):
    bornes = {0.25: (0, 25), 0.35: (25, 35), 0.45: (35, 45), 0.55: (45, 55), 0.65: (55, 65), 0.75: (65, 75),
              0.85: (75, 85), 1.0: (85, 100)}[b]
    return f"{bornes[0]}–{bornes[1]} %"


def memoire(carnet):
    """Les leçons du carnet : paris simples réglés (un pari compté une fois)."""
    vus = {}
    for p in carnet:
        if p.get("statut") not in ("gagné", "perdu") or len(p.get("jambes") or []) != 1:
            continue
        j = p["jambes"][0]
        if j.get("court") not in TYPES or not j.get("proba") or not j.get("cote"):
            continue
        vus[(j.get("id"), j["court"])] = (j, p["statut"] == "gagné")
    par_type, par_champ = {}, {}
    for j, ok in vus.values():
        pa = j.get("p_marche") or j["proba"]
        for d, k in ((par_type, (j["court"], _tranche(pa))), (par_champ, j.get("championnat") or "?")):
            s = d.setdefault(k, {"n": 0, "gagnes": 0, "annonce": 0.0, "gain": 0.0})
            s["n"] += 1
            s["gagnes"] += ok
            s["annonce"] += pa
            s["gain"] += (j["cote"] - 1) if ok else -1
    for d in (par_type, par_champ):
        for s in d.values():
            s["reel"] = s["gagnes"] / s["n"]
            s["annonce"] /= s["n"]
            s["roi"] = s["gain"] / s["n"]
    return {"type": par_type, "champ": par_champ, "n": len(vus)}


def estimer(mem, m, i):
    """Chance corrigée par la mémoire (écarts réels contre annoncés, prudemment : plus il y a de paris, plus on y croit)."""
    base = i.get("proba_marche") or i["proba"]
    st = mem["type"].get((i["court"], _tranche(base)))
    sc = mem["champ"].get(m.get("champ_nom") or m.get("championnat") or "?")
    p = base
    if st and st["n"] >= 20:
        p += (st["reel"] - st["annonce"]) * st["n"] / (st["n"] + 60)
    if sc and sc["n"] >= 15 and base >= SEUIL_SUR:   # le carnet joue surtout des favoris : pas d'effet sur un outsider
        p += (sc["reel"] - sc["annonce"]) * sc["n"] / (sc["n"] + 80)
    return min(0.95, max(0.02, p)), st, sc


def calculer(analyses, mem, alertes_rouges, fautes=None, maison=None):
    """Tous les paris Betclic du jour, jugés par la mémoire. Renvoie une liste triée (les meilleurs d'abord)."""
    import autopsie
    import regles
    import moteur
    maison_ids = {(x["match"]["id"], x.get("court", "1")): x for x in (maison or [])}
    out = []
    for m in analyses:
        if m.get("deja_commence"):
            continue
        bc = (m.get("cotes_bk") or {}).get("betclic_fr") or {}
        for i in m.get("issues") or []:
            c = bc.get(i["court"])
            if not c or not i.get("proba"):
                continue
            p, st, sc = estimer(mem, m, i)
            traits = autopsie.traits_jambe({"court": i["court"], "cote": c, "proba": i["proba"]}, m)
            al = [alertes_rouges[t] for t in traits if t in alertes_rouges]
            # 🕵️⭐ chasseur de fautes (25/12, toutes issues) : faute prouvée = écarté · bon signal prouvé = en tête
            sig = moteur.juger_signaux({}, fautes, [t for t in moteur.traits_pari(m, i["court"], c, i["proba"],
                                                                                    moteur.atouts_extra(m, i["court"]))
                                                    if t not in alertes_rouges], i["court"])
            al += [f"faute connue ({f})" for f in sig.get("faute") or []]
            r = regles.interdit(m, i["court"])
            if r:
                al.append(r)
            if (m.get("avis") or {}).get("avis") == "eviter":
                al.append("l'IA dit d'éviter ce match")
            if sc and sc["n"] >= 25 and sc["roi"] <= -0.12:
                al.append(f"championnat perdant dans la mémoire ({sc['roi'] * 100:+.0f} % sur {sc['n']} paris)")
            an = None
            if i["court"] in ("1", "2"):   # 🔬 même analyse que le pari maison avant de dire « à jouer »
                try:
                    import caractere
                    an = caractere.analyse_pari(m, i["court"], i["proba"], c)
                    if an["verdict"] != "jouer":
                        al += [x for x in an["contre"] if x not in al]
                except Exception:
                    an = None
            retour = p * c
            # 🤝 duo Pinnacle + IA (18/12) : à jouer seulement si Pinnacle donne cette issue gagnante (≥ 50 %)
            # et que l'IA est d'accord ; la cote n'est plus un critère (le retour reste affiché pour info)
            duo = moteur.accord_duo(m, i["court"], pas_contre=True)
            # ce qui est rentable (mémoire du carnet) ET Pinnacle + IA pas contre
            jouer = retour >= RETOUR_MIN and not al and p >= SEUIL_SUR and duo["accord"] == "oui"
            mx = maison_ids.get((m["id"], i["court"]))
            if mx is not None:   # 🏠 même règle que le pari maison (cote minimum + fautes) : jamais deux avis contraires
                # 🏠 le pari maison garde son verdict (19/12) : les alertes du crible sont « à étudier », pas une exclusion
                jouer = bool(mx.get("prix_ok", True))
                if al:
                    mx["a_etudier"] = list(dict.fromkeys((mx.get("a_etudier") or []) + al))
                if not jouer:
                    al = list(mx.get("faute") or []) or al
            out.append({"match": m, "court": i["court"], "issue": i["issue"], "cote": c, "bookmaker": "Betclic",
                        "proba": p, "proba_bk": i.get("proba_marche") or i["proba"], "retour": retour,
                        "alertes": al, "risque": p < SEUIL_SUR,
                        "jouer": jouer, "maison": mx is not None, "analyse": an, "duo": duo,
                        "bons": sig.get("bons") or [],
                        "mem_type": st and st["n"] >= 20 and {"n": st["n"], "reel": st["reel"], "roi": st["roi"],
                                            "lib": f'{NOM_TYPE[i["court"]]} annoncée {_lib_tranche(_tranche(i.get("proba_marche") or i["proba"]))}'},
                        "mem_champ": sc and sc["n"] >= 15 and p >= SEUIL_SUR and {"n": sc["n"], "reel": sc["reel"], "roi": sc["roi"],
                                             "lib": m.get("champ_nom") or m.get("championnat")}})
    out.sort(key=lambda x: (not x["jouer"], x["risque"], -len(x["bons"]), -x["retour"]))
    return out


def a_jouer(crible):
    """Un seul pari par match : le meilleur pari « à jouer » (le plus sûr d'abord)."""
    vus, res = set(), []
    for x in sorted((x for x in crible if x["jouer"]), key=lambda x: (-len(x.get("bons") or []), -x["proba"])):
        if x["match"]["id"] not in vus:
            vus.add(x["match"]["id"])
            res.append(x)
    return res
