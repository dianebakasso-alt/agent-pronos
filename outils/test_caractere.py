"""Essai gratuit du 💪 caractère des équipes, sans clé ni crédit : lit les fiches ESPN des équipes du jour
et des anciens paris, puis écrit ce que l'appli afficherait et le premier bilan du chasseur de fautes."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import caractere  # noqa: E402
import expert  # noqa: E402
import moteur  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
auj = json.loads((DATA / "aujourdhui.json").read_text(encoding="utf-8"))
carnet = expert.charger(DATA / "carnet.json")
idx = moteur.archive_index()
caractere.MAX_PASSE = 600
journal = caractere.maj(auj["matchs"], carnet, idx)
out = {"journal": journal, "matchs": [], "exemple_fiches": dict(list(caractere.charger().items())[:3])}
for m in auj["matchs"]:
    car = caractere.pour_match(idx, m.get("espn"), m.get("debut"))
    out["matchs"].append({"match": f'{m["domicile"]} - {m["exterieur"]}', "espn": m.get("espn"), "caractere": car})
fa = moteur.maison_fautes(carnet)
out["fautes"] = {k: v for k, v in fa.items() if k.startswith(("dom_", "ext_"))}
(DATA / "caractere_test.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(journal), json.dumps(out["fautes"], ensure_ascii=False))
