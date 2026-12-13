"""Le stratège : « L'Art de la guerre » appliqué aux paris (gratuit, sans IA).

Il ne touche à rien de ce que font l'expert et l'analyste : il lit leurs tickets et leurs avis,
puis donne trois conseils de plus, écrits dans data/strategie.json et affichés sur le site.

1. ⚔️ La bataille du jour : UN seul pari, le plus favorable, ou « pas de bataille aujourd'hui ».
   « Ne livre que les batailles que tu sais pouvoir gagner. » Un ticket n'est retenu que si :
   - son prix paie le risque (chance × cote ≥ 1,05) : sur le carnet, ces tickets ont rapporté
     nettement plus que les autres, c'est le signal le plus solide qu'on ait ;
   - l'analyste ne dit pas « je passe » et l'IA ne dit d'éviter aucun de ses matchs ;
   - ce type de ticket gagne de l'argent sur le carnet (au moins 20 tickets réglés) : on se bat
     sur un terrain qu'on connaît.
2. 🗺️ Le plan de bataille : comment répartir un budget fixe par jour entre plusieurs tickets.
   - le budget est coupé en 4 parts : 2 pour la bataille du jour, 1 pour chacun de 2 renforts au plus ;
   - jamais deux tickets sur le même match (s'il rate, tout tombe d'un coup) ;
   - ce qui n'est pas engagé reste en réserve ;
   - retraite : si la semaine a déjà perdu 3 budgets du jour, on ne joue plus jusqu'à lundi.
3. 🔭 Les coups d'avance : le stratège regarde aussi les jours suivants (mêmes règles).
   Si un meilleur coup arrive bientôt, il le dit : « garde des munitions pour samedi ».
   Le budget de la semaine (7 budgets du jour) est suivi : ce qui est perdu tôt ne se rattrape pas
   en misant plus, on se retire.
4. 🛡️ Les favoris les plus sûrs : les 3 doubles chances (nul ou équipe) les mieux notées,
   avec leur vrai bilan sur le carnet (souvent gagnées, pas forcément rentables).

Chaque plan est gardé dans l'historique et réglé avec le carnet : on saura si le stratège rapporte.
"""
import html as _html
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
BUDGET_JOUR = 10.0
PRIX_BATAILLE = 1.05      # chance × cote minimum pour la bataille du jour
PRIX_RENFORT = 0.95       # un peu plus souple pour les renforts
TERRAIN_MIN = 20          # tickets réglés pour juger un type de ticket
RETRAITE = 3              # budgets du jour perdus sur la semaine avant de se retirer
NOMS = {"prudent": "Prudent", "equilibre": "Équilibré", "gros": "Gros gain", "mixte": "Mixte",
        "mixte_gros": "Mixte gros gain", "buts": "Buts", "systeme": "Système 2 sur 3", "verifie": "Vérifié"}


