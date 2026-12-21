"""Sonde 4 : les 7 atouts proposés (et les 2 actuels) auraient-ils rendu le pari maison plus rentable ?
Pari maison = victoire de l'équipe qui reçoit quand elle a 45-55 % de chances (cotes moyennes d'ouverture).
On regarde aussi les favoris à domicile (55-75 %) pour voir si un atout tient partout.
Rentabilité calculée à la cote moyenne (prudent) et à la meilleure cote. Une saison par colonne pour voir si c'est stable."""
import csv, io, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stats

CODES = ["E0", "E1", "E2", "SP1", "SP2", "I1", "I2", "D1", "D2", "F1", "F2", "N1", "P1", "B1", "T1", "SC0", "G1"]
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


def ajout(groupe, atout, saison, ok, cote, cote_max):
    for k in (f"{groupe}|{atout}", f"{groupe}|{atout}|{saison}"):
        s = g.setdefault(k, [0, 0, 0.0, 0.0])
        s[0] += 1; s[1] += ok
        s[2] += (cote - 1) if ok else -1
        s[3] += (cote_max - 1) if ok else -1


for code in CODES:
    lignes, extra = [], []
    for saison in SAISONS:
        try:
            t = stats._telecharger(f"{stats.BASE}/mmz4281/{saison}/{code}.csv")
        except Exception:
            continue
        for r in csv.DictReader(io.StringIO(t)):
            try:
                l = (stats._date(r["Date"]), r["HomeTeam"], r["AwayTeam"], int(float(r["FTHG"])), int(float(r["FTAG"])))
            except Exception:
                continue
            c = [f(r, "AvgH", "BbAvH", "B365H"), f(r, "AvgD", "BbAvD", "B365D"), f(r, "AvgA", "BbAvA", "B365A")]
            if None in c:
                continue
            lignes.append(l)
            extra.append({"c": c, "max": f(r, "MaxH", "BbMxH") or c[0], "ps": f(r, "PSH"), "psc": f(r, "PSCH"),
                          "avgc": f(r, "AvgCH", "B365CH"), "maxc": f(r, "MaxCH"), "saison": saison})
    for idx in range(200, len(lignes)):
        (_, h, a, hg, ag), x = lignes[idx], extra[idx]
        inv = [1 / v for v in x["c"]]; p = inv[0] / sum(inv)
        if 0.45 <= p <= 0.55:
            groupe = "maison"
        elif 0.55 < p <= 0.75:
            groupe = "favori"
        else:
            continue
        passe = lignes[:idx]
        ok = int(hg > ag)
        cote, cmax, sa = x["c"][0], x["max"], x["saison"]
        # --- données du passé, comme l'appli les voit avant le match ---
        dom_lieu = [l for l in passe if l[1] == h][-5:]           # derniers matchs à domicile de l'équipe qui reçoit
        dom_tous = [l for l in passe if h in (l[1], l[2])][-5:]
        ext_lieu = [l for l in passe if l[2] == a][-5:]           # derniers matchs à l'extérieur de l'adversaire
        fl = [stats._res(l, h)[0] for l in dom_lieu]
        forme = [stats._res(l, h)[0] for l in dom_tous]
        fa = stats._face_a_face(passe, h, a)
        at = {}
        at["forteresse"] = len(fl) >= 4 and "D" not in fl
        at["bete_noire"] = fa["n"] >= 3 and fa["v_ext"] == 0 and fa["v_dom"] >= fa["n"] - 1
        at["mur"] = len(dom_lieu) >= 4 and sum(l[4] for l in dom_lieu) / len(dom_lieu) <= 0.6
        at["serie"] = len(forme) >= 4 and forme[-4:] == ["V"] * 4
        at["attaque"] = len(dom_tous) == 5 and all(stats._res(l, h)[1] >= 1 for l in dom_tous)
        fe = [stats._res(l, a)[0] for l in ext_lieu]
        at["mauvais_voyageur"] = len(fe) >= 4 and "V" not in fe
        at["passoire"] = len(ext_lieu) >= 4 and sum(l[3] for l in ext_lieu) / len(ext_lieu) >= 2.0
        at["unanime"] = cmax / cote <= 1.04
        baisse = x["ps"] and x["psc"] and x["psc"] <= x["ps"] * 0.97
        # cote qui baisse : on parie après la baisse, donc à la cote de fermeture (plus basse)
        n_at = 0
        ajout(groupe, "tous", sa, ok, cote, cmax)
        if x["ps"] and x["psc"]:
            ajout(groupe, "tous_avec_cotes_fermeture", sa, ok, x["avgc"] or cote, x["maxc"] or cmax)
            if baisse:
                ajout(groupe, "cote_baisse", sa, ok, x["avgc"] or cote, x["maxc"] or cmax)
                n_at += 1
        for k, v in at.items():
            if v:
                ajout(groupe, k, sa, ok, cote, cmax)
                n_at += 1
        if at["forteresse"] and at["mauvais_voyageur"]:
            ajout(groupe, "forteresse+mauvais_voyageur", sa, ok, cote, cmax)
        if n_at >= 2:
            ajout(groupe, "au_moins_2_atouts", sa, ok, cote, cmax)
        if n_at >= 3:
            ajout(groupe, "au_moins_3_atouts", sa, ok, cote, cmax)
        if n_at == 0:
            ajout(groupe, "aucun_atout", sa, ok, cote, cmax)

out = {k: {"n": v[0], "reussite": round(v[1] / v[0], 3), "roi": round(v[2] / v[0], 3), "roi_meilleure": round(v[3] / v[0], 3)}
       for k, v in sorted(g.items())}
Path("data/sonde4.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in out.items() if k.count("|") == 1}, ensure_ascii=False, indent=1))
