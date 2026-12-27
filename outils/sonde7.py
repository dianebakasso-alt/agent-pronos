"""Sonde 7 (27/12/2026) : chercher des atouts FIABLES sur 6 saisons, 17 championnats (football-data).
Questions de l'utilisatrice :
1. « L'adversaire encaisse 2 buts ou plus par match » est-il un vrai atout ? (et d'autres du même genre)
2. La cote est-elle un critère ? On compare la rentabilité à la cote moyenne (≈ Betclic), à la meilleure cote,
   et le pari « valeur » : la cote moyenne / meilleure est au-dessus de la cote juste de Pinnacle.
Un atout est dit FIABLE s'il a au moins 300 paris, une rentabilité positive à la cote moyenne
et s'il est positif au moins 4 saisons sur 6. Simple test : l'appli ne change pas."""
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


def ajout(nom, saison, ok, cote, cmax):
    for k in (nom, f"{nom}|{saison}"):
        s = g.setdefault(k, [0, 0, 0.0, 0.0])
        s[0] += 1; s[1] += ok
        s[2] += (cote - 1) if ok else -1
        s[3] += (cmax - 1) if ok else -1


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
            ps = [f(r, "PSH"), f(r, "PSD"), f(r, "PSA")]
            lignes.append(l)
            extra.append({"c": c, "mx": [f(r, "MaxH", "BbMxH") or c[0], f(r, "MaxD", "BbMxD") or c[1], f(r, "MaxA", "BbMxA") or c[2]],
                          "ps": ps if None not in ps else None, "saison": saison, "code": code})
    hist, hist_dom, hist_ext = {}, {}, {}   # matchs passés par équipe (tous / à domicile / à l'extérieur)
    for idx in range(len(lignes)):
        (_, h, a, hg, ag), x = lignes[idx], extra[idx]
        if idx < 200:
            for t, dd in ((h, hist_dom), (a, hist_ext)):
                hist.setdefault(t, []).append(lignes[idx]); dd.setdefault(t, []).append(lignes[idx])
            continue
        inv = [1 / v for v in x["c"]]; s = sum(inv); p = [v / s for v in inv]
        if x["ps"]:
            ip = [1 / v for v in x["ps"]]; sp = sum(ip); pin = [v / sp for v in ip]
        else:
            pin = None
        sa = x["saison"]
        for cote_i, equipe, adv, dom in ((0, h, a, True), (2, a, h, False)):
            pr = p[cote_i]
            if not 0.35 <= pr <= 0.80:
                continue
            ok = int(hg > ag) if dom else int(ag > hg)
            cote, cmax = x["c"][cote_i], x["mx"][cote_i]
            lieu = "dom" if dom else "ext"
            bande = "35-50" if pr < 0.5 else "50-60" if pr < 0.6 else "60-80"
            e6 = hist.get(equipe, [])[-6:]
            a6 = hist.get(adv, [])[-6:]
            if len(e6) < 6 or len(a6) < 6:
                continue
            e_res = [stats._res(l, equipe) for l in e6]
            a_res = [stats._res(l, adv) for l in a6]
            e_bp, e_bc = sum(r[1] for r in e_res) / 6, sum(r[2] for r in e_res) / 6
            a_bp, a_bc = sum(r[1] for r in a_res) / 6, sum(r[2] for r in a_res) / 6
            a_lieu = (hist_ext if dom else hist_dom).get(adv, [])[-5:]   # adversaire au même lieu
            a_lieu_bc = (sum(stats._res(l, adv)[2] for l in a_lieu) / len(a_lieu)) if len(a_lieu) >= 4 else None
            at = {
                "tous": True,
                "adv_encaisse_2": a_bc >= 2.0,
                "adv_encaisse_1.7": a_bc >= 1.7,
                "adv_encaisse_2_lieu": a_lieu_bc is not None and a_lieu_bc >= 2.0,
                "adv_marque_peu_0.8": a_bp <= 0.8,
                "equipe_marque_2": e_bp >= 2.0,
                "equipe_encaisse_peu_0.8": e_bc <= 0.8,
                "attaque_vs_passoire": e_bp >= 1.7 and a_bc >= 1.7,
                "ecart_buts_1": (e_bp - e_bc) - (a_bp - a_bc) >= 1.0,
                "ecart_buts_negatif": (e_bp - e_bc) - (a_bp - a_bc) <= 0,
                "solide_5": "D" not in [r[0] for r in e_res[-5:]],
                "adv_crise_0V5": "V" not in [r[0] for r in a_res[-5:]],
                "rebond_3D": [r[0] for r in e_res].count("D") >= 3,
                "cote_2_plus": cote >= 2.0,
            }
            if pin:
                pj = pin[cote_i]
                at["valeur_moy"] = cote * pj >= 1.0              # cote moyenne au-dessus de la cote juste Pinnacle
                at["valeur_max_2pc"] = cmax * pj >= 1.02         # meilleure cote 2 % au-dessus
                at["valeur_max_5pc"] = cmax * pj >= 1.05
            for k, v in at.items():
                if v:
                    ajout(f"{lieu}|{bande}|{k}", sa, ok, cote, cmax)
                    ajout(f"tout|tout|{k}", sa, ok, cote, cmax)
                    ajout(f"{lieu}|tout|{k}", sa, ok, cote, cmax)
        hist.setdefault(h, []).append(lignes[idx]); hist.setdefault(a, []).append(lignes[idx])
        hist_dom.setdefault(h, []).append(lignes[idx]); hist_ext.setdefault(a, []).append(lignes[idx])

out = {}
for k, v in sorted(g.items()):
    if k.count("|") != 2:
        continue
    saisons = {s: g.get(f"{k}|{s}") for s in SAISONS}
    pos = sum(1 for s in saisons.values() if s and s[0] >= 20 and s[2] > 0)
    nb = sum(1 for s in saisons.values() if s and s[0] >= 20)
    out[k] = {"n": v[0], "reussite": round(v[1] / v[0], 3), "roi": round(v[2] / v[0], 3), "roi_max": round(v[3] / v[0], 3),
              "saisons_pos": f"{pos}/{nb}",
              "par_saison": {s: round(x[2] / x[0], 3) for s, x in saisons.items() if x and x[0] >= 20},
              "fiable": v[0] >= 300 and v[2] / v[0] > 0 and pos >= 4}
Path("data/sonde7.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
for k, v in out.items():
    if v["fiable"] or k.startswith("tout|"):
        print(k, v["n"], v["reussite"], v["roi"], v["roi_max"], v["saisons_pos"], "FIABLE" if v["fiable"] else "")
