"""🕵️ Le chasseur de fautes, ses contrôles (25/12/2026).

Le calcul des signaux (fautes prouvées, bons signaux, signaux combinés, « bientôt prouvé ») est dans
moteur.maison_fautes. Ce module ajoute :
1. ✅ le contrôle de ses propres choix : les paris écartés auraient-ils gagné ? Pour chaque raison d'écarter,
   le bilan réel des paris écartés est comparé à celui des paris joués. Une alerte de l'appli qui écarte surtout
   des gagnants (preuve solide) est levée toute seule. Les règles de l'utilisatrice (désaccord Pinnacle + IA,
   championnat en pause) ne sont jamais levées toutes seules : leur bilan est montré, elle décide.
2. 🔬 l'autopsie des pertes d'hier : pour chaque pari « à jouer » perdu la veille, les signaux qui étaient là
   et ce que le carnet en dit.
Tout est écrit dans data/chasseur.json pour le site et le résumé du matin.
"""
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
CATS = ("maison", "crible", "duo", "bonus")
LEVER_N, LEVER_SE = 40, 2.5   # même exigence que pour prouver une faute
# raisons qui viennent des règles de l'utilisatrice : jamais levées automatiquement
REGLES_UTILISATRICE = ("désaccord pinnacle + ia", "l'ia dit d'éviter", "l'ia voit une autre issue", "championnat en pause",
                       "pinnacle", "chances sous 60")


def cle_raison(txt):
    """« série noire (3 défaites sur 5) » → « série noire » ; « championnat en pause : 2 gagnés… » → « championnat en pause »."""
    t = re.sub(r"\(.*?\)", "", str(txt))
    t = t.split(" : ")[0].split(" — ")[0]
    return re.sub(r"\s+", " ", t).strip().lower()


