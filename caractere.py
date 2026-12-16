"""💪 Le caractère des équipes, lu dans leurs derniers matchs (ESPN, gratuit).

Deux choses que les résultats seuls ne montrent pas :

1. 🎯 Domine sans marquer : l'équipe a le ballon et tire plus que l'adversaire, mais marque peu
   par rapport à ses tirs cadrés (maladresse ou malchance). À l'inverse, 🍀 réaliste : elle marque
   beaucoup avec peu d'occasions (souvent de la chance qui finit par tourner).
2. Le caractère quand le score bouge :
   - 💪 répond vite : quand elle encaisse, elle remarque dans le quart d'heure ; 😶 accuse le coup : presque jamais ;
   - 🔒 tue le match : quand elle mène, elle en remet un avant d'être rejointe ; 🫠 se fait rattraper : elle mène puis se fait rejoindre ;
   - 🔄 revient au score : quand elle encaisse en premier, elle prend souvent au moins le nul.

Pour chaque équipe du jour, on lit la fiche ESPN (tirs, possession, minute de chaque but) de ses 8 derniers
matchs joués. Les fiches sont gardées dans data/fiches.json : chaque match n'est lu qu'une fois.
Les fiches des anciens paris du carnet sont lues petit à petit, pour que le chasseur de fautes puisse
vérifier si ces signaux font vraiment gagner ou perdre (ils ne changent pas les tickets sans preuve).
"""
import json
import time
from pathlib import Path

FICHIER = Path(__file__).parent / "data" / "fiches.json"
N_MATCHS, N_MIN = 8, 4          # matchs lus par équipe, minimum pour juger
MAX_AUJ, MAX_PASSE = 250, 150   # fiches lues par passage : équipes du jour, puis anciens paris

_CACHE = {}


def charger():
    if "f" not in _CACHE:
        try:
            _CACHE["f"] = json.loads(FICHIER.read_text(encoding="utf-8"))
        except Exception:
            _CACHE["f"] = {}
    return _CACHE["f"]


