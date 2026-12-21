"""Sonde 5 : atouts pour l'équipe qui se déplace (victoire à l'extérieur) et pour le match nul, sur 6 saisons.
- « ext_serre » : victoire de l'équipe qui se déplace quand elle a 45-55 % de chances ; « ext_favori » : 55-75 %.
- « nul » : match nul quand il a 24-34 % de chances (cotes ~2,9 à 4,2, la zone des bonus).
Rentabilité à la cote moyenne (prudent) et à la meilleure cote ; une ligne par saison pour voir si c'est stable."""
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


def moy(ls, i):
    return sum(l[i] for l in ls) / len(ls) if ls else None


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
            extra.append({"c": c, "mx": [f(r, "MaxH", "BbMxH") or c[0], f(r, "MaxD", "BbMxD") or c[1], f(r, "MaxA", "BbMxA") or c[2]],
                          "saison": saison})
    for idx in range(200, len(lignes)):
        (_, h, a, hg, ag), x = lignes[idx], extra[idx]
        inv = [1 / v for v in x["c"]]; s = sum(inv); p = [v / s for v in inv]
        sa = x["saison"]
        passe = lignes[:idx]
        h_lieu = [l for l in passe if l[1] == h][-5:]            # derniers matchs à domicile de l'équipe qui reçoit
        a_lieu = [l for l in passe if l[2] == a][-5:]            # derniers matchs à l'extérieur de l'équipe qui se déplace
        h_tous = [l for l in passe if h in (l[1], l[2])][-5:]
        a_tous = [l for l in passe if a in (l[1], l[2])][-5:]
        fh = [stats._res(l, h)[0] for l in h_lieu]
        fa_ = [stats._res(l, a)[0] for l in a_lieu]
        forme_a = [stats._res(l, a)[0] for l in a_tous]
        ff = stats._face_a_face(passe, h, a)

        # ---------- victoire de l'équipe qui se déplace ----------
        groupe = "ext_serre" if 0.45 <= p[2] <= 0.55 else "ext_favori" if 0.55 < p[2] <= 0.75 else None
        if groupe:
            ok = int(ag > hg); cote, cmax = x["c"][2], x["mx"][2]
            at = {
                "route_forte": len(fa_) >= 4 and "D" not in fa_,                     # invaincue à l'extérieur
                "hote_faible": len(fh) >= 4 and "V" not in fh,                       # l'équipe qui reçoit ne gagne plus chez elle
                "bete_noire_ext": ff["n"] >= 3 and ff["v_dom"] == 0 and ff["v_ext"] >= ff["n"] - 1,
                "mur_ext": len(a_lieu) >= 4 and moy(a_lieu, 3) <= 0.6,              # encaisse très peu en déplacement
                "hote_passoire": len(h_lieu) >= 4 and moy(h_lieu, 4) >= 2.0,        # l'équipe qui reçoit encaisse beaucoup chez elle
                "serie_ext": len(forme_a) >= 4 and forme_a[-4:] == ["V"] * 4,
            }
            ajout(groupe, "tous", sa, ok, cote, cmax)
            n_at = 0
            for k, v in at.items():
                if v:
                    ajout(groupe, k, sa, ok, cote, cmax); n_at += 1
            if at["route_forte"] and at["hote_faible"]:
                ajout(groupe, "double_ext(route_forte+hote_faible)", sa, ok, cote, cmax)
            if at["mur_ext"] and at["hote_faible"]:
                ajout(groupe, "mur_ext+hote_faible", sa, ok, cote, cmax)
            if n_at >= 2:
                ajout(groupe, "au_moins_2_atouts", sa, ok, cote, cmax)
            if n_at == 0:
                ajout(groupe, "aucun_atout", sa, ok, cote, cmax)

        # ---------- match nul ----------
        if 0.24 <= p[1] <= 0.34:
            ok = int(hg == ag); cote, cmax = x["c"][1], x["mx"][1]
            nh = sum(1 for l in h_tous if l[3] == l[4]); na = sum(1 for l in a_tous if l[3] == l[4])
            tot_h = moy(h_tous, 3) + moy(h_tous, 4) if h_tous else None
            tot_a = moy(a_tous, 3) + moy(a_tous, 4) if a_tous else None
            at = {
                "nuls_les_deux": len(h_tous) == 5 and len(a_tous) == 5 and nh >= 2 and na >= 2,
                "face_nuls": ff["n"] >= 3 and ff["nuls"] >= 2,
                "peu_de_buts": tot_h is not None and tot_a is not None and len(h_tous) == 5 and len(a_tous) == 5
                               and tot_h <= 2.2 and tot_a <= 2.2,
                "equilibre": abs(p[0] - p[2]) <= 0.08,
                "nul_cher_32": p[1] >= 0.30,
            }
            ajout("nul", "tous", sa, ok, cote, cmax)
            n_at = 0
            for k, v in at.items():
                if v:
                    ajout("nul", k, sa, ok, cote, cmax); n_at += 1
            if at["peu_de_buts"] and at["equilibre"]:
                ajout("nul", "peu_de_buts+equilibre", sa, ok, cote, cmax)
            if at["nuls_les_deux"] and at["peu_de_buts"]:
                ajout("nul", "nuls_les_deux+peu_de_buts", sa, ok, cote, cmax)
            if at["face_nuls"] and at["equilibre"]:
                ajout("nul", "face_nuls+equilibre", sa, ok, cote, cmax)
            if n_at >= 2:
                ajout("nul", "au_moins_2_atouts", sa, ok, cote, cmax)
            if n_at >= 3:
                ajout("nul", "au_moins_3_atouts", sa, ok, cote, cmax)

out = {k: {"n": v[0], "reussite": round(v[1] / v[0], 3), "roi": round(v[2] / v[0], 3), "roi_meilleure": round(v[3] / v[0], 3)}
       for k, v in sorted(g.items())}
Path("data/sonde5.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in out.items() if k.count("|") == 1}, ensure_ascii=False, indent=1))