def _dt(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _gain(p):
    return (p["cote"] - 1) if p["statut"] == "gagné" else -1.0


def _paris_regles(carnet):
    """Chaque pari simple réglé (maison, crible, duo, bonus) une seule fois par (match, issue), avec :
    joue = il était « à jouer » dans au moins une catégorie ; raisons = pourquoi il a été écarté ailleurs."""
    par = {}
    for p in carnet:
        if p.get("cat") not in CATS or len(p.get("jambes") or []) != 1 or p.get("statut") not in ("gagné", "perdu") \
                or not p.get("cote"):
            continue
        j = p["jambes"][0]
        k = (j.get("id") or (j.get("domicile"), (j.get("date") or "")[:10]), j.get("court"))
        x = par.setdefault(k, {"p": p, "joue": False, "raisons": set(), "date": j.get("date") or ""})
        ok = p.get("prix_ok")
        if ok is None and p["cat"] == "crible":   # le crible n'inscrit que ses paris « à jouer »
            ok = True
        if ok:
            x["joue"] = True
        elif ok is False:
            r = [cle_raison(f) for f in p.get("faute") or []]
            d = p.get("duo") or {}
            if d.get("accord") == "non":
                r.append(f"désaccord pinnacle + ia : {d.get('pourquoi') or 'désaccord'}".lower())
            elif d.get("accord") == "attente" and not r:
                r.append("l'ia n'avait pas encore lu le match")
            x["raisons"].update(r or ["sans raison notée"])
    return sorted(par.values(), key=lambda x: x["date"])


def _seg(xs):
    v = [_gain(x["p"]) for x in xs]
    n = len(v)
    moy = sum(v) / n if n else 0.0
    var = sum((a - moy) ** 2 for a in v) / (n - 1) if n > 1 else 1.0
    return {"n": n, "gagnes": sum(x["p"]["statut"] == "gagné" for x in xs), "roi": moy, "var": var}


def controle_ecartes(carnet):
    """✅ Les paris écartés auraient-ils gagné ? Bilan par raison, comparé aux paris joués."""
    ps = _paris_regles(carnet)
    joues = [x for x in ps if x["joue"]]
    ecartes = [x for x in ps if not x["joue"] and x["raisons"]]
    sj = _seg(joues)
    moitie = len(ps) // 2
    raisons = {}
    for r in sorted({r for x in ecartes for r in x["raisons"]}):
        a = [x for x in ecartes if r in x["raisons"]]
        sa = _seg(a)
        se = (sa["var"] / sa["n"] + sj["var"] / max(sj["n"], 1)) ** 0.5 if sa["n"] and sj["n"] else 0.0
        preuve = (sa["roi"] - sj["roi"]) / se if se else 0.0
        deux = all(_seg([x for x in h if x in a])["n"] and _seg([x for x in h if x in a])["roi"] > _seg([x for x in h if x["joue"]])["roi"]
                   for h in (ps[:moitie], ps[moitie:]))
        regle = any(r.startswith(u) for u in REGLES_UTILISATRICE)
        a_tort = sa["n"] >= LEVER_N and sa["roi"] > 0 and preuve >= LEVER_SE and deux
        raisons[r] = {"n": sa["n"], "gagnes": sa["gagnes"], "roi": round(sa["roi"], 3), "preuve": round(preuve, 1),
                      "deux_moities": deux, "regle_utilisatrice": regle,
                      "a_tort": a_tort,                         # écarte surtout des gagnants, preuve solide
                      "levee": a_tort and not regle,            # levée toute seule (alerte de l'appli seulement)
                      "a_surveiller": not a_tort and sa["n"] >= 5 and sa["roi"] > max(sj["roi"], 0)}
    se_ = _seg(ecartes)
    return {"malgre_ia": malgre_ia(carnet),
            "joues": {k: round(v, 3) if k == "roi" else v for k, v in sj.items() if k != "var"},
            "ecartes": {k: round(v, 3) if k == "roi" else v for k, v in se_.items() if k != "var"},
            "raisons": raisons}


MALGRE_N = 10   # ✋ 26/12 : à partir de 10 paris réglés, un bilan négatif remet l'ancienne règle


def malgre_ia(carnet):
    """✋ Règle du 26/12 : dans le Duo, un pari où l'IA dit « éviter » est joué quand même (Pinnacle seul décide).
    Bilan réel de TOUS les paris du Duo où l'IA disait « éviter » (avant et après le changement), un seul compte par
    (match, issue). La règle reste active tant que ce bilan n'est pas négatif sur au moins MALGRE_N paris."""
    vus, v = set(), []
    for p in carnet:
        d = p.get("duo") or {}
        if p.get("cat") != "duo" or d.get("ia") != "eviter" or p.get("statut") not in ("gagné", "perdu") \
                or len(p.get("jambes") or []) != 1 or not p.get("cote"):
            continue
        j = p["jambes"][0]
        k = (j.get("id") or (j.get("domicile"), (j.get("date") or "")[:10]), j.get("court"))
        if k in vus:
            continue
        vus.add(k)
        v.append(_gain(p))
    n = len(v)
    roi = sum(v) / n if n else 0.0
    return {"n": n, "gagnes": sum(g > 0 for g in v), "roi": round(roi, 3),
            "active": not (n >= MALGRE_N and roi < 0)}


def alertes_actives(alertes_rouges, controle):
    """Les alertes rouges de l'appli, sans celles que le contrôle a levées (elles écartaient surtout des gagnants)."""
    lev = {r for r, v in (controle or {}).get("raisons", {}).items() if v.get("levee")}
    return {k: v for k, v in alertes_rouges.items() if cle_raison(v) not in lev}


def _noms_signaux():
    import moteur
    return {**moteur.FAUTES_SURVEILLEES, **moteur.SIGNAUX_ATOUTS}


def autopsie_hier(carnet, maintenant, fautes=None):
    """🔬 Chaque pari « à jouer » perdu hier (heure de Paris) : les signaux présents et ce que le carnet en dit."""
    hier = (maintenant.astimezone(PARIS) - timedelta(days=1)).date()
    noms = _noms_signaux()
    fautes = fautes or {}
    vus, out = set(), []
    for p in carnet:
        if p.get("cat") not in ("maison", "crible", "duo") or len(p.get("jambes") or []) != 1 or p.get("statut") != "perdu":
            continue
        ok = p.get("prix_ok")
        if not (ok or (ok is None and p["cat"] == "crible")):
            continue
        j = p["jambes"][0]
        if _dt(j["date"]).astimezone(PARIS).date() != hier:
            continue
        k = (j.get("id"), j.get("court"))
        if k in vus:
            continue
        vus.add(k)
        tr = list(dict.fromkeys(list(j.get("traits") or []) + list(j.get("atouts") or [])))
        sig = []
        for t in tr:
            if t not in noms:
                continue
            f = fautes.get(t) or {}
            etat = ("faute prouvée" if f.get("actif") else "bon signal prouvé" if f.get("bon")
                    else f"bientôt {'faute' if f['bientot'] == 'faute' else 'bon'}" if f.get("bientot")
                    else "en observation" if f else "pas encore mesuré")
            sig.append({"signal": t, "nom": noms[t], "etat": etat,
                        "bilan": (f"{f['gagnes']} sur {f['n']} ({f['roi'] * 100:+.0f} %)" if f else None)})
        perdants = [s for s in sig if (fautes.get(s["signal"]) or {}).get("roi", 0) < 0]
        d = p.get("duo") or {}
        if perdants:
            lecon = "signal qui fait déjà perdre sur le carnet : " + ", ".join(f'{s["nom"]} ({s["bilan"]})' for s in perdants)
        elif d.get("confiance") == "pinnacle_seul":
            lecon = "aucun signal perdant connu ; l'IA n'avait pas lu ce match (Pinnacle seul)"
        else:
            lecon = "aucun signal perdant connu : sans doute le hasard du match"
        out.append({"cat": p["cat"], "match": f'{j["domicile"]} – {j["exterieur"]}', "pari": j.get("pari"),
                    "score": j.get("score"), "cote": p["cote"], "signaux": sig, "lecon": lecon})
    return {"jour": hier.isoformat(), "pertes": out}


def resume(fautes):
    """Les signaux du jour, triés pour le site et le résumé du matin."""
    f = fautes or {}
    tri = lambda L: sorted(L, key=lambda v: -abs(v["preuve"]))
    return {"ecartes": tri([dict(v, cle=k) for k, v in f.items() if v.get("actif")]),
            "bons": tri([dict(v, cle=k) for k, v in f.items() if v.get("bon")]),
            "bientot_faute": tri([dict(v, cle=k) for k, v in f.items() if v.get("bientot") == "faute"]),
            "bientot_bon": tri([dict(v, cle=k) for k, v in f.items() if v.get("bientot") == "bon"])}


def ecrire(chemin, carnet, maintenant, fautes, controle):
    """data/chasseur.json : tout ce que le chasseur a trouvé ce matin."""
    data = {"quand": maintenant.isoformat(timespec="minutes"), "signaux": resume(fautes), "controle": controle,
            "autopsie_hier": autopsie_hier(carnet, maintenant, fautes)}
    for k in ("ecartes", "bons", "bientot_faute", "bientot_bon"):
        for v in data["signaux"][k]:
            v.pop("historique", None)
    chemin.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data
