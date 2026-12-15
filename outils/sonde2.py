import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import direct
out = {}
an = json.loads(Path("data/aujourdhui.json").read_text())["matchs"]
m = next((a for a in an if "Adelaide" in a["domicile"]), an[0])
esp = m.get("espn") or {}
out["espn"] = esp
try:
    sm = direct._get(f"{direct.BASE}/{esp['ligue']}/summary?event={esp['id']}")
    out["cles"] = list(sm)
    lf = sm.get("lastFiveGames") or []
    out["l5"] = [{"team": (g.get("team") or {}).get("displayName"), "ev": g.get("events", [])[:2]} for g in lf]
    st = sm.get("standings") or {}
    out["standings"] = json.dumps(st)[:1500]
except Exception as e:
    out["err"] = str(e)
Path("data/sonde2.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
