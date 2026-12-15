"""📚 Archive des résultats : tous les matchs des championnats suivis (ESPN, gratuit), pas seulement ceux du carnet.

Sert à mesurer la forme récente de chaque équipe sur ses vrais derniers matchs (toutes compétitions),
même quand l'appli n'a jamais parié sur ces matchs. Une requête par jour (tous championnats), tout est gardé
dans data/resultats.json ; ensuite seuls les derniers jours sont relus.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

import direct

FICHIER = Path(__file__).parent / "data" / "resultats.json"
DEBUT_SAISON = "2026-07-15"


def charger():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except Exception:
        return {"maj": None, "matchs": {}, "erreurs": {}}


def _lire(ev, slug):
    c = (ev.get("competitions") or [{}])[0]
    eq = {x.get("homeAway"): x for x in c.get("competitors") or []}
    h, a = eq.get("home") or {}, eq.get("away") or {}
    if not h.get("team") or not a.get("team"):
        return None
    fini = ((ev.get("status") or {}).get("type") or {}).get("completed")
    sc = f'{int(float(h.get("score") or 0))}-{int(float(a.get("score") or 0))}' if fini else None
    return {"d": ev.get("date"), "l": slug, "h": str(h["team"].get("id")), "a": str(a["team"].get("id")),
            "hn": h["team"].get("displayName"), "an": a["team"].get("displayName"), "s": sc}


def maj(maintenant=None, jours_avant=8):
    """Relit ESPN (tous championnats, un jour par requête) : chaque jour depuis le début de saison une seule fois,
    les 4 derniers jours et la semaine à venir à chaque passage (scores tardifs, équipes des prochains matchs).
    Ne plante jamais l'appli."""
    maintenant = maintenant or datetime.utcnow()
    arch = charger()
    lus = set(arch.get("jours_lus") or [])
    arch["erreurs"] = {}
    nb = 0
    d = datetime.strptime(DEBUT_SAISON, "%Y-%m-%d")
    fin = maintenant + timedelta(days=jours_avant)
    recent = (maintenant - timedelta(days=4)).strftime("%Y%m%d")
    while d <= fin:
        j = d.strftime("%Y%m%d")
        d += timedelta(days=1)
        if j in lus and j < recent:
            continue
        try:
            for ev in direct._get(f"{direct.BASE}/all/scoreboard?dates={j}&limit=900").get("events", []):
                x = _lire(ev, ((ev.get("season") or {}).get("slug") or ""))
                if x:
                    arch["matchs"][str(ev["id"])] = x
                    nb += 1
            if j < recent:
                lus.add(j)
        except Exception as e:
            arch["erreurs"][j] = str(e)[:120]
    arch["jours_lus"] = sorted(lus)
    arch["maj"] = maintenant.strftime("%Y-%m-%d %H:%M")
    FICHIER.write_text(json.dumps(arch, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {"lus": nb, "total": len(arch["matchs"]), "joues": sum(1 for x in arch["matchs"].values() if x.get("s")),
            "erreurs": len(arch["erreurs"])}


def index(arch=None):
    """{id équipe ESPN: [(date, points), …] du plus ancien au plus récent} et les matchs par id."""
    arch = arch or charger()
    par = {}
    for x in arch.get("matchs", {}).values():
        if not x.get("s") or not x.get("d"):
            continue
        g, p = map(int, x["s"].split("-"))
        par.setdefault(x["h"], []).append((x["d"][:16], 3 if g > p else 1 if g == p else 0))
        par.setdefault(x["a"], []).append((x["d"][:16], 3 if p > g else 1 if g == p else 0))
    for v in par.values():
        v.sort()
    return {"equipes": par, "matchs": arch.get("matchs", {})}


def forme(idx, equipe_id, avant, n=6, n_min=3):
    """Points par match sur les n derniers matchs joués avant la date."""
    pts = [p for d, p in idx["equipes"].get(str(equipe_id), []) if d < avant[:16]][-n:]
    return {"pts": round(sum(pts) / len(pts), 2), "n": len(pts)} if len(pts) >= n_min else None


if __name__ == "__main__":
    print(maj())
