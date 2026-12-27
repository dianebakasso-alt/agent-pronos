"""Fabrique la page web (une seule page, pensée pour le téléphone)."""
import json
import shutil
from collections import OrderedDict
from pathlib import Path
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from moteur import LIBELLES_BUTS
import strategie
from ecussons import championnat, couleur_ligue, ecusson

PARIS = ZoneInfo("Europe/Paris")
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


# L'utilisatrice veut voir seulement les tickets « Gros gain » sur la page Aujourd'hui.
# Mettre False pour retrouver tous les tickets (prudent, équilibré, mixte, paris simples…).
GROS_GAIN_SEUL = True
NOMS_JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def nom_jour(cle):
    d = datetime.strptime(cle, "%Y-%m-%d")
    return f"{NOMS_JOURS[d.weekday()]} {d.day}"


def e(x):
    return escape(str(x))


def heure(iso_str):
    d = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(PARIS)
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} · {d:%H:%M}"


def euros(x, signe=False):
    s = f"{x:+.2f}" if signe else f"{x:.2f}"
    return s.replace(".", ",").replace(",00", "") + " €"


def pct(x, signe=False):
    return (f"{x * 100:+.1f}" if signe else f"{x * 100:.0f}").replace(".", ",") + " %"


BOUTON_JOUE = """<div class="joue"><button class="btn-joue" onclick="ouvrirJoue(this)">✍️ J'ai joué ce pari</button>
      <div class="joue-f" hidden><label>Mise <input type="number" inputmode="decimal" step="0.5" min="0" class="j-mise"> €</label>
        <label>Cote <input type="number" inputmode="decimal" step="0.01" min="1" class="jj-cote"></label>
        <button onclick="enregistrerJoue(this)">Enregistrer</button></div></div>"""

AVIS = {
    "confirme": ("ok", "L'actu confirme"),
    "prudence": ("warn", "Prudence"),
    "eviter": ("bad", "À éviter"),
}


def barre_probas(m, surligne=None):
    segs = ""
    for i in m["issues"]:
        cls = {"1": "s1", "N": "sn", "2": "s2"}[i["court"]]
        on = " on" if i["court"] == surligne else ""
        lab = f'<em>{i["court"]} · {pct(i["proba"])}</em>' if i["proba"] >= 0.13 else ""
        segs += f'<span class="{cls}{on}" style="flex:{i["proba"]:.3f}">{lab}</span>'
    return f'<div class="barre-p">{segs}</div>'


def favori(m):
    """'1' ou '2' si une équipe est nettement favorite, sinon None."""
    p = {i["court"]: i["proba"] for i in m["issues"]}
    if not p:
        return None
    k = max(p, key=p.get)
    return k if k in ("1", "2") and p[k] >= 0.40 else None


def affiche(m, grand=False):
    t = 56 if grand else 42
    d = datetime.fromisoformat(m["debut"].replace("Z", "+00:00")).astimezone(PARIS)
    jour = f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"
    esp = m.get("espn") or {}
    data = (f' data-espn="{e(esp["ligue"])}|{e(esp["id"])}"' if esp else "") + f' data-mid="{e(m["id"])}" data-dom="{e(m["domicile"])}" data-ext="{e(m["exterieur"])}" data-ko="{e(m["debut"])}"'
    fav = favori(m)
    pr = {i["court"]: i["proba"] for i in m["issues"]}

    def cote_eq(nom, k):
        f = fav == k
        pill = f'<em class="pill">⭐ Favori {pct(pr[k])}</em>' if f else f'<em class="pill pill-o">{pct(pr.get(k, 0))}</em>'
        return f"""<div class="eq eq{k}{' fav' if f else ''}"><div class="ecu-w">{ecusson(nom, t)}</div><span>{e(nom)}</span>{pill}</div>"""

    return f"""<div class="affiche{' grande' if grand else ''}"{data}>
        {cote_eq(m["domicile"], "1")}
        <div class="ko"><i class="vs">VS</i><b class="ko-h">{d:%H:%M}</b><small class="ko-j">{jour}</small><em class="cd" data-ko="{e(m["debut"])}"></em></div>
        {cote_eq(m["exterieur"], "2")}
      </div>"""


def tag_champ(m):
    drap, nom = championnat(m.get("sport_key", ""), m["championnat"])
    return f'<span class="champ"><i>{drap}</i>{e(nom)}</span>'


def _nb(v):
    return f"{v:.1f}".replace(".", ",")


def _forme_txt(nom, f):
    v = f["forme"].count("V")
    n = len(f["forme"])
    if not n:
        return ""
    if v >= 4 or f["points"] >= 11:
        return f"{nom} est en forme ({v} victoires sur {n})"
    if v == 0 and f["forme"].count("N") <= 1:
        return f"{nom} est en crise (aucune victoire sur {n})"
    if v <= 1:
        return f"{nom} gagne peu ({v} victoire sur {n})"
    return ""


def pourquoi_1n2(m, court, cote=None, bk=None, valeur=True):
    """Une à deux phrases simples qui expliquent un pari 1-N-2."""
    i = next((x for x in m["issues"] if x["court"] == court), None)
    if not i:
        return ""
    p = i["proba"]
    morceaux = []
    if valeur and cote:
        morceaux.append(f"La cote {cote:.2f}{' chez ' + bk if bk else ''} paie plus que le vrai risque : "
                        f"{pct(p)} de chances, soit une cote juste de {1 / p:.2f}")
    else:
        morceaux.append(f"{pct(p)} de chances selon le marché")
    st, b = m.get("stats"), m.get("buts")
    if st:
        d, x, f = st["domicile"], st["exterieur"], st["face"]
        if court in ("1", "2"):
            (moi, fm), (lui, fl) = ((m["domicile"], d), (m["exterieur"], x)) if court == "1" else ((m["exterieur"], x), (m["domicile"], d))
            t_moi, t_lui = _forme_txt(moi, fm), _forme_txt(lui, fl)
            morceaux += [z for z in (t_moi if "est en forme" in t_moi else "", t_lui if "crise" in t_lui or "gagne peu" in t_lui else "") if z]
        else:
            if f["n"] >= 3 and f["nuls"] >= 2:
                morceaux.append(f"face-à-face serrés : {f['nuls']} nuls sur les {f['n']} derniers")
            if abs(d["points"] - x["points"]) <= 3 and d["forme"] and x["forme"]:
                morceaux.append("deux équipes de niveau proche en ce moment")
    if court == "N" and b and b["total"] < 2.45:
        morceaux.append(f"peu de buts attendus ({_nb(b['total'])})")
    a = (m.get("avis") or {}).get("avis")
    if a == "confirme":
        morceaux.append("l'actu va dans le même sens")
    elif a == "eviter":
        morceaux.append("mais l'actu le déconseille")
    texte = " ; ".join(morceaux[:3])
    return texte[0].upper() + texte[1:] + "." if texte else ""


def pourquoi_buts(m, marche):
    b, st = m.get("buts"), m.get("stats")
    if not b:
        return ""
    if marche in ("plus25", "btts", "plus15"):
        t = f"{_nb(b['total'])} buts attendus ({_nb(b['lh'])} pour {m['domicile']}, {_nb(b['la'])} pour {m['exterieur']})"
        if st and min(st["domicile"]["buts_pour"], st["exterieur"]["buts_pour"]) >= 1.3:
            t += " ; les deux attaques marquent régulièrement"
    else:
        t = f"seulement {_nb(b['total'])} buts attendus : match plutôt fermé"
        if st and max(st["domicile"]["buts_contre"], st["exterieur"]["buts_contre"]) <= 1.0:
            t += " ; deux défenses solides"
    return t[0].upper() + t[1:] + "."


def carte_value(m):
    v = m["value"]
    avis_html = ""
    a = m.get("avis")
    if a:
        cls, titre = AVIS.get(a.get("avis"), AVIS["prudence"])
        points = "".join(f"<li>{e(p)}</li>" for p in a.get("points", [])[:5])
        avis_html = f"""
      <div class="avis {cls}">
        <div class="avis-t">{titre}</div>
        <p>{e(a.get("resume", ""))}</p>
        {f'<ul>{points}</ul>' if points else ''}
      </div>"""
    return f"""
    <article style="--lig:{couleur_ligue(m.get('sport_key', ''))}" class="carte value{' barre' if a and a.get('avis') == 'eviter' else ''}" data-poids="{0 if a and a.get('avis') == 'eviter' else v['mise']}" data-cote="{v['cote']:.2f}" data-pari="{e(json.dumps({"type": "simple", "id": m["id"], "date": m["debut"], "match": m["domicile"] + " – " + m["exterieur"], "pari": v["issue"], "court": v["court"], "cote": v["cote"], "bk": v["bookmaker"]}, ensure_ascii=False))}">
      <div class="meta">{tag_champ(m)}<span class="badge c-{e(v["confiance"]).lower()}">Confiance {e(v["confiance"]).lower()}</span></div>
      {affiche(m, grand=True)}
      {barre_probas(m, v["court"])}
      {bloc_stats(m)}
      {bloc_buts(m)}
      <div class="pari">
        <div><div class="lbl">Le pari</div><div class="choix">{e(v["issue"])}</div></div>
        <div class="cote"><div class="lbl">Cote</div><div class="num">{v["cote"]:.2f}</div>
          <div class="bk">chez {e(v["bookmaker"])}</div></div>
      </div>
      <div class="calc" hidden></div>
      <div class="grille">
        <div><span>Proba marché</span><b>{pct(v["proba"])}</b></div>
        <div><span>Cote juste</span><b>{v["cote_juste"]:.2f}</b></div>
        <div><span>Avantage</span><b class="vert">{pct(v["edge"], True)}</b></div>
      </div>
      <p class="pq">💡 {e(pourquoi_1n2(m, v["court"], v["cote"], v["bookmaker"]))}</p>
      <div class="src">Réf. : {e(m["source_proba"])} · {m["nb_bookmakers"]} bookmakers comparés</div>{avis_html}
      {BOUTON_JOUE}
    </article>"""


def bloc_alertes(m):
    """Note de force maison, alertes « match piège » et compos (tout est gratuit)."""
    lignes = []
    fo = m.get("force")
    if fo:
        p = fo["p"]
        mk = {i["court"]: i["proba"] for i in m["issues"]}
        d1, d2 = p["1"] - mk.get("1", 0), p["2"] - mk.get("2", 0)
        if max(abs(d1), abs(d2)) < 0.05:
            avis = "même avis que les bookmakers."
        else:
            qui = m["domicile"] if d1 > d2 else m["exterieur"]
            avis = f"l'expert voit <b>{e(qui)}</b> plus fort que les bookmakers."
        lignes.append(f'<li>💪 <b>Note de force</b> (classement maison sur les 2 dernières saisons) : '
                      f'{e(m["domicile"])} {fo["rang_dom"]}<sup>e</sup>, {e(m["exterieur"])} {fo["rang_ext"]}<sup>e</sup> sur {fo["nb"]}.<br>'
                      f'Selon lui : {e(m["domicile"])} {p["1"] * 100:.0f} % · nul {p["N"] * 100:.0f} % · {e(m["exterieur"])} {p["2"] * 100:.0f} % '
                      f'(bookmakers : {mk.get("1", 0) * 100:.0f} / {mk.get("N", 0) * 100:.0f} / {mk.get("2", 0) * 100:.0f} %) → {avis}'
                      f'<br><small>Simple info : les bookmakers restent plus fiables, ça ne change pas les tickets.</small></li>')
    for c, nom in (("1", m["domicile"]), ("2", m["exterieur"])):
        for r in (m.get("pieges") or {}).get(c, []):
            lignes.append(f'<li class="pg">🪤 <b>Si tu joues {e(nom)}</b> : {e(r)}</li>')
    cp = m.get("compos") or {}
    for c, nom in (("1", m["domicile"]), ("2", m["exterieur"])):
        x = cp.get(c)
        if x and x.get("titulaires"):
            lignes.append(f'<li>📋 <b>Compo {e(nom)}</b> : {x["changements"]} changement(s) par rapport au dernier match'
                          + (f' · absents : {e(", ".join(x["absents"][:4]))}' if x.get("absents") else "") + "</li>")
    if not lignes:
        return ""
    return '<ul class="alertes">' + "".join(lignes) + "</ul>"


def ligne_match(m):
    vcourt = m["value"]["court"] if m["value"] else None
    cases = ""
    for i in m["issues"]:
        cls = "case val" if i["court"] == vcourt else "case"
        if i["court"] == favori(m):
            cls += " fav"
        cases += f"""<button class="{cls}" data-ajout="{e(m["id"])}|{i["court"]}"><span class="k">{i["court"]}</span>
          <b>{i["cote"]:.2f}</b><span class="p">{pct(i["proba"])}</span></button>"""
    buts = ""
    if m.get("buts"):
        buts = '<div class="ajout-buts">' + "".join(
            f'<button data-ajout="{e(m["id"])}|{k}">{lbl}</button>'
            for k, lbl in (("plus25", "+2,5 buts"), ("moins25", "−2,5 buts"), ("btts", "Les 2 marquent"), ("pas_btts", "Pas les 2"))) + "</div>"
    jm = datetime.fromisoformat(m["debut"].replace("Z", "+00:00")).astimezone(PARIS).strftime("%Y-%m-%d")
    return f"""
      <div class="match" data-jour="{jm}">
        {affiche(m)}
        {barre_probas(m, vcourt)}
        {bloc_stats(m, compact=True)}
        {pin_match(m)}
        {'<div class="car-bloc">' + bloc_caractere(m) + '</div>' if bloc_caractere(m) else ''}
        {bloc_alertes(m)}
        {bloc_buts(m, compact=True)}
        <div class="cases">{cases}</div>
        {buts}
      </div>"""


def avis_jambe(j):
    a = j.get("avis")
    if not a:
        return ""
    cls, titre = AVIS.get(a.get("avis"), AVIS["prudence"])
    return f"""<li class="avis-j {cls}"><b>{titre} :</b> {e(a.get("resume", ""))}</li>"""


def avis_analyste(c):
    """🧐 Le deuxième avis : l'analyste relit le ticket (je joue / petite mise / je passe)."""
    a = c.get("analyste")
    if not a:
        return ""
    import analyste
    b = analyste.BILAN.get(a["avis"])
    flair = ""
    if b and b["n"] >= 10 and b["roi"] is not None:
        flair = (f'<small class="an-b">Quand il dit « {analyste.AVIS[a["avis"]][1].lower()} » : '
                 f'{"+" if b["roi"] >= 0 else "−"}{abs(b["roi"]) * 100:.0f} % sur {b["n"]} tickets.</small>')
    return f'<p class="analyste an-{a["avis"]}">🧐 <b>L\'analyste :</b> {e(analyste.phrase(a))}{flair}</p>'


PAR_ID = {}   # 📌 les matchs analysés par id (posé par generer) : pour l'avis de Pinnacle sur chaque pari


def _pin_probas(m):
    return ((m or {}).get("probas_bk") or {}).get("pinnacle") or {}


def pin_jambe(m, court, cote=None):
    """📌 L'avis de Pinnacle (le bookmaker le plus fiable, marge retirée) sur un pari : ses chances et sa cote juste."""
    if isinstance(m, str):
        m = PAR_ID.get(m)
    pp = _pin_probas(m)
    if not pp or not court:
        return ""
    p = sum(pp.get(k, 0) for k in court) if all(k in pp for k in court) else None
    if not p:
        return ""
    txt = f"📌 Pinnacle : {p * 100:.0f} % de chances, cote juste {1 / p:.2f}"
    if cote:
        txt += f" · à {cote:.2f} : {(p * cote - 1) * 100:+.0f} %"
    return f'<small class="pin">{e(txt.replace(".", ","))}</small>'


def pin_match(m):
    pp = _pin_probas(m)
    if not all(k in pp for k in ("1", "N", "2")):
        return ""
    return (f'<small class="pin pin-m">📌 Pinnacle (le plus fiable) : {e(m["domicile"])} {pp["1"] * 100:.0f} % · '
            f'nul {pp["N"] * 100:.0f} % · {e(m["exterieur"])} {pp["2"] * 100:.0f} %</small>')


def carte_combine_estime(c, jour):
    style = c["style"]
    jambes = ""
    for j in c["jambes"]:
        m = j["match"]
        etiquette = "⚽" if j["type"] == "buts" else "🎯"
        jambes += f"""<li>{ecusson(m["domicile"], 26)}{ecusson(m["exterieur"], 26)}
          <div class="j-txt"><b>{etiquette} {e(j["issue"])}</b><small>{e(m["domicile"])} – {e(m["exterieur"])} · {heure(m["debut"])}</small>
          <small class="pq-j">💡 {e(pourquoi_buts(m, j["marche"]) if j["type"] == "buts" else pourquoi_1n2(m, j["court"], valeur=False))}</small></div>
          <span class="j-cote">{pct(j["proba"])}</span></li>"""
    legs = [{"id": j["match"]["id"], **({"marche": j["marche"]} if j["type"] == "buts" else {"court": j["court"]}),
             "pari": j["issue"]} for j in c["jambes"]]
    pari = {"type": "combine", "id": f"combo-{style}{c.get('num', '')}-{c['jambes'][0]['match']['id']}", "date": c["jambes"][0]["match"]["debut"],
            "match": " + ".join(j["match"]["domicile"] + " – " + j["match"]["exterieur"] for j in c["jambes"]),
            "pari": f"Combiné {c['nom']} · {len(c['jambes'])} matchs", "cote": round(c["cote_cible"], 2), "bk": "ton bookmaker", "jambes": legs}
    return f"""
    <article class="carte combo st-{style} estime" id="combo-{jour}-{style}{c.get('num', '')}" data-style="{style}" data-nom="{e(c['nom'])}" data-cote="{c['cote_cible']:.4f}" data-pari="{e(json.dumps(pari, ensure_ascii=False))}">
      <div class="combo-t"><span class="ct"><i class="ct-e">{c["emoji"]}</i> <span class="ct-n">{e(c["nom"])}</span></span><span class="badge c-moyenne">À vérifier</span></div>
      <p class="combo-desc">{e(c["desc"])}</p>{avis_analyste(c)}
      <div class="chance"><div class="chance-b"><span style="width:{max(3, round(c["proba"] * 100))}%"></span></div>
        <b>{pct(c["proba"])}</b><small>de chances que ça passe</small></div>
      <ul class="jambes">{jambes}</ul>
      <div class="pari">
        <div><div class="lbl">Cote juste du ticket</div><div class="choix">{c["cote_juste"]:.2f}</div></div>
        <div class="cote"><div class="lbl">Prends-le à</div><div class="num">{c["cote_cible"]:.2f}+</div></div>
      </div>
      <div class="calc" hidden></div>
      <p class="src combo-note">L'agent n'a pas les cotes des bookmakers pour les paris de buts. Compose ce ticket chez ton bookmaker :
        <b>s'il te propose {c["cote_cible"]:.2f} ou plus</b>, le ticket vaut le coup ; en dessous, passe. Le gain affiché est calculé à {c["cote_cible"]:.2f}.</p>
      {BOUTON_JOUE}
    </article>"""


def carte_systeme(c, jour=""):
    jambes = "".join(f"""<li>{ecusson(j["match"]["domicile"], 26)}{ecusson(j["match"]["exterieur"], 26)}
          <div class="j-txt"><b>{e(j["issue"])}</b><small>{e(j["match"]["domicile"])} – {e(j["match"]["exterieur"])} · {heure(j["match"]["debut"])}</small>{pin_jambe(j["match"], j.get("court"), j.get("cote"))}</div>
          <span class="j-cote">{j["cote"]:.2f}</span></li>""" for j in c["jambes"])
    r = ROI_STYLE.get("systeme")
    roi = (f'<p class="roi-l {"vert" if r >= 0 else "rouge"}">📈 Sur le carnet : <b>{"+" if r >= 0 else "−"}{abs(r) * 100:.0f} %</b></p>'
           if r is not None else "")
    return f"""<article class="carte combo st-systeme" id="combo-{jour}-systeme" data-style="systeme">
      <div class="combo-t"><span class="ct"><i class="ct-e">🎯</i> <span class="ct-n">Système 2 sur 3</span></span><span class="badge c-bonne">Moins risqué</span></div>
      <p class="combo-desc">{e(c["desc"])}</p>{avis_analyste(c)}
      <div class="chance"><div class="chance-b"><span style="width:{max(3, round(c["proba"] * 100))}%"></span></div>
        <b>{pct(c["proba"])}</b><small>de chances qu'au moins 2 matchs sur 3 passent</small></div>{roi}
      <ul class="jambes">{jambes}</ul>
      <p class="src">Chez ton bookmaker : choisis <b>Système → 2/3</b> (3 doubles). Pour <b>3 €</b> (1 € par double) :
        si 2 matchs passent, tu reçois environ <b class="vert">{euros(c["retour2"])}</b> ; si les 3 passent, <b class="vert">{euros(c["retour3"])}</b>.
        Avec 2 matchs sur 3, tu récupères environ ta mise ; le vrai gain vient quand les 3 passent.
        Le Gros gain n°1 paie plus si tout passe, mais le système ne te laisse pas à zéro quand un seul match rate.</p>
    </article>"""


def carte_combine(c, jour=""):
    if c and c.get("style") == "systeme":
        return carte_systeme(c, jour)
    if not c:
        return """<article class="carte combo vide-c"><div class="combo-t">🎟️ Pas de combiné aujourd'hui</div>
      <p class="src">Pas assez de matchs avec des cotes correctes chez un même bookmaker.</p></article>"""
    if c.get("estime"):
        return carte_combine_estime(c, jour)
    jambes = ""
    for j in c["jambes"]:
        m = j["match"]
        jambes += f"""<li>{ecusson(m["domicile"], 26)}{ecusson(m["exterieur"], 26)}
          <div class="j-txt"><b>{e(j["issue"])}</b><small>{e(m["domicile"])} – {e(m["exterieur"])} · {heure(m["debut"])}</small>
          <small class="pq-j">💡 {e(pourquoi_1n2(m, j["court"], j["cote"], None, valeur=j.get("edge", 0) > 0))}</small>{pin_jambe(m, j["court"], j["cote"])}</div>
          <span class="j-cote">{j["cote"]:.2f}</span></li>{avis_jambe(j)}"""
    style = c.get("style", "equilibre")
    if c.get("estime"):
        return carte_combine_estime(c, jour)
    badge = '<span class="badge c-bonne">Conseillé</span>' if c["conseille"] else '<span class="badge c-risque">Non conseillé</span>'
    entete = f"""<div class="combo-t"><span class="ct"><i class="ct-e">{c.get("emoji", "🎟️")}</i> <span class="ct-n">{e(c.get("nom", "Combiné"))}</span></span>{badge}</div>
      <p class="combo-desc">{e(c.get("desc", ""))}</p>{avis_analyste(c)}
      <div class="chance"><div class="chance-b"><span style="width:{max(3, round(c["proba"] * 100))}%"></span></div>
        <b>{pct(c["proba"])}</b><small>de chances que ça passe</small></div>"""
    r = ROI_STYLE.get(style)
    if r is not None:
        entete += (f'<p class="roi-l {"vert" if r >= 0 else "rouge"}">📈 Ce type de ticket, sur le carnet : '
                   f'<b>{"+" if r >= 0 else "−"}{abs(r) * 100:.0f} %</b> de rendement</p>')
    if c.get("valide_ia") or style == "verifie":
        note = (f'🔎 Chaque match a été <b>vérifié par l\'IA</b> (blessés, compos, forme, enjeu) et elle dit « je le joue ». '
                f'Prends-le chez {e(c["bookmaker"])}.')
    elif c["conseille"]:
        note = f'Chaque match a un avantage chez {e(c["bookmaker"])} : le ticket garde un avantage de <b class="vert">{pct(c["edge"], True)}</b>.'
    elif r is not None and r > 0:
        note = (f'Pas d\'avantage de cote mesurable aujourd\'hui, mais ce type de ticket rapporte '
                f'<b class="vert">+{r * 100:.0f} %</b> sur la durée dans le carnet. Mise petit, joue-le régulièrement.')
    else:
        perte = -c["edge"] * 10
        note = (f'Pas de ticket rentable dans ce style aujourd\'hui. Celui-ci est le moins coûteux, mais sur la durée '
                f'il fait perdre environ <b class="rouge">{euros(perte)} pour 10 € joués</b>. À toi de voir.')
    return f"""
    <article class="carte combo st-{style}{'' if c['conseille'] else ' risque'}" id="combo-{jour}-{style}{c.get('num', '')}" data-style="{style}" data-nom="{e(c.get('nom', 'Combiné'))}" data-cote="{c['cote']:.4f}" data-pari="{e(json.dumps({"type": "combine", "id": "combo-" + style + "-" + c["jambes"][0]["match"]["id"], "date": c["jambes"][0]["match"]["debut"], "match": " + ".join(j["match"]["domicile"] + " – " + j["match"]["exterieur"] for j in c["jambes"]), "pari": "Combiné " + c.get("nom", "") + " · " + str(len(c["jambes"])) + " matchs", "cote": round(c["cote"], 2), "bk": c["bookmaker"], "jambes": [{"id": j["match"]["id"], "court": j["court"], "pari": j["issue"]} for j in c["jambes"]]}, ensure_ascii=False))}">
      {entete}
      <ul class="jambes">{jambes}</ul>
      <div class="pari">
        <div><div class="lbl">Cote du ticket</div><div class="choix">{len(c["jambes"])} matchs chez {e(c["bookmaker"])}</div></div>
        <div class="cote"><div class="lbl">Cote</div><div class="num">{c["cote"]:.2f}</div></div>
      </div>
      <div class="calc" hidden></div>
      <div class="grille">
        <div><span>Chance que ça passe</span><b>{pct(c["proba"])}</b></div>
        <div><span>Soit environ</span><b>1 fois sur {max(1, round(1 / c["proba"]))}</b></div>
        <div><span>Avantage</span><b class="{'vert' if c['edge'] > 0 else 'rouge'}">{pct(c["edge"], True)}</b></div>
      </div>
      <p class="src combo-note">{note}</p>
      {BOUTON_JOUE}
    </article>"""


def bloc_buts(m, compact=False):
    b = m.get("buts")
    if not b:
        return ""
    nb = lambda v: f"{v:.1f}".replace(".", ",")
    if compact:
        return f"""<div class="buts compact">⚽ <b>{nb(b["total"])}</b> buts attendus · +2,5&nbsp;: <b>{pct(b["plus25"])}</b> · Les 2 marquent&nbsp;: <b>{pct(b["btts"])}</b></div>"""
    score = " · ".join(f"{e(sc)} <small>{pct(p)}</small>" for sc, p in b["scores"])
    return f"""<div class="buts">
        <div class="buts-t">⚽ Les buts <small>{nb(b["lh"])} – {nb(b["la"])} attendus</small></div>
        <div class="buts-g">
          <div><span>+1,5</span><b>{pct(b["plus15"])}</b></div>
          <div><span>+2,5</span><b>{pct(b["plus25"])}</b></div>
          <div><span>+3,5</span><b>{pct(b["plus35"])}</b></div>
          <div><span>Les 2 marquent</span><b>{pct(b["btts"])}</b></div>
        </div>
        <div class="buts-s">Scores les plus probables : {score}</div>
      </div>"""


def carte_buts(c, jour):
    m = c["match"]
    pari = {"type": "buts", "id": m["id"], "date": m["debut"], "match": m["domicile"] + " – " + m["exterieur"],
            "pari": c["libelle"], "marche": c["marche"], "cote": c["cote_cible"], "bk": "ton bookmaker"}
    return f"""
    <article class="carte prono-buts" style="--lig:{couleur_ligue(m.get('sport_key', ''))}" data-pari="{e(json.dumps(pari, ensure_ascii=False))}">
      <div class="meta">{tag_champ(m)}<span class="badge c-bonne">{pct(c["proba"])} de chances</span></div>
      {affiche(m)}
      <p class="pq">💡 {e(pourquoi_buts(m, c["marche"]))}</p>
      <div class="pb-pari"><b>{e(c["libelle"])}</b>
        <span>Cote juste <b>{c["cote_juste"]:.2f}</b> · joue-le seulement si ton bookmaker propose <b class="vert">{c["cote_cible"]:.2f} ou plus</b></span></div>
      {bloc_buts(m, compact=True)}
      {BOUTON_JOUE}
    </article>"""


def pastilles(forme):
    return "".join(f'<i class="f-{x}">{x}</i>' for x in forme) or '<small>—</small>'


def bloc_stats(m, compact=False):
    st = m.get("stats")
    if not st:
        return ""
    d, x, f = st["domicile"], st["exterieur"], st["face"]
    ligne_forme = f"""<div class="st-l"><div class="pas">{pastilles(d["forme"])}</div><span>Forme</span>
        <div class="pas r">{pastilles(x["forme"])}</div></div>"""
    if compact:
        return f'<div class="stats compact">{ligne_forme}</div>'
    def nb(v):
        return f"{v:.1f}".replace(".", ",")
    face = ""
    if f["n"]:
        face = f"""<div class="st-l"><b>{f["v_dom"]}</b><span>Face-à-face ({f["n"]} derniers) · {f["nuls"]} nul{'s' if f["nuls"] > 1 else ''}</span><b>{f["v_ext"]}</b></div>"""
    return f"""<div class="stats">
        {ligne_forme}
        <div class="st-l"><div class="pas">{pastilles(d["forme_lieu"])}</div><span>À dom. / à l'ext.</span>
          <div class="pas r">{pastilles(x["forme_lieu"])}</div></div>
        <div class="st-l"><b>{nb(d["buts_pour"])}</b><span>Buts marqués / match</span><b>{nb(x["buts_pour"])}</b></div>
        <div class="st-l"><b>{nb(d["buts_contre"])}</b><span>Buts encaissés / match</span><b>{nb(x["buts_contre"])}</b></div>
        {face}
      </div>"""


def section_appris(a):
    if not a:
        return ""
    lecons = "".join(f"<li>{e(l)}</li>" for l in a["lecons"])
    lignes = ""
    for nom, sg in list(a["par_championnat"].items())[:8]:
        roi = pct(sg["roi"], True) if sg["roi"] is not None else "—"
        cls = "vert" if (sg["roi"] or 0) >= 0 else "rouge"
        nom = championnat(nom, nom)[1] if nom.startswith("soccer_") else nom
        lignes += f"""<tr><td>{e(nom)}<small>{sg["gagnes"]} gagnés sur {sg["n"]} · {sg["gagnes_attendus"]} attendus</small></td>
          <td class="r"><b class="{cls}">{roi}</b></td></tr>"""
    tableau = f'<table class="hist">{lignes}</table>' if lignes else ""
    return f"""<ul class="lecons">{lecons}</ul>{tableau}"""


def section_combines(cs, bc):
    if not cs:
        return '<p class="vide">Le suivi des combinés commence demain matin.</p>'
    def roi(x):
        return pct(x["roi"], True) if x["roi"] is not None else "—"
    t, k = bc["tous"], bc["conseilles"]
    cls = "vert" if t["benefice"] >= 0 else "rouge"
    lignes = ""
    for c in sorted(cs, key=lambda c: c["jour"], reverse=True)[:15]:
        st = {"gagné": "ok", "perdu": "bad"}.get(c["statut"], "att")
        j_txt = " + ".join(f'{"✅" if j.get("ok") else "❌" if j.get("ok") is False else "⏳"} {e(j["pari"])}' for j in c["jambes"])
        tag = "" if c["conseille"] else ' <span class="c-risque">· non conseillé</span>'
        lignes += f"""<tr><td>{e(c["jour"][8:10])}/{e(c["jour"][5:7])} · cote {c["cote"]:.2f}{tag}<small>{j_txt}</small></td>
          <td class="r"><span class="st {st}">{e(c["statut"])}</span><small>{euros(c["gain"], True) if c["statut"] != "en attente" else ""}</small></td></tr>"""
    return f"""
    <p class="note">Comme si tu avais misé <b>10 € chaque jour</b> sur le combiné de l'agent.</p>
    <div class="bilan">
      <div><span>Tickets réglés</span><b>{t["nb"]}</b></div>
      <div><span>Passés</span><b>{t["gagnes"]}</b></div>
      <div><span>Bénéfice</span><b class="{cls}">{euros(t["benefice"], True)}</b></div>
      <div><span>Rendement</span><b class="{cls}">{roi(t)}</b></div>
    </div>
    <p class="note">Seulement les combinés <b>conseillés</b> : {k["nb"]} ticket{'s' if k["nb"] > 1 else ''}, {k["gagnes"]} passé{'s' if k["gagnes"] > 1 else ''}, bénéfice <b class="{'vert' if k['benefice'] >= 0 else 'rouge'}">{euros(k["benefice"], True)}</b> ({roi(k)}).</p>
    <table class="hist">{lignes}</table>"""


def _courbe_svg(pts, w=340, h=90):
    if len(pts) < 2:
        return ""
    vals = [0.0] + pts
    lo, hi = min(vals + [0]), max(vals + [0])
    rng = (hi - lo) or 1
    xs = lambda i: round(i * w / (len(vals) - 1), 1)
    ys = lambda v: round(h - 6 - (v - lo) * (h - 12) / rng, 1)
    ligne = " ".join(f"{xs(i)},{ys(v)}" for i, v in enumerate(vals))
    zero = ys(0)
    coul = "var(--ok)" if vals[-1] >= 0 else "var(--bad)"
    return f"""<svg class="courbe" viewBox="0 0 {w} {h}" preserveAspectRatio="none" aria-label="Évolution du bénéfice">
      <defs><linearGradient id="cb-g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{coul}" stop-opacity=".35"/><stop offset="1" stop-color="{coul}" stop-opacity="0"/></linearGradient></defs>
      <line x1="0" y1="{zero}" x2="{w}" y2="{zero}" stroke="var(--line)" stroke-dasharray="4 4"/>
      <polygon points="0,{zero} {ligne} {w},{zero}" fill="url(#cb-g)"/>
      <polyline points="{ligne}" fill="none" stroke="{coul}" stroke-width="2.5" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>
    </svg>"""


def section_duel(d):
    """🥊 La note de force maison contre les bookmakers : qui a le plus souvent raison ?"""
    test = ("<p class=\"note\">Test sur le passé (2 saisons, 8 grands championnats, 4 000 matchs) : "
            "<b>les bookmakers ont gagné</b>, ils prévoient mieux que la note de force dans les 8 championnats.</p>")
    if not d or not d.get("n"):
        return f"""<h3 class="sous">🥊 Duel : l'expert contre les bookmakers</h3>
    <p class="note">Le duel commence aujourd'hui : à chaque match joué, on compte qui avait vu juste.</p>{test}"""
    meilleur = "l'expert" if d["brier_force"] < d["brier_bk"] else "les bookmakers"
    ex = "".join(f'<tr><td>{e(x["match"])}<small>{e(x["jour"][8:10])}/{e(x["jour"][5:7])} · {e(x["score"])}</small></td>'
                 f'<td class="r">{"💪 Expert" if x["gagnant"] == "force_raison" else "🏦 Bookmakers" if x["gagnant"] == "bk_raison" else "🤝 Aucun (nul ou 3e issue)"}</td></tr>'
                 for x in d["exemples"])
    return f"""<h3 class="sous">🥊 Duel : l'expert contre les bookmakers</h3>
    <p class="note">Sur les matchs où ils <b>ne sont pas d'accord sur le favori</b>, qui avait raison ?</p>
    <div class="bilan">
      <div><span>Désaccords</span><b>{d["desaccords"]}</b></div>
      <div><span>💪 Expert</span><b>{d["force_raison"]}</b></div>
      <div><span>🏦 Bookmakers</span><b>{d["bk_raison"]}</b></div>
      <div><span>Personne</span><b>{d["aucun"]}</b></div>
    </div>
    <p class="note">Précision sur tous les matchs ({d["n"]}) : <b>{meilleur}</b> devant
      (score d'erreur {d["brier_force"]:.3f} pour l'expert, {d["brier_bk"]:.3f} pour les bookmakers ; plus petit = meilleur).</p>
    {test}
    {'<table class="hist">' + ex + '</table>' if ex else ''}"""