def _f(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


def _euros(x):
    return (f"{x:.0f}" if abs(x - round(x)) < 0.01 else _f(x)) + " €"


def _heure(iso):
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(PARIS)
    return f"{dt.hour} h" + (f" {dt.minute:02d}" if dt.minute else "")


def _terrain(carnet):
    """Rendement de chaque type de ticket sur le carnet (tickets réglés)."""
    out = {}
    for p in carnet:
        if p.get("statut") not in ("gagné", "perdu"):
            continue
        s = out.setdefault(p["cat"], {"n": 0, "gagnes": 0, "mises": 0.0, "gains": 0.0})
        s["n"] += 1
        s["gagnes"] += p["statut"] == "gagné"
        s["mises"] += p["mise"]
        s["gains"] += p["gain"]
    for s in out.values():
        s["roi"] = s["gains"] / s["mises"] if s["mises"] else None
    return out


def _nom(c):
    return NOMS.get(c.get("style"), c.get("style")) + (f" n°{c['num']}" if c.get("num", 1) > 1 else "")


def _candidat(c, jour, terrain):
    cote = c.get("cote_cible") if c.get("estime") else c.get("cote")
    if not cote or not c.get("proba") or not c.get("jambes"):
        return None
    eviter = [f"{j['match']['domicile']}–{j['match']['exterieur']}" for j in c["jambes"]
              if (j["match"].get("verdict_ia") or {}).get("verdict") == "eviter"]
    t = terrain.get(c.get("style")) or {}
    num = f":{c['num']}" if c.get("num", 1) > 1 else ""
    return {"cle": f"{c['style']}:{jour}{num}", "nom": _nom(c), "style": c.get("style"),
            "cote": round(cote, 2), "proba": round(c["proba"], 4), "retour": round(c["proba"] * cote, 3),
            "avis": (c.get("analyste") or {}).get("avis"), "eviter": eviter,
            "terrain_n": t.get("n", 0), "terrain_roi": round(t["roi"], 3) if t.get("roi") is not None else None,
            "ids": [j["match"]["id"] for j in c["jambes"]],
            "matchs": [{"nom": f"{j['match']['domicile']}–{j['match']['exterieur']}", "pari": j.get("issue", ""),
                        "debut": j["match"]["debut"]} for j in c["jambes"]],
            "debut": min(j["match"]["debut"] for j in c["jambes"])}


def _refus(k, prix_min):
    """Pourquoi un ticket n'est pas retenu (None = il est bon pour le combat)."""
    if k["eviter"]:
        return "l'IA dit d'éviter " + " et ".join(k["eviter"])
    if k["avis"] == "passe":
        return "l'analyste passe"
    if k["terrain_n"] < TERRAIN_MIN:
        return "terrain inconnu (trop peu de tickets de ce type réglés)"
    if k["terrain_roi"] is None or k["terrain_roi"] < 0:
        return f"ce type de ticket perd sur la durée ({k['terrain_roi'] * 100:+.0f} %)"
    if k["retour"] < prix_min:
        return f"le prix ne paie pas assez le risque ({_f(k['retour'])} € rendus pour 1 €)"
    return None


def _regler(historique, carnet):
    """Résultat de chaque plan passé, à partir du carnet."""
    par_cle = {p["cle"]: p for p in carnet}
    for h in historique:
        for l in h["lignes"]:
            p = par_cle.get(l["cle"])
            if p and p["statut"] in ("gagné", "perdu"):
                l["statut"] = p["statut"]
                l["gain"] = round(l["mise"] * (p["cote"] - 1) if p["statut"] == "gagné" else -l["mise"], 2)
    return historique


def _bilan(historique):
    lignes = [l for h in historique for l in h["lignes"] if l.get("statut")]
    bat = [l for h in historique for l in h["lignes"] if l.get("statut") and l.get("role") == "bataille"]
    def s(ls):
        m = sum(l["mise"] for l in ls)
        return {"n": len(ls), "gagnes": sum(l["statut"] == "gagné" for l in ls), "mises": round(m, 2),
                "gains": round(sum(l["gain"] for l in ls), 2)}
    return {"plan": s(lignes), "bataille": s(bat)}


NOMS_JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def _coups_avance(jours_suivants, terrain, bataille):
    """Le meilleur coup de chacun des jours suivants (mêmes règles que la bataille du jour)."""
    out = []
    for cle, combos in jours_suivants:
        cands = [k for k in (_candidat(c, cle, terrain) for c in combos if c) if k]
        bons = sorted((k for k in cands if not _refus(k, PRIX_BATAILLE)), key=lambda k: (-k["retour"], -k["proba"]))
        b = bons[0] if bons else None
        out.append({"jour": cle, "nom_jour": NOMS_JOURS[datetime.fromisoformat(cle).weekday()],
                    "coup": {k: b[k] for k in ("nom", "cote", "proba", "retour", "matchs", "debut")} if b else None})
    meilleur = max((c for c in out if c["coup"]), key=lambda c: c["coup"]["retour"], default=None)
    if not meilleur:
        conseil = None
    elif not bataille:
        conseil = f"le prochain bon coup est {meilleur['nom_jour']} : garde tes munitions pour lui"
    elif meilleur["coup"]["retour"] > bataille["retour"] + 0.10:
        conseil = f"un meilleur coup arrive {meilleur['nom_jour']} : ne vide pas tes réserves aujourd'hui"
    else:
        conseil = "rien de mieux dans les prochains jours : le coup du jour est le bon"
    return out, conseil


def preparer(combos, prudence_picks, carnet, jour, maintenant, cfg=None, chemin=None, jours_suivants=None):
    """Prépare les trois conseils du jour. Ne modifie ni les tickets ni le carnet."""
    cfg = cfg or {}
    budget = float(cfg.get("strategie_budget_jour", BUDGET_JOUR))
    part = budget / 4
    terrain = _terrain(carnet)

    ancien = {}
    if chemin and chemin.exists():
        try:
            ancien = json.loads(chemin.read_text(encoding="utf-8"))
        except Exception:
            ancien = {}
    historique = _regler(ancien.get("historique", []), carnet)

    # ⚔️ les candidats : tous les tickets de l'expert du jour, jugés un par un
    cands = [k for k in (_candidat(c, jour, terrain) for c in combos if c) if k]
    for k in cands:
        k["refus"] = _refus(k, PRIX_BATAILLE)
    bons = sorted((k for k in cands if not k["refus"]), key=lambda k: (-k["retour"], -k["proba"]))
    bataille = bons[0] if bons else None

    # 🏳️ retraite : la semaine (lundi → aujourd'hui) a déjà trop perdu
    lundi = (datetime.fromisoformat(jour) - timedelta(days=datetime.fromisoformat(jour).weekday())).date().isoformat()
    semaine = sum(l.get("gain", 0) for h in historique if lundi <= h["jour"] < jour for l in h["lignes"])
    retraite = semaine <= -RETRAITE * budget

    # 🗺️ le plan : 2 parts sur la bataille, 1 part pour chaque renfort (2 au plus), jamais le même match deux fois
    plan = []
    if bataille and not retraite:
        plan.append(dict(bataille, role="bataille", mise=round(2 * part * 2) / 2))
        pris = set(bataille["ids"])
        for k in sorted(cands, key=lambda k: (-k["retour"], -k["proba"])):
            if len(plan) >= 3 or k is bataille or pris & set(k["ids"]) or _refus(k, PRIX_RENFORT):
                continue
            plan.append(dict(k, role="renfort", mise=max(1.0, round(part * 2) / 2)))
            pris |= set(k["ids"])
    engage = sum(p["mise"] for p in plan)

    # 🛡️ les favoris les plus sûrs (renseignement, hors budget)
    tp = terrain.get("prudence") or {}
    favoris = [{"nom": f"{r['domicile']}–{r['exterieur']}", "pari": r["issue"], "note": r["note"],
                "cote": round(r["cote"], 2) if r.get("cote") else None, "bookmaker": r.get("bookmaker"),
                "proba": round(r["proba"], 3), "debut": r["debut"]}
               for r in (prudence_picks or []) if r.get("jouable")][:3]

    # l'historique : le plan du jour remplace l'ancien tant qu'aucun match n'a commencé
    h_jour = next((h for h in historique if h["jour"] == jour), None)
    fige = h_jour and any(datetime.fromisoformat(l["debut"].replace("Z", "+00:00")) <= maintenant for l in h_jour["lignes"])
    if not fige:
        historique = [h for h in historique if h["jour"] != jour]
        if plan:
            historique.append({"jour": jour, "lignes": [{"cle": p["cle"], "nom": p["nom"], "role": p["role"], "mise": p["mise"],
                                                         "cote": p["cote"], "debut": p["debut"]} for p in plan]})
    historique = historique[-120:]
    avance, conseil_avance = _coups_avance(jours_suivants or [], terrain, bataille)
    reste_semaine = round(7 * budget + semaine - sum(l["mise"] for h in historique if lundi <= h["jour"] < jour
                                                     for l in h["lignes"] if not l.get("statut")), 2)

    out = {"jour": jour, "budget": budget, "engage": engage, "reserve": round(budget - engage, 2),
           "bataille": next((p for p in plan if p["role"] == "bataille"), None) if not retraite else None,
           "candidat_bataille": bataille, "plan": plan, "retraite": retraite, "semaine": round(semaine, 2),
           "ecartes": [{"nom": k["nom"], "cote": k["cote"], "raison": k["refus"]} for k in cands
                       if k["refus"] and k["cle"] not in {p["cle"] for p in plan}],
           "favoris": favoris, "avance": avance, "conseil_avance": conseil_avance,
           "reste_semaine": reste_semaine,
           "favoris_bilan": {"n": tp.get("n", 0), "gagnes": tp.get("gagnes", 0),
                             "roi": round(tp["roi"], 3) if tp.get("roi") is not None else None},
           "bilan": _bilan(historique), "historique": historique}
    out["phrase"] = phrase(out)
    if chemin:
        chemin.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def phrase(s):
    """Le conseil du stratège en une phrase (site et résumé du matin)."""
    if s["retraite"]:
        return (f"🏳️ Retraite : la semaine a déjà perdu {_euros(-s['semaine'])}. "
                "On garde ses troupes jusqu'à lundi.")
    b = s["bataille"]
    suite = f" 🔭 {s['conseil_avance'][0].upper()}{s['conseil_avance'][1:]}." if s.get("conseil_avance") else ""
    if not b:
        return "🧘 Pas de bataille aujourd'hui : aucun ticket n'est en position de force." + (suite or " Garde tes munitions.")
    m = ", ".join(x["nom"].split("–")[0] for x in b["matchs"])
    return (f"⚔️ Bataille du jour : {b['nom']} (cote {_f(b['cote'])} : {m}), "
            f"{_euros(b['mise'])}, avant {_heure(b['debut'])}." + suite)


def html(s):
    """La section du site."""
    if not s:
        return ""
    e = lambda x: _html.escape(str(x))
    lignes = ""
    for p in s["plan"]:
        r = "⚔️ Bataille" if p["role"] == "bataille" else "🛡️ Renfort"
        lignes += (f'<li><b>{r} · {e(p["nom"])}</b> — cote {_f(p["cote"])}, {round(p["proba"] * 100)} % de chances, '
                   f'<b>{_euros(p["mise"])}</b>, avant {_heure(p["debut"])}'
                   f'<small>{e(" · ".join(x["nom"] + " : " + x["pari"] for x in p["matchs"]))}</small></li>')
    plan = (f'<ul class="strat-plan">{lignes}</ul><p class="strat-n">Engagé : <b>{_euros(s["engage"])}</b> · '
            f'en réserve : {_euros(s["reserve"])} (budget du jour {_euros(s["budget"])})</p>') if lignes else ""
    ec = "".join(f"<li>{e(x['nom'])} (cote {_f(x['cote'])}) : {e(x['raison'])}</li>" for x in s["ecartes"][:6])
    ec = f'<details class="strat-ec"><summary>Tickets écartés et pourquoi</summary><ul>{ec}</ul></details>' if ec else ""
    av = "".join(f'<li><b>{e(a["nom_jour"].capitalize())}</b> : '
                 + (f'{e(a["coup"]["nom"])}, cote {_f(a["coup"]["cote"])} ({_f(a["coup"]["retour"])} € rendus pour 1 €)'
                    if a["coup"] else "pas de coup en position de force pour l'instant") + "</li>" for a in s.get("avance", []))
    av = (f'<h3>🔭 Les coups d\'avance</h3><ul class="strat-fav">{av}</ul>'
          f'<p class="strat-n">Budget de la semaine encore disponible : {_euros(max(0, s.get("reste_semaine", 0)))}. '
          "Les tickets des jours suivants peuvent encore changer d'ici là.</p>") if av else ""
    fb = s["favoris_bilan"]
    fav = "".join(f'<li><b>{e(f["nom"])}</b> : {e(f["pari"])} · note {_f(f["note"], 1)}/10'
                  f'{" · cote " + _f(f["cote"]) + " chez " + e(f["bookmaker"]) if f.get("cote") else ""} · avant {_heure(f["debut"])}</li>'
                  for f in s["favoris"])
    fav = (f'<h3>🛡️ Les favoris les plus sûrs</h3><ul class="strat-fav">{fav}</ul>'
           f'<p class="strat-n">Sur le carnet : {fb["gagnes"]} gagnés sur {fb["n"]}'
           + (f', rendement {fb["roi"] * 100:+.0f} %' if fb["roi"] is not None else "")
           + ". Sûr ne veut pas dire rentable : hors budget, petite mise si tu veux un ticket « sécurité ».</p>") if fav else ""
    b = s["bilan"]["plan"]
    bil = (f'<p class="strat-n">Bilan du stratège : {b["gagnes"]} tickets gagnés sur {b["n"]}, '
           f'{"+" if b["gains"] >= 0 else ""}{_euros(b["gains"])} pour {_euros(b["mises"])} engagés.</p>') if b["n"] else \
        '<p class="strat-n">Bilan du stratège : premiers plans en cours, résultats dans quelques jours.</p>'
    return f"""<section class="strategie">
<h2>♟️ Le stratège <small>l'Art de la guerre appliqué aux paris</small></h2>
<p class="strat-phrase">{e(s["phrase"])}</p>
{plan}{ec}{av}{fav}{bil}
<p class="note">Ses règles : ne combattre qu'en position de force (le prix paie le risque, le type de ticket gagne sur la durée, ni l'IA ni l'analyste contre) ·
jamais deux tickets sur le même match · un budget fixe par jour, le reste en réserve · retraite jusqu'à lundi si la semaine a perdu {RETRAITE} budgets.</p>
</section>"""


CSS = """
.strategie { margin:14px 0; padding:12px 14px; border-radius:14px; border:1px solid rgba(127,127,127,.25); background:rgba(127,127,127,.06); }
.strategie h3 { font-size:15px; margin:12px 0 4px; }
.strat-phrase { font-size:15px; font-weight:600; margin:6px 0 8px; }
.strat-plan, .strat-fav, .strat-ec ul { margin:4px 0; padding-left:18px; font-size:14px; }
.strat-plan li, .strat-fav li { margin:4px 0; }
.strat-plan small { display:block; color:var(--muted); }
.strat-n { font-size:13px; color:var(--muted); margin:4px 0; }
.strat-ec { font-size:13px; margin:6px 0; }
"""
