"""Page vitrine du projet (projet.html) : présenter Prono Malin à un client ou un employeur.

Elle est régénérée à chaque passage, avec les vrais chiffres du carnet. On n'y met rien de privé :
ni clé, ni code PIN, ni paris réels du joueur.
"""
from html import escape as e


def generer(chemin, infos, nb_matchs, nb_championnats, auteur=""):
    ex = infos.get("expert") or {}
    tot = ex.get("total") or {}
    n = tot.get("n") or 0
    roi = tot.get("roi") or 0
    bk = len(infos.get("bookmakers") or {}) or 10
    clv = ex.get("clv") or {}
    chiffres = [
        (f"{n:,}".replace(",", " "), "pronostics suivis et réglés automatiquement"),
        (str(nb_championnats), "championnats analysés chaque jour"),
        (str(bk), "bookmakers comparés sur chaque match"),
        (f"{nb_matchs}", "matchs analysés lors du dernier passage"),
    ]
    blocs = "".join(f'<div class="ch"><b>{e(a)}</b><span>{e(b)}</span></div>' for a, b in chiffres)
    html = f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Prono Malin · le projet</title>
<meta name="description" content="Un agent IA qui analyse chaque jour les matchs de football, apprend de ses erreurs et mesure honnêtement ses résultats.">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&display=swap" rel="stylesheet">
<style>
:root {{ --bg:#0b1310; --carte:#13201b; --txt:#eaf3ee; --muted:#9db3a8; --vert:#3ddc84; --or:#f5b942; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--txt); font:400 16px/1.6 Inter,system-ui,sans-serif; }}
main {{ max-width:860px; margin:0 auto; padding:32px 16px 64px; }}
h1 {{ font-size:clamp(30px,6vw,46px); line-height:1.1; margin:8px 0 12px; font-weight:800; }}
h2 {{ font-size:22px; margin:44px 0 12px; }}
.kick {{ color:var(--vert); font-weight:600; letter-spacing:.06em; text-transform:uppercase; font-size:13px; }}
.lead {{ color:var(--muted); font-size:18px; max-width:640px; }}
.chiffres {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-top:28px; }}
.ch {{ background:var(--carte); border-radius:14px; padding:16px; }}
.ch b {{ display:block; font-size:28px; color:var(--vert); }}
.ch span {{ color:var(--muted); font-size:14px; }}
.etapes {{ counter-reset:e; list-style:none; padding:0; display:grid; gap:10px; }}
.etapes li {{ background:var(--carte); border-radius:12px; padding:14px 16px 14px 52px; position:relative; }}
.etapes li::before {{ counter-increment:e; content:counter(e); position:absolute; left:16px; top:14px; width:24px; height:24px;
  border-radius:50%; background:var(--vert); color:#06130d; font-weight:800; text-align:center; line-height:24px; font-size:13px; }}
.etapes b {{ display:block; }}
.tags {{ display:flex; flex-wrap:wrap; gap:8px; }}
.tags span {{ background:var(--carte); border:1px solid #23362e; border-radius:999px; padding:6px 12px; font-size:14px; }}
.honnete {{ border-left:3px solid var(--or); background:var(--carte); padding:14px 16px; border-radius:0 12px 12px 0; }}
a {{ color:var(--vert); }}
footer {{ margin-top:48px; color:var(--muted); font-size:13px; }}
</style></head><body><main>
<div class="kick">Projet personnel · agent IA</div>
<h1>Prono Malin : un agent IA qui analyse le football et apprend de ses erreurs</h1>
<p class="lead">Chaque matin, l'agent récupère les cotes de dizaines de bookmakers, calcule la vraie probabilité de chaque match,
fait vérifier l'actualité par une IA, compose des tickets, puis règle lui-même ses pronostics et en tire des leçons.
Tout est automatique, et visible dans une appli mobile.</p>
<div class="chiffres">{blocs}</div>

<h2>Comment ça marche</h2>
<ol class="etapes">
<li><b>Collecte</b>Cotes en direct (The Odds API), scores et compositions (ESPN), historique de 2 saisons (football-data).</li>
<li><b>Calcul</b>Probabilité juste de chaque match : consensus des bookmakers, marge retirée, pondéré par leur justesse mesurée.</li>
<li><b>Vérification par l'IA</b>Un modèle Claude cherche sur le web blessés, suspensions, rotation et enjeu, puis donne son avis.</li>
<li><b>Tickets</b>Combinés, système 2 sur 3 et paris simples, avec une mise conseillée selon la cagnotte.</li>
<li><b>Apprentissage</b>Chaque pari est réglé automatiquement. Les erreurs sont analysées (cartons, penalties, tirs) et les types de paris qui perdent sont mis en pause tout seuls.</li>
<li><b>Contrôle</b>Budget IA plafonné par jour et par mois, nouvelles tentatives si un service tombe, bilan honnête dans l'appli.</li>
</ol>

<h2>Ce que le projet montre</h2>
<div class="tags"><span>Agents IA autonomes</span><span>API Claude + recherche web</span><span>Python</span>
<span>Automatisation (GitHub Actions)</span><span>Appli mobile (PWA)</span><span>Analyse de données</span>
<span>Mesure et contrôle des coûts</span><span>Tests sur données réelles</span></div>

<h2>Des résultats mesurés honnêtement</h2>
<div class="honnete">Sur {n:,} pronostics suivis en conditions réelles (mise fictive), le rendement est de
<b>{"+" if roi >= 0 else "−"}{abs(roi) * 100:.1f} %</b>.
{f"Après le prono, la cote a évolué dans le sens de l'expert dans {clv.get('positifs', 0) * 100:.0f} % des cas ({clv.get('n')} paris mesurés). " if clv.get("n") else ""}
Le projet ne promet pas de gains : il mesure. C'est ce qui permet de garder ce qui marche, de couper ce qui
ne marche pas, et de ne jamais se mentir sur les chiffres.</div>

<footer>Conçu et piloté {("par " + e(auteur)) if auteur else "en solo"}, avec Claude (Anthropic). Pronostics à but d'étude, réservés aux majeurs.
Jouer comporte des risques : Joueurs Info Service, 09 74 75 13 13.</footer>
</main></body></html>"""
    chemin.write_text(html.replace(f"{n:,}", f"{n:,}".replace(",", " ")), encoding="utf-8")
