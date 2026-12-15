"""Sonde : le pari maison (domicile 45-55 %) marche-t-il mieux quand l'équipe est une forteresse
(invaincue à domicile sur ses 5 derniers) ou quand elle bat toujours cet adversaire (face-à-face) ?"""
import csv, io, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stats

CODES = ["E0", "E1", "E2", "SP1", "SP2", "I1", "I2", "D1", "D2", "F1", "F2", "N1", "P1", "B1", "T1", "SC0", "G1"]
g = {}
def ajout(k, ok, cote):
    s = g.setdefault(k, [0, 0, 0.0])
    s[0] += 1; s[1] += ok; s[2] += (cote - 1) if ok else -1
for code in CODES:
    lignes, cotes = [], []
    for saison in ("2324", "2425", "2526"):
        try:
            t = stats._telecharger(f"{stats.BASE}/mmz4281/{saison}/{code}.csv")
        except Exception:
            continue
        for r in csv.DictReader(io.StringIO(t)):
            try:
                l = (stats._date(r["Date"]), r["HomeTeam"], r["AwayTeam"], int(float(r["FTHG"])), int(float(r["FTAG"])))
                c = [float(r.get("AvgH") or r["B365H"]), float(r.get("AvgD") or r["B365D"]), float(r.get("AvgA") or r["B365A"])]
                mx = float(r.get("MaxH") or r.get("BbMxH") or c[0])
            except Exception:
                continue
            lignes.append(l); cotes.append((c, mx))
    for idx in range(200, len(lignes)):
        (dt, h, a, hg, ag), (c, mx) = lignes[idx], cotes[idx]
        inv = [1 / x for x in c]; p = inv[0] / sum(inv)
        if not 0.45 <= p <= 0.55:
            continue
        passe = lignes[:idx]
        fd = stats._forme(passe, h, "dom")
        fa = stats._face_a_face(passe, h, a)
        ok = hg > ag
        cote = c[0]
        ajout("tous", ok, cote)
        fl = fd["forme_lieu"]
        fort = len(fl) >= 4 and "D" not in fl
        dom = fa["n"] >= 3 and fa["v_ext"] == 0 and fa["v_dom"] >= fa["n"] - 1
        ajout("forteresse" if fort else "pas_forteresse", ok, cote)
        ajout("domine_h2h" if dom else "pas_domine", ok, cote)
        if fort and dom: ajout("les_deux", ok, cote)
        if fort or dom: ajout("au_moins_un", ok, cote)
        ajout(f"ligue_{code}", ok, cote)
        ajout("tous_meilleure_cote", ok, mx)
out = {k: {"n": v[0], "reussite": round(v[1] / v[0], 3), "roi": round(v[2] / v[0], 3)} for k, v in sorted(g.items())}
Path("data/sonde3.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