def sauver():
    FICHIER.write_text(json.dumps(charger(), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# ---------------------------------------------------------------- lecture d'une fiche ESPN
def _stats(sm, tid):
    for t in (sm.get("boxscore") or {}).get("teams", []):
        if str((t.get("team") or {}).get("id")) == str(tid):
            out = {}
            for s in t.get("statistics", []):
                if s.get("name") in ("totalShots", "shotsOnTarget", "possessionPct"):
                    try:
                        out[s["name"]] = float(s.get("displayValue") or 0)
                    except (TypeError, ValueError):
                        pass
            return out
    return {}


def lire_fiche(sm, h_id, a_id, score):
    """Résumé compact d'une fiche ESPN : tirs / cadrés / possession des deux équipes et buts dans l'ordre.
    Les buts ne sont gardés que s'ils redonnent exactement le score final (sinon la chronologie est douteuse)."""
    sh, sa = _stats(sm, h_id), _stats(sm, a_id)
    fiche = {}
    if sh.get("totalShots") or sa.get("totalShots"):
        fiche["t"] = [sh.get("totalShots", 0), sa.get("totalShots", 0)]
        fiche["c"] = [sh.get("shotsOnTarget", 0), sa.get("shotsOnTarget", 0)]
        if sh.get("possessionPct") or sa.get("possessionPct"):
            fiche["p"] = [sh.get("possessionPct", 0), sa.get("possessionPct", 0)]
    buts = []
    for k in sm.get("keyEvents") or []:
        ty = str((k.get("type") or {}).get("type") or "").lower()
        if k.get("shootout") or not (k.get("scoringPlay") or ty.startswith("goal") or "own-goal" in ty):
            continue
        tid = str((k.get("team") or {}).get("id"))
        if tid not in (str(h_id), str(a_id)):
            continue
        per = int((k.get("period") or {}).get("number") or 1)
        if per > 4:      # tirs au but
            continue
        sec = float((k.get("clock") or {}).get("value") or 0)
        buts.append([per, sec, "h" if tid == str(h_id) else "a", "own" in ty])
    buts.sort(key=lambda b: (b[0], b[1]))
    try:
        gh, ga = map(int, score.split("-"))
    except (AttributeError, ValueError):
        gh = ga = None

    def compte(bb):
        return sum(b[2] == "h" for b in bb), sum(b[2] == "a" for b in bb)
    if gh is not None and compte(buts) != (gh, ga):
        # ESPN range parfois le but contre son camp du côté de l'équipe qui l'a marqué : on le retourne
        inv = [[p, s, ("a" if c == "h" else "h") if og else c, og] for p, s, c, og in buts]
        buts = inv if compte(inv) == (gh, ga) else None
    if buts is not None:
        fiche["b"] = [[round(s / 60), c] for _, s, c, _ in buts]
    return fiche


def _get_fiche(get, eid, ligue=None):
    for slug in ("all", ligue):
        if not slug:
            continue
        try:
            sm = get(f"{_base()}/{slug}/summary?event={eid}")
            if sm.get("boxscore") or sm.get("keyEvents"):
                return sm
        except Exception:
            continue
    return None


def _base():
    import direct
    return direct.BASE


# ---------------------------------------------------------------- mise à jour (sur GitHub, chaque matin)
def _derniers(idx, tid, avant, n=N_MATCHS):
    """Les n derniers matchs joués d'une équipe avant la date : [(id, match)], du plus récent au plus ancien."""
    out = []
    for eid, x in idx["matchs"].items():
        if x.get("s") and x.get("d") and x["d"][:16] < avant[:16] and tid in (x["h"], x["a"]):
            out.append((x["d"], eid, x))
    out.sort(reverse=True)
    return [(eid, x) for _, eid, x in out[:n]]


def _par_equipe(idx):
    """Index équipe -> matchs joués (pour ne pas parcourir les 20 000 matchs à chaque équipe)."""
    par = {}
    for eid, x in idx["matchs"].items():
        if x.get("s") and x.get("d"):
            par.setdefault(x["h"], []).append((x["d"], eid, x))
            par.setdefault(x["a"], []).append((x["d"], eid, x))
    for v in par.values():
        v.sort(reverse=True)
    return par


def derniers(par, tid, avant, n=N_MATCHS):
    return [(eid, x) for d, eid, x in par.get(str(tid), []) if d[:16] < avant[:16]][:n]


def trouver(idx, m):
    """Le match ESPN d'une analyse : son lien ESPN, sinon on le cherche dans l'archive (tous championnats et coupes)
    par la date (±3 h) et le nom des deux équipes. Sert quand la compétition n'est pas reliée (coupes, etc.)."""
    esp = m.get("espn") or {}
    if esp.get("id") and str(esp["id"]) in idx["matchs"]:
        return esp
    debut = (m.get("debut") or "")[:16]
    if not debut:
        return None
    from datetime import datetime
    from stats import _ressemblance
    try:
        t0 = datetime.fromisoformat(debut.replace("Z", ""))
    except ValueError:
        return None
    meilleur, score = None, 0.0
    for eid, x in idx["matchs"].items():
        d = (x.get("d") or "")[:16]
        if d[:10] not in (debut[:10], (t0.date().isoformat())):
            continue
        try:
            if abs((datetime.fromisoformat(d.replace("Z", "")) - t0).total_seconds()) > 3 * 3600:
                continue
        except ValueError:
            continue
        sc = min(_ressemblance(m.get("domicile", ""), x.get("hn") or ""), _ressemblance(m.get("exterieur", ""), x.get("an") or ""))
        if sc > score:
            meilleur, score = eid, sc
    return {"ligue": "all", "id": meilleur} if meilleur and score >= 0.6 else None


def maj(analyses, carnet, idx, get=None, pause=0.05):
    """Lit les fiches ESPN qui manquent : d'abord les 8 derniers matchs des équipes du jour,
    puis ceux des équipes des anciens paris du carnet (pour le test). Ne plante jamais l'appli."""
    if get is None:
        import direct
        get = direct._get
    fiches = charger()
    par = _par_equipe(idx)
    journal = {"lues": 0, "vides": 0, "erreurs": 0, "passe": 0}

    def lire(eid, x, ligue, budget_cle, budget):
        if eid in fiches or journal[budget_cle] >= budget:
            return
        sm = _get_fiche(get, eid, ligue)
        journal[budget_cle] += 1
        if sm is None:
            journal["erreurs"] += 1
            return
        f = lire_fiche(sm, x["h"], x["a"], x["s"])
        fiches[eid] = f
        journal["vides"] += not f
        time.sleep(pause)

    journal["lues_auj"] = 0
    for m in analyses:
        esp = trouver(idx, m) or {}
        ev = idx["matchs"].get(str(esp.get("id")))
        if not ev or m.get("deja_commence"):
            continue
        for tid in (ev["h"], ev["a"]):
            for eid, x in derniers(par, tid, m.get("debut") or ev["d"]):
                lire(eid, x, esp.get("ligue"), "lues_auj", MAX_AUJ)
    # les anciens paris, du plus récent au plus ancien : de quoi tester les signaux
    vus = set()
    for p in sorted(carnet or [], key=lambda p: p.get("jour") or "", reverse=True):
        for j in p.get("jambes") or []:
            esp = j.get("espn") or {}
            ev = idx["matchs"].get(str(esp.get("id")))
            if not ev or esp.get("id") in vus:
                continue
            vus.add(esp.get("id"))
            for tid in (ev["h"], ev["a"]):
                for eid, x in derniers(par, tid, j.get("date") or ev["d"]):
                    lire(eid, x, esp.get("ligue"), "passe", MAX_PASSE)
        if journal["passe"] >= MAX_PASSE:
            break
    journal["lues"] = journal["lues_auj"] + journal["passe"]
    journal["total"] = len(fiches)
    if journal["lues"]:
        sauver()
    return journal


# ---------------------------------------------------------------- le profil d'une équipe
def profil(par, tid, avant, fiches=None):
    """Chiffres et étiquettes d'une équipe sur ses derniers matchs avant la date (None si trop peu de fiches)."""
    fiches = charger() if fiches is None else fiches
    tid = str(tid)
    tirs = cad = poss = buts = tirs_c = n_st = n_poss = 0
    enc_eval = repond = mene = tue = rattrapee = encaisse_1er = revient = n_b = 0
    for eid, x in derniers(par, tid, avant):
        f = fiches.get(eid)
        if not f:
            continue
        moi = 0 if x["h"] == tid else 1
        cote = "h" if moi == 0 else "a"
        g = list(map(int, x["s"].split("-")))
        if f.get("t"):
            n_st += 1
            tirs += f["t"][moi]; tirs_c += f["t"][1 - moi]; cad += f["c"][moi]; buts += g[moi]
            if f.get("p"):
                poss += f["p"][moi]; n_poss += 1
        b = f.get("b")
        if b is None:
            continue
        n_b += 1
        # 💪 réponse : après chaque but encaissé (avant la 80e), remarque-t-elle dans le quart d'heure ?
        for i, (mn, c) in enumerate(b):
            if c != cote and mn < 80:
                enc_eval += 1
                repond += any(c2 == cote and mn <= mn2 <= mn + 15 for mn2, c2 in b[i + 1:])
        # 🔒 / 🫠 quand elle mène
        sc = [0, 0]
        a_mene = a_tue = a_rattrape = False
        for mn, c in b:
            sc[0 if c == "h" else 1] += 1
            avance = sc[moi] - sc[1 - moi]
            if avance >= 1 and not a_mene:
                a_mene = True
            elif a_mene and not a_rattrape and c == cote and avance >= 2:
                a_tue = True
            elif a_mene and avance <= 0:
                a_rattrape = True
        mene += a_mene; tue += a_tue and not a_rattrape; rattrapee += a_rattrape
        # 🔄 encaisse en premier
        if b and b[0][1] != cote:
            encaisse_1er += 1
            revient += g[moi] >= g[1 - moi]
    if n_st < N_MIN and n_b < N_MIN:
        return None
    out = {"n_stats": n_st, "n_buts": n_b, "etiquettes": []}
    et = out["etiquettes"]
    if n_st >= N_MIN:
        part = tirs / (tirs + tirs_c) if tirs + tirs_c else 0.5
        conv = buts / cad if cad else None
        out.update(tirs=round(tirs / n_st, 1), cadres=round(cad / n_st, 1), buts=round(buts / n_st, 1),
                   part_tirs=round(part, 2), possession=round(poss / n_poss) if n_poss else None,
                   conversion=round(conv, 2) if conv is not None else None)
        domine = part >= 0.55 or (n_poss and poss / n_poss >= 56)
        if domine and conv is not None and cad / n_st >= 3 and conv <= 0.22:
            et.append(("sterile", f"🎯 domine sans marquer : {out['tirs']:.0f} tirs ({out['cadres']:.0f} cadrés) par match "
                                  f"pour {out['buts']:.1f} but".replace(".", ",")))
        elif conv is not None and part <= 0.50 and cad >= 6 and conv >= 0.45:
            et.append(("realiste", f"🍀 réaliste : marque beaucoup avec peu d'occasions ({out['tirs']:.0f} tirs par match "
                                   f"pour {out['buts']:.1f} but), la chance peut tourner".replace(".", ",")))
    if n_b >= N_MIN:
        out.update(encaisses=enc_eval, repond=repond, mene=mene, tue=tue, rattrapee=rattrapee,
                   encaisse_1er=encaisse_1er, revient=revient)
        if enc_eval >= 3 and repond / enc_eval >= 0.40:
            et.append(("repond", f"💪 répond vite : a remarqué dans le quart d'heure {repond} fois sur {enc_eval} après avoir encaissé"))
        elif enc_eval >= 4 and repond / enc_eval <= 0.10:
            et.append(("accuse", f"😶 accuse le coup : n'a répondu vite que {repond} fois sur {enc_eval} après avoir encaissé"))
        if mene >= 3 and rattrapee / mene >= 0.40:
            et.append(("rattrapee", f"🫠 se fait rattraper : rejointe {rattrapee} fois sur {mene} matchs où elle menait"))
        elif mene >= 3 and tue / mene >= 0.50 and rattrapee / mene <= 0.25:
            et.append(("tueuse", f"🔒 tue le match : a creusé l'écart {tue} fois sur {mene} matchs où elle menait"))
        if encaisse_1er >= 3 and revient / encaisse_1er >= 0.50:
            et.append(("revient", f"🔄 revient au score : au moins le nul {revient} fois sur {encaisse_1er} après avoir encaissé en premier"))
    return out


def pour_match(idx, espn, avant, par=None):
    """{'dom': profil, 'ext': profil} pour un match relié à ESPN, ou None."""
    ev = idx["matchs"].get(str((espn or {}).get("id"))) if espn else None
    if not ev or not avant:
        return None
    par = par or _par_index(idx)
    d, x = profil(par, ev["h"], avant), profil(par, ev["a"], avant)
    return {"dom": d, "ext": x} if (d or x) else None


def _par_index(idx):
    if _CACHE.get("idx_id") != id(idx):
        _CACHE["par"], _CACHE["idx_id"] = _par_equipe(idx), id(idx)
    return _CACHE["par"]


def traits(car):
    """Signaux pour le chasseur de fautes (pari sur l'équipe qui reçoit)."""
    if not car:
        return []
    t = []
    for cote, pref in (("dom", "dom_"), ("ext", "ext_")):
        for k, _ in ((car.get(cote) or {}).get("etiquettes") or []):
            if k in ("sterile", "rattrapee", "tueuse", "repond", "accuse"):
                t.append(pref + k)
    return t


# ---------------------------------------------------------------- la conclusion en une phrase
_POINTS = {"repond": 1, "tueuse": 1, "revient": 1, "accuse": -1, "rattrapee": -1, "sterile": -1}


def conclusion(car, dom, ext):
    """🧠 En clair : ce que le caractère des deux équipes laisse attendre du match, en une ou deux phrases.
    C'est une lecture des derniers matchs : elle ne change pas les tickets tant que le chasseur de fautes
    n'a pas prouvé sur le carnet que ces signaux comptent."""
    if not car:
        return None
    et = {c: {k for k, _ in ((car.get(c) or {}).get("etiquettes") or [])} for c in ("dom", "ext")}
    nom = {"dom": dom, "ext": ext}
    if not et["dom"] and not et["ext"]:
        return None
    autre = {"dom": "ext", "ext": "dom"}
    phrases = []
    if "rattrapee" in et["dom"] and "rattrapee" in et["ext"]:
        phrases.append("Aucune des deux ne sait garder un avantage : un but d'avance ne sera jamais tranquille")
    if "repond" in et["dom"] and "repond" in et["ext"]:
        phrases.append("Les deux répondent vite quand elles encaissent : attends-toi à un match qui bouge")
    for c in ("dom", "ext"):
        a, b = nom[c], nom[autre[c]]
        if "tueuse" in et[c] and ({"accuse", "rattrapee"} & et[autre[c]]):
            phrases.append(f"Si {a} marque en premier, le match peut vite être plié : {b} a du mal à réagir")
        if "repond" in et[c] and "rattrapee" in et[autre[c]] and "rattrapee" not in et["dom"] & et["ext"]:
            phrases.append(f"Si {b} ouvre le score, ce n'est pas fini : {a} répond vite et {b} se fait souvent rejoindre")
        if "sterile" in et[c]:
            phrases.append(f"{a} risque d'avoir le ballon et des occasions sans les mettre au fond"
                           + (f", et {b} répond vite quand elle encaisse" if "repond" in et[autre[c]] else ""))
        if "realiste" in et[c]:
            phrases.append(f"{a} marque beaucoup avec peu d'occasions ces temps-ci : ça peut s'arrêter")
        if "accuse" in et[c] and "tueuse" not in et[autre[c]]:
            phrases.append(f"Si {a} encaisse, elle réagit rarement")
        if "revient" in et[c] and "accuse" not in et[c] and "rattrapee" not in et[autre[c]]:
            phrases.append(f"{a} ne lâche pas quand elle est menée")
    pts = {c: sum(_POINTS.get(k, 0) for k in et[c]) for c in ("dom", "ext")}
    ecart = pts["dom"] - pts["ext"]
    if abs(ecart) >= 2:
        fort = "dom" if ecart > 0 else "ext"
        verdict = f"Côté caractère, avantage {nom[fort]}"
    elif phrases:
        verdict = None
    else:
        return None
    vus, uniques = set(), []
    for p in phrases:
        if p not in vus:
            vus.add(p); uniques.append(p)
    texte = ". ".join(uniques[:2])
    if verdict:
        texte = f"{verdict}. {texte}" if texte else verdict
    return texte.rstrip(".") + "."


# ---------------------------------------------------------------- 🔬 l'analyse avant de lâcher un pari maison
FICHIER_BILAN = Path(__file__).parent / "data" / "caractere_bilan.json"


def charger_bilan():
    if "bilan" not in _CACHE:
        try:
            _CACHE["bilan"] = json.loads(FICHIER_BILAN.read_text(encoding="utf-8"))
        except Exception:
            _CACHE["bilan"] = {}
    return _CACHE["bilan"]


def analyse_pari(m, court, proba, cote, bilan=None):
    """🔬 Avant de lâcher un pari maison, on le passe aux mêmes analyses que les tickets :
    1. les bookmakers sont d'accord : au moins 5 bookmakers, références d'accord entre elles,
       (le prix est jugé à part : cote minimum du pari maison, rendement du crible) ;
    2. l'actu : l'IA n'a pas dit d'éviter le match, pas d'alerte « match piège » ;
    3. le caractère, jugé par le bilan de tes paris (data/caractere_bilan.json) : seul un signal PROUVÉ contre retire le pari ;
       un signal pas encore prouvé est affiché comme tendance, sans bloquer.
    Renvoie {'verdict': 'jouer' | 'surveiller' | 'retire', 'pour': [...], 'contre': [...]}."""
    pour, contre, tendances, retire = [], [], [], False
    # 1. bookmakers
    nb, ec = m.get("nb_bookmakers", 0), m.get("ecart_refs", 0) or 0
    if nb < 5:
        contre.append(f"seulement {nb} bookmakers : prix pas fiable"); retire = True
    elif ec > 0.03:
        contre.append("les bookmakers ne sont pas d'accord entre eux sur ce match"); retire = True
    else:   # le prix lui-même est jugé à part (cote minimum du pari maison, rendement du crible)
        pour.append(f"{nb} bookmakers d'accord sur ses chances ({proba:.0%})")
    # 1 bis. 📌 l'avis de Pinnacle, le bookmaker le plus fiable (sa marge retirée)
    pin = ((m.get("probas_bk") or {}).get("pinnacle") or {}).get(court)
    if pin is None:
        tendances.append("Pinnacle ne propose pas ce match")
    else:
        rend = pin * cote - 1
        txt = (f"📌 Pinnacle (le plus fiable) : {pin:.0%} de chances, cote juste {1 / pin:.2f}, "
               f"rendement attendu à {cote:.2f} : {rend:+.0%}").replace(".", ",")
        if pin <= proba - 0.05:
            contre.append(txt + " — Pinnacle y croit nettement moins que les autres")
        elif pin >= proba - 0.01:
            pour.append(txt + " — Pinnacle est d'accord")
        else:
            tendances.append(txt + " — Pinnacle un peu moins optimiste")
    # 2. actu
    if (m.get("verdict_ia") or {}).get("verdict") == "eviter":
        contre.append("l'IA a lu l'actu et dit d'éviter ce match"); retire = True
    elif (m.get("verdict_ia") or {}).get("verdict") == "jouer":
        pour.append("l'IA a lu l'actu et valide")
    if (m.get("pieges") or {}).get(court):
        contre.append("alerte « match piège »")
    # 3. caractère jugé par le bilan
    car = m.get("caractere") or {}
    bilan = charger_bilan() if bilan is None else bilan
    sig = {(r["qui"], r["signal"]): r for r in (bilan.get("signaux") or []) if r.get("type") == "victoire"}
    base = sig.get(("tous", "")) or {}
    roi_base = base.get("roi", 0)
    moi, lui = ("dom", "ext") if court in ("1", "1N") else ("ext", "dom")
    for cote_eq, qui in ((moi, "équipe jouée"), (lui, "adversaire")):
        for k, _ in ((car.get(cote_eq) or {}).get("etiquettes") or []):
            r = sig.get((qui, k))
            if not r:
                continue
            txt = ("elle " if qui == "équipe jouée" else "l'adversaire ") + r["nom"]
            d = r["reussite"] - r["annoncee"]
            if r.get("prouve") and d < 0:
                contre.append(f"✅ prouvé : quand {txt}, tes paris perdent ({r['reussite']:.0%} gagnés pour {r['annoncee']:.0%} prévus)")
                retire = True
            elif r.get("prouve") and d > 0:
                pour.append(f"✅ prouvé : quand {txt}, tes paris gagnent plus ({r['reussite']:.0%} pour {r['annoncee']:.0%} prévus)")
            elif r["n"] >= 100 and abs(r["roi"] - roi_base) >= 0.05:
                # pas encore prouvé : affiché comme tendance, ne bloque pas le pari (testé le 16/12 sur 1 387 paris :
                # écart réel mais le hasard fait aussi bien 1 fois sur 5, et aucun écart sur le pari maison)
                tendances.append(f"quand {txt}, tes paris rapportent {'moins' if r['roi'] < roi_base else 'plus'} "
                                 f"({r['roi']:+.0%} sur {r['n']} paris, moyenne {roi_base:+.0%}, pas encore prouvé)")
    verdict = "retire" if retire else ("surveiller" if contre else "jouer")
    return {"verdict": verdict, "pour": pour, "contre": contre, "tendances": tendances}