def section_expert(t):
    from expert import CATEGORIES, SEUIL_JUGER
    if not t:
        return ""
    tot = t["total"]
    n = tot["n"]
    roi = tot["roi"]
    if n == 0:
        verdict, vcls, vtxt = "⏳ Le compteur démarre", "att", (
            f"L'expert note chacun de ses pronos dès aujourd'hui ({t['en_attente']} en attente). "
            "Les premiers résultats tombent après les matchs.")
    elif n < SEUIL_JUGER:
        verdict, vcls = "🔍 Trop tôt pour juger", "att"
        vtxt = f"{n} pronos réglés sur {SEUIL_JUGER} minimum. Sur si peu, la chance pèse plus que le talent."
    elif roi >= 0:
        verdict, vcls, vtxt = "🏆 Dans le vert : c'est un expert", "ok", f"Sur {n} pronos, il gagne de l'argent."
    else:
        verdict, vcls, vtxt = "📉 Dans le rouge pour l'instant", "bad", f"Sur {n} pronos, il perd de l'argent : il s'ajuste."
    cls = "vert" if tot["benefice"] >= 0 else "rouge"
    reussite = f"{tot['gagnes'] / n * 100:.0f} %" if n else "—"
    attendu = f"{tot['attendus'] / n * 100:.0f} %" if n else "—"
    mieux = ""
    if n >= 10:
        d = tot["gagnes"] - tot["attendus"]
        mieux = (f'<p class="note">Il a trouvé <b class="vert">{d:+.0f} bons pronos de plus</b> que ce que les cotes prévoyaient.</p>' if d > 0.5
                 else f'<p class="note">Il a trouvé <b class="rouge">{d:+.0f} bons pronos</b> par rapport à ce que les cotes prévoyaient.</p>' if d < -0.5
                 else '<p class="note">Il trouve autant de bons pronos que ce que les cotes prévoyaient.</p>')
    lignes = ""
    for k, (emo, nom) in CATEGORIES.items():
        s = t["par_cat"].get(k) or {}
        if not s.get("n"):
            continue
        c = "vert" if s["benefice"] >= 0 else "rouge"
        lignes += f"""<tr><td>{emo} {e(nom)}<small>{s["gagnes"]} réussis sur {s["n"]}</small></td>
          <td class="r"><b class="{c}">{euros(s["benefice"], True)}</b><small>{pct(s["roi"], True) if s["roi"] is not None else "—"}</small></td></tr>"""
    derniers = ""
    for p in t["derniers"][:8]:
        emo = CATEGORIES.get(p["cat"], ("•", ""))[0]
        jb = " + ".join(f'{"✅" if j.get("ok") else "❌" if j.get("ok") is False else "➖"} {e(j["pari"])}'
                        + (f' <i>({e(j["score"])})</i>' if j.get("score") else "") for j in p["jambes"])
        st = "ok" if p["statut"] == "gagné" else "bad"
        derniers += f"""<tr><td>{emo} {e(p["jour"][8:10])}/{e(p["jour"][5:7])} · cote {p["cote"]:.2f}<small>{jb}</small></td>
          <td class="r"><span class="st {st}">{euros(p["gain"], True)}</span></td></tr>"""
    s7 = t["sept_jours"]
    return f"""
    <div class="ex-carte ex-{vcls}">
      <div class="ex-t">L'expert est-il vraiment un expert ?</div>
      <div class="ex-v">{verdict}</div>
      <p class="ex-p">{vtxt}</p>
      <div class="ex-gros"><b class="{cls}">{euros(tot["benefice"], True)}</b><span>de bénéfice si tu avais misé <b>10 € sur chaque prono</b></span></div>
      {_courbe_svg(t["courbe"])}
      <div class="bilan">
        <div><span>Pronos réglés</span><b>{n}</b></div>
        <div><span>Réussite</span><b>{reussite}</b></div>
        <div><span>Prévue par les cotes</span><b>{attendu}</b></div>
        <div><span>Rendement</span><b class="{cls}">{pct(roi, True) if roi is not None else "—"}</b></div>
      </div>
      {mieux}
      <p class="note">7 derniers jours : <b>{s7["n"]}</b> pronos, <b class="{'vert' if s7['benefice'] >= 0 else 'rouge'}">{euros(s7["benefice"], True)}</b> · {t["en_attente"]} en attente de résultat.</p>
    </div>
    <div id="toi-bilan"></div>
    {f'<h3 class="sous">Par type de prono</h3><table class="hist">{lignes}</table>' if lignes else ''}
    {f'<h3 class="sous">Derniers résultats</h3><table class="hist">{derniers}</table>' if derniers else ''}
    <p class="note">Le rendement, c'est le bénéfice pour 100 € misés. Un vrai expert se juge sur des centaines de pronos : un bon ou un mauvais soir ne veut rien dire.</p>"""


def _quand(iso):
    d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(PARIS)
    return f"{JOURS[d.weekday()]} {d.day} · {d:%H:%M}"


def carte_ticket(tk, style, emoji, nom, desc, badge):
    jambes = ""
    for j in tk["jambes"]:
        a = j.get("avis") or {}
        cls, titre = AVIS.get(a.get("avis"), ("att", "Analyse IA à venir"))
        jambes += f"""<li>{ecusson(j["domicile"], 26)}{ecusson(j["exterieur"], 26)}
          <div class="j-txt"><b>{e(j["issue"])}</b><small>{e(j["domicile"])} – {e(j["exterieur"])} · {_quand(j["debut"])}</small>
          <small class="pq-j">🤖 <b class="sm-{cls}">{titre}</b>{' : ' + e(a.get("resume", "")) if a.get("resume") else ''}</small>{pin_jambe(j.get("id"), j.get("court"), j.get("cote_t"))}</div>
          <span class="j-cote">{j["cote_t"]:.2f}</span></li>"""
    pari = {"type": "combine", "id": f"{style}-" + "-".join(j["id"][:6] for j in tk["jambes"]), "date": tk["jambes"][0]["debut"],
            "match": " + ".join(j["domicile"] + " – " + j["exterieur"] for j in tk["jambes"]),
            "pari": f"{nom} · {len(tk['jambes'])} matchs", "cote": round(tk["cote"], 2), "bk": tk["bookmaker"],
            "jambes": [{"id": j["id"], "court": j["court"], "pari": j["issue"]} for j in tk["jambes"]]}
    return f"""
    <article class="carte combo st-{style}" data-style="{style}" data-cote="{tk['cote']:.4f}" data-pari="{e(json.dumps(pari, ensure_ascii=False))}">
      <div class="combo-t"><span class="ct"><i class="ct-e">{emoji}</i> <span class="ct-n">{e(nom)}</span></span><span class="badge c-forte">{e(badge)}</span></div>
      <p class="combo-desc">{e(desc)}</p>
      <div class="chance"><div class="chance-b"><span style="width:{max(3, round(tk["proba"] * 100))}%"></span></div>
        <b>{pct(tk["proba"])}</b><small>de chances que ça passe</small></div>
      <ul class="jambes">{jambes}</ul>
      <div class="pari">
        <div><div class="lbl">Cote du ticket</div><div class="choix">{len(tk["jambes"])} matchs chez {e(tk["bookmaker"])}</div></div>
        <div class="cote"><div class="lbl">Cote</div><div class="num">{tk["cote"]:.2f}</div></div>
      </div>
      <div class="calc" hidden></div>
      {BOUTON_JOUE}
    </article>"""


def _bilan_prudence(calib, pause):
    """Le bilan réel de l'IA prudence : la note tient-elle ses promesses ?"""
    t = (calib or {}).get("total") or {}
    if not t.get("n"):
        return '<p class="pr-bil">📒 Bilan : chaque pari au-dessus de la note limite est noté dans le carnet et réglé tout seul. Premiers résultats après les matchs.</p>'
    roi = f"{t['roi'] * 100:+.1f} %".replace(".", ",") if t.get("roi") is not None else "—"
    lignes = "".join(
        f"<li><span>Note {e(x['tranche'])}</span><b>{x['gagnes']} gagnés sur {x['n']}</b>"
        f"<small>attendu {str(x['attendus']).replace('.', ',')} · {'✅ tenu' if x['gagnes'] >= x['attendus'] - 0.5 else '⚠️ en dessous'}</small></li>"
        for x in calib.get("tranches", []))
    tot = f"{t['gagnes']} gagnés sur {t['n']} · rendement {roi}"
    alerte = ""
    if pause:
        alerte = ('<p class="pr-al">⛔ Sur la durée, ces paris perdent de l\'argent : les cotes de double chance sont trop basses '
                  'pour couvrir la marge du bookmaker. Joue seulement ceux marqués 💎.</p>')
    elif t["n"] < 50:
        alerte = '<p class="pr-bil">Trop tôt pour juger : attends au moins 50 paris réglés.</p>'
    return f'<div class="pr-bilan"><div class="ex-t">📒 Bilan réel · {tot}</div><ul>{lignes}</ul>{alerte}</div>'


def carte_prudence_combi(c, pause=None, bilan=None, titre="🧱 Le combiné prudent", gros=False):
    """Le combiné prudent : 2 doubles chances chez un seul bookmaker."""
    if not c:
        return ""
    jambes = "".join(f"""<li>{ecusson(j["domicile"], 26)}{ecusson(j["exterieur"], 26)}
          <div class="j-txt"><b>{e(j["issue"])}</b><small>{e(j["domicile"])} – {e(j["exterieur"])} · {_quand(j["debut"])} · note {str(j["note"]).replace(".", ",")}/10</small>{pin_jambe(j.get("id"), j.get("court"), j.get("cote_t"))}</div>
          <span class="j-cote">{j["cote_t"]:.2f}</span></li>""" for j in c["jambes"])
    b = bilan or {}
    bil = (f'<small class="pr-s">📒 Bilan réel : {b["gagnes"]} tickets gagnés sur {b["n"]}'
           f' · rendement {b["roi"] * 100:+.1f} %</small>'.replace(".", ",") if b.get("n") and b.get("roi") is not None else "")
    stop = ('<p class="pr-al">⛔ En pause : ce combiné perd sur la durée. Il reste suivi en fictif.</p>' if pause else "")
    return f"""
  <div class="pr-combi{' risque' if pause else ''}{' pr-gros' if gros else ''}">
    <div class="ex-t">{titre} <small>· {len(c["jambes"])} doubles chances chez {e(c["bookmaker"])}</small></div>
    <div class="chance"><div class="chance-b"><span style="width:{max(3, round(c["proba"] * 100))}%"></span></div>
      <b>{pct(c["proba"])}</b><small>de chances que ça passe</small></div>
    <ul class="jambes">{jambes}</ul>
    <div class="pari"><div><div class="lbl">Cote estimée</div><div class="choix">{len(c["jambes"])} matchs · {e(c["bookmaker"])}</div></div>
      <div class="cote"><div class="lbl">Cote</div><div class="num">{c["cote"]:.2f}</div></div></div>
    <small class="pr-s">Joue-le en double chance seulement si ton bookmaker affiche au moins <b>{c["cote"] * 0.97:.2f}</b>.
      Sur 10 tickets comme celui-ci, environ {round(c["proba"] * 10)} passent. {"💎 Bon prix." if c["edge"] >= 0 else ""}</small>
    {'<small class="pr-r">🎲 Grosse cote = gros risque : mise petit, ce ticket perd le plus souvent.</small>' if gros else ''}
    {bil}{stop}
  </div>"""


def section_prudence(lst, quand, note_min=7, calib=None, pause=None, combi=None, combi_pause=None, combi_bilan=None,
                     gros=None, gros_pause=None, gros_bilan=None):
    """IA prudence : « nul ou équipe », chaque match noté sur 10."""
    if not lst:
        return ""
    bons = [r for r in lst if r["jouable"]]
    lignes = ""
    for r in lst:
        cls = "ok" if r["note"] >= 8 else "warn" if r["jouable"] else "bad"
        cote = (f'<span class="pr-c"><b>{r["cote"]:.2f}</b><small>{e(r["bookmaker"])}</small></span>' if r.get("cote")
                else f'<span class="pr-c"><b>{r["cote_juste"]:.2f}</b><small>cote juste</small></span>')
        conseil = ""
        if r.get("edge") is not None and r["edge"] >= 0:
            conseil += '<small class="pr-v">💎 La cote paie plus que le risque : bon prix</small>'
        elif r.get("edge") is not None and r["edge"] < -0.04:
            conseil += '<small class="pr-r">💸 Cote trop basse pour le risque : regarde si un autre bookmaker paie mieux</small>'
        if r.get("part_equipe") and r.get("cote"):
            conseil += (f'<small class="pr-s">Sans double chance chez ton bookmaker : {round(r["part_equipe"] * 100)} % de la mise '
                       f'sur la victoire, {100 - round(r["part_equipe"] * 100)} % sur le nul.</small>')
        raisons = "".join(f"<small class=\"pr-r\">• {e(x)}</small>" for x in r["raisons"])
        lignes += f"""
      <li class="pr-{cls}{'' if r['jouable'] else ' pr-off'}">
        <span class="pr-n"><b>{str(r["note"]).replace(".", ",")}</b><small>/10</small></span>
        <div class="pr-t"><b>{e(r["issue"])}</b>
          <small>{e(r["domicile"])} – {e(r["exterieur"])} · {_quand(r["debut"])} · {pct(r["proba"])} de chances</small>
          <div class="pr-bar"><span style="width:{round(r['note'] * 10)}%"></span><i style="left:{round(note_min * 10)}%"></i></div>
          {'' if r['jouable'] else '<small class="pr-r">⛔ Trop risqué : ' + ('sous la note limite' if r['note'] < note_min else 'cote trop basse' if not r.get('cote_ok', True) else "l'IA dit d'éviter") + '</small>'}{raisons}{conseil}</div>
        {cote}
      </li>"""
    nm = f"{note_min:g}".replace(".", ",")
    tete = (f"{len(bons)} match{'s' if len(bons) > 1 else ''} au-dessus de la note limite ({nm}/10)"
            if bons else f"Aucun match au-dessus de la note limite ({nm}/10) {e(quand)} : on passe.")
    return f"""
<h2>🛡️ IA prudence <small>match nul ou équipe · noté sur 10</small></h2>
<section class="carte prudence">
  <p class="note">La note = les chances que le pari passe (8/10 ≈ 80 %), corrigée par l'actu, les alertes piège et la fatigue.
  <b>{tete}</b> Même à 8/10, le pari perd environ 1 fois sur 5.</p>
  {carte_prudence_combi(combi, combi_pause, combi_bilan)}
  {carte_prudence_combi(gros, gros_pause, gros_bilan, "🚀 Le gros combiné prudence", gros=True)}
  <ul class="pr-l">{lignes}</ul>
  {_bilan_prudence(calib, pause)}
</section>"""


NIV_CLS = {"forte": "ok", "bonne": "ok", "moyenne": "warn", "ouvert": "att"}


def resume_jour(j, bankroll):
    tk = j.get("ticket")
    jv = [m for m in j["values"] if (m.get("avis") or {}).get("avis") != "eviter"]
    pr = j.get("pronos") or {}
    par_id = {m["id"]: m for m in j["analyses"]}
    eviter = [m for m in j["analyses"] if (m.get("avis") or {}).get("avis") == "eviter"]
    pieges = [par_id[k] for k, a in pr.items() if a and a.get("piege") and k in par_id]
    lignes = []
    mise = max(1, round(bankroll * 0.02))
    if tk:
        lignes.append(f"📌 <b>Le ticket du jour</b> à <b>{tk['cote']:.2f}</b> ({pct(tk['proba'])} de chances) : mise <b>{mise} €</b> pour {bankroll} € de budget.")
    for m in jv[:2]:
        v = m["value"]
        lignes.append(f"💎 <b>{e(v['issue'])}</b> à {v['cote']:.2f} chez {e(v['bookmaker'])} : mise <b>{euros(v['mise'])}</b>.")
    bons = [m for m in j["analyses"] if (m.get("verdict_ia") or {}).get("verdict") == "jouer" and not m.get("deja_commence")]
    for m in bons[:3]:
        v = m["verdict_ia"]
        issue = next((i for i in m["issues"] if i["court"] == v.get("pari")), None)
        if issue:
            lignes.append(f"✅ <b>{e(issue['issue'])}</b> à {issue['cote']:.2f} : l'IA dit que c'est bon. "
                          f"En simple, mise <b>{max(1, round(bankroll * 0.01))} €</b>.")
    if not tk and not bons:
        # pas de ticket : on nomme quand même les paris simples où l'expert a confiance
        surs = sorted([(a, par_id[k]) for k, a in pr.items() if a and k in par_id and a["niveau"] in ("forte", "bonne")
                       and not a.get("value") and not par_id[k].get("deja_commence")], key=lambda x: -x[0]["proba"])[:3]
        for a, m in surs:
            doute = " (l'IA a un doute)" if a.get("doute") else ""
            lignes.append(f"{'💪' if a['niveau'] == 'forte' else '👍'} <b>{e(a['issue'])}</b> à {a['cote']:.2f} "
                          f"({pct(a['proba'])} de chances){doute} : en simple, mise <b>{max(1, round(bankroll * 0.01))} €</b>.")
    for m, f in (j.get("foule") or [])[:2]:
        lignes.append(f"🎯 <b>Contre la foule : {e(f['issue'])}</b> à {f['cote']:.2f} ({e(m['domicile'])} – {e(m['exterieur'])}) : "
                      f"{pct(f['proba'])} de chances pour une cote qui en paie {pct(1 / f['cote'])}. Petite mise <b>{max(1, round(bankroll * 0.005))} €</b>.")
    if not lignes:
        lignes.append(f"🧘 <b>Rien de solide</b> : je ne jouerais pas {e(j['quand'])}. Garder son argent, c'est aussi gagner.")
    a_eviter = [f"{e(m['domicile'])} – {e(m['exterieur'])}" for m in (eviter + pieges)[:3]]
    ev = f'<p class="rj-ev">🚫 <b>À éviter :</b> {", ".join(a_eviter)} (favori en mauvaise forme ou mauvaise nouvelle).</p>' if a_eviter else ""
    nb_forte = sum(1 for m in j["analyses"] if (m.get("verdict_ia") or {}).get("verdict") == "jouer") \
        or sum(1 for a in pr.values() if a and a["niveau"] in ("forte", "bonne"))
    return f"""
<section class="rj">
  <div class="ex-t">🧠 Ce que je jouerais {e(j["quand"])}</div>
  <ul>{"".join(f"<li>{l}</li>" for l in lignes)}</ul>
  {ev}
  <p class="rj-n">{len(j["analyses"])} matchs étudiés · {nb_forte} que l'expert jouerait.</p>
</section>"""


VERDICT_IA = {"jouer": ("ok", "✅ L'IA dit : c'est bon"), "prudence": ("warn", "⚠️ L'IA dit : prudence"),
              "eviter": ("bad", "❌ L'IA dit : pas bon")}


DUEL_IA = {}
ROI_STYLE = {}     # {style: rendement réel du carnet}
IA_FIABLE = False


def bloc_duo(m, v):
    """À gauche les bookmakers, à droite l'IA, puis l'arbitrage : qui croire sur ce match."""
    fav = max(m["issues"], key=lambda i: i["proba"])
    nb = len(m.get("probas_bk") or {}) or m.get("nb_bookmakers") or 0
    dz = m.get("desaccord_bk") or 0
    accord = (f'<small class="rouge">⚠️ {nb} bookmakers en désaccord ({dz * 100:.0f} pts d\'écart) : match flou</small>' if dz > 0.07
              else f'<small>✅ {nb} bookmakers d\'accord</small>' if nb >= 2 else "")
    bk = f"{fav['issue']} · {fav['proba'] * 100:.0f} % <small>(cote {fav['cote']:.2f})</small>{accord}"
    hn = (m.get("prix_hors_norme") or {})
    prix = "".join(f'<p class="arb">💰 Bon prix possible : <b>{e(x["bookmaker"])}</b> paie '
                   f'{e(next((i["issue"] for i in m["issues"] if i["court"] == c), c))} à <b>{x["cote"]:.2f}</b> '
                   f'(les autres : ~{x["mediane"]:.2f}).</p>' for c, x in hn.items())
    if v:
        i = next((x for x in m["issues"] if x["court"] == v.get("pari")), None)
        ia = {"jouer": "✅ Je joue ", "prudence": "⚠️ Prudence : ", "eviter": "❌ À éviter"}[v["verdict"]] + \
             (e(i["issue"]) if i and v["verdict"] != "eviter" else "")
        if v["verdict"] == "eviter" and not IA_FIABLE:
            ev = (DUEL_IA or {}).get("eviter") or {}
            stat = (f" (sur {ev['n']} favoris qu'elle a écartés, {ev['reel'] * 100:.0f} % ont gagné)" if ev.get("n") else "")
            arb = ("L'IA voit un risque, mais ses « à éviter » ne sont pas encore fiables" + stat +
                   " : <b>simple info</b>, le match reste jouable.")
        elif v["verdict"] == "eviter":
            arb = "L'IA a lu l'actu et voit un risque que la cote ne montre pas : <b>on ne joue pas</b>."
        elif i and i["court"] == fav["court"]:
            arb = ("Les deux sont <b>d'accord</b> : c'est le pari le plus solide." if v["verdict"] == "jouer"
                   else "D'accord sur le favori, mais l'IA a un doute : <b>petite mise</b>.")
        else:
            j = (DUEL_IA or {}).get("desaccord") or {}
            stat = f" (quand ils ne sont pas d'accord : IA {j.get('ia', 0)} – bookmakers {j.get('bk', 0)})" if j.get("n") else ""
            arb = f"<b>Désaccord</b> : l'IA va contre les bookmakers{stat}. Le plus gros risque, mais la plus grosse cote."
    else:
        ia = "⚪ Pas vérifié"
        arb = "Sans avis de l'IA, on suit les bookmakers."
    if dz > 0.07 and not (v and v.get("verdict") == "eviter"):
        arb += " Les bookmakers eux-mêmes hésitent : <b>pas dans les combinés</b>."
    return (f'<div class="duo"><div><small>🏦 Bookmakers</small><b>{bk}</b></div>'
            f'<div><small>🤖 L\'expert IA</small><b>{ia}</b></div></div><p class="arb">⚖️ {arb}</p>{prix}')


NOMS_BK = {"pinnacle": "Pinnacle", "betfair_ex_eu": "Betfair Exchange", "betclic_fr": "Betclic", "winamax_fr": "Winamax",
           "unibet_fr": "Unibet", "pmu_fr": "PMU", "netbet_fr": "NetBet", "onexbet": "1xBet", "marathonbet": "Marathonbet",
           "sport888": "888sport"}


MAISON_ATOUTS = {}
ATOUTS_EXTRA = {}


def _bilan_atout(k, nom):
    a = ATOUTS_EXTRA.get(k)
    t = (f'{a["gagnes"]} gagnés sur {a["n"]} ({"+" if a["roi"] >= 0 else "−"}{abs(a["roi"]) * 100:.0f} %)' if a
         else "pas encore de résultat")
    return f'<p class="note">{nom} : {t}. Simple information suivie, ne change pas les paris à jouer.</p>'
PAR_CAT = {}   # résultats du carnet par catégorie (pour afficher le suivi des pistes)


def _suivi(cat, debut):
    sg = PAR_CAT.get(cat) or {}
    if not sg.get("n"):
        return f'<p class="note">🧪 Test fictif commencé le {debut} : les résultats s\'afficheront ici au fil des matchs.</p>'
    r = sg.get("roi") or 0
    return (f'<p class="note">🧪 Suivi fictif : <b>{sg["n"]}</b> paris réglés, {sg.get("gagnes", 0)} gagnés, '
            f'rendement <b class="{"vert" if r >= 0 else "rouge"}">{"+" if r >= 0 else "−"}{abs(r) * 100:.0f} %</b>.</p>')


ALERTES_FORME = {"serie_noire": "a perdu au moins 3 de ses 5 derniers matchs",
                 "fragile_domicile": "aucune victoire sur ses derniers matchs à domicile",
                 "bas_contre_haut": "équipe du bas du classement contre une du haut"}


def _infos_classement(x):
    """📊 Classement et forme (ESPN) de l'équipe jouée, avec les alertes que le chasseur de fautes surveille."""
    m = x["match"]
    ie = m.get("espn_infos") or {}
    moi, lui = ie.get(x.get("court")) or {}, ie.get("2" if x.get("court") == "1" else "1") or {}
    if not moi and not m.get("apif"):
        return ""
    nom = m["domicile"] if x.get("court") == "1" else m["exterieur"]
    adv = m["exterieur"] if x.get("court") == "1" else m["domicile"]
    t = ""
    if moi.get("rang"):
        t += f'📊 {e(nom)} {moi["rang"]}<sup>e</sup>' + (f' · {e(adv)} {lui["rang"]}<sup>e</sup>' if lui.get("rang") else "") + f' sur {moi["nb"]}'
    if moi.get("forme"):
        t += f' · forme {"".join(moi["forme"][:5])}' + (f' (à domicile : {"".join(moi["forme_dom"])})' if moi.get("forme_dom") and x.get("court") == "1" else "")
    import autopsie
    al = [ALERTES_FORME[k] for k in autopsie.traits_jambe({"court": x.get("court"), "cote": x.get("cote"), "proba": x.get("proba")}, m)
          if k in ALERTES_FORME]
    af = m.get("apif") or {}
    if af:
        bl = (af.get("blesses") or {}).get(x.get("court")) or []
        co = (af.get("coach") or {}).get(x.get("court"))
        ca = (af.get("cles_absents") or {}).get(x.get("court")) or []
        pa = ([f'🩹 {len(bl)} absent{"s" if len(bl) > 1 else ""} ({e(", ".join(b["nom"] for b in bl[:4]))})'] if bl else []) \
            + ([f'🧑‍💼 entraîneur : {e(co)}'] if co else [])
        if pa:
            t += "<br>" + " · ".join(pa)
        if ca:
            al.append("joueur clé absent : " + ", ".join(ca))
    return (f'<small>{t}</small>' if t else "") + "".join(f'<small class="rouge">⚠️ {e(a)}</small>' for a in al)


def _forme_maison(x):
    """📈 Forme récente des deux équipes (points par match sur leurs 6 derniers matchs, toutes compétitions).
    Pour information : rejouée sur le carnet, elle ne départage pas les paris maison (les cotes en tiennent déjà compte)."""
    fo = x.get("forme")
    if not fo:
        return ""
    m = x["match"]
    pts = lambda v: f'{v:.1f}'.replace(".", ",")
    return (f'<small>📈 Forme récente : {e(m["domicile"])} {pts(fo["dom"]["pts"])} pt/match · '
            f'{e(m["exterieur"])} {pts(fo["ext"]["pts"])} pt/match</small>')


def bloc_caractere(m, classe="car", sans_conclusion=False):
    """💪 Le caractère des deux équipes sur leurs derniers matchs (fiches ESPN) : domine sans marquer, répond vite,
    tue le match, se fait rattraper… Pour information : le chasseur de fautes vérifie sur le carnet si ça compte."""
    car = m.get("caractere") or {}
    lignes = []
    for cote, nom in (("dom", m.get("domicile", "")), ("ext", m.get("exterieur", ""))):
        et = [t for _, t in ((car.get(cote) or {}).get("etiquettes") or [])]
        if et:
            lignes.append(f'<small class="{classe}"><span class="car-n">{e(nom)}</span> : {" · ".join(e(t) for t in et)}</small>')
    try:
        import caractere
        cc = caractere.conclusion(car, m.get("domicile", ""), m.get("exterieur", ""))
    except Exception:
        cc = None
    if cc and not sans_conclusion:
        lignes.append(f'<small class="{classe} car-concl">🧠 <span class="car-n">En clair</span> : {e(cc)}</small>')
    for b in _bilan_caractere(car):
        lignes.append(f'<small class="{classe} car-bilan">📊 {e(b)}</small>')
    return "".join(lignes)


_BILAN_CAR = {}


def _bilan_caractere(car):
    """📊 Le bilan de tes paris pour les signaux de ce match (data/caractere_bilan.json, 10 000 simulations) :
    les 2 signaux les plus parlants, avec la réussite réelle contre la réussite annoncée par les cotes."""
    if "b" not in _BILAN_CAR:
        try:
            _BILAN_CAR["b"] = json.loads((Path(__file__).parent / "data" / "caractere_bilan.json").read_text(encoding="utf-8"))
        except Exception:
            _BILAN_CAR["b"] = {}
    sig = {(r["qui"], r["signal"]): r for r in (_BILAN_CAR["b"].get("signaux") or []) if r.get("type") == "victoire"}
    vus = []
    for cote in ("dom", "ext"):
        for k, _ in ((car.get(cote) or {}).get("etiquettes") or []):
            for qui, txt in (("équipe jouée", "l'équipe que tu joues"), ("adversaire", "l'équipe d'en face")):
                r = sig.get((qui, k))
                if r:
                    vus.append((min(r["hasard_aussi_bien"], r["hasard_aussi_mal"]), txt, r))
    out, deja = [], set()
    for _, txt, r in sorted(vus, key=lambda v: v[0]):
        if (txt, r["signal"]) in deja:
            continue
        deja.add((txt, r["signal"]))
        verdict = ("✅ signal confirmé" if r.get("prouve") else
                   "plutôt bon signe" if r["reussite"] - r["annoncee"] >= 0.04 else
                   "plutôt mauvais signe" if r["annoncee"] - r["reussite"] >= 0.04 else "ne change rien")
        if verdict == "ne change rien":
            continue
        out.append(f'Dans ton historique, quand {txt} {r["nom"]} : {r["reussite"] * 100:.0f} paris gagnés sur 100, '
                   f'les cotes en prévoyaient {r["annoncee"] * 100:.0f} ({r["n"]} paris · {verdict})')
        if len(out) == 2:
            break
    return out


def _analyse_pari(x):
    """🔬 Le résultat de l'analyse faite avant de lâcher le pari (bookmakers, actu, caractère jugé par le bilan)."""
    an = x.get("analyse")
    if not an:
        return ""
    tete = {"jouer": '<b class="vert">🔬 Analysé : à jouer</b>', "surveiller": '<b>🔬 Analysé : à surveiller, pas à jouer</b>',
            "retire": '<b class="rouge">🔬 Analysé : retiré</b>'}[an["verdict"]]
    det = " · ".join([f"✔ {e(p)}" for p in an["pour"]] + [f"✘ {e(c)}" for c in an["contre"]]
                     + [f"〰 {e(t)}" for t in an.get("tendances") or []])
    return f'<small class="car">{tete}{" — " + det if det else ""}</small>'


def _chasseur_controles(ch, sg):
    """🕵️ 25/12 : ce que le chasseur a vérifié ce matin — bientôt prouvé, contrôle de ses propres choix, pertes d'hier."""
    if not ch:
        return ""
    out = ""
    si = ch.get("signaux") or {}
    bf, bb = si.get("bientot_faute") or [], si.get("bientot_bon") or []
    if bf or bb:
        out += ('<p class="note">🔭 <b>Bientôt prouvé</b> : '
                + " ; ".join([f'⚠️ {e(f["nom"])} ({f["gagnes"]} sur {f["n"]}, {sg(f)})' for f in bf[:3]]
                             + [f'⭐ {e(f["nom"])} ({f["gagnes"]} sur {f["n"]}, {sg(f)})' for f in bb[:3]])
                + ". Pas encore assez sûr pour changer les paris : le chasseur les suit chaque matin.</p>")
    ct = ch.get("controle") or {}
    if ct.get("raisons"):
        jo, ec = ct["joues"], ct["ecartes"]
        lev = [r for r, v in ct["raisons"].items() if v.get("levee")]
        tort = [(r, v) for r, v in ct["raisons"].items() if v.get("a_tort") and v.get("regle_utilisatrice")]
        surv = sorted(((r, v) for r, v in ct["raisons"].items() if v.get("a_surveiller")), key=lambda t: -t[1]["n"])
        out += (f'<p class="note">✅ <b>Le chasseur vérifie ses propres choix</b> : paris joués {jo["gagnes"]} sur {jo["n"]} ({sg(jo)}), '
                f'paris écartés {ec["gagnes"]} sur {ec["n"]} ({sg(ec)}) — '
                + ("il a eu raison d'écarter. " if ec["roi"] <= jo["roi"] else "les écartés ont fait mieux : il surveille. ")
                + ("Alertes levées (elles écartaient surtout des gagnants) : " + e(", ".join(lev)) + ". " if lev else "")
                + ("À toi de décider (ta règle écarte surtout des gagnants, preuve solide) : "
                   + e(", ".join(f'{r} ({v["gagnes"]} sur {v["n"]})' for r, v in tort)) + ". " if tort else "")
                + ("À surveiller : " + e(" ; ".join(f'{r} : {v["gagnes"]} sur {v["n"]} ({v["roi"] * 100:+.0f} %)' for r, v in surv[:3]))
                   + "." if surv else "") + "</p>")
    mi = ct.get("malgre_ia") or {}
    if mi.get("n"):   # ✋ 26/12 : Duo joué même quand l'IA dit « éviter »
        out += (f'<p class="note">✋ <b>Ta règle du 26/12</b> (Duo joué même quand l\'IA dit d\'éviter) : '
                f'{mi["gagnes"]} gagnés sur {mi["n"]} ({sg(mi)}) — '
                + ("active." if mi.get("active") else "elle fait perdre : l'ancienne règle est revenue toute seule.") + "</p>")
    au = ch.get("autopsie_hier") or {}
    if au.get("pertes"):
        out += ('<p class="note">🔬 <b>Autopsie des pertes d\'hier</b> : '
                + " ; ".join(f'{e(p["match"])} {e(p.get("score") or "")} — {e(p["lecon"])}' for p in au["pertes"][:5]) + ".</p>")
    return out


