"""Rattrapage gratuit des fiches ESPN : tous les matchs joués depuis juillet par les équipes de tous les paris
du carnet (tirs, possession, minute des buts). Limité dans le temps, sauvegarde régulière : on peut le relancer."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import caractere  # noqa: E402
import direct  # noqa: E402
import expert  # noqa: E402
import moteur  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
LIMITE = float(sys.argv[1]) if len(sys.argv) > 1 else 45 * 60   # secondes

idx = moteur.archive_index()
carnet = expert.charger(DATA / "carnet.json")
equipes, ligue = set(), {}
for p in carnet:
    for j in p.get("jambes") or []:
        ev = idx["matchs"].get(str((j.get("espn") or {}).get("id")))
        if ev:
            equipes |= {ev["h"], ev["a"]}
            ligue.setdefault(ev["h"], j["espn"].get("ligue"))
            ligue.setdefault(ev["a"], j["espn"].get("ligue"))
fiches = caractere.charger()
a_lire = sorted(((x["d"], eid, x) for eid, x in idx["matchs"].items()
                 if x.get("s") and eid not in fiches and (x["h"] in equipes or x["a"] in equipes)), reverse=True)
print(f"{len(equipes)} équipes, {len(a_lire)} fiches à lire, {len(fiches)} déjà lues")
debut, lues, erreurs = time.time(), 0, 0
for _, eid, x in a_lire:
    if time.time() - debut > LIMITE:
        break
    sm = caractere._get_fiche(direct._get, eid, ligue.get(x["h"]) or ligue.get(x["a"]))
    if sm is None:
        erreurs += 1
        fiches[eid] = {}
    else:
        fiches[eid] = caractere.lire_fiche(sm, x["h"], x["a"], x["s"])
    lues += 1
    if lues % 300 == 0:
        caractere.sauver()
        print(f"  {lues} lues ({erreurs} erreurs), {time.time() - debut:.0f} s")
caractere.sauver()
print(json.dumps({"lues": lues, "erreurs": erreurs, "reste": len(a_lire) - lues, "total": len(fiches)}))
