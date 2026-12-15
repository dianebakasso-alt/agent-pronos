"""Test de la clé API-Football (4 requêtes) : la clé marche-t-elle, la saison en cours est-elle accessible ?"""
import json, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import apifootball as af
out = {"quand": datetime.now(timezone.utc).isoformat(), "cle_presente": bool(af.cle())}
if af.cle():
    try:
        st = af._get("status")
        out["compte"] = {"plan": (st.get("subscription") or {}).get("plan") if isinstance(st, dict) else None,
                         "requetes": (st.get("requests") if isinstance(st, dict) else None)}
    except Exception as e:
        out["status_err"] = str(e)[:300]
    try:
        jour = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        fx = af.fixtures(jour)
        out["fixtures_du_jour"] = len(fx)
        ex = next((f for f in fx if f["ligue"] in (61, 39, 140, 135, 78, 188)), fx[0] if fx else None)
        out["exemple"] = ex
        if ex:
            bl = af._get("injuries", fixture=ex["id"])
            out["blesses_exemple"] = [(b["team"]["name"], b["player"]["name"], b["player"].get("reason")) for b in bl[:6]]
            try:
                out["joueurs_cles"] = list(af.joueurs_cles(ex["ligue"], ex["saison"]).values())[:3]
            except Exception as e:
                out["joueurs_cles_err"] = str(e)[:300]
    except Exception as e:
        out["err"] = str(e)[:300]
out["etat"] = af.ETAT
Path("data/test_apifootball.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1)[:3000])