def _verdict_simple(x):
    """✅ / 👀 / ⛔ en une ligne : le verdict final (analyse + cote minimum + fautes + alertes), avec la raison principale."""
    an = x.get("analyse")
    if not an:
        return ""
    if x.get("prix_ok") and x.get("a_etudier") and not x.get("faute"):   # 🔍 pari maison : à jouer, signaux à étudier
        et = "".join(f"<br>🔍 {e(t)}" for t in x["a_etudier"][:4])
        return f'<small class="vd vd-ok">✅ À jouer · à étudier :{et}</small>'
    raisons = list(dict.fromkeys((an.get("contre") or []) + list(x.get("faute") or [])))
    du = x.get("duo")
    if du and du.get("accord") != "oui":   # 🤝 duo Pinnacle + IA : la première raison
        raisons.insert(0, "l'IA n'a pas encore donné son avis" if du["accord"] == "attente"
                       else f"pas d'accord Pinnacle + IA ({du.get('pourquoi') or 'désaccord'})")
    if an["verdict"] == "retire":
        return f'<small class="vd vd-non">⛔ Retiré : {e(raisons[0]) if raisons else ""}</small>'
    if raisons or x.get("prix_ok") is False:
        r = raisons[0] if raisons else "cote trop basse pour le pari maison"
        return f'<small class="vd vd-mid">👀 À surveiller, pas à jouer : {e(r)}</small>'
    if du and du.get("accord") == "oui":
        if du.get("confiance") == "pinnacle_seul":
            return '<small class="vd vd-ok">✅ À jouer : 📌 Pinnacle d\'accord (l\'IA n\'a pas encore lu ce match)</small>'
        if du.get("confiance") == "malgre_ia":
            return '<small class="vd vd-ok">✅ À jouer : 📌 Pinnacle seul (l\'IA dit d\'éviter, joué quand même : ta règle du 26/12)</small>'
        return ('<small class="vd vd-ok">✅ À jouer : 🤝 Pinnacle et l\'IA sont d\'accord'
                + (" ⭐ confiance forte" if du.get("confiance") == "forte" else "") + '</small>')
    return '<small class="vd vd-ok">✅ À jouer : tout est au vert</small>'


def _pin_court(x):
    """📌 Pinnacle en une ligne : ses chances et s'il est d'accord."""
    m = x["match"]
    pp = _pin_probas(m)
    c = x.get("court")
    if not pp or not c or not all(k in pp for k in c):
        return ""
    p = sum(pp[k] for k in c)
    avis = ("d'accord" if p >= x["proba"] - 0.01 else "y croit un peu moins" if p > x["proba"] - 0.05 else "y croit nettement moins")
    return f'<small class="pin">📌 Pinnacle (le plus fiable) : {p * 100:.0f} % · {avis}</small>'


def _en_clair(m):
    try:
        import caractere
        cc = caractere.conclusion(m.get("caractere") or {}, m.get("domicile", ""), m.get("exterieur", ""))
    except Exception:
        cc = None
    return f'<small class="car car-concl">🧠 {e(cc)}</small>' if cc else ""


def _ligne_simple(x, extra=""):
    """Une ligne de pari simple : l'essentiel visible (chances, verdict, Pinnacle, en clair), le reste dans « Voir le détail »."""
    m = x["match"]
    atouts = "".join(f'<small class="atout">{ {"forteresse": "🏰", "voyageur": "🏰✈️", "route_forte": "🛣️", "face_nul": "⚖️", "solide": "🛡️", "outsider_ext": "🧳", "defense_fer": "🧱", "attaque_route": "⚡", "passoire": "🕳️"}.get(k, "🎯") } {e(v)}</small>'
                     for k, v in (x.get("atouts") or {}).items())
    if x.get("papier"):   # 📄 prioritaire (27/12) : équipe donnée à 60 % ou plus, 8 sur 10 gagnés dans le carnet
        atouts = '<small class="atout">📄 prioritaire : donnée à 60 % ou plus (8 sur 10 gagnés dans le carnet)</small>' + atouts
    if x.get("bons"):   # ⭐ bon signal prouvé gagnant par le chasseur (25/12) : le pari passe en tête
        atouts = f'<small class="atout">⭐ bon signal prouvé : {e(" ; ".join(x["bons"]))}</small>' + atouts
    detail = (_analyse_pari(x) or pin_jambe(m, x.get("court"), x.get("cote"))) + _forme_maison(x) \
        + bloc_caractere(m, sans_conclusion=True) + _infos_classement(x)
    return (f'<li>{ecusson(m["domicile"], 26)}{ecusson(m["exterieur"], 26)}'
            f'<div class="j-txt"><b>{e(x["issue"])}</b><small>{e(m["domicile"])} – {e(m["exterieur"])}</small>'
            f'<span class="j-h">🕒 {heure(m["debut"])}</span>'
            f'<small>{pct(x["proba"])} de chances{extra}</small>'
            + _verdict_simple(x) + _pin_court(x) + _en_clair(m) + atouts
            + (f'<details class="det-p"><summary>Voir le détail</summary>{detail}</details>' if detail else "") + '</div>'
            f'<span class="j-cote">{x["cote"]:.2f}<small>{e(x.get("bookmaker") or "")}</small></span></li>')


def _mini_pin(x):
    """📌 La cote minimum du pari selon Pinnacle."""
    c = x.get("cote_min_pin")
    return f' · 📌 prix juste Pinnacle {c:.2f}'.replace(".", ",") if c else ""


def _ligne_duo(x):
    d = x["duo"]
    if d["accord"] == "oui" and d.get("confiance") == "malgre_ia":
        t = " · <strong class=vert>📌 Pinnacle seul</strong> (l'IA dit d'éviter, joué quand même : ta règle du 26/12)"
    elif d["accord"] == "oui":
        t = (" · <strong class=vert>🤝 d'accord" + (" ⭐ confiance forte" if d["confiance"] == "forte" else " · confiance moyenne")
             + "</strong>")
    elif d["accord"] == "attente":
        t = " · ⏳ l'IA n'a pas encore donné son avis"
    else:
        t = " · ✘ pas d'accord : l'IA dit " + e({"eviter": "d'éviter", "jouer": "autre chose", "prudence": "autre chose"}.get(d.get("ia"), "autre chose"))
    if d.get("raison"):
        t += f'<br><small class="car">🧠 IA : {e(d["raison"])}</small>'
    return _ligne_simple(x, f" selon Pinnacle{t}")


def _duo_txt(x):
    d = x.get("duo") or {}
    if d.get("accord") == "oui":
        t = " · <strong class=vert>🤝 l'IA est d'accord</strong>"
    elif d.get("accord") == "attente":
        t = " · ⏳ l'IA n'a pas encore vérifié ce match"
    elif d:
        t = " · ✘ l'IA ne confirme pas"
    else:
        return ""
    return t + (f'<br><small class="car">🧠 IA : {e(d["raison"])}</small>' if d.get("raison") else "")


def section_duo(j):
    """🤝 Le duo Pinnacle + IA : Pinnacle dit qui gagne, l'IA lit l'actu et confirme."""
    du = j.get("duo")
    if du is None:
        return ""
    ok = [x for x in du if x["duo"]["accord"] == "oui"]
    reste = [x for x in du if x["duo"]["accord"] != "oui"]
    out = ('<h2>🤝 Le duo Pinnacle + IA <small>Pinnacle dit qui gagne, l\'IA confirme</small></h2>'
           '<p class="note">Pinnacle (le bookmaker le plus fiable) donne l\'équipe gagnante à au moins 50 % ; '
           'l\'IA lit l\'actu (blessés, compos, forme) et l\'explique. Depuis le 27/12, elle ne bloque un pari que sur un fait concret : '
           'au moins 3 titulaires de l\'équipe jouée absents (ses « prudence » et « éviter » ne départageaient pas mieux que les cotes). '
           '⭐ confiance forte : Pinnacle à 60 % ou plus. Petite mise fixe, en simple.</p>')
    out += (f'<ul class="jambes simples">{"".join(_ligne_duo(x) for x in ok[:10])}</ul>' if ok
            else '<p class="vide">Pas encore d\'équipe où Pinnacle et l\'IA sont d\'accord ce jour-là.</p>')
    out += _bilan_atout("route_forte", "🛣️ Route forte (l'équipe qui se déplace est invaincue à l'extérieur)")
    out += _bilan_atout("solide", "🛡️ Équipe solide (l'équipe jouée n'a perdu aucun de ses derniers matchs)")
    out += _bilan_atout("defense_fer", "🧱 Défense de fer (favori à domicile qui encaisse 0,8 but ou moins ; 6 saisons : +1,9 %)")
    out += _bilan_atout("attaque_route", "⚡ Attaque en déplacement (favori 50-60 % à l'extérieur qui marque 2 buts ou plus ; 6 saisons : +2,0 %)")
    out += _bilan_atout("passoire", "🕳️ Hôte passoire (favori 60 %+ à l'extérieur, l'hôte encaisse 1,7 but ou plus ; 6 saisons : +1,1 %)")
    if reste:
        out += (f'<details class="maison-bas"><summary>{len(reste)} autre(s) favori(s) de Pinnacle sans accord de l\'IA</summary>'
                f'<ul class="jambes simples">{"".join(_ligne_duo(x) for x in reste[:10])}</ul></details>')
    return out


def section_cagnotte(j):
    """💰 Cagnotte d'essai (27/12) : on joue sans argent réel jusqu'à ce que l'appli rapporte vraiment."""
    c = j.get("cagnotte")
    if not c:
        return ""
    c17 = j.get("cagnotte_17") or {}
    sg = lambda v: f'{"+" if v >= 0 else "−"}{abs(v):.2f} €'.replace(".", ",")
    out = ('<h2>💰 Ta cagnotte d\'essai <small>sans argent réel, avec les vrais résultats</small></h2>'
           f'<p class="note">Départ le {c["depuis"][8:10]}/{c["depuis"][5:7]} avec {c["capital"]:.0f} €, 2 € sur chaque pari « à jouer ». '
           f'<b>Solde : {c["solde"]:.2f} €</b> ({sg(c["gain"])}) · {c["gagnes"]} gagnés sur {c["n"]} · '
           f'{c["roi"] * 100:+.1f} %.<br><b>{e(c["avis"])}</b></p>')
    if c17.get("n"):
        out += (f'<p class="note">Pour comparer : si la cagnotte avait démarré le 17/12, elle serait à {c17["solde"]:.2f} € '
                f'({c17["gagnes"]}/{c17["n"]}, {c17["roi"] * 100:+.1f} %).</p>')
    if c.get("derniers"):
        out += ('<ul class="jambes simples">' + "".join(
            f'<li><div class="j-txt"><b>{"✅" if x["statut"] == "gagné" else "❌"} {e(x["pari"])}</b>'
            f'<small>{e(x["match"])} · {x["jour"][8:10]}/{x["jour"][5:7]} · cote {x["cote"]:.2f} · {sg(x["gain"])}</small></div></li>'
            for x in c["derniers"]) + '</ul>')
    return out


def section_pistes(j):
    """🏠 Pari maison, 💰 bons prix, 🎁 bonus : les pistes à tester (décembre 2026)."""
    out = section_cagnotte(j) + section_duo(j)
    cj = j.get("champ_jouables") or {}
    sg = lambda v: f'{"+" if v["roi"] >= 0 else "−"}{abs(v["roi"]) * 100:.0f} %'
    out += ('<p class="note">🏆 <b>Les championnats que l\'appli sait jouer</b> (règle du 27/12 : au moins 15 paris réglés '
            'et rentables dans le carnet), du meilleur au moins bon : '
            + (" ; ".join(f'{i}. {e(k)} ({v["gagnes"]}/{v["n"]}, {sg(v)})' for i, (k, v) in enumerate(cj.items(), 1))
               or "aucun pour l'instant")
            + '. Même là, un pari n\'est à jouer que si le pronostic est bon (Pinnacle + IA, sans faute) Les paris sur une équipe donnée à <b>60 % ou plus</b> passent en tête avec 📄 (8 sur 10 gagnés dans le carnet).</p>')
    cp = j.get("champ_pause") or {}
    perd = {k: v for k, v in cp.items() if v.get("raison") == "fait perdre"}
    if perd:   # ⛔ règles du 21/12 et du 27/12 : là où l'appli perd, elle arrête et s'améliore avant d'y revenir
        out += ('<p class="note">⛔ <b>Championnats en pause</b> (l\'appli y perd dans le carnet, aucun pari à jouer) : '
                + " ; ".join(f'{e(k)} ({v["gagnes"]}/{v["n"]}, {sg(v)})'
                             for k, v in sorted(perd.items(), key=lambda t: t[1]["roi"]))
                + ". Les matchs restent suivis : ils reviennent tout seuls quand leur bilan repasse positif. "
                  "Les championnats avec moins de 15 paris réglés sont aussi en pause.</p>")
    mai = j.get("maison") or []
    out += '<h2>🏠 Le pari maison <small>en simple, Pinnacle et l\'IA d\'accord, sans alerte rouge</small></h2>'
    rg = j.get("maison_reglage")
    if rg:
        cm = f'{rg["cote_mini"]:.2f}'.replace(".", ",")
        r, ok, bas = rg["rejoue"], rg["rejoue_ok"], rg["rejoue_bas"]
        sg = lambda s: f'{"+" if (s["roi"] or 0) >= 0 else "−"}{abs(s["roi"] or 0) * 100:.0f} %'
        out += (f'<p class="note">L\'équipe qui reçoit, donnée entre 45 et 55 %. Rejoué sur le carnet ({r["n"]} matchs), '
                f'elle gagne <b>{r["gagnes"] / max(1, r["n"]) * 100:.0f} %</b> du temps, plus que ce qu\'annoncent les bookmakers. '
                f'Mais ça ne paie que si la cote est assez haute : <b>à {cm} ou plus, {sg(ok)}</b> ({ok["n"]} paris) ; '
                f'en dessous, {sg(bas)} ({bas["n"]} paris).</p>')
        out += ('<p class="note">🔍 <b>Le pari maison n\'est plus écarté par les alertes</b> (19/12) : chaque signal (désaccord Pinnacle + IA, '
                'match piège, série noire…) est affiché « à étudier » avec ce qu\'il a donné par le passé sur le carnet. '
                'Seul un signal <b>prouvé perdant</b> par le chasseur de fautes écarte un pari. Exemple : « match piège » est passé 22 fois sur 37 (+9 %).</p>')
        sv, so, dj = rg["suivi"], rg["suivi_ok"], rg.get("dernier")
        if sv["n"]:
            out += (f'<p class="note">🧪 Suivi depuis le 12/12 : <b>{sv["gagnes"]} passés sur {sv["n"]}</b> ({sg(sv)})'
                    + (f' · avec la règle des {cm} : {so["gagnes"]} sur {so["n"]} ({sg(so)})' if so["n"] else "")
                    + (f' · dernier jour joué ({nom_jour(rg["dernier_jour"])}) : {dj["gagnes"]} sur {dj["n"]}' if dj and dj["n"] else "")
                    + '.</p>')
        else:
            out += _suivi("maison", "12/12")
        fa = j.get("maison_fautes") or {}
        if fa:
            act = [f for f in fa.values() if f["actif"]]
            bns = [f for f in fa.values() if f.get("bon")]
            obs = sorted((f for f in fa.values() if not f["actif"] and f["roi"] < 0 and f["n"] >= 15), key=lambda f: f["roi"])
            out += ('<p class="note">🕵️ <b>Chasseur de fautes</b> : chaque matin, il vérifie sur le carnet quels signaux font perdre '
                    'et lesquels font gagner, pour tous les paris (maison, crible, duo, bonus). '
                    + ('Écartés automatiquement : ' + " ; ".join(f'{e(f["nom"])} ({sg(f)} sur {f["n"]})' for f in act) + '. '
                       if act else "Aucun signal assez prouvé pour être écarté pour l'instant. ")
                    + ('⭐ Bons signaux prouvés (paris mis en tête) : ' + " ; ".join(f'{e(f["nom"])} ({sg(f)} sur {f["n"]})' for f in bns) + '. '
                       if bns else "⭐ Aucun bon signal assez prouvé pour l'instant. ")
                    + ('En observation : ' + " ; ".join(f'{e(f["nom"])} ({sg(f)} sur {f["n"]} paris, '
                                                        f'les autres {"+" if f["roi_sans"] >= 0 else "−"}{abs(f["roi_sans"]) * 100:.0f} %)' for f in obs[:3])
                       + " : pas encore assez sûr pour l'écarter." if obs else "")
                    + ' Le match qu\'une IA dit d\'éviter est toujours écarté.</p>')
        out += _chasseur_controles(j.get("chasseur") or {}, sg)
        ma = MAISON_ATOUTS
        if ma.get("avec_atout") or ma.get("sans_atout"):
            fa_ = lambda k: (f'{ma[k]["gagnes"]} passés sur {ma[k]["n"]} ({sg(ma[k])})' if ma.get(k) else "pas encore de résultat")
            out += (f'<p class="note">🏰🎯 Avec un atout (forteresse à domicile ou bête noire) : {fa_("avec_atout")} · '
                    f'sans atout : {fa_("sans_atout")}.'
                    f' 🏰✈️ Double atout (forteresse + adversaire qui ne gagne pas à l\'extérieur) : {fa_("voyageur")}.</p>')
        bons = [x for x in mai if x.get("prix_ok", True)]
        bas_l = [x for x in mai if not x.get("prix_ok", True)]
        out += (f'<ul class="jambes simples">{"".join(_ligne_simple(x, " · <strong class=vert>✅ bon prix</strong>" + _mini_pin(x)) for x in bons[:8])}</ul>'
                if bons else '<p class="vide">Aucun pari maison au bon prix ce jour-là : on passe.</p>')
        if bas_l:
            out += (f'<details class="maison-bas"><summary>{len(bas_l)} autre{"s" if len(bas_l) > 1 else ""} écarté{"s" if len(bas_l) > 1 else ""} '
                    f'(pas d\'accord Pinnacle + IA ou faute connue)</summary><ul class="jambes simples">'
                    f'{"".join(_ligne_simple(x, (" · 🕵️ " + e("; ".join(x["faute"])) if x.get("faute") else f" · ⚠️ il faudrait {cm}") + _mini_pin(x)) for x in bas_l[:8])}</ul></details>')
        return out + _pistes_suite(j)
    out += ('<p class="note">L\'équipe qui reçoit, donnée entre 45 et 55 % : la seule piste restée positive avant '
            'et après le 24 novembre (+5,6 % sur 221 paris). À jouer en simple, petite mise, seulement si le test confirme.</p>')
    out += _suivi("maison", "12/12")
    out += (f'<ul class="jambes simples">{"".join(_ligne_simple(x) for x in mai[:8])}</ul>' if mai
            else '<p class="vide">Pas de pari maison ce jour-là.</p>')
    return out + _pistes_suite(j)


MEMOIRE_CRIBLE = {}   # 📚 les leçons du carnet (posées par agent.py)


def _lecons_crible():
    """Ce que la mémoire a appris : les championnats et les genres de paris qui passent (ou pas)."""
    mem = MEMOIRE_CRIBLE or {}
    ch = [(k, v) for k, v in (mem.get("champ") or {}).items() if v["n"] >= 25]
    if not ch:
        return ""
    bons = sorted((x for x in ch if x[1]["roi"] > 0), key=lambda x: -x[1]["roi"])[:4]
    mauvais = sorted((x for x in ch if x[1]["roi"] <= -0.12), key=lambda x: x[1]["roi"])[:4]
    f = lambda k, v: f'{e(k)} {v["roi"] * 100:+.0f} %'
    return (f'<p class="note">📚 <b>Ce que la mémoire a appris</b> ({mem.get("n", 0)} paris simples réglés) : '
            + ("ça passe bien en " + ", ".join(f(k, v) for k, v in bons) + ". " if bons else "")
            + ("Ça perd en " + ", ".join(f(k, v) for k, v in mauvais) + " : écartés. " if mauvais else "")
            + 'Chaque pari ci-dessous est jugé avec ces leçons, le consensus des bookmakers et la cote Betclic.</p>')


def _ligne_crible(x):
    mt, mc = x.get("mem_type"), x.get("mem_champ")
    mem = " · ".join(f'{e(v["lib"])} : passé {v["reel"] * 100:.0f} % ({v["n"]} paris, {v["roi"] * 100:+.0f} %)'
                     for v in (mt, mc) if v)
    lab = (f' · 📚 {mem}' if mem else "") + f' · {"rapporte" if round((x["retour"] - 1) * 100) >= 0 else "perd"} <strong class="{"vert" if x["retour"] >= 1 else ""}">{abs(round((x["retour"] - 1) * 100))} %</strong> en moyenne à cette cote'
    du = x.get("duo") or {}
    if du.get("p_pinnacle"):
        lab += f' · 📌 Pinnacle {du["p_pinnacle"] * 100:.0f} %'
    if du.get("accord") == "oui":
        lab += " · 🤝 l'IA est d'accord" + (" ⭐" if du.get("confiance") == "forte" else "")
    elif du.get("accord") == "non" and du.get("ia"):
        lab += " · ✘ l'IA ne confirme pas"
    if x["jouer"]:
        lab += " · <strong class=vert>✅ à jouer</strong>" + (" (🏠 pari maison)" if x.get("maison") else "")
    elif x["alertes"]:
        lab += " · " + " · ".join(f'<span class="rouge">⚠️ {e(a)}</span>' for a in x["alertes"][:2])
    if x["proba"] < 0.25:
        lab += " · ⚠️ coup risqué, gagne rarement"
    elif x["risque"]:
        lab += f" · 🟠 risque moyen : gagne environ 1 fois sur {round(1 / x['proba'])}"
    return _ligne_simple(dict(x, atouts={k: v for k, v in (x.get("atouts") or {}).items() if k in ("route_forte", "solide", "defense_fer", "attaque_route", "passoire")} or None), lab)


def section_crible(j):
    """🔎 Tous les matchs du jour au crible Betclic, jugés par la mémoire du carnet (15/12/2026)."""
    cr = j.get("crible") or []
    if not cr:
        return ""
    jouer = j.get("crible_jouer") or []
    ids_j = {(x["match"]["id"], x["court"]) for x in jouer}
    # un pari par match pour le reste : le plus sûr sans alerte, sinon le plus sûr
    par_match = {}
    for x in sorted(cr, key=lambda x: (bool(x["alertes"]), -x["proba"])):
        if (x["match"]["id"], x["court"]) not in ids_j and x["match"]["id"] not in {y["match"]["id"] for y in jouer}:
            par_match.setdefault(x["match"]["id"], x)
    reste = sorted(par_match.values(), key=lambda x: -x["retour"])
    presque = [x for x in reste if x["retour"] >= 0.97 and not x["alertes"] and not x["risque"]]
    risques = [x for x in cr if x["risque"] and x["retour"] >= 1 and not x["alertes"]]
    autres = [x for x in reste if x not in presque]
    nm = len({x["match"]["id"] for x in cr})
    out = (f'<h2>🔎 Tous les matchs au crible Betclic <small>{nm} match{"s" if nm > 1 else ""}, jugés par la mémoire</small></h2>'
           + _lecons_crible()
           + '<p class="note"><b>✅ À jouer</b> = rentable d\'après la mémoire du carnet (au moins 40 % de chances, la cote Betclic rapporte), '
             'sans alerte rouge, <b>et 🤝 Pinnacle + IA d\'accord</b> : Pinnacle met cette issue devant et l\'IA, si elle a lu l\'actu, '
             'ne dit pas le contraire. En simple, petite mise.</p>' + _suivi("crible", "15/12"))
    out += (f'<ul class="jambes simples">{"".join(_ligne_crible(x) for x in jouer[:12])}</ul>' if jouer
            else '<p class="vide">Aucun pari rentable avec l\'accord Pinnacle + IA ce jour-là : on passe.</p>')
    if presque:
        out += (f'<details class="maison-bas" open><summary>🟡 {len(presque)} presque (la cote Betclic doit monter un peu)</summary>'
                f'<ul class="jambes simples">{"".join(_ligne_crible(x) for x in presque[:10])}</ul></details>')
    if risques:
        out += (f'<details class="maison-bas"><summary>⚠️ {len(risques)} coup{"s" if len(risques) > 1 else ""} risqué{"s" if len(risques) > 1 else ""} '
                f'rentable{"s" if len(risques) > 1 else ""} (moins de 40 % de chances : perd souvent, mise minuscule ou passe)</summary>'
                f'<ul class="jambes simples">{"".join(_ligne_crible(x) for x in risques[:10])}</ul></details>')
    if autres:
        out += (f'<details class="maison-bas"><summary>Voir les {len(autres)} autres matchs (pas rentables ou alerte)</summary>'
                f'<ul class="jambes simples">{"".join(_ligne_crible(x) for x in autres)}</ul></details>')
    return out

def section_voyage(j):
    """🧳 Outsider en voyage (27/12) : piste en test, suivie au carnet."""
    vo = j.get("voyage")
    if vo is None:
        return ""
    out = ('<h2>🧳 Outsider en voyage <small>piste en test, pas encore à jouer</small></h2>'
           '<p class="note">L\'équipe qui se déplace est donnée à 35-50 % avec une cote de 2 ou plus. Sur le carnet (27/12) : '
           '123 gagnés sur 266, +3,8 %, positif avant et après le 20/11, et +14 % dans les championnats que l\'appli sait jouer. '
           'Chaque match est noté au carnet pour voir si ça tient en vrai.</p>')
    out += _bilan_atout("outsider_ext", "🧳 Bilan réel depuis le 27/12")
    bons = [x for x in vo if x.get("jouable")]
    out += (f'<ul class="jambes simples">{"".join(_ligne_simple(x, " · 🏆 bon championnat") for x in bons[:10])}</ul>' if bons
            else '<p class="vide">Aucun outsider en voyage dans un bon championnat ce jour-là.</p>')
    autres = [x for x in vo if not x.get("jouable")]
    if autres:
        out += (f'<details class="maison-bas"><summary>{len(autres)} autre(s) dans des championnats en pause</summary>'
                f'<ul class="jambes simples">{"".join(_ligne_simple(x) for x in autres[:10])}</ul></details>')
    return out


def _pistes_suite(j):
    """💰 bons prix et 🎁 bonus (inchangés)."""
    out = section_voyage(j)
    bp = j.get("bonprix") or []
    out += '<h2>💰 Les bons prix <small>un bookmaker paie plus que la cote juste</small></h2>'
    out += ('<p class="note">Ici on ne devine pas le gagnant : on joue quand un bookmaker français paie nettement plus que '
            'la cote juste (moyenne des bookmakers, Pinnacle en tête). C\'est la seule méthode avec un avantage mathématique, '
            'mais il faut des comptes chez plusieurs bookmakers, et les occasions sont rares.</p>')
    out += _suivi("bonprix", "12/12")
    lignes_bp = "".join(_ligne_simple(x, f' · cote juste {x["cote_juste"]:.2f} · <strong class="vert">+{x["edge"] * 100:.0f} %</strong>')
                        for x in bp[:8])
    out += (f'<ul class="jambes simples">{lignes_bp}</ul>' if bp
            else '<p class="vide">Aucun bon prix ce jour-là : aucune cote ne dépasse nettement la cote juste.</p>')
    bo = j.get("bonus") or {}
    fb, rb = bo.get("freebet"), bo.get("rembourse")
    if fb or rb:
        out += '<h2>🎁 Tes bonus de bienvenue <small>le plus sûr pour gagner un peu</small></h2>'
        out += ('<p class="note">Chaque bookmaker français offre un bonus à l\'inscription (freebets ou premier pari remboursé). '
                'Vérifie l\'offre exacte et ses conditions sur le site du bookmaker. Réservé aux majeurs. '
                'Joue-le sur le bon match pour en garder le maximum :</p><ul class="jambes simples">')
        if rb:
            out += _ligne_simple(rb, " selon Pinnacle · <strong>1er pari remboursé</strong> : vise ce pari ; s'il perd, tu récupères ta mise en freebet"
                                 + _duo_txt(rb))
        if fb:
            out += _ligne_simple(fb, f' selon Pinnacle · <strong>freebet</strong> : tu gardes en moyenne <strong class="vert">{fb["valeur"] * 100:.0f} %</strong> de sa valeur'
                                 + _duo_txt(fb))
        out += '</ul>' + _bilan_atout("face_nul", "⚖️ Face-à-face nul (match équilibré, souvent nul entre ces deux équipes)")
        out += '<p class="note">Un freebet ne rend pas la mise : on le joue sur une cote de 3 à 7, pas sur un favori. Ouvre un compte à la fois, et ne remets jamais plus que le dépôt minimum.</p>'
    return out


def section_comparatif(c):
    """🏆 Mon appli contre le pari le plus simple : toujours le favori des bookmakers."""
    if not c or not c.get("semaines"):
        return ""
    f = lambda s: ("—" if not s or s.get("roi") is None else
                   f'<b class="{"vert" if s["roi"] >= 0 else "rouge"}">{"+" if s["roi"] >= 0 else "−"}{abs(s["roi"]) * 100:.0f} %</b>'
                   f'<small>{s["n"]} paris</small>')
    lignes = "".join(f'<tr><td>sem. du {l["semaine"][8:10]}/{l["semaine"][5:7]}</td><td class="r">{f(l["favori"])}</td>'
                     f'<td class="r">{f(l["appli"])}</td><td class="r">{f(l.get("maison"))}</td></tr>' for l in c["semaines"])
    t = c["total"]
    ra, rf = (t.get("appli") or {}).get("roi"), (t.get("favori") or {}).get("roi")
    verdict = ("" if ra is None or rf is None else
               "✅ <b>Ton appli fait mieux que le pari favori</b> sur ces semaines." if ra > rf else
               "Pour l'instant, <b>le pari favori fait mieux</b> que ton appli sur ces semaines : elle doit encore progresser.")
    return f"""<h3 class="sous">🏆 Mon appli contre le pari favori</h3>
    <p class="note">Le test le plus simple : est-ce que l'appli fait mieux que de jouer à chaque fois le favori des bookmakers ?
      (rendement : ce que rapporte 1 € misé, en fictif)</p>
    <table class="hist"><tr><th></th><th class="r">🏦 Favori</th><th class="r">📱 Mon appli</th><th class="r">🏠 Maison</th></tr>
    {lignes}<tr><td><b>Total</b></td><td class="r">{f(t.get("favori"))}</td><td class="r">{f(t.get("appli"))}</td><td class="r">{f(t.get("maison"))}</td></tr></table>
    <p class="note">{verdict}</p>"""


def section_bookmakers(f):
    """🏦 Quels bookmakers se trompent le moins ? (mesuré sur les matchs joués)"""
    titre = '<h3 class="sous">🏦 Les bookmakers les plus justes</h3>'
    if not f:
        return titre + ('<p class="note">La mesure commence : pour chaque match joué, on compare la probabilité de chaque '
                        'bookmaker au vrai résultat. Les plus justes compteront plus dans les calculs de l\'expert.</p>')
    lignes = "".join(
        f'<tr><td>{i + 1}. {e(NOMS_BK.get(k, k))}<small>{x["n"]} matchs · favori juste {x["favori_ok"] * 100:.0f} %</small></td>'
        f'<td class="r">{x.get("relatif", 0) * 1000:+.1f}<small>poids ×{x.get("poids", 1):.1f}</small></td></tr>'
        for i, (k, x) in enumerate(sorted(f.items(), key=lambda kv: kv[1].get("relatif", kv[1]["brier"]))))
    return titre + ('<p class="note">Écart d\'erreur par rapport aux autres bookmakers, sur les mêmes matchs (négatif = plus juste que les autres). '
                    'Le poids, c\'est combien il compte dans la probabilité de l\'expert : il grandit avec le nombre de matchs.</p>'
                    f'<table class="hist">{lignes}</table>')


def section_clv(c):
    titre = '<h3 class="sous">⏱️ Le marché donne-t-il raison à l\'expert ?</h3>'
    if not c or not c.get("n"):
        return titre + ('<p class="note">On compare la chance donnée par l\'expert le matin à celle des cotes juste avant le match. '
                        'Si elle monte après son prono, le marché lui donne raison : c\'est le meilleur signe d\'un vrai avantage. '
                        'La mesure commence.</p>')
    bon = c["moyenne"] > 0
    return titre + f"""<div class="bilan">
      <div><span>Paris mesurés</span><b>{c["n"]}</b></div>
      <div><span>Écart moyen</span><b class="{"vert" if bon else "rouge"}">{"+" if bon else "−"}{abs(c["moyenne"]) * 100:.1f} pts</b></div>
      <div><span>Cote battue</span><b>{c["positifs"] * 100:.0f} %</b><small>des paris</small></div></div>
    <p class="note">{"✅ Le marché va dans le sens de l'expert après ses pronos : bon signe." if bon else
                     "Le marché ne va pas encore dans le sens de l'expert : son avantage n'est pas prouvé."}
      Comparaison des cotes ESPN le matin et à la dernière lecture avant le match : une indication.</p>"""


def section_duel_ia(d):
    if not d:
        return ""
    j, p, ev, dz = d["jouer"], d["prudence"], d["eviter"], d["desaccord"]
    if not (j["n"] or ev["n"] or dz["n"]):
        return """<h3 class="sous">🤖 L'IA contre les bookmakers</h3>
    <p class="note">Le score commence : à chaque match joué, on compare ce que l'IA avait dit et ce que disaient les cotes.</p>"""
    pc = lambda x: "—" if x is None else f"{x * 100:.0f} %"
    verdict = {"ia": "🤖 <b>L'IA voit plus juste que les bookmakers</b> : ses avis passent devant.",
               "bk": "🏦 <b>Les bookmakers voient plus juste</b> : l'IA sert surtout à écarter les pièges.",
               "egal": "⚖️ Pas encore assez de matchs (15) pour dire qui est le meilleur."}[d.get("meilleur", "egal")]
    ex = "".join(f'<tr><td>{e(x["match"])}<small>{e(x["jour"][8:10])}/{e(x["jour"][5:7])} · {e(x["score"])}</small></td>'
                 f'<td class="r">{"🤖 IA" if x["qui"] == "ia" else "🏦 Bookmakers" if x["qui"] == "bk" else "🤝 Aucun"}</td></tr>'
                 for x in d.get("exemples", []))
    return f"""<h3 class="sous">🤖 L'IA contre les bookmakers</h3>
    <div class="bilan">
      <div><span>« Je joue » passés</span><b>{pc(j["reel"])}</b><small>cotes : {pc(j["attendu"])} · {j["n"]} matchs</small></div>
      <div><span>« Prudence » passés</span><b>{pc(p["reel"])}</b><small>cotes : {pc(p["attendu"])} · {p["n"]} matchs</small></div>
      <div><span>Favori « à éviter » gagnant</span><b>{pc(ev["reel"])}</b><small>cotes : {pc(ev["attendu"])} · {ev["n"]} matchs</small></div>
      <div><span>Désaccords</span><b>IA {dz["ia"]} – {dz["bk"]}</b><small>{dz["aucun"]} pour personne</small></div>
    </div>
    <p class="note">{verdict}</p>
    {'<table class="hist">' + ex + '</table>' if ex else ''}"""


