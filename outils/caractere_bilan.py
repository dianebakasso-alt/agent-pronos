"""💪 Le caractère des équipes fait-il gagner ? Test sur tous les paris du carnet, avec 10 000 simulations.

Pour chaque pari réglé du carnet (relié à ESPN), on calcule le caractère des deux équipes AVANT le match
(leurs 8 matchs précédents), puis, pour chaque signal :
- réussite réelle des paris qui ont ce signal, contre la réussite annoncée par les cotes (probabilité juste) ;
- rendement réel à la cote prise ;
- 10 000 simulations : on rejoue chaque pari au hasard avec sa probabilité annoncée, et on compte combien de fois
  le hasard fait aussi bien (ou aussi mal). Si c'est rare, le signal compte vraiment.
Comme on teste beaucoup de signaux à la fois, un signal n'est « prouvé » que si le hasard fait aussi bien
moins de 5 % / (nombre de tests) du temps.
Écrit data/caractere_bilan.json et data/caractere_bilan.txt.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import caractere  # noqa: E402
import expert  # noqa: E402
import moteur  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
N_SIM, N_MIN = 10_000, 30
rng = np.random.default_rng(2026)

NOMS = {"sterile": "domine sans marquer", "realiste": "marque beaucoup avec peu d'occasions", "repond": "répond vite",
        "accuse": "accuse le coup", "tueuse": "tue le match", "rattrapee": "se fait rattraper",
        "revient": "revient au score"}

idx = moteur.archive_index()
par = caractere._par_equipe(idx)
carnet = expert.charger(DATA / "carnet.json")

# ---------------------------------------------------------------- 1. les paris du carnet
jambes, vus = [], set()
for p in carnet:
    for j in p.get("jambes") or []:
        esp = j.get("espn") or {}
        cle = (esp.get("id"), j.get("court"), j.get("marche"))
        if not esp.get("id") or cle in vus or j.get("ok") not in (True, False) or not j.get("proba") or not j.get("cote"):
            continue
        vus.add(cle)
        car = caractere.pour_match(idx, esp, j.get("date"), par)
        if not car:
            continue
        et = {c: {k for k, _ in ((car.get(c) or {}).get("etiquettes") or [])} for c in ("dom", "ext")}
        jambes.append({"court": j.get("court"), "marche": j.get("marche"), "p": float(j["proba"]),
                       "cote": float(j["cote"]), "ok": bool(j["ok"]), "et": et})

groupes = {}


def ajouter(cle, j):
    groupes.setdefault(cle, []).append(j)


for j in jambes:
    if j["court"] in ("1", "2", "1N", "N2"):
        moi = "dom" if j["court"] in ("1", "1N") else "ext"
        lui = "ext" if moi == "dom" else "dom"
        typ = "victoire" if j["court"] in ("1", "2") else "double chance"
        ajouter((typ, "tous", ""), j)
        for k in j["et"][moi]:
            ajouter((typ, "équipe jouée", k), j)
        for k in j["et"][lui]:
            ajouter((typ, "adversaire", k), j)
    elif j["marche"]:
        typ = "beaucoup de buts" if j["marche"] in ("plus25", "btts", "plus15") else "peu de buts"
        ajouter((typ, "tous", ""), j)
        for k in set(j["et"]["dom"]) | set(j["et"]["ext"]):
            ajouter((typ, "une des deux", k), j)
            if k in j["et"]["dom"] and k in j["et"]["ext"]:
                ajouter((typ, "les deux", k), j)


def simuler(js):
    p = np.array([j["p"] for j in js])
    ok = np.array([j["ok"] for j in js], dtype=float)
    cote = np.array([j["cote"] for j in js])
    sims = (rng.random((N_SIM, len(js))) < p).sum(axis=1)
    h = ok.sum()
    return {"n": len(js), "gagnes": int(h), "attendu": round(float(p.sum()), 1),
            "reussite": round(float(h / len(js)), 3), "annoncee": round(float(p.mean()), 3),
            "roi": round(float((ok * cote - 1).mean()), 3),
            "hasard_aussi_bien": round(float((sims >= h).mean()), 4),
            "hasard_aussi_mal": round(float((sims <= h).mean()), 4)}


res = []
for (typ, qui, k), js in sorted(groupes.items()):
    if len(js) < N_MIN:
        continue
    r = simuler(js)
    r.update(type=typ, qui=qui, signal=k, nom=NOMS.get(k, "tous les paris"))
    res.append(r)
n_tests = max(1, sum(1 for r in res if r["signal"]))
seuil = 0.05 / n_tests
for r in res:
    r["prouve"] = bool(r["signal"]) and min(r["hasard_aussi_bien"], r["hasard_aussi_mal"]) < seuil
    r["sens"] = "mieux" if r["reussite"] > r["annoncee"] else "moins bien"

# ---------------------------------------------------------------- 2. tous les matchs lus (sans cotes)
desc = {}
fiches = caractere.charger()
for eid, x in idx["matchs"].items():
    if not x.get("s") or eid not in fiches:
        continue
    pd_, pa_ = caractere.profil(par, x["h"], x["d"], fiches), caractere.profil(par, x["a"], x["d"], fiches)
    if not pd_ or not pa_:
        continue
    g = list(map(int, x["s"].split("-")))
    ed = {k for k, _ in pd_["etiquettes"]}
    ea = {k for k, _ in pa_["etiquettes"]}
    cles = ["tous"] + [f"les deux : {NOMS[k]}" for k in NOMS if k in ed and k in ea] \
        + [f"domicile : {NOMS[k]}" for k in ed] + [f"extérieur : {NOMS[k]}" for k in ea]
    for c in cles:
        d = desc.setdefault(c, {"n": 0, "dom": 0, "nul": 0, "ext": 0, "btts": 0, "plus25": 0})
        d["n"] += 1
        d["dom"] += g[0] > g[1]; d["nul"] += g[0] == g[1]; d["ext"] += g[0] < g[1]
        d["btts"] += g[0] > 0 and g[1] > 0; d["plus25"] += sum(g) > 2
for d in desc.values():
    for k in ("dom", "nul", "ext", "btts", "plus25"):
        d[k] = round(d[k] / d["n"], 3)

out = {"paris_testes": len(jambes), "fiches": len(fiches), "n_tests": n_tests, "seuil": seuil,
       "signaux": res, "matchs": dict(sorted(desc.items(), key=lambda kv: -kv[1]["n"]))}
# 📈 suivi nuit après nuit : chaque signal se rapproche-t-il d'une preuve ?
from datetime import datetime, timezone  # noqa: E402
try:
    hist = json.loads((DATA / "caractere_historique.json").read_text(encoding="utf-8"))
except Exception:
    hist = []
jour = datetime.now(timezone.utc).strftime("%Y-%m-%d")
hist = [h for h in hist if h.get("jour") != jour] + [{
    "jour": jour, "paris": len(jambes), "fiches": len(fiches),
    "signaux": {f'{r["type"]} | {r["qui"]} | {r["signal"]}': [r["n"], r["reussite"], r["annoncee"],
                min(r["hasard_aussi_bien"], r["hasard_aussi_mal"]), r["prouve"]] for r in res if r["signal"]}}]
(DATA / "caractere_historique.json").write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
out["prouves"] = [f'{r["type"]} | {r["qui"]} {r["nom"]} : {r["reussite"]:.0%} gagnés pour {r["annoncee"]:.0%} prévus ({r["n"]} paris)'
                  for r in res if r["prouve"]]
(DATA / "caractere_bilan.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

lignes = [f"{len(jambes)} paris testés, {len(fiches)} fiches de match, {n_tests} signaux testés (seuil {seuil:.4f})", ""]
for r in sorted(res, key=lambda r: (r["type"], min(r["hasard_aussi_bien"], r["hasard_aussi_mal"]))):
    lignes.append(f'{"✅ PROUVÉ " if r["prouve"] else ""}{r["type"]} | {r["qui"]} {r["nom"]} | n={r["n"]} '
                  f'réussite {r["reussite"]:.0%} vs annoncée {r["annoncee"]:.0%} | rendement {r["roi"]:+.0%} | '
                  f'hasard aussi bien {r["hasard_aussi_bien"]:.1%}, aussi mal {r["hasard_aussi_mal"]:.1%}')
lignes.append("")
for c, d in out["matchs"].items():
    if d["n"] >= 40:
        lignes.append(f'{c} | n={d["n"]} | 1 {d["dom"]:.0%} N {d["nul"]:.0%} 2 {d["ext"]:.0%} | 2 marquent {d["btts"]:.0%} | +2,5 {d["plus25"]:.0%}')
(DATA / "caractere_bilan.txt").write_text("\n".join(lignes), encoding="utf-8")
print("\n".join(lignes))
