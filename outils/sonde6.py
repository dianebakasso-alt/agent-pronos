"""Sonde 6 : enlever les championnats « pas rentables » aide-t-il vraiment ?
On note, pour chaque championnat et chaque saison, la rentabilité des paris types de l'appli
(pari maison 45-55 %, favori à domicile 55-75 %, favori à l'extérieur 55-75 %, nul 24-34 %).
Puis on vérifie si un championnat mauvais les saisons d'avant reste mauvais la saison d'après (sinon, c'est le hasard)."""
import csv, io, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stats

CODES = ["E0", "E1", "E2", "E3", "SP1", "SP2", "I1", "I2", "D1", "D2", "F1", "F2", "N1", "P1", "B1", "T1", "SC0", "G1"]
SAISONS = ("2122", "2223", "2324", "2425", "2526", "2627")


def f(r, *cles):
    for k in cles:
        try:
            v = float(r.get(k) or "")
            if v > 1:
                return v
        except ValueError:
            pass
    return None


g = {}
for code in CODES:
    for saison in SAISONS:
        try:
            t = stats._telecharger(f"{stats.BASE}/mmz4281/{saison}/{code}.csv")
        except Exception:
            continue
        for r in csv.DictReader(io.StringIO(t)):
            try:
                hg, ag = int(float(r["FTHG"])), int(float(r["FTAG"]))
            except Exception:
                continue
            c = [f(r, "AvgH", "BbAvH", "B365H"), f(r, "AvgD", "BbAvD", "B365D"), f(r, "AvgA", "BbAvA", "B365A")]
            if None in c:
                continue
            inv = [1 / v for v in c]; s = sum(inv); p = [v / s for v in inv]
            res = "1" if hg > ag else "N" if hg == ag else "2"
            types = []
            if 0.45 <= p[0] <= 0.55: types.append(("maison", "1"))
            if 0.55 < p[0] <= 0.75: types.append(("favori_dom", "1"))
            if 0.55 < p[2] <= 0.75: types.append(("favori_ext", "2"))
            if 0.24 <= p[1] <= 0.34: types.append(("nul", "N"))
            for ty, court in types:
                cote = c["1N2".index(court)]
                k = f"{ty}|{code}|{saison}"
                x = g.setdefault(k, [0, 0, 0.0])
                x[0] += 1; x[1] += res == court; x[2] += (cote - 1) if res == court else -1
out = {k: {"n": v[0], "gagnes": v[1], "gain": round(v[2], 2)} for k, v in sorted(g.items())}
Path("data/sonde6.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(out), "lignes")