def liste_avis(j):
    pr = j.get("pronos") or {}
    if not pr:
        return ""
    lignes = ""
    rang_v = {"jouer": 0, "prudence": 1, "eviter": 3}
    rang_n = {"forte": 1, "bonne": 1, "moyenne": 2, "ouvert": 3}

    def rang(m):
        v = m.get("verdict_ia")
        return (rang_v[v["verdict"]] if v else 2 + rang_n.get((pr.get(m["id"]) or {}).get("niveau"), 2) / 10, m["debut"])

    for m in sorted(j["analyses"], key=rang):
        a = pr.get(m["id"])
        if not a:
            continue
        v = m.get("verdict_ia")
        piege = ""
        if v:
            cls, badge = VERDICT_IA[v["verdict"]]
            issue = next((i for i in m["issues"] if i["court"] == v.get("pari")), None)
            pari = f"{issue['issue']} · {issue['cote']:.2f}" if issue and v["verdict"] != "eviter" else \
                (f"Ne pas jouer {issue['issue'].lower()}" if issue else "Pas de pari")
            txt = v["raison"]
            icone = "🤖"
        else:
            auj = j.get("quand") == "aujourd'hui"
            cls, badge = ("att", "⚪ Pas vérifié par l'IA") if auj else ("att", "⏳ Vérifié par l'IA le jour du match")
            if a["niveau"] == "ouvert":
                pari = "Pas de pari conseillé"
            else:
                pari = f"{a['issue']} · {a['cote']:.2f}"
            ia = (m.get("avis") or {})
            txt = ia.get("resume") or (
                "Chaque matin, l'IA vérifie les 12 matchs les plus importants (ceux des combinés d'abord). Celui-ci n'en fait "
                "pas partie aujourd'hui : avis basé sur les cotes, la forme et les absences connues." if auj else
                "L'IA lira l'actu (blessés, compos, forme) le matin du match.")
            icone = "🤖" if ia.get("resume") else "💡"
        fat = m.get("fatigue") or {}
        if fat:
            txt = txt + " 😓 " + " ; ".join(fat.values()) + "."
        if a.get("rebond"):
            piege += ' <span class="av-r">🔄 rebond</span>'
        duo = bloc_duo(m, v)
        lignes += f"""<li class="av-l av-{cls}"><div class="av-h"><span>{ecusson(m["domicile"], 22)}{ecusson(m["exterieur"], 22)}</span>
          <div><b>{e(m["domicile"])} – {e(m["exterieur"])}</b><small>{heure(m["debut"])} · {e(championnat(m.get("sport_key", ""), m["championnat"])[1])}</small></div></div>
          <div class="av-v">{badge}</div>
          <div class="av-p1"><b>{e(pari)}</b>{piege}</div>{duo}<small class="av-ia">{icone} {e(txt)}</small></li>"""
    return f"""<h2>🗂️ L'avis de l'expert <small>le verdict de l'IA, match par match</small></h2><ul class="av">{lignes}</ul>"""


NIVEAUX_TXT = {"forte": "💪 Forte", "bonne": "👍 Bonne", "moyenne": "🤔 Moyenne", "ouvert": "🎲 Ouvert"}


def section_semaine(s):
    if not s:
        return ""
    suivis = s.get("suivis") or []
    tk = s.get("ticket")
    if not suivis:
        return ""
    def quand(iso):
        d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(PARIS)
        return f"{JOURS[d.weekday()]} {d.day} · {d:%H:%M}"
    ticket_html = ""
    if tk:
        jambes = ""
        for j in tk["jambes"]:
            a = j.get("avis") or {}
            cls, titre = AVIS.get(a.get("avis"), ("att", "Analyse en cours"))
            jambes += f"""<li>{ecusson(j["domicile"], 26)}{ecusson(j["exterieur"], 26)}
          <div class="j-txt"><b>{e(j["issue"])}</b><small>{e(j["domicile"])} – {e(j["exterieur"])} · {quand(j["debut"])}</small>
          <small class="pq-j">🤖 <b class="sm-{cls}">{titre}</b>{' : ' + e(a.get("resume", "")) if a.get("resume") else ''}</small>{pin_jambe(j.get("id"), j.get("court"), j.get("cote_t"))}</div>
          <span class="j-cote">{j["cote_t"]:.2f}</span></li>"""
        pari = {"type": "combine", "id": "semaine-" + "-".join(j["id"][:6] for j in tk["jambes"]), "date": tk["jambes"][0]["debut"],
                "match": " + ".join(j["domicile"] + " – " + j["exterieur"] for j in tk["jambes"]),
                "pari": f"Ticket de la semaine · {len(tk['jambes'])} matchs", "cote": round(tk["cote"], 2), "bk": tk["bookmaker"],
                "jambes": [{"id": j["id"], "court": j["court"], "pari": j["issue"]} for j in tk["jambes"]]}
        ticket_html = f"""
    <article class="carte combo st-semaine" data-style="semaine" data-cote="{tk['cote']:.4f}" data-pari="{e(json.dumps(pari, ensure_ascii=False))}">
      <div class="combo-t"><span class="ct"><i class="ct-e">🔭</i> <span class="ct-n">Ticket de la semaine</span></span><span class="badge c-forte">Suivi de près</span></div>
      <p class="combo-desc">Les matchs où l'expert a le plus confiance, analysés en profondeur chaque jour jusqu'au coup d'envoi.</p>
      <div class="chance"><div class="chance-b"><span style="width:{max(3, round(tk["proba"] * 100))}%"></span></div>
        <b>{pct(tk["proba"])}</b><small>de chances que ça passe</small></div>
      <ul class="jambes">{jambes}</ul>
      <div class="pari">
        <div><div class="lbl">Cote du ticket</div><div class="choix">{len(tk["jambes"])} matchs chez {e(tk["bookmaker"])}</div></div>
        <div class="cote"><div class="lbl">Cote</div><div class="num">{tk["cote"]:.2f}</div></div>
      </div>
      <div class="calc" hidden></div>
      {BOUTON_JOUE}
    </article>"""
    lignes = ""
    for x in suivis:
        a = x.get("avis") or {}
        if x["statut"] == "suivi":
            etat = {"confirme": "✅ confirmé", "prudence": "⚠️ prudence"}.get(a.get("avis"), "🔎 en analyse")
            det = e(a.get("resume", "")) if a.get("resume") else f"{pct(x['proba'])} de chances · cote {x['cote']:.2f}"
        else:
            etat, det = "❌ retiré", e(x.get("raison", ""))
        n = len(x.get("analyses") or [])
        lignes += f"""<li class="sm-l {'out' if x['statut'] != 'suivi' else ''}"><div><b>{e(x["issue"])}</b>
          <small>{e(x["domicile"])} – {e(x["exterieur"])} · {quand(x["debut"])}</small><small class="sm-d">{det}</small></div>
          <span class="sm-e">{etat}<small>{n} analyse{'s' if n > 1 else ''}</small></span></li>"""
    return f"""
<section class="sem">
  <h2>🔭 La sélection de la semaine <small>suivie jusqu'au jour J</small></h2>
  {ticket_html or '<p class="note">Pas encore assez de matchs solides pour un ticket : l\'expert continue de chercher.</p>'}
  <details class="sm-det"><summary>Les {len(suivis)} matchs suivis par l'expert <span class="cpt">▾</span></summary><ul class="sm-liste">{lignes}</ul></details>
</section>"""


def section_autopsie(lecons, ajust):
    from autopsie import TRAITS, MIN_N
    if not lecons and not ajust:
        return '<p class="vide">Dès qu\'un prono sera perdu, l\'expert en fera l\'autopsie ici.</p>'
    cartes = ""
    for l in reversed(lecons or []):
        prev = {"oui": ("bad", "Prévisible"), "en partie": ("warn", "En partie prévisible"), "non": ("ok", "Malchance")}.get(l.get("previsible"), ("att", "?"))
        cartes += f"""<li class="ap"><div class="ap-h"><b>{e(l["match"])}</b><span class="ap-s">{e(l.get("score") or "")}</span></div>
          <small>❌ {e(l["pari"])}{f' · cote {l["cote"]:.2f}' if l.get("cote") else ''}{f' · {pct(l["proba"])} de chances' if l.get("proba") else ''}</small>
          <p>{e(l.get("pourquoi") or "")}</p>
          {f'<p class="ap-sig">🔎 Signal raté : {e(l["signal_rate"])}</p>' if l.get("signal_rate") else ''}
          <p class="ap-l"><span class="ap-p ap-{prev[0]}">{prev[1]}</span> 📚 {e(l.get("lecon") or "")}</p></li>"""
    lignes = ""
    for k, s in sorted((ajust or {}).items(), key=lambda x: -x[1]["n"]):
        if k not in TRAITS:
            continue
        c = "vert" if s["ecart"] >= 0 else "rouge"
        etat = ("⬇️ pénalisé" if s["ajust"] < 0 else "⬆️ favorisé" if s["ajust"] > 0 else "observé") if s["n"] >= MIN_N else f"observé ({s['n']}/{MIN_N})"
        lignes += f"""<tr><td>{e(TRAITS[k])}<small>{pct(s["reussite"])} réussis · {pct(s["attendu"])} attendus · {etat}</small></td>
          <td class="r"><b class="{c}">{s["ecart"] * 100:+.0f} pts</b></td></tr>"""
    return f"""{f'<ul class="aps">{cartes}</ul>' if cartes else ''}
    {f'<h3 class="sous">📐 Ce qu\'il ajuste tout seul</h3><p class="note">Pour chaque type de pari : réussite réelle contre réussite attendue. Au-delà de {MIN_N} pronos, un écart de 8 points change sa sélection.</p><table class="hist">{lignes}</table>' if lignes else ''}"""


def section_specialites(detail, ajust):
    if not detail:
        return ""
    lignes = ""
    for ch, s in sorted(detail.items(), key=lambda x: -x[1]["n"]):
        if not ch or not s["n"]:
            continue
        a = (ajust or {}).get(ch, 0)
        etat = "⭐ spécialité" if a > 0 else "⛔ écarté des tickets" if a < 0 else (f"observé ({s['n']}/15)" if s["n"] < 15 else "neutre")
        c = "vert" if (s["roi"] or 0) >= 0 else "rouge"
        lignes += f"""<tr><td>{e(ch)}<small>{s["gagnes"]} gagnés sur {s["n"]} · {etat}</small></td>
          <td class="r"><b class="{c}">{pct(s["roi"], True) if s["roi"] is not None else "—"}</b></td></tr>"""
    return f"""<h3 class="sous">🏆 Ses championnats</h3><p class="note">Là où il gagne vraiment, il est favorisé ; là où il perd (15 pronos minimum), il est écarté des tickets.</p><table class="hist">{lignes}</table>"""


def section_historique(historique, b):
    if not historique:
        return '<p class="vide">Le suivi commencera après les premiers paris.</p>'
    roi = pct(b["roi"], True) if b["roi"] is not None else "—"
    cls = "vert" if b["benefice"] >= 0 else "rouge"
    lignes = ""
    for h in sorted(historique, key=lambda h: h["date"], reverse=True)[:20]:
        st = {"gagné": "ok", "perdu": "bad"}.get(h["statut"], "att")
        lignes += f"""<tr><td>{e(h["match"])}<small>{e(h["pari"])} · {h["cote"]:.2f}{' · ' + e(h["score"]) if h.get("score") else ''}</small></td>
          <td class="r">{euros(h["mise"])}</td><td class="r"><span class="st {st}">{e(h["statut"])}</span></td></tr>"""
    return f"""
    <div class="bilan">
      <div><span>Paris réglés</span><b>{b["nb"]}</b></div>
      <div><span>Gagnés</span><b>{b["gagnes"]}</b></div>
      <div><span>Bénéfice</span><b class="{cls}">{euros(b["benefice"], True)}</b></div>
      <div><span>Rendement</span><b class="{cls}">{roi}</b></div>
    </div>
    <p class="note">Le rendement compte plus que le nombre de paris gagnés. Juge l'agent sur 200 paris minimum, pas sur une semaine.</p>
    <table class="hist">{lignes}</table>"""


def mot_agent(analyses, values, combos, quand="aujourd'hui", k=0):
    jouables = [m for m in values if (m.get("avis") or {}).get("avis") != "eviter"]
    conseilles = [c for c in combos if c.get("conseille")]
    if jouables or conseilles:
        icone, titre = "🎯", f"Il y a de quoi jouer {quand}"
        lignes = []
        if jouables:
            m = jouables[0]; v = m["value"]
            lignes.append(f"<b>{len(jouables)} bon{'s' if len(jouables) > 1 else ''} pari{'s' if len(jouables) > 1 else ''}</b>. "
                          f"Le meilleur : <b>{e(v['issue'])}</b> ({e(m['domicile'])} – {e(m['exterieur'])}) à <b>{v['cote']:.2f}</b> chez {e(v['bookmaker'])}.")
        if conseilles:
            noms = ", ".join(f"{c['emoji']} {e(c['nom'])}" for c in conseilles)
            lignes.append(f"Combiné{'s' if len(conseilles) > 1 else ''} conseillé{'s' if len(conseilles) > 1 else ''} : <b>{noms}</b>.")
        eviter = sum(1 for m in values if (m.get("avis") or {}).get("avis") == "eviter")
        if eviter:
            lignes.append(f"⚠️ L'IA a écarté {eviter} pari{'s' if eviter > 1 else ''} après lecture de l'actu.")
        ton = "go"
    else:
        icone, titre = "🧘", f"{quand[0].upper() + quand[1:]}, le plus malin c'est d'attendre"
        lignes = ["Aucune cote ne paie plus que le vrai risque : les bookmakers sont trop gourmands sur ces matchs. "
                  "Garder ton argent, c'est gagner contre eux."]
        if combos:
            c = max(combos, key=lambda c: c["edge"])
            lignes.append(f"Si tu veux quand même jouer, le ticket le moins cher est le {c['emoji']} <b>{e(c['nom'])}</b> "
                          f"({round(c['proba'] * 100)} % de chances).")
        ton = "calme"
    if not analyses:
        icone, titre, ton = "📭", f"Pas de match suivi {quand}", "calme"
        lignes = ["Les bookmakers n'ont pas encore publié de cotes pour ce jour dans les championnats suivis."]
    if k >= 1 and analyses:
        lignes.append("🕒 <i>Verdict provisoire : les cotes et les compos bougent. L'agent refait le point chaque matin à 6 h 45.</i>")
    return f"""<section class="mot {ton}"><div class="mot-i">{icone}</div><div><div class="mot-t">Le mot de l'agent</div>
      <h3>{titre}</h3>{''.join(f'<p>{l}</p>' for l in lignes)}</div></section>"""


def statut_ia(ia):
    if not ia:
        return ""
    if ia["etat"] == "active":
        souv = f" 🧠 {ia['souvenirs']} avec des souvenirs des jours précédents." if ia.get("souvenirs") else ""
        return f"🤖 IA active : {ia['ok']} match{'s' if ia['ok'] > 1 else ''} vérifié{'s' if ia['ok'] > 1 else ''} (actu, compos, avis d'experts).{souv}"
    if ia["etat"] == "rien":
        return "🤖 IA prête : aucun match à vérifier aujourd'hui."
    if ia["etat"] == "erreur":
        return f"🤖 IA en erreur : {e(ia.get('erreur') or '')}"
    return "🤖 IA éteinte (clé ANTHROPIC_API_KEY absente)."


def generer(chemin, analyses, values, historique, b, infos, combos=None):
    global DUEL_IA, ROI_STYLE, IA_FIABLE, PAR_CAT, MAISON_ATOUTS, ATOUTS_EXTRA
    PAR_ID.clear()
    PAR_ID.update({m["id"]: m for m in analyses if m.get("id")})
    for jr in (infos.get("jours") or []):
        PAR_ID.update({m["id"]: m for m in (jr.get("analyses") or []) if m.get("id") and m["id"] not in PAR_ID})
    MAISON_ATOUTS = (infos.get("expert") or {}).get("maison_atouts") or {}
    ATOUTS_EXTRA = (infos.get("expert") or {}).get("atouts_extra") or {}
    PAR_CAT = (infos.get("expert") or {}).get("par_cat") or {}
    DUEL_IA = infos.get("duel_ia") or {}
    ROI_STYLE = (infos.get("expert") or {}).get("roi_style") or {}
    IA_FIABLE = bool(infos.get("ia_fiable"))
    fact_roi = json.dumps({k: (1.5 if v > 0.2 else 0.5 if v < 0 else 1) for k, v in ROI_STYLE.items()})
    if isinstance(combos, dict):
        combos = [combos]
    combos = [c for c in (combos or []) if c]
    d = infos["genere"].astimezone(PARIS)
    date_txt = f"{['Lundi','Mardi','Mercredi','Jeudi','Vendredi','Samedi','Dimanche'][d.weekday()]} {d.day} {MOIS[d.month-1]}"

    a_jouer = [m for m in values if not (m.get("avis") and m["avis"].get("avis") == "eviter")]
    total_mises = sum(m["value"]["mise"] for m in a_jouer)

    if values:
        cartes = "".join(carte_value(m) for m in values)
    else:
        cartes = """<div class="rien"><div class="sifflet">🧘</div><b>Aucun pari simple aujourd'hui.</b>
        <p>Aucune cote ne paie plus que le vrai risque. Ne pas parier, c'est aussi une décision gagnante.</p></div>"""
    if analyses:
        choc = max(analyses, key=lambda m: (m["nb_bookmakers"], -abs(m["issues"][0]["proba"] - m["issues"][-1]["proba"])))
        cartes += f"""
    <h2>🔥 L'affiche du jour <small>le match le plus suivi</small></h2>
    <article class="carte choc" style="--lig:{couleur_ligue(choc.get('sport_key', ''))}">
      <div class="meta">{tag_champ(choc)}<span class="src">{choc["nb_bookmakers"]} bookmakers</span></div>
      {affiche(choc, grand=True)}
      {barre_probas(choc)}
      {bloc_stats(choc)}
      {bloc_buts(choc)}
      <div class="leg">{''.join(f'<span><i class="{ {"1":"s1","N":"sn","2":"s2"}[i["court"]] }"></i>{e(i["issue"])} <b>{pct(i["proba"])}</b> · {i["cote"]:.2f}</span>' for i in choc["issues"])}</div>
      {f'<div class="avis {AVIS.get(choc["avis"].get("avis"), AVIS["prudence"])[0]}"><div class="avis-t">🤖 L&#39;actu du match</div><p>{e(choc["avis"].get("resume", ""))}</p></div>' if choc.get("avis") else ""}
    </article>"""

    par_champ = OrderedDict()
    for m in sorted(analyses, key=lambda m: (-sum(1 for x in analyses if x["sport_key"] == m["sport_key"] and x["value"]),
                                             championnat(m.get("sport_key", ""), m["championnat"])[1], m["debut"])):
        par_champ.setdefault(championnat(m.get("sport_key", ""), m["championnat"]), []).append(m)
    groupes = ""
    for champ, ms in par_champ.items():
        nv = sum(1 for m in ms if m["value"])
        tag = f'<span class="nv">{nv} value</span>' if nv else ""
        groupes += f"""
    <details data-l="{e(champ[1])}" style="--lig:{couleur_ligue(ms[0].get('sport_key', ''))}"{' open' if nv else ''}><summary><span class="champ g"><i>{champ[0]}</i>{e(champ[1])}</span><span class="cpt">{tag}<span class="cpt-n">{len(ms)} match{'s' if len(ms) > 1 else ''}</span></span></summary>
      {''.join(ligne_match(m) for m in ms)}
    </details>"""

    jours = infos.get("jours") or [{"cle": d.strftime("%Y-%m-%d"), "quand": "aujourd'hui",
                                     "analyses": analyses, "values": values, "combos": combos}]
    selecteur, mots, corps = "", "", ""
    for k, j in enumerate(jours):
        jv = [m for m in j["values"] if (m.get("avis") or {}).get("avis") != "eviter"]
        jc = [c for c in j["combos"] if c.get("conseille")]
        if GROS_GAIN_SEUL:   # le plus rentable seulement : paris maison au bon prix, sans alerte, et bons prix
            jv, jc = [], list(j.get("crible_jouer") or [x for x in (j.get("maison") or []) if x.get("prix_ok", True)]) \
                + list(j.get("bonprix") or [])
        if not j["analyses"]:
            etat, sous = "vide", "—"
        elif jv or jc:
            n = len(jv) + len(jc)
            etat, sous = "go", f"{n} à jouer"
        else:
            etat, sous = "calme", "attendre"
        dt = datetime.strptime(j["cle"], "%Y-%m-%d")
        titre_j = "Auj." if k == 0 else "Demain" if k == 1 else NOMS_JOURS[dt.weekday()][:3] + "."
        selecteur += f"""<button data-j="{j["cle"]}" class="j-{etat}"><span>{titre_j}</span><b>{dt.day}</b><small>{sous}</small></button>"""
        mots += f"""<div class="jour-mot" data-jour="{j["cle"]}"{'' if k == 0 else ' hidden'}>{mot_agent(j["analyses"], j["values"], j["combos"], j["quand"], k)}{resume_jour(j, infos.get("bankroll") or 100)}</div>"""
        if j["values"]:
            cartes_j = "".join(carte_value(m) for m in j["values"])
        else:
            cartes_j = f"""<div class="rien"><div class="sifflet">🧘</div><b>Aucun pari simple {e(j["quand"])}.</b>
        <p>Aucune cote ne paie plus que le vrai risque. Ne pas parier, c'est aussi une décision gagnante.</p></div>"""
        if j["analyses"]:
            choc = max(j["analyses"], key=lambda m: (m["nb_bookmakers"], -abs(m["issues"][0]["proba"] - m["issues"][-1]["proba"])))
            cartes_j += f"""
    <h2>🔥 L'affiche {'du jour' if k == 0 else 'de ' + e(j["quand"])} <small>le match le plus suivi</small></h2>
    <article class="carte choc" style="--lig:{couleur_ligue(choc.get('sport_key', ''))}">
      <div class="meta">{tag_champ(choc)}<span class="src">{choc["nb_bookmakers"]} bookmakers</span></div>
      {affiche(choc, grand=True)}
      {barre_probas(choc)}
      {bloc_stats(choc)}
      {bloc_buts(choc)}
      <div class="leg">{''.join(f'<span><i class="{ {"1":"s1","N":"sn","2":"s2"}[i["court"]] }"></i>{e(i["issue"])} <b>{pct(i["proba"])}</b> · {i["cote"]:.2f}</span>' for i in choc["issues"])}</div>
      {f'<div class="avis {AVIS.get(choc["avis"].get("avis"), AVIS["prudence"])[0]}"><div class="avis-t">🤖 L&#39;actu du match</div><p>{e(choc["avis"].get("resume", ""))}</p></div>' if choc.get("avis") else ""}
    </article>"""
        combos_j = "".join(carte_combine(c, j["cle"]) for c in j["combos"]) or carte_combine(None)
        if GROS_GAIN_SEUL:
            corps += f"""<div class="jour-corps" data-jour="{j["cle"]}"{'' if k == 0 else ' hidden'}>
<div class="carte rentable"><b>💎 Mode « le plus rentable »</b>
<p>Ici, seulement ce qui a le plus de chances de rapporter sur la durée : des <b>paris simples</b> au <b>bon prix chez Betclic</b>,
sans alerte rouge, et tes <b>bonus</b>. Les gros combinés, Gros gain et tickets à 4 ou 5 matchs sont retirés : ils font perdre sur la durée
(la marge du bookmaker se multiplie à chaque match ajouté). Ils restent suivis en fictif dans le Bilan.</p>
<p class="note">Règles : un pari simple à la fois, mise fixe et petite, jamais sous la cote minimum, et « J'ai joué ce pari » pour suivre ton vrai bilan.</p></div>
{strategie.html(j.get("strategie"))}
{section_pistes(j)}
{section_crible(j)}
</div>"""
            continue
        tkj = carte_ticket(j["ticket"], "jour", "📌", "Ticket du jour", "Les 2 à 3 matchs les plus solides du jour, vérifiés en profondeur par l'IA.", "Le plus solide") if j.get("ticket") else ""
        corps += f"""<div class="jour-corps" data-jour="{j["cle"]}"{'' if k == 0 else ' hidden'}>
{strategie.html(j.get("strategie"))}
{tkj}
{section_prudence(j.get("prudence") or [], j["quand"], infos.get("prudence_note_min", 7), infos.get("prudence_calib"), infos.get("prudence_pause"),
                 j.get("prudence_combi"), infos.get("prudence_combi_pause"), ((infos.get("expert") or {}).get("par_cat") or {}).get("prudence_combi"),
                 j.get("prudence_gros"), infos.get("prudence_gros_pause"), ((infos.get("expert") or {}).get("par_cat") or {}).get("prudence_gros"))}
{liste_avis(j)}
<h2>🎟️ Combinés d'experts <small>résultats, buts ou mixte · un seul bookmaker par ticket</small></h2>
{combos_j}
<h2>🎯 Paris simples <small>selon l'avantage de chaque pari</small></h2>
{cartes_j}
<h2>⚽ Pronos buts <small>calculés à partir des cotes du marché</small></h2>
<p class="note">L'agent n'a pas les cotes des bookmakers sur ces paris : il te donne la <b>cote juste</b>.
Si ton bookmaker propose <b>au moins la cote indiquée</b>, le pari vaut le coup ; sinon, passe.</p>
{"".join(carte_buts(c, j["cle"]) for c in j.get("buts", [])) or '<p class="vide">Pas de prono buts assez net ce jour-là.</p>'}
</div>"""

    donnees = {}
    for m in analyses:
        donnees[m["id"]] = {
            "dom": m["domicile"], "ext": m["exterieur"], "ko": m["debut"],
            "champ": championnat(m.get("sport_key", ""), m["championnat"])[1],
            "issues": {i["court"]: {"p": round(i["proba"], 4), "c": i["cote"], "bk": i["bookmaker"], "lib": i["issue"]} for i in m["issues"]},
            "bks": {v["titre"]: {k: v.get(k) for k in ("1", "N", "2")} for v in (m.get("cotes_bk") or {}).values()},
            "buts": {k: round(m["buts"][k], 4) for k in ("plus15", "plus25", "plus35", "btts")} if m.get("buts") else None,
            "avis": (m.get("avis") or {}).get("resume"),
        }
    donnees_json = json.dumps(donnees, ensure_ascii=False).replace("</", "<\\/")

    # vue « par heure » : tous les matchs de la semaine dans l'ordre chronologique
    chrono, jour_prec, heure_prec = "", None, None
    for m in sorted(analyses, key=lambda m: m["debut"]):
        dl = datetime.fromisoformat(m["debut"].replace("Z", "+00:00")).astimezone(PARIS)
        cle_j = dl.strftime("%Y-%m-%d")
        if cle_j != jour_prec:
            if jour_prec is not None:
                chrono += "</div></div>"
            chrono += (f'<div class="ch-jour" data-jour="{cle_j}"><div class="ch-jt">'
                       f'{["Lundi","Mardi","Mercredi","Jeudi","Vendredi","Samedi","Dimanche"][dl.weekday()]} {dl.day} {MOIS[dl.month-1]}</div><div>')
            jour_prec, heure_prec = cle_j, None
        h = dl.strftime("%H:%M")
        if h != heure_prec:
            chrono += f'<div class="ch-h" data-jour="{cle_j}">🕒 {h}</div>'
            heure_prec = h
        drap, nom = championnat(m.get("sport_key", ""), m["championnat"])
        chrono += (f'<div class="ch-m" data-l="{e(nom)}" style="--lig:{couleur_ligue(m.get("sport_key", ""))}">'
                   f'<div class="ch-l">{drap} {e(nom)}</div>{ligne_match(m)}</div>')
    if jour_prec is not None:
        chrono += "</div></div>"

    # rangée de jours de l'onglet Matchs (avec le nombre de matchs par jour)
    selecteur_m = '<button data-jm="" class="j-tous"><span>Semaine</span><b>7 j</b><small>' + str(len(analyses)) + ' matchs</small></button>'
    for k, j in enumerate(jours):
        dt = datetime.strptime(j["cle"], "%Y-%m-%d")
        titre_j = "Auj." if k == 0 else "Demain" if k == 1 else NOMS_JOURS[dt.weekday()][:3] + "."
        n = len(j["analyses"])
        selecteur_m += f'<button data-jm="{j["cle"]}" class="{"" if n else "j-vide"}"><span>{titre_j}</span><b>{dt.day}</b><small>{n} match{"s" if n > 1 else ""}</small></button>'

    bandeau_demo = '<div class="demo">Mode démo : données fictives</div>' if infos.get("demo") else ""
    credits = ""
    if infos.get("credits_restants") is not None:
        credits = f" · {infos['credits_restants']} crédits API restants"

    html = f"""<!doctype html>
<html lang="fr" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex">
<meta name="theme-color" content="#060b09">
<meta name="color-scheme" content="dark">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Prono Malin">
<link rel="manifest" href="manifest.webmanifest">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<link rel="icon" href="logo.svg" type="image/svg+xml">
<link rel="alternate icon" href="icon-192.png">
<title>Prono Malin</title>
<script>
try {{
  const pin = localStorage.getItem("pin"), jusqu = +localStorage.getItem("pin-ok-jusqu") || 0;
  if (pin && !sessionStorage.getItem("pin-ok") && Date.now() > jusqu) document.documentElement.classList.add("verrouille");
}} catch (e) {{}}
</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root {{
  --bg:#0e1411; --surface:#161e1a; --surface2:#1d2722; --line:#2a3630;
  --text:#ecf2ee; --muted:#93a39a; --accent:#c8f169; --accent-ink:#13200a;
  --ok:#5fd38d; --warn:#f2c14e; --bad:#ff6b6b;
  --p1:#c8f169; --pn:#7d8a83; --p2:#5aa9e6; --pitch:rgba(200,241,105,.10); --glow:rgba(200,241,105,.07);
}}
@media (prefers-color-scheme: light) {{
  :root:not([data-theme="dark"]) {{
    --bg:#f3f5f1; --surface:#ffffff; --surface2:#eef2ec; --line:#dbe2d9;
    --text:#14201a; --muted:#5d6b63; --accent:#2f7d32; --accent-ink:#ffffff;
    --ok:#1f8a4c; --warn:#a86b00; --bad:#c62828;
    --p1:#3c9a3f; --pn:#a3ada7; --p2:#2f78c4; --pitch:rgba(47,125,50,.14); --glow:rgba(47,125,50,.08);
  }}
}}
* {{ box-sizing:border-box; margin:0; padding:0; }}
body {{ background:var(--bg); color:var(--text); font:15px/1.45 Inter, system-ui, sans-serif;
  padding:0 16px calc(32px + env(safe-area-inset-bottom)); max-width:640px; margin:0 auto; }}
h1,h2,h3,.num,.choix,.bilan b,.grille b {{ font-family:"Barlow Condensed", Inter, sans-serif; letter-spacing:.01em; }}
header {{ position:relative; padding:calc(20px + env(safe-area-inset-top)) 0 18px; }}
header::before {{ content:""; position:absolute; z-index:-1; inset:0 -16px; pointer-events:none;
  background:
    radial-gradient(circle at 50% 100%, transparent 58px, var(--pitch) 59px, var(--pitch) 60px, transparent 61px),
    linear-gradient(180deg, var(--glow), transparent 75%);
  border-bottom:1px solid var(--pitch); }}
.haut {{ display:flex; justify-content:space-between; align-items:center; gap:8px; }}
.maj {{ background:var(--surface); color:var(--text); border:1px solid var(--line); border-radius:99px;
  font:600 13px Inter, sans-serif; padding:6px 12px; cursor:pointer; }}
.installer {{ display:none; background:var(--surface); border:1px solid var(--accent); border-radius:12px;
  padding:12px 14px; margin-top:14px; font-size:14px; }}
.installer b {{ color:var(--accent); }}
.installer button {{ float:right; background:none; border:0; color:var(--muted); font-size:18px; line-height:1; cursor:pointer; }}
.date {{ color:var(--muted); font-size:13px; text-transform:uppercase; letter-spacing:.08em; }}
h1 {{ font-size:40px; line-height:1; margin-top:4px; }}
h1 em {{ font-style:normal; color:var(--accent); }}
.ballon {{ font-size:28px; vertical-align:6px; }}
.resume {{ display:flex; gap:8px; margin-top:16px; }}
.resume div {{ flex:1; background:var(--surface); border:1px solid var(--line); border-radius:12px; padding:10px 12px; }}
.resume span {{ display:block; color:var(--muted); font-size:12px; }}
.resume b {{ font-size:22px; font-family:"Barlow Condensed",sans-serif; }}
h2 {{ font-size:24px; margin:28px 0 12px; display:flex; justify-content:space-between; align-items:baseline; flex-wrap:wrap; gap:4px 12px; }}
h2 small {{ font-family:Inter,sans-serif; font-size:12px; color:var(--muted); font-weight:500; }}
.demo {{ background:var(--warn); color:#1d1500; font-weight:600; text-align:center; font-size:13px;
  padding:6px; border-radius:0 0 10px 10px; }}
.carte {{ background:var(--surface); border:1px solid var(--line); border-radius:16px; padding:16px; margin-bottom:12px; }}
.carte.barre {{ opacity:.6; }}
.meta {{ display:flex; justify-content:space-between; align-items:center; color:var(--muted); font-size:12px; gap:8px; }}
.champ {{ display:inline-flex; align-items:center; gap:6px; font-weight:600; color:var(--text); }}
.champ i {{ font-style:normal; font-size:15px; line-height:1; }}
.champ.g i {{ font-size:18px; }}
.affiche {{ display:grid; grid-template-columns:1fr auto 1fr; align-items:start; gap:6px; text-align:center; margin:4px 0 10px; }}
.affiche.grande {{ margin:14px 0 14px; }}
.eq {{ display:flex; flex-direction:column; align-items:center; gap:6px; min-width:0; }}
.eq span {{ font-weight:600; font-size:13px; line-height:1.2; overflow-wrap:anywhere; }}
.affiche.grande .eq span {{ font-family:"Barlow Condensed",sans-serif; font-size:19px; font-weight:700; }}
.ecu {{ display:block; filter:drop-shadow(0 2px 3px rgba(0,0,0,.25)); }}
.ko {{ display:flex; flex-direction:column; align-items:center; padding-top:8px; min-width:62px; }}
.ko b {{ font-family:"Barlow Condensed",sans-serif; font-size:22px; line-height:1; }}
.affiche.grande .ko b {{ font-size:28px; padding-top:4px; }}
.ko small {{ color:var(--muted); font-size:11px; margin-top:3px; white-space:nowrap; }}
.barre-p {{ display:flex; gap:3px; height:6px; margin:0 0 12px; }}
.barre-p span {{ border-radius:3px; opacity:.55; }}
.barre-p span.on {{ opacity:1; box-shadow:0 0 0 2px var(--surface), 0 0 0 3px currentColor; }}
.s1 {{ background:var(--p1); color:var(--p1); }} .sn {{ background:var(--pn); color:var(--pn); }} .s2 {{ background:var(--p2); color:var(--p2); }}
.leg {{ display:flex; flex-direction:column; gap:4px; font-size:13px; color:var(--muted); }}
.leg i {{ display:inline-block; width:10px; height:10px; border-radius:3px; margin-right:7px; vertical-align:-1px; }}
.leg b {{ color:var(--text); }}
.choc {{ background:linear-gradient(160deg, var(--glow), transparent 60%), var(--surface); }}
.sifflet {{ font-size:30px; margin-bottom:6px; }}
.budget {{ background:var(--surface); border:1px solid var(--line); border-radius:16px; padding:14px; margin-top:22px; }}
.budget label {{ font-family:"Barlow Condensed",sans-serif; font-weight:700; font-size:20px; display:block; }}
.saisie {{ display:flex; align-items:center; gap:8px; margin-top:8px; background:var(--surface2); border:2px solid var(--line);
  border-radius:12px; padding:4px 14px; }}
.saisie:focus-within {{ border-color:var(--accent); }}
.saisie input {{ flex:1; min-width:0; background:none; border:0; outline:0; color:var(--text);
  font:700 30px "Barlow Condensed",sans-serif; padding:6px 0; }}
.saisie span {{ font:700 24px "Barlow Condensed",sans-serif; color:var(--muted); }}
.puces {{ display:flex; gap:6px; margin-top:8px; }}
.puces button {{ flex:1; background:var(--surface2); color:var(--text); border:1px solid var(--line); border-radius:99px;
  font:600 14px Inter,sans-serif; padding:8px 0; cursor:pointer; }}
.puces button.on {{ background:var(--accent); color:var(--accent-ink); border-color:var(--accent); }}
.budget-res {{ margin-top:10px; font-size:14px; color:var(--muted); }}
.budget-res b {{ color:var(--text); }}
.budget-res .gros {{ color:var(--ok); }}
.calc {{ margin-top:10px; border:2px dashed var(--accent); border-radius:12px; padding:10px 12px;
  display:flex; justify-content:space-between; align-items:center; gap:8px; }}
.calc[hidden] {{ display:none; }}
.mode[hidden] {{ display:none !important; }}
.mode {{ display:grid; grid-template-columns:1fr 1fr; gap:4px; margin-top:10px; background:var(--surface2); border-radius:12px; padding:4px; }}
.mode button {{ background:none; border:0; border-radius:9px; padding:9px 0; font:600 14px Inter,sans-serif; color:var(--muted); cursor:pointer; }}
.mode button.on {{ background:var(--surface); color:var(--text); box-shadow:0 1px 3px rgba(0,0,0,.2); }}
.combo {{ border:1.5px solid var(--accent); background:linear-gradient(160deg, var(--glow), transparent 55%), var(--surface); }}
.combo.risque {{ border-color:var(--warn); }}
.combo.risque .pari {{ background:var(--surface2); color:var(--text); }}
.combo-t {{ font:700 21px "Barlow Condensed",sans-serif; display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }}
.c-risque {{ color:var(--warn); }}
.jambes {{ list-style:none; margin:12px 0; display:flex; flex-direction:column; gap:8px; }}
.jambes li {{ display:flex; align-items:center; gap:4px; background:var(--surface2); border-radius:12px; padding:8px 10px; }}
.jambes .ecu {{ flex:none; }}
.j-txt {{ flex:1; min-width:0; margin-left:6px; }}
.j-txt b {{ display:block; font-size:14px; }}
.j-txt small {{ display:block; color:var(--muted); font-size:12px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.j-cote {{ font:700 20px "Barlow Condensed",sans-serif; }}
.jambes li.avis-j {{ display:block; background:none; padding:0 4px 4px 12px; margin-top:-4px; font-size:13px; color:var(--muted);
  border-left:3px solid var(--warn); border-radius:0; }}
.avis-j.ok {{ border-color:var(--ok); }} .avis-j.bad {{ border-color:var(--bad); }}
.avis-j.ok b {{ color:var(--ok); }} .avis-j.warn b {{ color:var(--warn); }} .avis-j.bad b {{ color:var(--bad); }}
.stats {{ background:var(--surface2); border-radius:12px; padding:8px 10px; margin:-2px 0 12px; display:flex; flex-direction:column; gap:6px; }}
.stats.compact {{ background:none; padding:0; margin:0 0 8px; }}
.st-l {{ display:grid; grid-template-columns:1fr auto 1fr; align-items:center; gap:8px; font-size:12px; }}
.st-l > span {{ color:var(--muted); text-align:center; white-space:nowrap; }}
.st-l > b {{ font:700 17px "Barlow Condensed",sans-serif; }}
.st-l > b:last-child {{ text-align:right; }}
.pas {{ display:flex; gap:3px; }}
.pas.r {{ justify-content:flex-end; }}
.pas i {{ font-style:normal; font:700 10px Inter,sans-serif; width:17px; height:17px; border-radius:5px; display:grid; place-items:center; color:#fff; }}
.f-V {{ background:#2f9e55; }} .f-N {{ background:#8a958f; }} .f-D {{ background:#d64545; }}
.sous {{ font-size:19px; margin:18px 0 8px; }}
.hist td small + small {{ margin-top:0; }}
.joue {{ margin-top:12px; }}
.btn-joue {{ width:100%; background:var(--surface2); color:var(--text); border:1px dashed var(--line); border-radius:12px;
  padding:10px; font:600 14px Inter,sans-serif; cursor:pointer; }}
.btn-joue.fait {{ border-style:solid; border-color:var(--ok); color:var(--ok); }}
.joue-f {{ display:flex; gap:8px; align-items:center; margin-top:8px; flex-wrap:wrap; font-size:13px; color:var(--muted); }}
.joue-f[hidden] {{ display:none; }}
.joue-f input {{ width:70px; background:var(--surface2); color:var(--text); border:1px solid var(--line); border-radius:8px;
  padding:7px; font:600 15px Inter,sans-serif; }}
.joue-f button {{ margin-left:auto; background:var(--accent); color:var(--accent-ink); border:0; border-radius:10px;
  padding:9px 14px; font:700 14px Inter,sans-serif; cursor:pointer; }}
.mp-act {{ display:flex; gap:6px; justify-content:flex-end; margin-top:4px; }}
.mp-act button {{ background:var(--surface2); border:1px solid var(--line); color:var(--muted); border-radius:8px; font-size:12px; padding:3px 7px; cursor:pointer; }}
.lecons {{ margin:0 0 10px 18px; font-size:14px; display:flex; flex-direction:column; gap:6px; }}
.combo-note {{ margin-top:10px; font-size:13px; line-height:1.45; }}
.vide-c p {{ margin-top:6px; }}
.calc span {{ display:block; font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.06em; }}
.calc b {{ font:700 24px "Barlow Condensed",sans-serif; }}
.calc .r b {{ color:var(--ok); }}
.calc .r {{ text-align:right; }}
.carte h3 {{ font-size:23px; margin:6px 0 12px; line-height:1.1; }}
.vs {{ color:var(--muted); }}
.pari {{ display:flex; justify-content:space-between; align-items:flex-end; background:var(--accent); color:var(--accent-ink);
  border-radius:12px; padding:12px 14px; }}
.lbl {{ font-size:11px; text-transform:uppercase; letter-spacing:.08em; opacity:.75; }}
.choix {{ font-size:22px; font-weight:700; line-height:1.1; }}
.cote {{ text-align:right; }}
.num {{ font-size:34px; font-weight:700; line-height:1; }}
.bk {{ font-size:12px; font-weight:600; }}
.grille {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; margin-top:10px; }}
.grille div {{ background:var(--surface2); border-radius:10px; padding:8px 4px; text-align:center; }}
.grille span {{ display:block; font-size:11px; color:var(--muted); }}
.grille b {{ font-size:18px; white-space:nowrap; }}
.vert {{ color:var(--ok); }} .rouge {{ color:var(--bad); }}
.pied-carte {{ display:flex; justify-content:space-between; align-items:center; gap:8px; margin-top:10px; flex-wrap:wrap; }}
.badge {{ font-size:12px; font-weight:600; padding:3px 9px; border-radius:99px; background:var(--surface2); }}
.c-forte,.c-bonne {{ color:var(--ok); }} .c-moyenne {{ color:var(--warn); }} .c-faible {{ color:var(--muted); }}
.src {{ font-size:11px; color:var(--muted); }}
.carte > .src {{ margin-top:10px; }}
.avis {{ margin-top:12px; border-left:3px solid var(--warn); padding:4px 0 2px 12px; font-size:14px; }}
.avis.ok {{ border-color:var(--ok); }} .avis.bad {{ border-color:var(--bad); }}
.avis-t {{ font-weight:600; font-size:13px; }}
.avis.ok .avis-t {{ color:var(--ok); }} .avis.warn .avis-t {{ color:var(--warn); }} .avis.bad .avis-t {{ color:var(--bad); }}
.avis ul {{ margin:6px 0 0 16px; color:var(--muted); font-size:13px; }}
.rien {{ background:var(--surface); border:1px dashed var(--line); border-radius:16px; padding:20px; text-align:center; }}
.rien p {{ color:var(--muted); margin-top:6px; font-size:14px; }}
details {{ background:var(--surface); border:1px solid var(--line); border-radius:12px; margin-bottom:8px; overflow:hidden; }}
summary {{ list-style:none; cursor:pointer; padding:13px 14px; display:flex; justify-content:space-between; gap:8px; font-weight:600; }}
summary::-webkit-details-marker {{ display:none; }}
.cpt {{ color:var(--muted); font-weight:500; font-size:13px; white-space:nowrap; }}
.nv {{ color:var(--accent); margin-right:8px; }}
.match {{ border-top:1px solid var(--line); padding:12px 14px 14px; }}
.match .barre-p {{ height:4px; margin-bottom:8px; }}
.mh {{ display:flex; justify-content:space-between; gap:8px; font-size:14px; }}
.mh .h {{ color:var(--muted); font-size:12px; white-space:nowrap; }}
.cases {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; margin-top:8px; }}
.case {{ background:var(--surface2); border-radius:8px; padding:6px 8px; display:flex; align-items:baseline; gap:6px; }}
.case .k {{ color:var(--muted); font-size:12px; font-weight:600; }}
.case .p {{ margin-left:auto; color:var(--muted); font-size:12px; }}
.case.val {{ outline:2px solid var(--accent); }}
.carte {{ animation:monte .45s ease both; }}
@keyframes monte {{ from {{ opacity:0; transform:translateY(8px); }} }}
@media (prefers-reduced-motion: reduce) {{ .carte {{ animation:none; }} }}
.bilan {{ display:grid; grid-template-columns:repeat(4,1fr); gap:6px; }}
.bilan div {{ background:var(--surface); border:1px solid var(--line); border-radius:10px; padding:8px; text-align:center; }}
.bilan span {{ display:block; font-size:11px; color:var(--muted); }}
.bilan b {{ font-size:20px; white-space:nowrap; }}
.note {{ color:var(--muted); font-size:13px; margin:10px 0; }}
.hist {{ width:100%; border-collapse:collapse; font-size:14px; }}
.hist td {{ border-top:1px solid var(--line); padding:9px 0; vertical-align:top; }}
.hist small {{ display:block; color:var(--muted); font-size:12px; }}
.r {{ text-align:right; white-space:nowrap; padding-left:8px !important; }}
.st {{ font-size:12px; font-weight:600; }}
.st.ok {{ color:var(--ok); }} .st.bad {{ color:var(--bad); }} .st.att {{ color:var(--muted); }}
.vide {{ color:var(--muted); }}
footer {{ margin-top:32px; color:var(--muted); font-size:13px; border-top:1px solid var(--line); padding-top:16px; }}
footer p + p {{ margin-top:8px; }}
footer b {{ color:var(--text); }}

/* ===================== thème vif ===================== */
:root {{
  --bg:#060b09; --surface:#0f1814; --surface2:#16231d; --line:#22352c;
  --text:#f2fbf5; --muted:#9db3a6; --accent:#c6ff3d; --accent-ink:#0b1500;
  --ok:#34d399; --warn:#fbbf24; --bad:#fb7185;
  --p1:#c6ff3d; --pn:#fbbf24; --p2:#38bdf8;
  --grad:linear-gradient(120deg,#c6ff3d 0%,#34d399 55%,#22d3ee 100%);
  --grad-ticket:linear-gradient(135deg,#a855f7 0%,#ec4899 50%,#f97316 100%);
  --pitch:rgba(198,255,61,.12); --glow:rgba(198,255,61,.10);
}}
@media (prefers-color-scheme: light) {{
  :root:not([data-theme="dark"]) {{
    --bg:#f2f7f1; --surface:#ffffff; --surface2:#eef5ec; --line:#d9e6d6;
    --text:#0d1a12; --muted:#56685d; --accent:#16a34a; --accent-ink:#ffffff;
    --ok:#059669; --warn:#d97706; --bad:#e11d48;
    --p1:#22c55e; --pn:#f59e0b; --p2:#0ea5e9;
    --grad:linear-gradient(120deg,#16a34a 0%,#059669 55%,#0891b2 100%);
    --pitch:rgba(22,163,74,.14); --glow:rgba(22,163,74,.10);
  }}
}}
body {{
  background:
    radial-gradient(600px 380px at 0% -5%, rgba(198,255,61,.16), transparent 70%),
    radial-gradient(520px 360px at 100% 0%, rgba(34,211,238,.14), transparent 70%),
    radial-gradient(700px 500px at 50% 110%, rgba(168,85,247,.10), transparent 70%),
    var(--bg);
  background-attachment:fixed;
}}
h1 {{ font-size:clamp(32px, 10.5vw, 46px); white-space:nowrap; }}
h1 em {{ background:var(--grad); -webkit-background-clip:text; background-clip:text; color:transparent; }}
.marque {{ display:flex; align-items:center; gap:12px; margin-top:6px; }}
.logo {{ width:58px; height:58px; flex:none; filter:drop-shadow(0 6px 16px rgba(52,211,153,.45)); animation:rebond 3.2s ease-in-out infinite; }}
@keyframes rebond {{ 0%,100% {{ transform:translateY(0) rotate(0); }} 50% {{ transform:translateY(-4px) rotate(-6deg); }} }}
.marque h1 {{ margin-top:0; }}
.slogan {{ color:var(--muted); font-size:13px; font-weight:500; margin-top:2px; }}
header.reduit .logo {{ width:40px; height:40px; }}
header.reduit .slogan {{ display:none; }}
@keyframes roule {{ to {{ transform:rotate(360deg); }} }}
.resume div {{ position:relative; overflow:hidden; border:0; background:var(--surface);
  box-shadow:inset 0 0 0 1px var(--line); }}
.resume div::before {{ content:""; position:absolute; inset:0 0 auto 0; height:3px; }}
.resume div:nth-child(1)::before {{ background:#38bdf8; }}
.resume div:nth-child(2)::before {{ background:var(--accent); }}
.resume div:nth-child(3)::before {{ background:#a855f7; }}
.resume div:nth-child(2) b {{ color:var(--accent); }}
h2 {{ font-size:26px; }}
.carte {{ position:relative; overflow:hidden; box-shadow:0 10px 30px -18px rgba(0,0,0,.6); }}
.carte.value::before, .carte.choc::before {{ content:""; position:absolute; inset:0 0 auto 0; height:4px; background:var(--lig, var(--accent)); }}
.carte.value {{ background:radial-gradient(400px 160px at 100% 0%, color-mix(in srgb, var(--lig) 16%, transparent), transparent 70%), var(--surface); }}
.choc {{ background:radial-gradient(420px 200px at 50% 0%, color-mix(in srgb, var(--lig) 22%, transparent), transparent 70%), var(--surface); }}
.pari {{ background:var(--grad); color:var(--accent-ink); position:relative; overflow:hidden; box-shadow:0 8px 24px -10px rgba(52,211,153,.55); }}
.pari::after {{ content:""; position:absolute; top:0; bottom:0; width:40%; left:-60%;
  background:linear-gradient(100deg, transparent, rgba(255,255,255,.45), transparent); animation:brille 3.8s ease-in-out infinite; }}
@keyframes brille {{ 0%,55% {{ left:-60%; }} 100% {{ left:130%; }} }}
@media (prefers-color-scheme: light) {{ :root:not([data-theme="dark"]) .pari {{ color:#fff; }} }}
.grille div {{ border:1px solid var(--line); }}
.vert {{ color:var(--ok); }}
.badge {{ border:1px solid currentColor; background:transparent; }}
.barre-p {{ height:8px; }}
.barre-p span {{ opacity:.85; }}
/* combiné façon ticket */
.combo {{ border:0; padding:2px; background:var(--grad-ticket); box-shadow:0 14px 34px -16px rgba(236,72,153,.6); }}
.combo > * {{ position:relative; }}
.combo::after {{ content:""; position:absolute; inset:2px; border-radius:14px; background:
  radial-gradient(420px 180px at 100% 0%, rgba(236,72,153,.14), transparent 70%), var(--surface); z-index:0; }}
.combo > * {{ z-index:1; margin-left:14px; margin-right:14px; }}
.combo > .combo-t {{ margin-top:14px; }}
.combo > .joue {{ margin-bottom:14px; }}
.combo .pari {{ background:var(--grad-ticket); color:#fff; box-shadow:0 8px 24px -10px rgba(236,72,153,.6); }}
.combo.risque {{ background:linear-gradient(135deg,#f59e0b,#ef4444); }}
.combo.risque .pari {{ background:var(--surface2); color:var(--text); box-shadow:none; }}
.combo-t {{ font-size:23px; }}
.combo:not(.risque) .combo-t .ct-n {{ background:var(--grad-ticket); -webkit-background-clip:text; background-clip:text; color:transparent; }}
.ct-e {{ font-style:normal; }}
.combo .combo-t .badge {{ -webkit-text-fill-color:initial; }}
.jambes li {{ border-left:3px solid #ec4899; }}
.combo.risque .jambes li {{ border-left-color:var(--warn); }}
.jambes li.avis-j {{ border-left-width:3px; }}
/* saisie de la mise */
.budget {{ border:0; background:linear-gradient(var(--surface),var(--surface)) padding-box, var(--grad) border-box; border:2px solid transparent; }}
.puces button.on, .mode button.on {{ background:var(--grad); color:var(--accent-ink); border-color:transparent; }}
.saisie input {{ color:var(--accent); }}
.calc {{ border-color:var(--ok); background:color-mix(in srgb, var(--ok) 8%, transparent); }}
/* liste des matchs */
details {{ border-left:4px solid var(--lig, var(--line)); }}
.case.val {{ outline:2px solid var(--accent); background:color-mix(in srgb, var(--accent) 14%, var(--surface2)); }}
.f-V {{ background:#10b981; }} .f-N {{ background:#64748b; }} .f-D {{ background:#f43f5e; }}
.btn-joue {{ border:1px solid transparent; background:linear-gradient(var(--surface2),var(--surface2)) padding-box, var(--grad) border-box; }}
.maj {{ background:var(--grad); color:var(--accent-ink); border:0; }}
.installer {{ border:0; background:linear-gradient(var(--surface),var(--surface)) padding-box, var(--grad) border-box; border:2px solid transparent; }}
.styles {{ display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }}
.styles button {{ flex:1 1 30%; }}
.styles[hidden] {{ display:none; }}
.styles button {{ background:var(--surface2); color:var(--text); border:1px solid var(--line); border-radius:10px;
  padding:8px 4px; font:600 13px Inter,sans-serif; cursor:pointer; white-space:nowrap; }}
.styles button.on {{ background:var(--grad-ticket); color:#fff; border-color:transparent; }}
.styles button::before {{ content:"☐ "; opacity:.6; }}
.styles button.on::before {{ content:"☑ "; opacity:1; }}
.combo {{ margin-bottom:14px; cursor:pointer; transition:transform .2s, box-shadow .2s; }}
.combo.choisi {{ transform:scale(1.01); box-shadow:0 0 0 3px color-mix(in srgb, #ec4899 45%, transparent), 0 16px 36px -14px rgba(236,72,153,.7); }}
.combo.st-prudent {{ --grad-ticket:linear-gradient(135deg,#22d3ee 0%,#3b82f6 60%,#6366f1 100%); }}
.combo.st-buts {{ --grad-ticket:linear-gradient(135deg,#fbbf24 0%,#f59e0b 50%,#ea580c 100%); }}
.combo.st-mixte {{ --grad-ticket:linear-gradient(135deg,#22c55e 0%,#14b8a6 50%,#f59e0b 100%); }}
.combo.st-buts .jambes li {{ border-left-color:#f59e0b; }}
.combo.st-mixte .jambes li {{ border-left-color:#14b8a6; }}
.combo.estime .pari .choix {{ font-size:30px; }}
.combo.st-gros {{ --grad-ticket:linear-gradient(135deg,#f97316 0%,#ef4444 50%,#db2777 100%); }}
.combo.st-prudent .jambes li {{ border-left-color:#3b82f6; }}
.combo.st-gros .jambes li {{ border-left-color:#f97316; }}
.combo-desc {{ color:var(--muted); font-size:13px; margin-top:2px; }}
.analyste {{ font-size:13px; margin:8px 0 2px; padding:7px 10px; border-radius:10px; border-left:3px solid var(--muted); background:rgba(127,127,127,.08); }}
{strategie.CSS}
.analyste.an-joue {{ border-left-color:#22a35a; }}
.analyste.an-petit {{ border-left-color:#d99a1e; }}
.analyste.an-passe {{ border-left-color:#d0443e; }}
.analyste .an-b {{ display:block; color:var(--muted); margin-top:2px; }}
.chance {{ display:grid; grid-template-columns:1fr auto; grid-template-rows:auto auto; column-gap:10px; align-items:center; margin-top:10px; }}
.chance-b {{ height:10px; border-radius:99px; background:var(--surface2); overflow:hidden; }}
.chance-b span {{ display:block; height:100%; border-radius:99px; background:var(--grad-ticket); }}
.chance b {{ font:700 26px "Barlow Condensed",sans-serif; grid-row:span 2; }}
.chance small {{ color:var(--muted); font-size:12px; }}
body {{ padding-bottom:calc(92px + env(safe-area-inset-bottom)); }}
.onglet[hidden], .match[hidden], details[hidden], .ch-m[hidden], .ch-h[hidden], .ch-jour[hidden], #vue-heure[hidden], #vue-champ[hidden], .toast[hidden], #aucun[hidden] {{ display:none !important; }}
header.reduit .resume, header.reduit .mot, header.reduit .installer {{ display:none !important; }}
header.reduit {{ padding-bottom:4px; }}
header.reduit h1 {{ font-size:30px; }}
.barre-nav {{ position:fixed; z-index:50; left:50%; transform:translateX(-50%); bottom:calc(10px + env(safe-area-inset-bottom));
  width:min(608px, calc(100% - 24px)); display:grid; grid-template-columns:repeat(5,1fr); gap:2px; padding:6px;
  background:color-mix(in srgb, var(--surface) 82%, transparent); backdrop-filter:blur(14px); -webkit-backdrop-filter:blur(14px);
  border:1px solid var(--line); border-radius:22px; box-shadow:0 12px 30px -10px rgba(0,0,0,.6); }}
.barre-nav button {{ position:relative; background:none; border:0; border-radius:16px; padding:7px 2px 6px; color:var(--muted);
  font:600 11px Inter,sans-serif; display:flex; flex-direction:column; align-items:center; gap:2px; cursor:pointer; }}
.barre-nav button i {{ font-style:normal; font-size:20px; line-height:1; filter:grayscale(.7); transition:transform .2s; }}
.barre-nav button.on {{ color:var(--text); background:color-mix(in srgb, var(--accent) 16%, transparent); }}
.barre-nav button.on i {{ filter:none; transform:translateY(-2px) scale(1.12); }}
.pastille {{ position:absolute; top:3px; right:calc(50% - 22px); min-width:17px; height:17px; padding:0 4px; border-radius:99px;
  background:#ec4899; color:#fff; font:700 10px/17px Inter,sans-serif; }}
.pastille[hidden] {{ display:none; }}
.mot {{ display:flex; gap:12px; margin-top:14px; padding:14px; border-radius:16px; position:relative;
  background:linear-gradient(var(--surface),var(--surface)) padding-box, var(--grad) border-box; border:2px solid transparent; }}
.mot.calme {{ background:linear-gradient(var(--surface),var(--surface)) padding-box, linear-gradient(120deg,#38bdf8,#a855f7) border-box; }}
.mot-i {{ font-size:30px; line-height:1; }}
.mot-t {{ font-size:11px; text-transform:uppercase; letter-spacing:.1em; color:var(--muted); font-weight:600; }}
.mot h3 {{ font:700 20px "Barlow Condensed",sans-serif; margin:2px 0 4px; }}
.mot p {{ font-size:14px; color:var(--muted); }}
.mot p + p {{ margin-top:4px; }}
.mot b {{ color:var(--text); }}
.cd {{ display:block; font-style:normal; font-size:11px; font-weight:600; color:var(--accent); margin-top:2px; white-space:nowrap; }}
.cd.bientot {{ color:var(--warn); }}
.cd.live {{ color:#fb7185; animation:clignote 1.4s ease-in-out infinite; }}
.cd.fini {{ color:var(--muted); }}
@keyframes clignote {{ 50% {{ opacity:.35; }} }}
.filtres {{ position:relative; z-index:5; padding:8px 0 10px; margin:0 -16px 6px; padding-left:16px; padding-right:16px;
  background:linear-gradient(var(--bg) 75%, transparent); }}
#cherche {{ width:100%; background:var(--surface); border:1px solid var(--line); border-radius:12px; color:var(--text);
  font:500 15px Inter,sans-serif; padding:10px 12px; outline:0; }}
#cherche:focus {{ border-color:var(--accent); }}
.chips {{ display:flex; gap:6px; overflow-x:auto; margin-top:8px; padding-bottom:2px; scrollbar-width:none; }}
.chips::-webkit-scrollbar {{ display:none; }}
.chips button {{ flex:none; background:var(--surface); color:var(--text); border:1px solid var(--line); border-radius:99px;
  padding:6px 11px; font:600 13px Inter,sans-serif; cursor:pointer; }}
.chips button.on {{ background:var(--grad); color:var(--accent-ink); border-color:transparent; }}
.cagnotte {{ margin-bottom:12px; padding-bottom:12px; border-bottom:1px solid rgba(255,255,255,.08); }}
.cag-res {{ font:500 13px Inter,sans-serif; color:var(--muted); margin:6px 0 0; }}
.cag-go {{ margin-left:6px; padding:3px 9px; border-radius:999px; border:1px solid var(--ok); background:none; color:var(--ok); font:600 12px Inter,sans-serif; }}
.mise-c {{ font:600 13px Inter,sans-serif; margin:8px 0 4px; }}
.compo-l {{ margin:6px 0; padding:8px 10px; border-radius:10px; background:rgba(255,255,255,.04); font:500 12px Inter,sans-serif; }}
.compo-l div {{ margin-top:4px; }}
.roi-l {{ font:600 12.5px Inter,sans-serif; margin:4px 0 0; }}
.carte.rentable {{ border:1px solid var(--ok); padding:14px 16px; margin:12px 0; }}
.carte.rentable p {{ margin:6px 0 0; font:500 13.5px Inter,sans-serif; }}
.car-bloc {{ display:flex; flex-direction:column; gap:2px; margin:6px 0; }} small.car {{ display:block; color:var(--muted); line-height:1.35; }} small.car .car-n {{ display:inline; font-weight:700; color:var(--text); }} small.vd {{ display:block; font-weight:700; margin-top:3px; }} small.vd-ok {{ color:var(--accent); }} small.vd-mid {{ color:#e0a43a; }} small.vd-non {{ color:#ef6b6b; }}
details.det-p {{ background:none; border:0; margin:4px 0 0; }} details.det-p summary {{ color:var(--muted); font-size:13px; cursor:pointer; padding:2px 0; }} details.det-p small {{ display:block; }}
small.pin {{ display:block; color:var(--muted); font-size:12px; }} small.pin-m {{ margin:4px 0 2px; }}
small.car-concl {{ color:var(--text); margin-top:2px; }} small.car-bilan {{ font-size:12px; }}
details.maison-bas {{ margin:6px 0 10px; font-size:13px; }} details.maison-bas summary {{ color:var(--muted); cursor:pointer; }}
.jambes.simples li small {{ display:block; white-space:normal; }}
.jambes.simples small.atout {{ color:#f5b942; font-weight:600; }}
.jambes.simples .j-h {{ display:inline-block; margin:3px 0 2px; padding:2px 8px; border-radius:999px; background:rgba(61,220,132,.14);
  color:var(--ok); font:700 12px Inter,sans-serif; }}
.jambes.simples .j-cote small {{ display:block; font-size:10px; color:var(--muted); font-weight:500; }}
.duo {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; margin:8px 0 4px; }}
.duo div {{ padding:8px 10px; border-radius:10px; background:rgba(255,255,255,.05); font:600 13px Inter,sans-serif; }}
.duo small {{ display:block; color:var(--muted); font-weight:500; font-size:11px; margin-bottom:2px; }}
.duo b small {{ display:inline; font-size:11px; }}
.duo b small.rouge, .duo b small:last-child {{ display:block; margin-top:3px; }}
.arb {{ font:500 12.5px Inter,sans-serif; margin:4px 0 6px; }}
.alertes {{ list-style:none; margin:6px 0; padding:0; font:500 12px Inter,sans-serif; color:var(--muted); }}
.alertes li {{ padding:3px 0; }}
.alertes li.pg {{ color:#f5b942; }}
.semaine {{ display:flex; gap:6px; overflow-x:auto; margin:4px -16px 12px; padding:2px 16px 4px; scrollbar-width:none; }}
.semaine::-webkit-scrollbar {{ display:none; }}
.semaine button {{ flex:none; width:64px; display:flex; flex-direction:column; align-items:center; gap:1px; padding:8px 0 7px;
  border-radius:14px; border:1px solid var(--line); background:var(--surface); color:var(--text); cursor:pointer; position:relative; }}
.semaine button span {{ font:600 11px Inter,sans-serif; color:var(--muted); text-transform:capitalize; }}
.semaine button b {{ font:700 22px "Barlow Condensed",sans-serif; line-height:1.05; }}
.semaine button small {{ font:600 10px Inter,sans-serif; white-space:nowrap; }}
.semaine .j-go small {{ color:var(--ok); }}
.semaine .j-calme small {{ color:var(--muted); }}
.semaine .j-vide {{ opacity:.5; }}
.semaine .j-go::after {{ content:""; position:absolute; top:6px; right:7px; width:7px; height:7px; border-radius:50%; background:var(--ok);
  box-shadow:0 0 0 3px color-mix(in srgb, var(--ok) 25%, transparent); }}
.semaine button.on {{ border:0; background:var(--grad); color:var(--accent-ink); }}
.semaine button.on span, .semaine button.on small {{ color:var(--accent-ink); }}
.jour-mot[hidden], .jour-corps[hidden], #styles button[hidden] {{ display:none !important; }}
.jour-mot .mot {{ margin-top:0; }}
.buts {{ background:var(--surface2); border-radius:12px; padding:9px 10px; margin:-2px 0 12px; }}
.buts-t {{ font:700 15px "Barlow Condensed",sans-serif; display:flex; justify-content:space-between; align-items:baseline; }}
.buts-t small {{ font:500 12px Inter,sans-serif; color:var(--muted); }}
.buts-g {{ display:grid; grid-template-columns:repeat(4,1fr); gap:5px; margin-top:6px; }}
.buts-g div {{ background:var(--surface); border-radius:8px; padding:5px 2px; text-align:center; }}
.buts-g span {{ display:block; font-size:10px; color:var(--muted); white-space:nowrap; }}
.buts-g b {{ font:700 17px "Barlow Condensed",sans-serif; color:#fbbf24; }}
.buts-s {{ font-size:12px; color:var(--muted); margin-top:6px; }}
.buts-s small {{ opacity:.75; }}
.buts.compact {{ background:none; padding:0; margin:0 0 8px; font-size:12px; color:var(--muted); }}
.buts.compact b {{ color:var(--text); white-space:nowrap; }}
.prono-buts::before {{ content:""; position:absolute; inset:0 0 auto 0; height:4px; background:linear-gradient(90deg,#fbbf24,#f97316); }}
.pb-pari {{ background:linear-gradient(120deg, rgba(251,191,36,.16), rgba(249,115,22,.10)); border:1px solid rgba(251,191,36,.45);
  border-radius:12px; padding:10px 12px; margin-bottom:10px; }}
.pb-pari > b {{ display:block; font:700 22px "Barlow Condensed",sans-serif; }}
.pb-pari span {{ font-size:13px; color:var(--muted); }}
.direct {{ margin:4px 0 14px; padding:12px; border-radius:16px; background:var(--surface);
  border:1.5px solid #fb7185; box-shadow:0 0 0 4px rgba(251,113,133,.10); }}
.direct[hidden] {{ display:none; }}
.direct-t {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; }}
.direct-t b {{ font:700 20px "Barlow Condensed",sans-serif; color:#fb7185; }}
.direct-t button {{ background:var(--surface2); color:var(--text); border:1px solid var(--line); border-radius:99px; padding:6px 10px; font:600 12px Inter,sans-serif; cursor:pointer; }}
.dl {{ display:grid; grid-template-columns:1fr auto 1fr; align-items:center; gap:8px; padding:8px 0; border-top:1px solid var(--line); font-size:14px; }}
.dl:first-child {{ border-top:0; }}
.dl b {{ font:700 22px "Barlow Condensed",sans-serif; min-width:58px; text-align:center; background:var(--surface2); border-radius:8px; padding:0 6px; }}
.dl .dl-e {{ font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
.dl .dl-e.r {{ text-align:right; }}
.dl small {{ grid-column:1 / -1; text-align:center; color:#fb7185; font-size:11px; font-weight:600; margin-top:-2px; }}
.dl.moi b {{ background:var(--grad); color:var(--accent-ink); }}
.affiche.en-direct .ko-h {{ color:#fb7185; }}
.affiche.termine .ko-h {{ color:var(--text); }}
.mp-live {{ display:block; font-size:12px; font-weight:600; margin-top:2px; }}
.mp-live.ok {{ color:var(--ok); }} .mp-live.bad {{ color:var(--bad); }}
button.case {{ border:0; color:inherit; font:inherit; cursor:pointer; text-align:left; }}
button.case.pris, .ajout-buts button.pris {{ outline:2px solid #ec4899 !important; background:color-mix(in srgb, #ec4899 18%, var(--surface2)); }}
.ajout-buts {{ display:grid; grid-template-columns:repeat(4,1fr); gap:5px; margin-top:6px; }}
.ajout-buts button {{ background:var(--surface2); color:var(--text); border:1px dashed var(--line); border-radius:8px; padding:6px 2px;
  font:600 11px Inter,sans-serif; cursor:pointer; }}
.btn-plein {{ background:var(--grad); color:var(--accent-ink); border:0; border-radius:12px; padding:11px 14px; font:700 14px Inter,sans-serif; cursor:pointer; margin-top:10px; }}
.mt-res {{ background:var(--surface); border-radius:16px; padding:14px; margin-bottom:12px; border:2px solid var(--line); }}
.mt-res.ok {{ border-color:var(--ok); }} .mt-res.moy {{ border-color:var(--warn); }} .mt-res.bad {{ border-color:var(--bad); }}
.mt-t {{ font:700 26px "Barlow Condensed",sans-serif; }}
.mt-res > p {{ color:var(--muted); font-size:14px; margin:2px 0 6px; }}
.mt-res .grille {{ grid-template-columns:repeat(3,1fr); }}
.mt-al {{ margin:10px 0 0 18px; font-size:13px; color:var(--warn); display:flex; flex-direction:column; gap:4px; }}
.mt-l {{ background:var(--surface); border:1px solid var(--line); border-left:4px solid #ec4899; border-radius:12px; padding:10px 12px; margin-bottom:8px; }}
.mt-h {{ display:flex; justify-content:space-between; align-items:center; gap:8px; }}
.mt-h b {{ font-size:15px; }}
.mt-h button {{ background:var(--surface2); border:0; color:var(--muted); border-radius:8px; width:28px; height:28px; cursor:pointer; }}
.mt-l small {{ display:block; color:var(--muted); font-size:12px; margin-top:2px; }}
.mt-g {{ display:flex; justify-content:space-between; align-items:center; gap:8px; margin-top:8px; font-size:13px; color:var(--muted); }}
.mt-g b {{ color:var(--text); font:700 18px "Barlow Condensed",sans-serif; }}
.mt-g input {{ width:78px; margin-left:6px; background:var(--surface2); color:var(--text); border:1px solid var(--line); border-radius:8px; padding:6px; font:600 15px Inter,sans-serif; }}
.mt-v {{ margin-top:8px; font-size:13px; font-weight:600; padding:6px 8px; border-radius:8px; background:var(--surface2); }}
.mt-v.ok {{ color:var(--ok); }} .mt-v.moy {{ color:var(--warn); }} .mt-v.bad {{ color:var(--bad); }} .mt-v.att {{ color:var(--muted); }}
.mt-ia {{ font-style:italic; }}
.mt-exp {{ margin-top:8px; font-size:13px; padding:8px 10px; border-radius:10px; background:var(--surface2); border-left:3px solid var(--warn); }}
.mt-exp.ok {{ border-color:var(--ok); }} .mt-exp.eviter {{ border-color:var(--bad); }}
.mt-expg {{ background:var(--surface); border-radius:16px; padding:14px; margin-bottom:12px; border:2px solid var(--warn);
  background:linear-gradient(var(--surface),var(--surface)) padding-box, linear-gradient(120deg,#a855f7,#ec4899) border-box; border-color:transparent; }}
.mt-expg p {{ font-size:14px; margin-top:6px; }}
.mt-expg small {{ display:block; color:var(--muted); font-size:11px; margin-top:6px; }}
.mt-expg .mt-t {{ font-size:22px; }}
.mt-cle {{ background:var(--surface); border:2px dashed #a855f7; border-radius:16px; padding:14px; margin:6px 0 10px; }}
.mt-cle[hidden] {{ display:none; }}
.mt-cle p {{ font-size:13px; color:var(--muted); margin:6px 0 10px; }}
.mt-cle code {{ color:var(--text); }}
.mt-cle input {{ width:100%; background:var(--surface2); color:var(--text); border:1px solid var(--line); border-radius:10px; padding:10px; font:500 15px Inter,sans-serif; }}
.btn-plein[disabled] {{ opacity:.7; }}
.note a {{ color:var(--accent); }}
.mt-act {{ display:flex; flex-direction:column; gap:8px; margin-top:6px; }}
.mt-act button:not(.btn-plein) {{ background:var(--surface); color:var(--text); border:1px solid var(--line); border-radius:12px; padding:10px; font:600 14px Inter,sans-serif; cursor:pointer; }}
.barre-nav button {{ font-size:10px; }}
.semaine-m {{ margin:0 -16px 8px; }}
.semaine-m button {{ width:62px; padding:6px 0 5px; }}
.semaine-m button b {{ font-size:19px; }}
.semaine-m button.on {{ border:0; background:var(--grad); color:var(--accent-ink); }}
.semaine-m button.on span, .semaine-m button.on small {{ color:var(--accent-ink); }}
.vues {{ display:grid; grid-template-columns:1fr 1fr; gap:4px; background:var(--surface2); border-radius:12px; padding:4px; margin:0 0 12px; }}
.vues button {{ background:none; border:0; border-radius:9px; padding:8px 0; font:600 13px Inter,sans-serif; color:var(--muted); cursor:pointer; }}
.vues button.on {{ background:var(--surface); color:var(--text); box-shadow:0 1px 3px rgba(0,0,0,.25); }}
.ch-jt {{ font:700 22px "Barlow Condensed",sans-serif; margin:14px 0 6px; padding-bottom:4px; border-bottom:2px solid var(--line); }}
.ch-h {{ position:sticky; top:calc(8px + env(safe-area-inset-top)); z-index:3; display:inline-block; margin:10px 0 6px; padding:4px 12px; border-radius:99px;
  background:var(--grad); color:var(--accent-ink); font:700 14px Inter,sans-serif; }}
.ch-m {{ background:var(--surface); border:1px solid var(--line); border-left:4px solid var(--lig, var(--line)); border-radius:12px; margin-bottom:8px; overflow:hidden; }}
.ch-l {{ font-size:12px; font-weight:600; color:var(--muted); padding:8px 14px 0; }}
.ch-m .match {{ border-top:0; padding-top:4px; }}
html.verrouille body > *:not(#verrou) {{ visibility:hidden; }}
#verrou {{ position:fixed; inset:0; z-index:100; display:grid; place-items:center; padding:24px;
  background:radial-gradient(600px 400px at 20% 0%, rgba(198,255,61,.18), transparent 70%),
             radial-gradient(500px 400px at 100% 100%, rgba(34,211,238,.16), transparent 70%), var(--bg); }}
#verrou[hidden] {{ display:none; }}
.vr-box {{ width:min(320px, 100%); text-align:center; }}
.vr-logo {{ width:72px; height:72px; border-radius:18px; }}
.vr-t {{ font:700 28px "Barlow Condensed",sans-serif; margin-top:10px; }}
.vr-s {{ color:var(--muted); font-size:14px; min-height:20px; margin-top:2px; }}
.vr-s.err {{ color:var(--bad); }}
.vr-pts {{ display:flex; justify-content:center; gap:16px; margin:22px 0; }}
.vr-pts i {{ width:16px; height:16px; border-radius:50%; border:2px solid var(--muted); }}
.vr-pts i.on {{ background:var(--accent); border-color:var(--accent); }}
.vr-pts.secoue {{ animation:secoue .35s; }}
@keyframes secoue {{ 25% {{ transform:translateX(-10px); }} 75% {{ transform:translateX(10px); }} }}
.vr-pad {{ display:grid; grid-template-columns:repeat(3, 76px); justify-content:center; gap:14px; }}
.vr-pad button {{ width:76px; height:76px; border-radius:50%; border:1px solid var(--line); background:var(--surface);
  color:var(--text); font:600 28px Inter,sans-serif; cursor:pointer; }}
.vr-pad button:active {{ background:var(--surface2); }}
.vr-pad .vr-x {{ border:0; background:none; font-size:14px; color:var(--muted); }}
.vr-pad .vr-x[data-k="del"] {{ font-size:24px; }}
.vr-reste {{ display:block; margin-top:20px; font-size:13px; color:var(--muted); }}
.vr-oubli {{ margin-top:10px; background:none; border:0; color:var(--muted); text-decoration:underline; font-size:13px; cursor:pointer; }}
.pq {{ font-size:13px; line-height:1.45; margin:10px 0 0; padding:8px 10px; border-radius:10px;
  background:color-mix(in srgb, #fbbf24 10%, var(--surface2)); border-left:3px solid #fbbf24; }}
.pq-j {{ color:var(--text) !important; opacity:.85; white-space:normal !important; margin-top:3px; font-size:12px; line-height:1.35; }}
.toast {{ position:fixed; z-index:60; left:50%; transform:translateX(-50%); bottom:calc(96px + env(safe-area-inset-bottom));
  background:var(--text); color:var(--bg); font:600 14px Inter,sans-serif; padding:10px 16px; border-radius:99px;
  box-shadow:0 8px 24px rgba(0,0,0,.35); animation:monte .25s ease both; }}
.onglet {{ animation:fondu .25s ease both; }}
@keyframes fondu {{ from {{ opacity:0; transform:translateY(6px); }} }}
@media (prefers-reduced-motion: reduce) {{ .logo, .pari::after {{ animation:none; }} }}
@media (max-width:380px) {{ .bilan {{ grid-template-columns:repeat(2,1fr); }} }}

/* ===================== look appli de sport (sombre, énergique) ===================== */
.affiche {{ align-items:center; gap:4px; padding:12px 6px; margin:6px 0 10px; border-radius:16px;
  background:
    radial-gradient(120px 90px at 12% 50%, color-mix(in srgb, var(--p1) 14%, transparent), transparent 70%),
    radial-gradient(120px 90px at 88% 50%, color-mix(in srgb, var(--p2) 14%, transparent), transparent 70%),
    linear-gradient(180deg, rgba(255,255,255,.035), rgba(255,255,255,0)), var(--surface2);
  box-shadow:inset 0 0 0 1px var(--line); position:relative; overflow:hidden; }}
.affiche::before {{ content:""; position:absolute; left:50%; top:0; bottom:0; width:1px; background:linear-gradient(transparent, var(--line), transparent); }}
.affiche > * {{ position:relative; }}
.ecu-w {{ display:grid; place-items:center; padding:6px; border-radius:50%;
  background:radial-gradient(circle, rgba(255,255,255,.10), rgba(255,255,255,.02) 70%); box-shadow:inset 0 0 0 1px rgba(255,255,255,.08); transition:transform .3s; }}
.eq.fav .ecu-w {{ box-shadow:0 0 0 2px var(--fc), 0 0 22px -2px var(--fc); transform:scale(1.06); }}
.eq1 {{ --fc:var(--p1); }} .eq2 {{ --fc:var(--p2); }}
.eq span {{ font-weight:700; }}
.pill {{ font-style:normal; font:700 11px Inter,sans-serif; padding:3px 8px; border-radius:99px; white-space:nowrap;
  background:var(--fc); color:#06110b; letter-spacing:.01em; }}
.pill-o {{ background:transparent; color:var(--muted); box-shadow:inset 0 0 0 1px var(--line); }}
.ko {{ padding-top:0; min-width:64px; }}
.vs {{ font-style:normal; font:800 italic 15px "Barlow Condensed",sans-serif; letter-spacing:.06em; color:#06110b;
  background:var(--grad); padding:2px 9px; border-radius:7px; margin-bottom:6px; transform:skewX(-8deg);
  box-shadow:0 4px 14px -4px rgba(52,211,153,.6); }}
.affiche.grande .ko b {{ padding-top:0; }}
.affiche.en-direct {{ box-shadow:inset 0 0 0 1.5px #fb7185, 0 0 24px -8px #fb7185; }}
.affiche.en-direct .vs {{ background:#fb7185; animation:clignote 1.4s ease-in-out infinite; }}
.barre-p {{ height:20px; gap:3px; margin:0 0 12px; }}
.barre-p span {{ opacity:.9; border-radius:6px; display:flex; align-items:center; justify-content:center; overflow:hidden; min-width:6px; }}
.barre-p em {{ font-style:normal; font:700 11px Inter,sans-serif; color:#06110b; white-space:nowrap; }}
.barre-p span.on {{ opacity:1; box-shadow:0 0 0 2px var(--surface), 0 0 0 4px currentColor, 0 0 16px -2px currentColor; }}
.match .barre-p {{ height:18px; margin-bottom:8px; }}
.case {{ border-radius:10px; padding:8px; position:relative; box-shadow:inset 0 0 0 1px var(--line); transition:transform .15s; }}
.case:active {{ transform:scale(.96); }}
.case b {{ font:700 18px "Barlow Condensed",sans-serif; }}
.case.fav {{ box-shadow:inset 0 0 0 1.5px color-mix(in srgb, var(--accent) 60%, transparent); }}
.case.val {{ outline:0; box-shadow:0 0 0 2px var(--accent), 0 0 18px -4px var(--accent); }}
.case.val::after {{ content:"VALUE"; position:absolute; top:-8px; right:6px; font:800 9px Inter,sans-serif; letter-spacing:.06em;
  background:var(--accent); color:var(--accent-ink); padding:1px 5px; border-radius:5px; }}
.ch-m, details {{ background:linear-gradient(135deg, color-mix(in srgb, var(--lig, var(--accent)) 10%, transparent), transparent 45%), var(--surface);
  box-shadow:0 10px 26px -18px rgba(0,0,0,.8); }}
.ch-h {{ box-shadow:0 6px 16px -6px rgba(52,211,153,.6); }}
.carte {{ border-color:color-mix(in srgb, var(--line) 70%, transparent);
  box-shadow:0 18px 40px -24px rgba(0,0,0,.9), inset 0 1px 0 rgba(255,255,255,.04); }}
h2 {{ font-size:28px; text-transform:uppercase; letter-spacing:.02em; font-style:italic; }}
.carte h3, .combo-t {{ letter-spacing:.01em; }}
.ex-carte {{ position:relative; overflow:hidden; border-radius:18px; padding:16px; margin-bottom:12px;
  background:linear-gradient(var(--surface),var(--surface)) padding-box, var(--grad) border-box; border:2px solid transparent; }}
.ex-carte.ex-bad {{ background:linear-gradient(var(--surface),var(--surface)) padding-box, linear-gradient(120deg,#fb7185,#f97316) border-box; }}
.ex-carte.ex-att {{ background:linear-gradient(var(--surface),var(--surface)) padding-box, linear-gradient(120deg,#38bdf8,#a855f7) border-box; }}
.ex-t {{ font-size:11px; text-transform:uppercase; letter-spacing:.1em; color:var(--muted); font-weight:700; }}
.ex-v {{ font:800 italic 26px "Barlow Condensed",sans-serif; margin-top:2px; line-height:1.1; }}
.ex-p {{ color:var(--muted); font-size:14px; margin-top:4px; }}
.ex-gros {{ display:flex; align-items:baseline; gap:10px; margin:14px 0 6px; flex-wrap:wrap; }}
.ex-gros b {{ font:800 46px/1 "Barlow Condensed",sans-serif; }}
.ex-gros span {{ color:var(--muted); font-size:13px; flex:1; min-width:150px; }}
.ex-gros span b {{ font:600 13px Inter,sans-serif; color:var(--text); }}
.courbe {{ display:block; width:100%; height:90px; margin:4px 0 12px; }}
.toi {{ background:var(--surface); border:1px solid var(--line); border-left:4px solid #ec4899; border-radius:14px; padding:12px 14px; margin-bottom:12px; }}
.toi b.g {{ font:800 28px "Barlow Condensed",sans-serif; }}
.hist td i {{ font-style:normal; color:var(--muted); }}
.combo.st-semaine {{ --grad-ticket:linear-gradient(135deg,#c6ff3d 0%,#22d3ee 50%,#a855f7 100%); }}
.combo.st-semaine .jambes li {{ border-left-color:#22d3ee; }}
.sem h2 {{ margin-top:22px; }}
.sm-ok {{ color:var(--ok); }} .sm-warn {{ color:var(--warn); }} .sm-bad {{ color:var(--bad); }} .sm-att {{ color:var(--muted); }}
.sm-det {{ border-left:4px solid #22d3ee; }}
.j-txt .pq-j b {{ display:inline; font-size:12px; }}
.sm-liste {{ list-style:none; padding:0 14px 10px; display:flex; flex-direction:column; gap:8px; }}
.sm-l {{ display:flex; justify-content:space-between; gap:10px; padding-top:8px; border-top:1px solid var(--line); }}
.sm-l small {{ display:block; color:var(--muted); font-size:12px; }}
.sm-l .sm-d {{ color:var(--text); opacity:.8; margin-top:2px; }}
.sm-l.out {{ opacity:.55; }}
.sm-e {{ text-align:right; font-size:12px; font-weight:600; white-space:nowrap; }}
.combo.st-jour {{ --grad-ticket:linear-gradient(135deg,#34d399 0%,#22d3ee 55%,#3b82f6 100%); }}
.combo.st-jour .jambes li {{ border-left-color:#34d399; }}
.rj {{ margin:14px 0 12px; padding:14px; border-radius:16px; background:linear-gradient(135deg, color-mix(in srgb, var(--accent) 12%, transparent), transparent 60%), var(--surface);
  border:1px solid color-mix(in srgb, var(--accent) 40%, var(--line)); }}
.rj ul {{ list-style:none; margin:8px 0 0; display:flex; flex-direction:column; gap:8px; font-size:15px; }}
.rj-ev {{ margin-top:10px; font-size:13px; color:var(--warn); }}
.rj-n {{ margin-top:8px; font-size:12px; color:var(--muted); }}
.av {{ list-style:none; display:flex; flex-direction:column; gap:8px; }}
.av-l {{ background:var(--surface); border:1px solid var(--line); border-left:4px solid var(--muted); border-radius:12px; padding:10px 12px; }}
.av-l.av-ok {{ border-left-color:var(--ok); }} .av-l.av-warn {{ border-left-color:var(--warn); }} .av-l.av-att {{ opacity:.8; }}
.av-h {{ display:flex; align-items:center; gap:8px; }}
.av-h > span {{ display:flex; gap:2px; flex:none; }}
.av-h > div {{ flex:1; min-width:0; }}
.av-h b {{ display:block; font-size:14px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
.av-h small {{ display:block; color:var(--muted); font-size:12px; }}
.av-n {{ font-style:normal; font-size:12px; font-weight:700; white-space:nowrap; }}
.av-ok .av-n {{ color:var(--ok); }} .av-warn .av-n {{ color:var(--warn); }} .av-att .av-n {{ color:var(--muted); }}
.av-p1 {{ margin-top:6px; font:700 18px "Barlow Condensed",sans-serif; }}
.av-p {{ font:700 12px Inter,sans-serif; color:var(--warn); margin-left:6px; }}
.av-t, .av-ia {{ display:block; font-size:12px; color:var(--muted); margin-top:3px; line-height:1.4; }}
.av-ia {{ color:var(--text); opacity:.85; }}
.aps {{ list-style:none; display:flex; flex-direction:column; gap:8px; margin-bottom:6px; }}
.ap {{ background:var(--surface); border:1px solid var(--line); border-left:4px solid var(--bad); border-radius:12px; padding:10px 12px; }}
.ap-h {{ display:flex; justify-content:space-between; gap:8px; }}
.ap-s {{ font:700 18px "Barlow Condensed",sans-serif; }}
.ap small {{ display:block; color:var(--muted); font-size:12px; }}
.ap p {{ font-size:13px; margin-top:6px; line-height:1.4; }}
.ap-sig {{ color:var(--warn); }}
.ap-l {{ color:var(--text); }}
.ap-p {{ font-size:11px; font-weight:700; padding:2px 7px; border-radius:99px; margin-right:4px; border:1px solid currentColor; }}
.ap-bad {{ color:var(--bad); }} .ap-warn {{ color:var(--warn); }} .ap-ok {{ color:var(--ok); }} .ap-att {{ color:var(--muted); }}
.av-r {{ font:700 12px Inter,sans-serif; color:#38bdf8; margin-left:6px; }}
.av-v {{ margin-top:6px; font:800 13px Inter,sans-serif; }}
.av-ok .av-v {{ color:var(--ok); }} .av-warn .av-v {{ color:var(--warn); }} .av-bad .av-v {{ color:var(--bad); }} .av-att .av-v {{ color:var(--muted); }}
.av-l.av-bad {{ border-left-color:var(--bad); opacity:.85; }}
.secours {{ margin:12px 0; padding:10px 12px; border-radius:12px; font-size:13px; background:color-mix(in srgb, var(--warn) 14%, var(--surface)); border:1px solid var(--warn); }}
.combo.st-verifie {{ --grad-ticket:linear-gradient(135deg,#22c55e 0%,#06b6d4 100%); }}
.combo.st-verifie .jambes li {{ border-left-color:#22c55e; }}
.combo.st-mixte_gros {{ --grad-ticket:linear-gradient(135deg,#f43f5e 0%,#f59e0b 45%,#22c55e 100%); }}
.combo.st-mixte_gros .jambes li {{ border-left-color:#f43f5e; }}
.prudence {{ padding:14px; }}
.pr-l {{ list-style:none; display:flex; flex-direction:column; gap:10px; margin-top:10px; }}
.pr-l li {{ display:grid; grid-template-columns:52px 1fr auto; gap:10px; align-items:start; padding:10px 0; border-top:1px solid var(--line); }}
.pr-n {{ display:flex; flex-direction:column; align-items:center; justify-content:center; height:52px; border-radius:12px; background:var(--surface2); }}
.pr-n b {{ font:700 24px/1 "Barlow Condensed",sans-serif; }}
.pr-n small {{ color:var(--muted); font-size:11px; }}
.pr-ok .pr-n b {{ color:var(--ok); }} .pr-warn .pr-n b {{ color:var(--warn); }} .pr-bad .pr-n b {{ color:var(--bad); }}
.pr-t {{ display:flex; flex-direction:column; gap:3px; min-width:0; }}
.pr-t small {{ color:var(--muted); font-size:12px; }}
.pr-bar {{ position:relative; height:6px; border-radius:99px; background:var(--surface2); margin:4px 0 2px; }}
.pr-bar span {{ display:block; height:100%; border-radius:99px; background:var(--ok); }}
.pr-warn .pr-bar span {{ background:var(--warn); }} .pr-bad .pr-bar span {{ background:var(--bad); }}
.pr-bar i {{ position:absolute; top:-3px; width:2px; height:12px; background:var(--text); opacity:.6; }}
.pr-c {{ display:flex; flex-direction:column; align-items:flex-end; }}
.pr-c b {{ font:700 22px/1 "Barlow Condensed",sans-serif; }}
.pr-c small {{ color:var(--muted); font-size:11px; }}
.pr-off {{ opacity:.6; }}
.pr-combi {{ margin-top:12px; padding:12px; border-radius:14px; background:var(--surface2); }}
.pr-combi .jambes {{ margin-top:8px; }}
.pr-gros {{ border:1px solid var(--warn); }}
.pr-combi.risque {{ opacity:.7; }}
.pr-v {{ color:var(--ok)!important; font-weight:600; }}
.pr-bilan {{ margin-top:12px; padding-top:12px; border-top:1px solid var(--line); }}
.pr-bilan ul {{ list-style:none; display:flex; flex-direction:column; gap:6px; margin-top:8px; }}
.pr-bilan li {{ display:grid; grid-template-columns:1fr auto; column-gap:8px; }}
.pr-bilan li small {{ grid-column:span 2; color:var(--muted); font-size:12px; }}
.pr-bil, .pr-al {{ color:var(--muted); font-size:13px; margin-top:10px; }}
.pr-al {{ color:var(--bad); }}
.garde-fou {{ margin-bottom:16px; padding-bottom:14px; border-bottom:1px solid var(--line); }}
.gf-res {{ display:flex; flex-direction:column; gap:8px; margin-top:10px; }}
.gf-l {{ display:grid; grid-template-columns:1fr auto; column-gap:8px; align-items:baseline; }}
.gf-l b {{ font:700 22px/1 "Barlow Condensed",sans-serif; }}
.gf-l small {{ grid-column:span 2; color:var(--muted); font-size:12px; }}
.gf-bar {{ height:8px; border-radius:99px; background:var(--surface2); overflow:hidden; }}
.gf-bar span {{ display:block; height:100%; border-radius:99px; }}
.gf-bar .gf-ok {{ background:var(--ok); }} .gf-bar .gf-warn {{ background:var(--warn); }} .gf-bar .gf-bad {{ background:var(--bad); }}
b.gf-ok {{ color:var(--ok); }} b.gf-warn {{ color:var(--warn); }} b.gf-bad {{ color:var(--bad); }}
.gf-stop, .gf-al {{ font-size:13px; padding:10px; border-radius:10px; background:var(--surface2); }}
.gf-stop {{ color:var(--bad); }}
</style>
</head>
<body>
<div id="verrou" hidden>
  <div class="vr-box">
    <img src="logo.svg" alt="" class="vr-logo">
    <div class="vr-t" id="vr-t">Entre ton code</div>
    <div class="vr-s" id="vr-s">Prono Malin est verrouillé</div>
    <div class="vr-pts" id="vr-pts"><i></i><i></i><i></i><i></i></div>
    <div class="vr-pad">{''.join(f'<button data-k="{k}">{k}</button>' for k in "123456789")}<button data-k="plus" class="vr-x" id="vr-plus">Plus tard</button><button data-k="0">0</button><button data-k="del" class="vr-x">⌫</button></div>
    <label class="vr-reste" id="vr-reste"><input type="checkbox" id="vr-rc"> Rester déverrouillé 30 jours sur ce téléphone</label>
    <button class="vr-oubli" id="vr-oubli">Code oublié ?</button>
  </div>
</div>
{bandeau_demo}
<header>
  <div class="haut"><div class="date">{date_txt} · mis à jour {d:%H:%M}</div>
    <button class="maj" onclick="location.reload()">Actualiser</button></div>
  <div class="marque"><svg class="logo" viewBox="40 40 432 432" aria-hidden="true">
  <defs>
    <linearGradient id="lgg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c6ff3d"/><stop offset=".55" stop-color="#34d399"/><stop offset="1" stop-color="#22d3ee"/></linearGradient>
    <radialGradient id="lgglowA"><stop offset="0" stop-color="#c6ff3d" stop-opacity=".28"/><stop offset="1" stop-color="#c6ff3d" stop-opacity="0"/></radialGradient>
    <radialGradient id="lgglowB"><stop offset="0" stop-color="#22d3ee" stop-opacity=".22"/><stop offset="1" stop-color="#22d3ee" stop-opacity="0"/></radialGradient>
    <clipPath id="lgballon"><circle cx="292" cy="222" r="118"/></clipPath>
  </defs>
  
  <g transform="translate(-12 0)">
    <rect x="128" y="104" width="78" height="318" rx="39" fill="url(#lgg)"/>
    <circle cx="292" cy="222" r="118" fill="url(#lgg)"/>
    <g clip-path="url(#lgballon)" fill="#060b09" stroke="#060b09" stroke-width="9" stroke-linecap="round" stroke-linejoin="round">
      <polygon points="292.0,180.0 331.9,209.0 316.7,256.0 267.3,256.0 252.1,209.0"/><line x1="292.0" y1="180.0" x2="292.0" y2="130.0"/><line x1="331.9" y1="209.0" x2="379.5" y2="193.6"/><line x1="316.7" y1="256.0" x2="346.1" y2="296.5"/><line x1="267.3" y1="256.0" x2="237.9" y2="296.5"/><line x1="252.1" y1="209.0" x2="204.5" y2="193.6"/><polygon points="309.6,82.1 320.5,115.6 292.0,136.4 263.5,115.6 274.4,82.1"/><polygon points="430.5,195.5 402.0,216.3 373.4,195.5 384.3,162.0 419.6,162.0"/><polygon points="360.0,345.6 331.4,324.8 342.3,291.3 377.6,291.3 388.5,324.8"/><polygon points="195.5,324.8 206.4,291.3 241.7,291.3 252.6,324.8 224.0,345.6"/><polygon points="164.4,162.0 199.7,162.0 210.6,195.5 182.0,216.3 153.5,195.5"/>
    </g>
    <circle cx="292" cy="222" r="118" fill="none" stroke="#060b09" stroke-width="10"/>
  </g>
</svg><div><h1>Prono <em>Malin</em></h1><div class="slogan">Parier moins, parier mieux.</div></div></div>
  <div class="resume">
    <div><span>Matchs sur 7 jours</span><b>{len(analyses)}</b></div>
    <div><span>{'À jouer aujourd’hui' if GROS_GAIN_SEUL else 'Value bets'}</span><b>{(len((infos.get("jours") or [{}])[0].get("crible_jouer") or []) + len((infos.get("jours") or [{}])[0].get("bonprix") or [])) if GROS_GAIN_SEUL else len(values)}</b></div>
    <div><span>Championnats</span><b>{len({m["sport_key"] for m in analyses})}</b></div>
  </div>
  <div class="installer" id="installer"><button onclick="fermer()" aria-label="Fermer">×</button>
    <b>Installe Prono Malin :</b> touche <b>Partager</b> en bas de Safari, puis <b>Sur l'écran d'accueil</b>.</div>
</header>

<main>
{'<div class="secours">⚠️ <b>Mode secours</b> : le quota de cotes du mois est épuisé. Les chances viennent des cotes publiées par ESPN (un seul bookmaker) : pas de comparaison entre bookmakers ni de value bets jusqu\'au 1er du mois.</div>' if infos.get("secours") else ''}
<div class="onglet" id="t-jour">
<section class="direct" id="direct" hidden>
  <div class="direct-t"><b>⚡ En direct</b><button id="btn-alertes" onclick="activerAlertes()">🔔 Alertes buts</button></div>
  <div id="direct-l"></div>
</section>
<div class="semaine" id="semaine">{selecteur}</div>
{'' if GROS_GAIN_SEUL else mots}
{'' if GROS_GAIN_SEUL else section_semaine(infos.get("semaine"))}
<section class="budget">
  <div class="garde-fou" id="garde-fou">
    <label for="budget-mois">🛡️ Mon budget du mois <small>(ce que j'accepte de perdre ce mois-ci, pas plus)</small></label>
    <div class="saisie"><input id="budget-mois" type="number" inputmode="decimal" min="0" step="1" placeholder="Ex. 30"><span>€</span></div>
    <div class="gf-res" id="gf-res"></div>
  </div>
  <div class="cagnotte"><label for="cagnotte">💰 Ma cagnotte <small>(l'argent réservé aux paris, pas plus)</small></label>
    <div class="saisie"><input id="cagnotte" type="number" inputmode="decimal" min="0" step="1" placeholder="Ex. 100"><span>€</span></div>
    <p class="cag-res" id="cag-res">Indique ta cagnotte : l'expert te dira combien miser sur chaque ticket pour ne jamais tout perdre d'un coup.</p></div>
  <label for="somme">Ma mise du jour</label>
  <div class="saisie"><input id="somme" type="number" inputmode="decimal" min="0" step="0.5" placeholder="Ex. 6"><span>€</span></div>
  <div class="puces">{''.join(f'<button data-v="{x}">{x} €</button>' for x in (5, 10, 20, 50))}</div>
  <div class="mode"{' hidden' if GROS_GAIN_SEUL else ''}><button data-m="combine" class="on">🎟️ En combiné</button><button data-m="simples">Paris séparés</button></div>
  <div class="styles" id="styles"><button data-s="prudent">🛡️ Prudent</button><button data-s="equilibre">⚖️ Équilibré</button><button data-s="gros">🚀 Gros gain</button><button data-s="buts">⚽ Buts</button><button data-s="mixte">🔀 Mixte</button><button data-s="mixte_gros">💥 Mixte gros</button><button data-s="verifie">🔎 Vérifié IA</button><button data-s="systeme">🎯 Système</button></div>
  <p class="budget-res" id="budget-res">Tape la somme que tu sors aujourd'hui.</p>
</section>

{corps}
</div>

<div class="onglet" id="t-matchs" hidden>
<h2>📅 Tous les matchs <small>meilleure cote · proba marché</small></h2>
<div class="filtres">
  <div class="semaine semaine-m" id="jours-m">{selecteur_m}</div>
  <input id="cherche" type="search" placeholder="🔍 Chercher une équipe…" autocomplete="off">
  <div class="chips" id="chips"><button class="on" data-l="">Tous</button>{''.join(f'<button data-l="{e(ch[1])}">{ch[0]} {e(ch[1])}</button>' for ch in par_champ)}</div>
</div>
<div class="vues"><button data-v="heure" class="on">🕒 Par heure</button><button data-v="champ">🏆 Par championnat</button></div>
<div id="vue-heure">{chrono or '<p class="vide">Aucun match dans les prochains jours.</p>'}</div>
<div id="vue-champ" hidden>{groupes or '<p class="vide">Aucun match dans les prochaines heures.</p>'}</div>
<p class="vide" id="aucun" hidden>Aucun match ne correspond.</p>
</div>

<div class="onglet" id="t-ticket" hidden>
<h2>✏️ Mon ticket <small>compose, l'expert vérifie</small></h2>
<div id="mt"></div>
</div>

<div class="onglet" id="t-mes" hidden>
<h2 id="mes-paris-t">✍️ Mes paris <small>enregistrés sur ce téléphone</small></h2>
<div id="mes-paris"><p class="vide">Touche « J'ai joué ce pari » sur un pari ou un combiné : il apparaîtra ici et sera réglé tout seul.</p></div>

</div>

<div class="onglet" id="t-bilan" hidden>
<h2>📊 Bilan de l'expert</h2>
{section_expert(infos.get("expert"))}
{section_comparatif((infos.get("expert") or {}).get("comparatif"))}
{section_duel_ia(infos.get("duel_ia"))}
{section_bookmakers(infos.get("bookmakers"))}
{section_clv((infos.get("expert") or {}).get("clv"))}
{section_duel((infos.get("expert") or {}).get("duel"))}
{section_specialites(infos.get("specialites"), infos.get("specialite_ajust"))}
<h3 class="sous">🔬 L'expert apprend de ses erreurs</h3>
{section_autopsie(infos.get("lecons"), infos.get("ajust"))}
<h3 class="sous">🧠 Ce que l'agent a appris</h3>
{section_appris(infos.get("appris"))}
<h3 class="sous">Paris simples</h3>
{section_historique(historique, b)}
<h3 class="sous">Combinés</h3>
{section_combines(infos.get("combines") or [], infos.get("bilan_combines") or {"tous": {}, "conseilles": {}})}

<footer>
  <p><b>Comment lire :</b> la « proba marché » vient du bookmaker le plus juste (Pinnacle), marge retirée.
  Un value bet, c'est quand la meilleure cote en France paie plus que ce risque réel.
  L'« avantage » est le gain moyen espéré par euro misé, sur la durée.
  <b>Forme :</b> V victoire, N nul, D défaite, le match le plus récent à droite (source : football-data.co.uk).</p>
  <p>Aucun pari n'est sûr. Ne mise que ce que tu peux perdre et respecte les mises conseillées.
  Besoin d'aide : <b>Joueurs Info Service, 09 74 75 13 13</b> (appel non surtaxé).</p>
  <p>🧑‍💻 <a href="projet.html">Présentation du projet</a> (à montrer pour ta reconversion dans l'IA)</p>
  <p>Généré automatiquement{credits}.</p>
  <p>{statut_ia(infos.get("ia"))}</p>
  <p>🔒 Code d'accès : <a href="#" onclick="reglerCode(); return false" id="lien-code">régler</a></p>
  <p>🧠 Mémoire de l'actu : {infos.get("memoire_equipes", 0)} équipe{'s' if infos.get("memoire_equipes", 0) > 1 else ''} suivie{'s' if infos.get("memoire_equipes", 0) > 1 else ''} (21 jours).</p>
</footer>
</div>
</main>

<nav class="barre-nav">
  <button data-t="jour" class="on"><i>🎯</i>Aujourd'hui</button>
  <button data-t="matchs"><i>📅</i>Matchs</button>
  <button data-t="ticket"><i>✏️</i>Mon ticket<span class="pastille" id="nb-ticket" hidden></span></button>
  <button data-t="mes"><i>✍️</i>Mes paris<span class="pastille" id="nb-attente" hidden></span></button>
  <button data-t="bilan"><i>📊</i>Bilan</button>
</nav>
<div class="toast" id="toast" hidden></div>
<script>
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {{}});
const appli = window.navigator.standalone || matchMedia("(display-mode: standalone)").matches;
const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
let vu = null; try {{ vu = localStorage.getItem("installer-vu"); }} catch (e) {{}}
if (ios && !appli && !vu) document.getElementById("installer").style.display = "block";
// ---- ma mise du jour : répartition sur les paris jouables
const champ = document.getElementById("somme");
const fmt = x => x.toFixed(2).replace(".", ",").replace(",00", "") + " €";
let jourActif = "{jours[0]["cle"]}", cartesV = [], tickets = [];
// plusieurs tickets cochables à la fois (ancienne clé « style-ticket » reprise si elle existe)
let stylesCoches = new Set(), choixPerso = false;
try {{
  const l = JSON.parse(localStorage.getItem("styles-tickets") || "null");
  if (Array.isArray(l)) {{ stylesCoches = new Set(l); choixPerso = true; }}
  else if (localStorage.getItem("style-ticket")) {{ stylesCoches = new Set([localStorage.getItem("style-ticket")]); choixPerso = true; }}
}} catch (e) {{}}
function majJour() {{
  const corps = document.querySelector(`.jour-corps[data-jour="${{jourActif}}"]`);
  cartesV = [...corps.querySelectorAll("article[data-poids]")].filter(c => +c.dataset.poids > 0);
  tickets = [...corps.querySelectorAll(".combo[data-style]")];
  document.querySelectorAll("#styles button").forEach(b => b.hidden = !tickets.some(t => t.dataset.style === b.dataset.s));
}}
const ticketsCoches = () => {{
  if (!choixPerso && tickets.length) return [tickets.find(t => t.dataset.style === "equilibre") || tickets[0]];
  if (choixPerso && !tickets.some(t => stylesCoches.has(t.dataset.style))) return tickets.slice(0, 1);
  return tickets.filter(t => stylesCoches.has(t.dataset.style));
}};
function choisirJour(cle) {{
  jourActif = cle;
  document.querySelectorAll(".jour-mot, .jour-corps").forEach(el => el.hidden = el.dataset.jour !== cle);
  document.querySelectorAll("#semaine button").forEach(b => b.classList.toggle("on", b.dataset.j === cle));
  const lbl = document.querySelector('label[for="somme"]');
  const b = document.querySelector(`#semaine button[data-j="${{cle}}"]`);
  lbl.textContent = cle === "{jours[0]["cle"]}" ? "Ma mise du jour" : "Ma mise pour " + (b.querySelector("span").textContent === "Demain" ? "demain" : b.querySelector("span").textContent.toLowerCase() + " " + b.querySelector("b").textContent);
  try {{ sessionStorage.setItem("jour", cle); }} catch (e) {{}}
  majJour(); repartir();
}}
function choisirStyle(st) {{
  if (!choixPerso) {{ stylesCoches = new Set(ticketsCoches().map(t => t.dataset.style)); choixPerso = true; }}
  if (stylesCoches.has(st)) stylesCoches.delete(st); else stylesCoches.add(st);
  try {{ localStorage.setItem("styles-tickets", JSON.stringify([...stylesCoches])); localStorage.removeItem("style-ticket"); }} catch (e) {{}}
  repartir();
}}
let mode = "combine";
try {{ mode = localStorage.getItem("mode-mise") || "combine"; }} catch (e) {{}}
{'mode = "combine";' if GROS_GAIN_SEUL else ''}
function choisirMode(m) {{
  mode = m;
  document.querySelectorAll(".mode button").forEach(b => b.classList.toggle("on", b.dataset.m === m));
  try {{ localStorage.setItem("mode-mise", m); }} catch (e) {{}}
  repartir();
}}
function repartir() {{
  const total = Math.max(0, parseFloat(String(champ.value).replace(",", ".")) || 0);
  const res = document.getElementById("budget-res");
  document.querySelectorAll(".puces button").forEach(b => b.classList.toggle("on", +b.dataset.v === total));
  document.querySelectorAll(".calc").forEach(c => c.hidden = true);
  // cases cochées (même sans somme tapée)
  const coches = ticketsCoches();
  document.getElementById("styles").hidden = mode !== "combine" || !tickets.length;
  const actifs = new Set(coches.map(t => t.dataset.style));
  document.querySelectorAll("#styles button").forEach(b => b.classList.toggle("on", choixPerso ? stylesCoches.has(b.dataset.s) : actifs.has(b.dataset.s)));
  document.querySelectorAll(".combo[data-style]").forEach(t => t.classList.toggle("choisi", mode === "combine" && coches.includes(t)));
  if (!total) {{ res.innerHTML = mode === "combine" ? "Coche un ou plusieurs tickets, puis tape la somme que tu sors." : "Tape la somme que tu sors aujourd'hui."; return; }}
  if (mode === "combine") {{
    if (!tickets.length) {{ res.innerHTML = "<b>Pas de combiné ce jour-là.</b> Garde tes " + fmt(total) + " en poche."; return; }}
    if (!coches.length) {{ res.innerHTML = "👆 <b>Coche au moins un ticket</b> {'(Gros gain)' if GROS_GAIN_SEUL else '(Prudent, Équilibré, Gros gain, Buts, Mixte)'} pour répartir ta mise."; return; }}
    // part égale par ticket, au centime ; le reste va sur le dernier
    const centimes = Math.round(total * 100), part = Math.floor(centimes / coches.length);
    let maxi = 0, risque = 0, estime = 0;
    coches.forEach((t, i) => {{
      const mise = (i === coches.length - 1 ? centimes - part * (coches.length - 1) : part) / 100;
      const gain = mise * +t.dataset.cote;
      maxi += gain;
      if (t.classList.contains("risque")) risque++;
      if (t.classList.contains("estime")) estime++;
      const z = t.querySelector(".calc");
      z.innerHTML = `<div><span>Ta mise</span><b>${{fmt(mise)}}</b></div><div class="r"><span>Si ça passe, tu touches${{t.classList.contains("estime") ? " (au moins)" : ""}}</span><b>${{fmt(gain)}}</b></div>`;
      z.hidden = false;
    }});
    const noms = coches.map(t => t.dataset.nom).join(" + ");
    res.innerHTML = coches.length === 1
      ? `Tes <b>${{fmt(total)}}</b> sur le combiné <b>${{noms}}</b> : s'il passe, tu touches <b class="gros">${{fmt(maxi)}}</b>. Un seul raté et tu perds ${{fmt(total)}}.`
      : `<b>${{fmt(total)}}</b> répartis sur <b>${{coches.length}} tickets</b> (${{noms}}), soit ${{fmt(total / coches.length)}} chacun. ` +
        `Si tout passe : <b class="gros">${{fmt(maxi)}}</b>. Si rien ne passe : tu perds ${{fmt(total)}}. ` +
        `<br><small>Chaque combiné est indépendant : un raté dans un ticket ne fait perdre que ce ticket.</small>`;
    if (estime) res.innerHTML += `<br><small>⚽🔀 Buts et Mixte : gain calculé à la cote minimum à obtenir chez ton bookmaker.</small>`;
    if (risque) res.innerHTML += `<br><b>⚠️ ${{risque}} ticket${{risque > 1 ? "s" : ""}} non conseillé${{risque > 1 ? "s" : ""}} ce jour-là.</b>`;
    return;
  }}
  if (!cartesV.length) {{ res.innerHTML = "<b>Aucun bon pari ce jour-là.</b> Garde tes " + fmt(total) + " en poche : c'est la meilleure décision du jour."; return; }}
  const somme = cartesV.reduce((t, c) => t + +c.dataset.poids, 0);
  let reste = Math.round(total * 10), maxi = 0;
  cartesV.forEach((c, i) => {{
    const dixiemes = i === cartesV.length - 1 ? reste : Math.round(total * 10 * c.dataset.poids / somme);
    reste -= dixiemes;
    const mise = dixiemes / 10, gain = mise * +c.dataset.cote;
    maxi += gain;
    const z = c.querySelector(".calc");
    z.innerHTML = `<div><span>Ta mise</span><b>${{fmt(mise)}}</b></div><div class="r"><span>Si ça passe, tu touches</span><b>${{fmt(gain)}}</b></div>`;
    z.hidden = false;
  }});
  res.innerHTML = `<b>${{fmt(total)}}</b> répartis sur <b>${{cartesV.length}} pari${{cartesV.length > 1 ? "s" : ""}}</b>. ` +
    `Si tout passe : <b class="gros">${{fmt(maxi)}}</b>. Si rien ne passe : tu perds ${{fmt(total)}}.`;
}}
const sauverMise = () => {{ try {{ localStorage.setItem("mise-jour", JSON.stringify({{ jour: "{d:%Y-%m-%d}", v: champ.value }})); }} catch (e) {{}} }};
champ.addEventListener("input", () => {{ sauverMise(); repartir(); }});
document.querySelectorAll(".mode button").forEach(b => b.addEventListener("click", () => choisirMode(b.dataset.m)));
document.querySelectorAll("#styles button").forEach(b => b.addEventListener("click", () => choisirStyle(b.dataset.s)));
document.querySelectorAll(".combo[data-style]").forEach(t => t.addEventListener("click", ev => {{ if (mode === "combine" && !ev.target.closest(".joue")) choisirStyle(t.dataset.style); }}));
document.querySelectorAll("#semaine button").forEach(b => b.addEventListener("click", () => choisirJour(b.dataset.j)));
majJour();
try {{ const j = sessionStorage.getItem("jour"); if (j && document.querySelector(`#semaine button[data-j="${{j}}"]`)) choisirJour(j); else choisirJour(jourActif); }} catch (e) {{ choisirJour(jourActif); }}
document.querySelectorAll(".mode button").forEach(b => b.classList.toggle("on", b.dataset.m === mode));
document.querySelectorAll(".puces button").forEach(b => b.addEventListener("click", () => {{ champ.value = b.dataset.v; sauverMise(); repartir(); }}));
try {{ const m = JSON.parse(localStorage.getItem("mise-jour") || "null"); if (m && m.jour === "{d:%Y-%m-%d}") {{ champ.value = m.v; repartir(); }} }} catch (e) {{}}

// ---- gestion des mises : un % de la cagnotte par ticket, un plafond par jour, une pause si la semaine tourne mal
const FACT_ROI = {fact_roi};
const PART_TICKET = {{ systeme: 1.5, verifie: 2, prudent: 2, equilibre: 1.5, mixte: 1, buts: 1, mixte_gros: 1, gros: 0.5, jour: 1.5, semaine: 1 }};
const champCag = document.getElementById("cagnotte");
function perteSemaine() {{
  const il7 = Date.now() - 7 * 864e5;
  let perte = 0;
  lireMP().filter(p => p.joueLe && Date.parse(p.joueLe) >= il7).forEach(p => {{
    const s = statutMP(p);
    if (s === "perdu") perte += p.mise;
    if (s === "gagné") perte -= p.mise * (p.cote - 1);
  }});
  return perte;
}}
// ---- garde-fou : budget du mois, série de tickets perdus, mise fixe
const champBud = document.getElementById("budget-mois");
const lireBudget = () => Math.max(0, parseFloat(String(champBud.value).replace(",", ".")) || 0);
function etatMois() {{
  const now = new Date(), debut = new Date(now.getFullYear(), now.getMonth(), 1).getTime();
  let sorti = 0, revenu = 0, attente = 0;
  lireMP().filter(p => p.joueLe && Date.parse(p.joueLe) >= debut).forEach(p => {{
    const s = statutMP(p), m = +p.mise || 0;
    sorti += m;
    if (s === "gagné") revenu += m * (+p.cote || 1);
    if (s === "en attente") attente += m;
  }});
  return {{ sorti, revenu, attente, perte: sorti - revenu }};
}}
function serie() {{
  // tickets perdus d'affilée, du plus récent au plus ancien (les paris en attente ne comptent pas)
  let n = 0, argent = 0;
  for (const p of lireMP().slice().sort((a, b) => (b.joueLe || "").localeCompare(a.joueLe || ""))) {{
    const s = statutMP(p);
    if (s === "en attente") continue;
    if (s === "gagné") break;
    n++; argent += +p.mise || 0;
  }}
  return {{ n, argent }};
}}
const miseFixe = b => Math.max(0.5, Math.floor(b / 30 * 2) / 2);
function stopMois() {{ const b = lireBudget(); return b > 0 && b - etatMois().perte <= 0; }}
function gardeFou() {{
  const z = document.getElementById("gf-res"), b = lireBudget(), m = etatMois(), sr = serie();
  if (!b) {{ z.innerHTML = '<p class="note">Indique ton budget du mois : l’appli te dit ce qu’il te reste, combien miser par ticket, et quand t’arrêter.</p>'; return; }}
  const reste = Math.max(0, b - Math.max(0, m.perte)), pc = Math.round(reste / b * 100), mise = miseFixe(b);
  const cls = reste <= 0 ? "bad" : pc < 35 ? "warn" : "ok";
  let html = `<div class="gf-l"><span>Il te reste</span><b class="gf-${{cls}}">${{fmt(reste)}}</b><small>sur ${{fmt(b)}} ce mois-ci</small></div>
    <div class="gf-bar"><span class="gf-${{cls}}" style="width:${{pc}}%"></span></div>`;
  if (reste <= 0) {{
    html += `<p class="gf-stop">🛑 <b>Budget du mois épuisé : stop jusqu'au 1er du mois prochain.</b> Ne recharge pas pour te refaire : c'est comme ça qu'on perd le plus.</p>`;
  }} else {{
    html += `<div class="gf-l"><span>Mise fixe par ticket</span><b>${{fmt(Math.min(mise, reste))}}</b><small>toujours la même, gagné ou perdu</small></div>`;
  }}
  html += `<div class="gf-l"><span>Tickets perdus d'affilée</span><b class="gf-${{sr.n >= 10 ? "bad" : sr.n >= 5 ? "warn" : "ok"}}">${{sr.n}}</b><small>${{sr.n ? fmt(sr.argent) + " perdus pendant la série" : "pas de série en cours"}}</small></div>`;
  if (sr.n >= 5) html += `<p class="gf-al">⚠️ Après ${{sr.n}} pertes, le prochain ticket n'a <b>pas plus de chances</b> de passer : chaque match repart de zéro. N'augmente surtout pas la mise.</p>`;
  if (m.attente) html += `<small class="note">${{fmt(m.attente)}} en attente de résultat ce mois-ci.</small>`;
  z.innerHTML = html;
}}
champBud.addEventListener("input", () => {{ try {{ localStorage.setItem("budget-mois", champBud.value); }} catch (e) {{}} gardeFou(); conseilMises(); }});
try {{ champBud.value = localStorage.getItem("budget-mois") || ""; }} catch (e) {{}}

function conseilMises() {{
  setTimeout(gardeFou, 0);
  const cag = Math.max(0, parseFloat(String(champCag.value).replace(",", ".")) || 0);
  const res = document.getElementById("cag-res");
  document.querySelectorAll(".mise-c").forEach(x => x.remove());
  if (!cag) {{ res.innerHTML = "Indique ta cagnotte : l'expert te dira combien miser sur chaque ticket pour ne jamais tout perdre d'un coup."; return; }}
  const perte = perteSemaine(), stop = stopMois(), pause = stop || perte > cag * 0.25;
  const arrondi = x => Math.max(0.5, Math.round(x * 2) / 2);
  const jour = pause ? 0 : arrondi(cag * 0.05);
  res.innerHTML = stop ? `🛑 <b>Budget du mois épuisé</b> : mise conseillée 0 € jusqu'au mois prochain.` : pause
    ? `🛑 <b>Pause conseillée</b> : tu as perdu ${{fmt(perte)}} cette semaine, plus du quart de ta cagnotte. Ne rejoue pas pour te refaire : reviens dans quelques jours.`
    : `Aujourd'hui, ne sors pas plus de <b>${{fmt(jour)}}</b> (5 % de ta cagnotte), tous tickets confondus.` +
      (perte > 0 ? `<br><small>Cette semaine : −${{fmt(perte)}} sur tes paris notés.</small>` : perte < 0 ? `<br><small>Cette semaine : +${{fmt(-perte)}} sur tes paris notés 👏</small>` : "") +
      ` <button class="cag-go" type="button">Utiliser ${{fmt(jour)}}</button>`;
  const go = res.querySelector(".cag-go");
  if (go) go.addEventListener("click", () => {{ champ.value = jour; sauverMise(); repartir(); }});
  document.querySelectorAll("article.combo[data-style]").forEach(t => {{
    const part = Math.round((PART_TICKET[t.dataset.style] || 1) * (FACT_ROI[t.dataset.style] || 1) * 10) / 10;
    const d = document.createElement("p");
    d.className = "mise-c";
    d.innerHTML = pause ? "💰 Mise conseillée : <b>0 €</b> (pause)" : `💰 Mise conseillée : <b>${{fmt(arrondi(cag * part / 100))}}</b> <small>(${{String(part).replace(".", ",")}} % de ta cagnotte)</small>`;
    const calc = t.querySelector(".calc");
    if (calc) calc.before(d); else t.appendChild(d);
  }});
}}
champCag.addEventListener("input", () => {{ try {{ localStorage.setItem("cagnotte", champCag.value); }} catch (e) {{}} conseilMises(); }});
try {{ champCag.value = localStorage.getItem("cagnotte") || ""; }} catch (e) {{}}

// ---- mes vrais paris (gardés sur ce téléphone, réglés avec les résultats publiés par l'agent)
const RESULTATS = {json.dumps(infos.get("resultats") or {}, ensure_ascii=False)};
const lireMP = () => {{ try {{ return JSON.parse(localStorage.getItem("mes-paris") || "[]"); }} catch (e) {{ return []; }} }};
const ecrireMP = l => {{ try {{ localStorage.setItem("mes-paris", JSON.stringify(l)); }} catch (e) {{}} }};
function ouvrirJoue(btn) {{
  const carte = btn.closest("article"), f = carte.querySelector(".joue-f");
  const p = JSON.parse(carte.dataset.pari);
  const calc = carte.querySelector(".calc:not([hidden]) b");
  f.querySelector(".j-mise").value = calc ? calc.textContent.replace(/[^0-9,]/g, "").replace(",", ".") : "";
  f.querySelector(".jj-cote").value = p.cote;
  f.hidden = !f.hidden;
}}
function enregistrerJoue(btn) {{
  const carte = btn.closest("article"), f = carte.querySelector(".joue-f");
  const p = JSON.parse(carte.dataset.pari);
  const mise = parseFloat(f.querySelector(".j-mise").value), cote = parseFloat(f.querySelector(".jj-cote").value);
  if (!(mise > 0) || !(cote > 1)) {{ alert("Indique ta mise et la cote que tu as eue."); return; }}
  const l = lireMP();
  l.push({{ ...p, mise, cote, cote_expert: p.cote, uid: Date.now() + "-" + Math.random().toString(36).slice(2, 6), joueLe: new Date().toISOString() }});
  ecrireMP(l); f.hidden = true; marquerJoues(); afficherMP();
  toast("✅ Ajouté à « Mes paris »");
}}
function resultat(id) {{
  const d = typeof resDirect === "function" ? resDirect(id) : null;
  return RESULTATS[id] || (d && d.fini ? d : null);
}}
function statutMP(p) {{
  if (p.manuel) return p.manuel;
  if (p.type === "buts") {{
    const r = resultat(p.id);
    if (!r || !r.score) return "en attente";
    const [d, x] = r.score.split("-").map(Number), t = d + x, btts = d > 0 && x > 0;
    const ok = {{ plus15: t >= 2, moins15: t < 2, plus25: t >= 3, moins25: t < 3, plus35: t >= 4, moins35: t < 4, btts: btts, pas_btts: !btts }}[p.marche];
    return ok === undefined ? "en attente" : ok ? "gagné" : "perdu";
  }}
  if (p.type === "combine") {{
    const r = p.jambes.map(j => {{
      const x = resultat(j.id);
      if (!x) return null;
      if (j.marche) {{
        if (!x.score) return null;
        const [d, e] = x.score.split("-").map(Number), t = d + e, b = d > 0 && e > 0;
        return {{ plus25: t >= 3, moins25: t < 3, btts: b, pas_btts: !b }}[j.marche] ?? null;
      }}
      return x.res === j.court;
    }});
    if (r.includes(false)) return "perdu";
    return r.every(x => x === true) ? "gagné" : "en attente";
  }}
  const r = resultat(p.id);
  return r ? (r.res === p.court ? "gagné" : "perdu") : "en attente";
}}
function marquerJoues() {{
  const ids = new Set(lireMP().map(p => p.id));
  document.querySelectorAll("article[data-pari]").forEach(c => {{
    const b = c.querySelector(".btn-joue");
    if (b && ids.has(JSON.parse(c.dataset.pari).id)) {{ b.classList.add("fait"); b.textContent = "✅ Joué — rejouer ?"; }}
  }});
}}
function changerCote(uid) {{
  const l = lireMP(), p = l.find(x => x.uid === uid); if (!p) return;
  const v = parseFloat(String(prompt("Cote que tu as vraiment eue chez ton bookmaker :", p.cote) || "").replace(",", "."));
  if (v > 1) {{ if (!p.cote_expert) p.cote_expert = p.cote; p.cote = v; ecrireMP(l); afficherMP(); }}
}}
function regler(uid, v) {{ const l = lireMP(); const p = l.find(x => x.uid === uid); if (p) {{ p.manuel = v; ecrireMP(l); afficherMP(); }} }}
function suppr(uid) {{ if (confirm("Supprimer ce pari de ta liste ?")) {{ ecrireMP(lireMP().filter(x => x.uid !== uid)); afficherMP(); marquerJoues(); }} }}
function bilanToi() {{
  const z = document.getElementById("toi-bilan"); if (!z) return;
  const l = lireMP(); if (!l.length) {{ z.innerHTML = ""; return; }}
  let n = 0, g = 0, mises = 0, ben = 0;
  l.forEach(p => {{ const s = statutMP(p), m = +p.mise || 0;
    if (s === "gagné") {{ n++; g++; mises += m; ben += m * ((+p.cote || 1) - 1); }}
    else if (s === "perdu") {{ n++; mises += m; ben -= m; }} }});
  const cmp = l.filter(p => p.cote_expert && p.cote);
  const ecartCote = cmp.length ? cmp.reduce((s, p) => s + (p.cote / p.cote_expert - 1), 0) / cmp.length : null;
  const att = l.length - n, c = ben >= 0 ? "vert" : "rouge", f = x => (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(2).replace(".", ",") + " €";
  z.innerHTML = `<div class="toi"><div class="ex-t">✍️ Toi, avec tes vrais paris</div>
    <b class="g ${{c}}">${{n ? f(ben) : "—"}}</b> <span class="note">${{n}} réglé${{n > 1 ? "s" : ""}}, ${{g}} gagné${{g > 1 ? "s" : ""}}${{mises ? " · rendement " + (ben / mises * 100 >= 0 ? "+" : "") + (ben / mises * 100).toFixed(0) + " %" : ""}}${{att ? " · " + att + " en attente" : ""}}</span>${{ecartCote !== null ? `<small class="note">Tes vraies cotes : ${{ecartCote >= 0 ? "+" : "−"}}${{Math.abs(ecartCote * 100).toFixed(1).replace(".", ",")}} % par rapport à celles de l'expert (${{cmp.length}} paris)${{ecartCote < -0.02 ? " : ton bookmaker paie moins, compare avant de jouer." : "."}}</small>` : ""}}</div>`;
}}
function afficherMP() {{
  setTimeout(bilanToi, 0); setTimeout(gardeFou, 0);
  const l = lireMP(), z = document.getElementById("mes-paris");
  if (!l.length) return;
  let mises = 0, gains = 0, n = 0, g = 0, att = 0, engage = 0, lignes = "";
  l.slice().sort((a, b) => (b.joueLe || "").localeCompare(a.joueLe || "")).forEach(p => {{
    const st = statutMP(p), gain = st === "gagné" ? p.mise * (p.cote - 1) : st === "perdu" ? -p.mise : 0;
    engage += p.mise;
    if (st === "en attente") att++; else {{ n++; mises += p.mise; gains += gain; if (st === "gagné") g++; }}
    const cls = {{ "gagné": "ok", "perdu": "bad" }}[st] || "att";
    let live = "";
    if (st === "en attente" && typeof resDirect === "function") {{
      const ok1 = (id, court, marche) => {{
        const d = resDirect(id); if (!d) return null;
        if (marche) {{ const [x, y] = d.score.split("-").map(Number), t = x + y, b = x > 0 && y > 0;
          return {{ plus25: t >= 3, moins25: t < 3, plus15: t >= 2, moins15: t < 2, plus35: t >= 4, moins35: t < 4, btts: b, pas_btts: !b }}[marche]; }}
        return d.res === court;
      }};
      const legs = p.type === "combine" ? p.jambes : [{{ id: p.id, court: p.court, marche: p.marche }}];
      const etats = legs.map(j => ok1(j.id, j.court, j.marche)).filter(x => x !== null && x !== undefined);
      if (etats.length) {{
        const bons = etats.filter(Boolean).length;
        live = `<small class="mp-live ${{bons === etats.length ? "ok" : "bad"}}">● en direct : ${{bons}}/${{legs.length}} ${{bons === etats.length ? "ça passe" : "ça ne passe pas"}} pour l'instant</small>`;
      }}
    }}
    const esc = t => String(t).replace(/[&<>"]/g, c => ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }})[c]);
    lignes += `<tr><td>${{esc(p.pari)}}<small>${{esc(p.match)}} · cote ${{p.cote.toFixed(2)}} · ${{esc(p.bk || "")}}</small>${{live}}</td>
      <td class="r">${{fmt(p.mise)}}<small class="st ${{cls}}">${{st}}${{st !== "en attente" ? " " + (gain >= 0 ? "+" : "") + fmt(gain) : ""}}</small>
      <div class="mp-act"><button onclick="regler('${{p.uid}}','gagné')">✓</button><button onclick="regler('${{p.uid}}','perdu')">✗</button><button onclick="changerCote('${{p.uid}}')" title="Corriger la cote">✏️</button><button onclick="suppr('${{p.uid}}')">🗑</button></div></td></tr>`;
  }});
  const pa = document.getElementById("nb-attente"); pa.textContent = att; pa.hidden = !att;
  const roi = mises ? (gains >= 0 ? "+" : "") + (gains / mises * 100).toFixed(1).replace(".", ",") + " %" : "—";
  const c = gains >= 0 ? "vert" : "rouge";
  z.innerHTML = `<div class="bilan"><div><span>Paris réglés</span><b>${{n}}</b></div><div><span>Gagnés</span><b>${{g}}</b></div>
    <div><span>Bénéfice</span><b class="${{c}}">${{(gains >= 0 ? "+" : "") + fmt(gains)}}</b></div><div><span>Rendement</span><b class="${{c}}">${{roi}}</b></div></div>
    <p class="note">${{att}} en attente · misé au total ${{fmt(engage)}}. Réglés tout seuls avec les scores ; ✓ ✗ pour corriger à la main.</p>
    <table class="hist">${{lignes}}</table>`;
}}
marquerJoues(); afficherMP(); conseilMises();

// ---- onglets
function ouvrirOnglet(t, haut = true) {{
  document.querySelectorAll(".onglet").forEach(o => o.hidden = o.id !== "t-" + t);
  document.querySelectorAll(".barre-nav button").forEach(b => b.classList.toggle("on", b.dataset.t === t));
  document.querySelector("header").classList.toggle("reduit", t !== "jour");
  try {{ sessionStorage.setItem("onglet", t); }} catch (e) {{}}
  if (haut) window.scrollTo({{ top: 0 }});
}}
document.querySelectorAll(".barre-nav button").forEach(b => b.addEventListener("click", () => ouvrirOnglet(b.dataset.t)));
try {{ const t = sessionStorage.getItem("onglet"); if (t) ouvrirOnglet(t, false); }} catch (e) {{}}

// ---- filtres des matchs
let ligue = "", jourM = "{jours[0]["cle"]}";
try {{ const v = sessionStorage.getItem("jour-m"); if (v !== null) jourM = v; }} catch (e) {{}}
let vueM = "heure";
try {{ vueM = localStorage.getItem("vue-matchs") || "heure"; }} catch (e) {{}}
function choisirVue(v) {{
  vueM = v;
  document.getElementById("vue-heure").hidden = v !== "heure";
  document.getElementById("vue-champ").hidden = v !== "champ";
  document.querySelectorAll(".vues button").forEach(b => b.classList.toggle("on", b.dataset.v === v));
  try {{ localStorage.setItem("vue-matchs", v); }} catch (e) {{}}
  filtrer();
}}
function filtrer() {{
  const q = document.getElementById("cherche").value.trim().toLowerCase();
  let visibles = 0;
  if (vueM === "heure") {{
    document.querySelectorAll("#vue-heure .ch-m").forEach(c => {{
      const m = c.querySelector(".match");
      const ok = (!ligue || c.dataset.l === ligue) && (!jourM || m.dataset.jour === jourM) && (!q || c.textContent.toLowerCase().includes(q));
      c.hidden = !ok; m.hidden = !ok; if (ok) visibles++;
    }});
    // on masque les repères d'heure et de jour devenus vides
    document.querySelectorAll("#vue-heure .ch-h").forEach(h => {{
      let el = h.nextElementSibling, n = 0;
      while (el && !el.classList.contains("ch-h")) {{ if (!el.hidden) n++; el = el.nextElementSibling; }}
      h.hidden = n === 0;
    }});
    document.querySelectorAll("#vue-heure .ch-jour").forEach(j => j.hidden = !j.querySelector(".ch-m:not([hidden])"));
    document.getElementById("aucun").hidden = visibles > 0;
    return;
  }}
  document.querySelectorAll("#t-matchs details").forEach(d => {{
    const okL = !ligue || d.dataset.l === ligue;
    let n = 0;
    d.querySelectorAll(".match").forEach(m => {{
      const ok = okL && (!jourM || m.dataset.jour === jourM) && (!q || m.textContent.toLowerCase().includes(q));
      m.hidden = !ok; if (ok) n++;
    }});
    d.hidden = n === 0;
    if (q || ligue || jourM) d.open = n > 0;
    const cpt = d.querySelector(".cpt-n"); if (cpt) cpt.textContent = n + " match" + (n > 1 ? "s" : "");
    visibles += n;
  }});
  document.getElementById("aucun").hidden = visibles > 0;
}}
document.getElementById("cherche").addEventListener("input", filtrer);
function choisirJourM(v) {{
  jourM = v;
  document.querySelectorAll("#jours-m button").forEach(b => b.classList.toggle("on", b.dataset.jm === v));
  try {{ sessionStorage.setItem("jour-m", v); }} catch (e) {{}}
  filtrer();
}}
document.querySelectorAll("#jours-m button").forEach(b => b.addEventListener("click", () => choisirJourM(b.dataset.jm)));
document.querySelectorAll(".vues button").forEach(b => b.addEventListener("click", () => choisirVue(b.dataset.v)));
choisirJourM(jourM); choisirVue(vueM);
document.querySelectorAll("#chips button").forEach(b => b.addEventListener("click", () => {{
  ligue = b.dataset.l;
  document.querySelectorAll("#chips button").forEach(x => x.classList.toggle("on", x === b));
  filtrer();
}}));

// ---- compte à rebours avant chaque match
function rebours() {{
  const now = Date.now();
  document.querySelectorAll(".cd").forEach(el => {{
    const dt = (new Date(el.dataset.ko) - now) / 60000;
    let t = "", c = "";
    if (dt > 24 * 60) t = "dans " + Math.round(dt / 1440) + " j";
    else if (dt > 60) t = "dans " + Math.floor(dt / 60) + " h " + String(Math.round(dt % 60)).padStart(2, "0");
    else if (dt > 0) {{ t = "dans " + Math.ceil(dt) + " min"; c = "bientot"; }}
    else if (dt > -110) {{ t = "● en cours"; c = "live"; }}
    else {{ t = "terminé"; c = "fini"; }}
    el.textContent = t; el.className = "cd " + c;
  }});
}}
rebours(); setInterval(rebours, 30000);

// ---- ⚡ scores en direct (ESPN, lus par le téléphone toutes les 45 s)
const ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer";
var DIRECT = {{}};            // mid -> {{ h, a, etat, minute, fini }}
let directEnErreur = false;
const affichesParMid = () => {{
  const m = {{}};
  document.querySelectorAll(".affiche[data-mid]").forEach(el => (m[el.dataset.mid] = m[el.dataset.mid] || []).push(el));
  return m;
}};
function mesIds() {{
  const ids = new Set();
  lireMP().forEach(p => {{ if (statutMP(p) === "en attente") {{ ids.add(p.id); (p.jambes || []).forEach(j => ids.add(j.id)); }} }});
  return ids;
}}
function resDirect(mid) {{
  const d = DIRECT && DIRECT[mid];
  if (!d || d.etat === "pre") return null;
  return {{ res: d.h > d.a ? "1" : d.h < d.a ? "2" : "N", score: d.h + "-" + d.a, fini: d.fini }};
}}
async function majDirect() {{
  if (document.hidden) return;
  const parMid = affichesParMid(), now = Date.now(), aLire = {{}};
  Object.values(parMid).forEach(els => {{
    const el = els[0]; if (!el.dataset.espn) return;
    const ko = new Date(el.dataset.ko).getTime();
    if (now > ko - 15 * 60e3 && now < ko + 150 * 60e3) {{
      const [lig] = el.dataset.espn.split("|");
      const jour = new Date(ko).toISOString().slice(0, 10).replace(/-/g, "");
      aLire[lig + "|" + jour] = 1;
    }}
  }});
  const cles = Object.keys(aLire);
  if (!cles.length) {{ dessinerDirect(); return; }}
  const parEspn = {{}};
  await Promise.all(cles.map(async k => {{
    const [lig, jour] = k.split("|");
    try {{
      const r = await fetch(`${{ESPN}}/${{lig}}/scoreboard?dates=${{jour}}`, {{ cache: "no-store" }});
      const j = await r.json();
      (j.events || []).forEach(ev => parEspn[lig + "|" + ev.id] = ev);
      directEnErreur = false;
    }} catch (e) {{ directEnErreur = true; }}
  }}));
  const suivis = mesIds();
  Object.entries(parMid).forEach(([mid, els]) => {{
    const ev = parEspn[els[0].dataset.espn]; if (!ev) return;
    const c = ev.competitions[0], st = c.status.type;
    const h = +(c.competitors.find(x => x.homeAway === "home") || {{}}).score || 0;
    const a = +(c.competitors.find(x => x.homeAway === "away") || {{}}).score || 0;
    const avant = DIRECT[mid];
    const nouveau = {{ h, a, etat: st.state, fini: !!st.completed, minute: st.state === "in" ? (c.status.displayClock || st.shortDetail) : st.shortDetail }};
    // un but ? (on ne prévient pas au premier chargement)
    if (avant && avant.etat !== "pre" && h + a > avant.h + avant.a) {{
      const qui = h > avant.h ? els[0].dataset.dom : els[0].dataset.ext;
      const buteur = ((c.details || []).filter(d => d.scoringPlay).slice(-1)[0] || {{}});
      const nom = buteur.athletesInvolved && buteur.athletesInvolved[0] ? " · " + buteur.athletesInvolved[0].displayName : "";
      alerteBut(`⚽ BUT ${{qui}} !`, `${{els[0].dataset.dom}} ${{h}}-${{a}} ${{els[0].dataset.ext}} (${{nouveau.minute}})${{nom}}`, suivis.has(mid));
    }}
    if (avant && !avant.fini && nouveau.fini && suivis.has(mid)) alerteBut("🏁 Match terminé", `${{els[0].dataset.dom}} ${{h}}-${{a}} ${{els[0].dataset.ext}}`, true);
    DIRECT[mid] = nouveau;
    els.forEach(el => {{
      if (nouveau.etat === "pre") return;
      el.classList.add("en-direct"); el.classList.toggle("termine", nouveau.fini);
      el.querySelector(".ko-h").textContent = h + " - " + a;
      el.querySelector(".ko-j").textContent = nouveau.fini ? "Terminé" : nouveau.minute;
      const cd = el.querySelector(".cd"); cd.textContent = nouveau.fini ? "terminé" : "● en direct"; cd.className = "cd " + (nouveau.fini ? "fini" : "live");
    }});
  }});
  dessinerDirect(); afficherMP();
}}
function dessinerDirect() {{
  const z = document.getElementById("direct"), l = document.getElementById("direct-l");
  const parMid = affichesParMid(), suivis = mesIds();
  const enCours = Object.entries(DIRECT).filter(([mid, d]) => d.etat === "in" || (d.fini && suivis.has(mid)));
  enCours.sort((x, y) => (suivis.has(y[0]) - suivis.has(x[0])));
  if (!enCours.length) {{ z.hidden = true; return; }}
  z.hidden = false;
  l.innerHTML = enCours.slice(0, 8).map(([mid, d]) => {{
    const el = parMid[mid][0];
    return `<div class="dl${{suivis.has(mid) ? " moi" : ""}}"><span class="dl-e">${{el.dataset.dom}}</span>
      <b>${{d.h}} - ${{d.a}}</b><span class="dl-e r">${{el.dataset.ext}}</span>
      <small>${{d.fini ? "Terminé" : "● " + d.minute}}${{suivis.has(mid) ? " · ton pari" : ""}}</small></div>`;
  }}).join("") + (directEnErreur ? '<p class="note">Scores en direct momentanément indisponibles.</p>' : "");
}}
function alerteBut(titre, texte, important) {{
  toast(titre + " " + texte, 6000);
  let ok = false; try {{ ok = localStorage.getItem("alertes") === "1"; }} catch (e) {{}}
  let tous = false; try {{ tous = localStorage.getItem("alertes-tous") === "1"; }} catch (e) {{}}
  if (!ok || !(important || tous) || !("Notification" in window) || Notification.permission !== "granted") return;
  navigator.serviceWorker.getRegistration().then(r => r && r.showNotification(titre, {{ body: texte, icon: "icon-192.png", tag: titre + texte }}));
}}
async function activerAlertes() {{
  if (!("Notification" in window)) {{ toast("Installe d'abord l'appli sur l'écran d'accueil pour les alertes."); return; }}
  const p = await Notification.requestPermission();
  if (p === "granted") {{
    try {{ localStorage.setItem("alertes", "1"); }} catch (e) {{}}
    document.getElementById("btn-alertes").textContent = "🔔 Alertes activées";
    toast("🔔 Tu seras prévenu à chaque but sur tes paris.");
  }} else toast("Alertes refusées : tu peux les autoriser dans Réglages > Prono Malin.");
}}
try {{ if (localStorage.getItem("alertes") === "1") document.getElementById("btn-alertes").textContent = "🔔 Alertes activées"; }} catch (e) {{}}
// ---- 📋 compos officielles (ESPN, lues par le téléphone dès leur sortie, ~1 h avant le match)
const COMPOS = {{}}, ESSAI_COMPO = {{}};
function idsSuivisCompos() {{
  const ids = mesIds();
  lireT().forEach(x => ids.add(x.id));
  document.querySelectorAll("article.combo[data-pari]").forEach(c => {{
    try {{ (JSON.parse(c.dataset.pari).jambes || []).forEach(j => ids.add(j.id)); }} catch (e) {{}}
  }});
  return ids;
}}
const nomsXI = r => (r.roster || []).filter(x => x.starter).map(x => x.athlete.displayName);
async function lireCompos(el) {{
  const mid = el.dataset.mid, [lig, id] = el.dataset.espn.split("|");
  ESSAI_COMPO[mid] = Date.now();
  try {{
    const s = await (await fetch(`${{ESPN}}/${{lig}}/summary?event=${{id}}`, {{ cache: "no-store" }})).json();
    const ro = (s.rosters || []).filter(r => nomsXI(r).length >= 11);
    if (ro.length < 2) return;                  // pas encore publiées : on réessaie dans 5 min
    const res = {{}};
    for (const r of ro) {{
      const xi = nomsXI(r), tous = new Set((r.roster || []).map(x => x.athlete.displayName)), tid = r.team && r.team.id;
      const l5 = (s.lastFiveGames || []).find(g => g.team && g.team.id === tid);
      const prev = ((l5 && l5.events) || []).filter(e => e.id !== id && new Date(e.gameDate) < new Date(el.dataset.ko))
        .sort((a, b) => new Date(b.gameDate) - new Date(a.gameDate))[0];
      let chg = null, banc = [], absents = [];
      if (prev) {{
        try {{
          const p = await (await fetch(`${{ESPN}}/all/summary?event=${{prev.id}}`)).json();
          const pr = (p.rosters || []).find(x => x.team && x.team.id === tid);
          const pxi = pr ? nomsXI(pr) : [];
          if (pxi.length >= 11) {{
            const sortis = pxi.filter(n => !xi.includes(n));
            chg = sortis.length; banc = sortis.filter(n => tous.has(n)); absents = sortis.filter(n => !tous.has(n));
          }}
        }} catch (e) {{}}
      }}
      res[r.homeAway] = {{ formation: r.formation, chg, banc, absents, contre: prev && prev.leagueAbbreviation }};
    }}
    COMPOS[mid] = res;
    dessinerCompos(mid);
    const alerte = ["home", "away"].map(k => res[k] && ((res[k].chg || 0) >= 5 || res[k].absents.length >= 2)
      ? `${{k === "home" ? el.dataset.dom : el.dataset.ext}} : ${{res[k].chg}} changements` : "").filter(Boolean);
    if (alerte.length && idsSuivisCompos().has(mid)) alerteBut("📋 Compos sorties — rotation", `${{el.dataset.dom}} – ${{el.dataset.ext}} · ${{alerte.join(" · ")}}`, true);
  }} catch (e) {{}}
}}
function dessinerCompos(mid) {{
  const res = COMPOS[mid]; if (!res) return;
  document.querySelectorAll(`.affiche[data-mid="${{mid}}"]`).forEach(el => {{
    let z = el.parentNode.querySelector(".compo-l");
    if (!z) {{ z = document.createElement("div"); z.className = "compo-l"; el.insertAdjacentElement("afterend", z); }}
    z.innerHTML = "<b>📋 Compos officielles</b>" + ["home", "away"].map(k => {{
      const c = res[k]; if (!c) return "";
      const nom = k === "home" ? el.dataset.dom : el.dataset.ext;
      const rot = c.chg === null ? "" : c.chg >= 5 ? ` · <span class="rouge">⚠️ ${{c.chg}} changements : grosse rotation</span>` : ` · ${{c.chg}} changement${{c.chg > 1 ? "s" : ""}} vs le dernier match`;
      return `<div>${{nom}} (${{c.formation || "?"}})${{rot}}` +
        (c.absents.length ? `<br><small>Absents du groupe : ${{c.absents.join(", ")}}</small>` : "") +
        (c.banc.length ? `<br><small>Sur le banc : ${{c.banc.join(", ")}}</small>` : "") + "</div>";
    }}).join("");
  }});
}}
function majCompos() {{
  if (document.hidden) return;
  const now = Date.now(), suivis = idsSuivisCompos();
  Object.entries(affichesParMid()).forEach(([mid, els]) => {{
    const el = els[0]; if (!el.dataset.espn || !suivis.has(mid)) return;
    if (COMPOS[mid]) {{ dessinerCompos(mid); return; }}
    const ko = new Date(el.dataset.ko).getTime();
    if (now > ko - 80 * 60e3 && now < ko + 20 * 60e3 && now - (ESSAI_COMPO[mid] || 0) > 5 * 60e3) lireCompos(el);
  }});
}}
setTimeout(majCompos, 1500); setInterval(majCompos, 60000);
majDirect(); setInterval(majDirect, 45000);
document.addEventListener("visibilitychange", () => {{ if (!document.hidden) majDirect(); }});

// ---- ✏️ Mon ticket : tu composes, l'expert vérifie
const MATCHS = {donnees_json};
const LIB_BUTS = {{ plus25: "Plus de 2,5 buts", moins25: "Moins de 2,5 buts", btts: "Les 2 équipes marquent", pas_btts: "Les 2 ne marquent pas" }};
const lireT = () => {{ try {{ return JSON.parse(localStorage.getItem("mon-ticket") || "[]"); }} catch (e) {{ return []; }} }};
const ecrireT = l => {{ try {{ localStorage.setItem("mon-ticket", JSON.stringify(l)); }} catch (e) {{}} }};
function selection(s) {{
  const m = MATCHS[s.id]; if (!m) return null;
  if (["1", "N", "2"].includes(s.choix)) {{
    const i = m.issues[s.choix];
    return {{ lib: i.lib, p: i.p, cote: s.cote || i.c, coteMarche: i.c, bk: i.bk, buts: false }};
  }}
  if (!m.buts) return null;
  const b = m.buts;
  const p = {{ plus25: b.plus25, moins25: 1 - b.plus25, btts: b.btts, pas_btts: 1 - b.btts }}[s.choix];
  return {{ lib: LIB_BUTS[s.choix], p, cote: s.cote || null, coteJuste: 1 / p, buts: true }};
}}
function ajouterAuTicket(id, choix) {{
  let l = lireT();
  const deja = l.findIndex(x => x.id === id && x.choix === choix);
  if (deja >= 0) {{ l.splice(deja, 1); toast("Retiré de ton ticket"); }}
  else {{
    if (l.some(x => x.id === id)) toast("⚠️ Tu as déjà un pari sur ce match : vérifie que les deux vont ensemble.", 3500);
    l.push({{ id, choix }}); toast("✅ Ajouté à « Mon ticket » (" + l.length + ")");
  }}
  ecrireT(l); dessinerTicket();
}}
function verdictSel(v) {{
  if (v.cote == null) return {{ cls: "att", txt: `Cote juste ${{v.coteJuste.toFixed(2)}} : joue-le à ${{(v.coteJuste * 1.05).toFixed(2)}} ou plus` }};
  const edge = v.p * v.cote - 1;
  if (edge >= 0.03) return {{ cls: "ok", txt: `✅ Bonne valeur (${{edge >= 0 ? "+" : ""}}${{(edge * 100).toFixed(1).replace(".", ",")}} %)`, edge }};
  if (edge >= -0.065) return {{ cls: "moy", txt: `👌 Cote correcte (${{(edge * 100).toFixed(1).replace(".", ",")}} %)`, edge }};
  return {{ cls: "bad", txt: `⚠️ Trop cher (${{(edge * 100).toFixed(1).replace(".", ",")}} %) : la vraie cote serait ${{(1 / v.p).toFixed(2)}}`, edge }};
}}
function dessinerTicket() {{
  const z = document.getElementById("mt"), l = lireT();
  const pt = document.getElementById("nb-ticket"); pt.textContent = l.length; pt.hidden = !l.length;
  document.querySelectorAll("[data-ajout]").forEach(b => {{ const [id, c] = b.dataset.ajout.split("|"); b.classList.toggle("pris", l.some(x => x.id === id && x.choix === c)); }});
  if (!l.length) {{
    z.innerHTML = `<div class="rien"><div class="sifflet">✏️</div><b>Ton ticket est vide.</b>
      <p>Va dans <b>📅 Matchs</b> et touche <b>1, N, 2</b> ou un pari de buts sous chaque match pour l'ajouter. L'expert vérifiera chaque choix.</p>
      <button class="btn-plein" onclick="ouvrirOnglet('matchs')">📅 Choisir des matchs</button></div>`;
    return;
  }}
  let chance = 1, cote = 1, coteConnue = true, juste = 1, lignes = "", alertes = [], tousEdge = [];
  const AV = avisT(), ICO = {{ ok: "✅", prudence: "⚠️", eviter: "❌" }};
  const vus = {{}};
  l.forEach((s, k) => {{
    const m = MATCHS[s.id], v = selection(s);
    if (!m || !v) {{ lignes += `<div class="mt-l"><b>Match plus disponible</b><button onclick="retirerT(${{k}})">✕</button></div>`; return; }}
    vus[s.id] = (vus[s.id] || 0) + 1;
    chance *= v.p; juste *= 1 / v.p;
    if (v.cote) cote *= v.cote; else coteConnue = false;
    const vd = verdictSel(v); if (vd.edge !== undefined) tousEdge.push(vd.edge);
    if (vd.cls === "bad") alertes.push(`« ${{v.lib}} » (${{m.dom}} – ${{m.ext}}) est trop cher : retire-le ou cherche une meilleure cote.`);
    if (v.p < 0.25) alertes.push(`« ${{v.lib}} » n'a que ${{Math.round(v.p * 100)}} % de chances : c'est lui qui risque de faire tomber le ticket.`);
    const d = new Date(m.ko);
    lignes += `<div class="mt-l">
      <div class="mt-h"><b>${{v.buts ? "⚽" : "🎯"}} ${{v.lib}}</b><button onclick="retirerT(${{k}})" aria-label="Retirer">✕</button></div>
      <small>${{m.dom}} – ${{m.ext}} · ${{m.champ}} · ${{d.toLocaleDateString("fr-FR", {{ weekday: "short", day: "numeric" }})}} ${{d.toLocaleTimeString("fr-FR", {{ hour: "2-digit", minute: "2-digit" }})}}</small>
      <div class="mt-g"><span>Chance <b>${{Math.round(v.p * 100)}} %</b></span>
        <label>Ta cote <input type="number" inputmode="decimal" step="0.01" min="1" value="${{s.cote || (v.buts ? "" : v.coteMarche)}}" placeholder="${{v.buts ? (v.coteJuste * 1.05).toFixed(2) + "+" : ""}}" onchange="coteT(${{k}}, this.value)"></label></div>
      ${{v.buts ? "" : `<small>Meilleure cote : ${{v.coteMarche.toFixed(2)}} chez ${{v.bk}}</small>`}}
      <div class="mt-v ${{vd.cls}}">${{vd.txt}}</div>
      ${{(() => {{ const a = AV && (AV.selections || []).find(x => +x.n === k + 1);
        return a ? `<div class="mt-exp ${{a.avis}}">🤖 ${{ICO[a.avis] || "⚠️"}} ${{a.texte}}</div>` : (m.avis ? `<small class="mt-ia">🤖 ${{m.avis}}</small>` : ""); }})()}}
    </div>`;
  }});
  Object.entries(vus).forEach(([id, n]) => {{ if (n > 1) alertes.push(`Deux paris sur ${{MATCHS[id].dom}} – ${{MATCHS[id].ext}} : beaucoup de bookmakers refusent de les combiner.`); }});
  if (l.length > 4) alertes.push(`${{l.length}} matchs : la marge du bookmaker se multiplie à chaque match ajouté. 2 à 4 matchs, c'est plus sain.`);
  // meilleur bookmaker unique pour les paris 1-N-2
  let bkTxt = "";
  const seulement1n2 = l.every(s => ["1", "N", "2"].includes(s.choix));
  if (seulement1n2) {{
    const noms = new Set(); l.forEach(s => Object.keys((MATCHS[s.id] || {{}}).bks || {{}}).forEach(n => noms.add(n)));
    const offres = [...noms].map(n => [n, l.reduce((c, s) => c * (((MATCHS[s.id] || {{}}).bks || {{}})[n] || {{}})[s.choix] || NaN, 1)]).filter(x => x[1] > 1).sort((a, b) => b[1] - a[1]);
    if (offres.length) bkTxt = `<p class="note">🏆 Meilleur bookmaker pour tout le ticket : <b>${{offres[0][0]}} à ${{offres[0][1].toFixed(2)}}</b>${{offres[1] ? ` · puis ${{offres[1][0]}} à ${{offres[1][1].toFixed(2)}}` : ""}}.</p>`;
  }}
  const edgeT = coteConnue ? chance * cote - 1 : null;
  let verdict;
  if (chance < 0.05) verdict = ["bad", "🎰 Loterie", `Seulement ${{(chance * 100).toFixed(1).replace(".", ",")}} % de chances : à peine 1 fois sur ${{Math.round(1 / chance)}}. Mise très petit, ou retire un match.`];
  else if (edgeT === null) verdict = ["moy", "🔍 À vérifier", `Entre les cotes de ton bookmaker pour les paris de buts : le ticket vaut le coup si sa cote totale atteint <b>${{(juste * 1.05).toFixed(2)}}</b>.`];
  else if (edgeT >= 0.05) verdict = ["ok", "✅ Très bon ticket", "Les cotes paient plus que le vrai risque. L'expert valide."];
  else if (edgeT >= 0) verdict = ["ok", "👍 Bon ticket", "Prix juste, légèrement en ta faveur."];
  else if (edgeT >= -0.10) verdict = ["moy", "😐 Ticket moyen", "Le bookmaker garde sa marge habituelle : jouable pour le plaisir, pas rentable sur la durée."];
  else verdict = ["bad", "❌ À éviter", "Trop cher par rapport au vrai risque : sur la durée, ce genre de ticket fait perdre."];
  z.innerHTML = `
    <section class="mt-res ${{verdict[0]}}">
      <div class="mt-t">${{verdict[1]}}</div><p>${{verdict[2]}}</p>
      <div class="chance"><div class="chance-b"><span style="width:${{Math.max(3, Math.round(chance * 100))}}%"></span></div>
        <b>${{Math.round(chance * 100)}} %</b><small>de chances que ça passe · 1 fois sur ${{Math.max(1, Math.round(1 / chance))}}</small></div>
      <div class="grille"><div><span>Matchs</span><b>${{l.length}}</b></div>
        <div><span>Cote totale</span><b>${{coteConnue ? cote.toFixed(2) : "?"}}</b></div>
        <div><span>Cote juste</span><b>${{juste.toFixed(2)}}</b></div></div>
      ${{alertes.length ? `<ul class="mt-al">${{alertes.map(a => `<li>${{a}}</li>`).join("")}}</ul>` : ""}}
      ${{bkTxt}}
    </section>
    ${{AV && AV.global ? `<section class="mt-expg ${{AV.global.avis}}"><div class="mt-t">🤖 ${{ICO[AV.global.avis] || "⚠️"}} L'avis de l'expert</div>
      <p>${{AV.global.texte}}</p>${{AV.global.changer ? `<p><b>Ce qu'il changerait :</b> ${{AV.global.changer}}</p>` : ""}}
      <small>Actu lue le ${{new Date(AV.quand).toLocaleString("fr-FR", {{ day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }})}}</small></section>` : ""}}
    ${{lignes}}
    <section class="mt-cle" id="mt-cle" hidden>
      <b>🔑 Une seule fois : ta clé Anthropic</b>
      <p>Pour que l'expert réponde ici, colle ta clé (elle commence par <code>sk-ant-</code>). Elle reste <b>uniquement sur ce téléphone</b> : elle n'est jamais publiée sur le site ni sur GitHub.
      Crée-la sur <b>console.anthropic.com</b> → Clés API. Conseil : fixe une limite de dépense mensuelle sur ton compte.</p>
      <input id="mt-cle-in" type="password" placeholder="sk-ant-…" autocomplete="off">
      <button class="btn-plein" onclick="enregistrerCle()">Enregistrer et demander l'avis</button>
    </section>
    <div class="mt-act">
      <button class="btn-plein" onclick="expertIA()" ${{expertEnCours ? "disabled" : ""}}>${{expertEnCours ? "⏳ L'expert lit l'actu… (30 s à 1 min)" : AV ? "🔄 Redemander l'avis de l'expert" : "🤖 Demander l'avis de l'expert sur l'actu"}}</button>
      <button onclick="copierT()">📋 Copier le ticket</button>
      <button onclick="jouerT(${{coteConnue ? cote.toFixed(2) : (juste * 1.05).toFixed(2)}})">✍️ J'ai joué ce ticket</button>
      <button onclick="if (confirm('Vider ton ticket ?')) {{ ecrireT([]); dessinerTicket(); }}">🗑 Vider</button>
    </div>
    <p class="note">L'expert lit l'actu (blessés, compos, forme, pronostiqueurs) seulement quand tu le demandes : environ quelques centimes par avis.
      ${{cleIA() ? `<a href="#" onclick="oublierCle(); return false">Supprimer ma clé de ce téléphone</a> · ` : ""}}<a href="#" onclick="expertDansClaude(); return false">Ouvrir plutôt dans Claude</a></p>`;
}}
function retirerT(k) {{ const l = lireT(); l.splice(k, 1); ecrireT(l); dessinerTicket(); }}
function coteT(k, v) {{ const l = lireT(); const c = parseFloat(String(v).replace(",", ".")); l[k].cote = c > 1 ? c : undefined; ecrireT(l); dessinerTicket(); }}
function texteTicket() {{
  return lireT().map((s, k) => {{
    const m = MATCHS[s.id], v = selection(s); if (!m || !v) return "";
    const d = new Date(m.ko).toLocaleString("fr-FR", {{ weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }});
    return `${{k + 1}}. ${{m.dom}} – ${{m.ext}} (${{m.champ}}, ${{d}}) : ${{v.lib}}${{v.cote ? " à " + v.cote.toFixed(2) : ""}}`;
  }}).filter(Boolean).join("\\n");
}}
// ---- 🤖 l'expert lit l'actu, directement dans l'appli (clé gardée sur ce téléphone uniquement)
const cleIA = () => {{ try {{ return localStorage.getItem("cle-ia") || ""; }} catch (e) {{ return ""; }} }};
const sigT = () => JSON.stringify(lireT().map(s => [s.id, s.choix]));
const avisT = () => {{ try {{ const a = JSON.parse(localStorage.getItem("avis-ticket") || "null"); return a && a.sig === sigT() ? a : null; }} catch (e) {{ return null; }} }};
let expertEnCours = false;
function expertIA() {{
  if (!cleIA()) {{ document.getElementById("mt-cle").hidden = false; document.getElementById("mt-cle").scrollIntoView({{ behavior: "smooth", block: "center" }}); return; }}
  lancerExpert();
}}
function enregistrerCle() {{
  const v = document.getElementById("mt-cle-in").value.trim();
  if (!v.startsWith("sk-ant-")) {{ toast("Cette clé ne ressemble pas à une clé Anthropic (sk-ant-…)", 3500); return; }}
  try {{ localStorage.setItem("cle-ia", v); }} catch (e) {{}}
  document.getElementById("mt-cle").hidden = true; toast("🔑 Clé enregistrée sur ce téléphone"); lancerExpert();
}}
function oublierCle() {{ try {{ localStorage.removeItem("cle-ia"); }} catch (e) {{}} toast("Clé supprimée de ce téléphone"); dessinerTicket(); }}
async function lancerExpert() {{
  if (expertEnCours || !lireT().length) return;
  expertEnCours = true; dessinerTicket();
  const sig = sigT();
  const consigne = "Tu es un pronostiqueur football expérimenté et prudent. Voici le ticket combiné que je veux jouer :\\n" + texteTicket() +
    "\\n\\nCherche sur le web les infos les plus récentes pour chaque match (compositions probables, blessés et suspendus, forme, enjeu, déclarations des coachs, avis des pronostiqueurs)." +
    "\\nRéponds UNIQUEMENT avec ce JSON, en français, phrases courtes :" +
    '\\n{{"selections":[{{"n":1,"avis":"ok|prudence|eviter","texte":"2 phrases"}}],"global":{{"avis":"ok|prudence|eviter","texte":"2 phrases","changer":"ce que tu changerais, ou vide"}}}}';
  try {{
    const r = await fetch("https://api.anthropic.com/v1/messages", {{
      method: "POST",
      headers: {{ "x-api-key": cleIA(), "anthropic-version": "2023-06-01", "content-type": "application/json",
                 "anthropic-dangerous-direct-browser-access": "true" }},
      body: JSON.stringify({{ model: "claude-sonnet-5-5", max_tokens: 3000,
        tools: [{{ type: "web_search_20250305", name: "web_search", max_uses: 6 }}],
        messages: [{{ role: "user", content: consigne }}] }})
    }});
    const j = await r.json();
    if (!r.ok) throw new Error((j.error && j.error.message) || ("erreur " + r.status));
    const t = (j.content || []).filter(x => x.type === "text").map(x => x.text).join("");
    const avis = JSON.parse(t.slice(t.indexOf("{{"), t.lastIndexOf("}}") + 1));
    try {{ localStorage.setItem("avis-ticket", JSON.stringify({{ sig, ...avis, quand: new Date().toISOString() }})); }} catch (e) {{}}
    toast("🤖 L'expert a rendu son avis");
  }} catch (e) {{
    const msg = String(e.message || e);
    if (/api.key|authentication|invalid x-api-key/i.test(msg)) {{ try {{ localStorage.removeItem("cle-ia"); }} catch (_) {{}} toast("🔑 Clé refusée : colle une nouvelle clé.", 4000); }}
    else if (/credit|billing/i.test(msg)) toast("💳 Plus de crédit sur ton compte Anthropic.", 4000);
    else toast("😕 L'expert n'a pas pu répondre : " + msg.slice(0, 90), 5000);
  }}
  expertEnCours = false; dessinerTicket();
}}
function expertDansClaude() {{
  const q = "Tu es un pronostiqueur football expérimenté et prudent. Voici le ticket combiné que je veux jouer :\\n" + texteTicket() +
    "\\n\\nCherche sur le web les infos les plus récentes pour chaque match et dis-moi pour chacun si mon choix tient la route (✅ / ⚠️ / ❌), puis un verdict global. Réponds en français, simplement.";
  window.open("https://claude.ai/new?q=" + encodeURIComponent(q), "_blank");
}}
function copierT() {{
  const t = "🎟️ Mon ticket Prono Malin\\n" + texteTicket();
  (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(() => toast("📋 Ticket copié"), () => prompt("Copie ton ticket :", t));
}}
function jouerT(coteDefaut) {{
  const l = lireT(); if (!l.length) return;
  const mise = parseFloat(String(prompt("Combien as-tu misé (€) ?", "") || "").replace(",", "."));
  if (!(mise > 0)) return;
  const cote = parseFloat(String(prompt("Cote totale obtenue chez ton bookmaker ?", coteDefaut) || "").replace(",", "."));
  if (!(cote > 1)) return;
  const premiers = l.map(s => MATCHS[s.id]).filter(Boolean);
  const mp = lireMP();
  mp.push({{ type: "combine", id: "mon-ticket-" + Date.now(), date: premiers[0] ? premiers[0].ko : "", pari: "Mon ticket · " + l.length + " matchs",
    match: premiers.map(m => m.dom + " – " + m.ext).join(" + "), cote, mise, bk: "ton bookmaker",
    jambes: l.map(s => ({{ id: s.id, pari: (selection(s) || {{}}).lib, ...(["1", "N", "2"].includes(s.choix) ? {{ court: s.choix }} : {{ marche: s.choix }}) }})),
    uid: Date.now() + "-t", joueLe: new Date().toISOString() }});
  ecrireMP(mp); afficherMP(); toast("✅ Ticket ajouté à « Mes paris »");
}}
document.addEventListener("click", ev => {{
  const b = ev.target.closest("[data-ajout]"); if (!b) return;
  const [id, c] = b.dataset.ajout.split("|"); ajouterAuTicket(id, c);
}});
dessinerTicket();

// ---- 🔒 code d'accès (gardé sur ce téléphone, sous forme d'empreinte)
async function empreinte(code) {{
  try {{
    const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("prono-malin:" + code));
    return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, "0")).join("");
  }} catch (e) {{ let h = 0; for (const c of "prono-malin:" + code) h = (h * 31 + c.charCodeAt(0)) | 0; return "f" + h; }}
}}
const VR = {{ mode: "entrer", saisie: "", premier: "", essais: 0, bloqueJusqu: 0 }};
function vrDessiner() {{
  document.querySelectorAll("#vr-pts i").forEach((p, i) => p.classList.toggle("on", i < VR.saisie.length));
  const t = {{ entrer: "Entre ton code", creer: "Choisis ton code", confirmer: "Confirme ton code" }}[VR.mode];
  document.getElementById("vr-t").textContent = t;
  document.getElementById("vr-plus").style.visibility = VR.mode === "entrer" ? "hidden" : "visible";
  document.getElementById("vr-reste").style.display = VR.mode === "entrer" ? "" : "none";
  document.getElementById("vr-oubli").style.display = VR.mode === "entrer" ? "" : "none";
}}
function vrMessage(txt, erreur) {{
  const el = document.getElementById("vr-s"); el.textContent = txt; el.classList.toggle("err", !!erreur);
  if (erreur) {{ const b = document.getElementById("vr-pts"); b.classList.remove("secoue"); void b.offsetWidth; b.classList.add("secoue"); }}
}}
function vrOuvrir(mode) {{
  VR.mode = mode; VR.saisie = ""; VR.premier = "";
  document.getElementById("verrou").hidden = false;
  vrMessage(mode === "entrer" ? "Prono Malin est verrouillé" : "4 chiffres, rien que pour toi. Il reste sur ce téléphone.");
  vrDessiner();
}}
function vrFermer() {{
  document.getElementById("verrou").hidden = true;
  document.documentElement.classList.remove("verrouille");
}}
async function vrTouche(k) {{
  if (k === "del") {{ VR.saisie = VR.saisie.slice(0, -1); return vrDessiner(); }}
  if (k === "plus") {{ try {{ localStorage.setItem("pin-plus-tard", "1"); }} catch (e) {{}} return vrFermer(); }}
  if (Date.now() < VR.bloqueJusqu) return vrMessage("Trop d'essais : attends quelques secondes.", true);
  if (VR.saisie.length >= 4) return;
  VR.saisie += k; vrDessiner();
  if (VR.saisie.length < 4) return;
  const code = VR.saisie;
  setTimeout(async () => {{
    if (VR.mode === "entrer") {{
      if (await empreinte(code) === localStorage.getItem("pin")) {{
        try {{
          sessionStorage.setItem("pin-ok", "1");
          if (document.getElementById("vr-rc").checked) localStorage.setItem("pin-ok-jusqu", Date.now() + 30 * 864e5);
        }} catch (e) {{}}
        VR.essais = 0; vrFermer();
      }} else {{
        VR.essais++; VR.saisie = ""; vrDessiner();
        if (VR.essais >= 5) {{ VR.bloqueJusqu = Date.now() + 30e3; VR.essais = 0; vrMessage("Code faux 5 fois : patiente 30 secondes.", true); }}
        else vrMessage("Code incorrect", true);
      }}
    }} else if (VR.mode === "creer") {{
      VR.premier = code; VR.saisie = ""; VR.mode = "confirmer"; vrMessage("Tape-le une deuxième fois."); vrDessiner();
    }} else {{
      if (code === VR.premier) {{
        try {{ localStorage.setItem("pin", await empreinte(code)); sessionStorage.setItem("pin-ok", "1"); localStorage.removeItem("pin-ok-jusqu"); }} catch (e) {{}}
        vrFermer(); majLienCode(); toast("🔒 Code enregistré : il sera demandé à l'ouverture de l'appli.", 3500);
      }} else {{ VR.mode = "creer"; VR.saisie = ""; VR.premier = ""; vrMessage("Les deux codes ne correspondent pas. Recommence.", true); vrDessiner(); }}
    }}
  }}, 120);
}}
document.querySelectorAll(".vr-pad button").forEach(b => b.addEventListener("click", () => vrTouche(b.dataset.k)));
document.getElementById("vr-oubli").addEventListener("click", () => {{
  if (!confirm("Code oublié : pour protéger tes données, on efface tout ce que l'appli garde sur ce téléphone (mes paris, mon ticket, réglages, clé de l'expert). Continuer ?")) return;
  try {{ localStorage.clear(); sessionStorage.clear(); }} catch (e) {{}}
  location.reload();
}});
function majLienCode() {{
  let a = false; try {{ a = !!localStorage.getItem("pin"); }} catch (e) {{}}
  document.getElementById("lien-code").textContent = a ? "activé · changer ou retirer" : "désactivé · créer un code";
}}
async function reglerCode() {{
  let a = false; try {{ a = !!localStorage.getItem("pin"); }} catch (e) {{}}
  if (!a) return vrOuvrir("creer");
  if (confirm("Retirer le code d'accès ? (Annuler pour le changer)")) {{
    try {{ localStorage.removeItem("pin"); localStorage.removeItem("pin-ok-jusqu"); }} catch (e) {{}}
    majLienCode(); toast("🔓 Code retiré");
  }} else vrOuvrir("creer");
}}
(function () {{
  let pin = null, plusTard = null;
  try {{ pin = localStorage.getItem("pin"); plusTard = localStorage.getItem("pin-plus-tard"); }} catch (e) {{}}
  if (document.documentElement.classList.contains("verrouille")) vrOuvrir("entrer");
  else if (!pin && !plusTard) vrOuvrir("creer");   // première ouverture : on propose de créer son code
  majLienCode();
}})();

// ---- petit message
function toast(txt, duree = 2200) {{
  const t = document.getElementById("toast"); t.textContent = txt; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => t.hidden = true, duree);
}}

function fermer() {{
  document.getElementById("installer").style.display = "none";
  try {{ localStorage.setItem("installer-vu", "1"); }} catch (e) {{}}
}}
document.addEventListener("visibilitychange", () => {{
  // l'appli revient au premier plan après plus d'une heure : on recharge les pronos
  if (document.visibilityState === "visible" && Date.now() - performance.timeOrigin > 3600e3) location.reload();
}});
</script>
</body>
</html>"""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(html, encoding="utf-8")
    try:   # la page vitrine du projet (à montrer à un client ou un employeur)
        import vitrine
        vitrine.generer(chemin.parent / "projet.html", infos, len(analyses),
                        len({m.get("sport_key") for m in analyses}), infos.get("auteur", ""))
    except Exception as ex:
        print(f"  ! page vitrine : {ex}")
    # fichiers de l'appli (icônes, manifeste, mode hors ligne)
    app = Path(__file__).parent / "app"
    for f in app.glob("*"):
        shutil.copy(f, chemin.parent / f.name)
