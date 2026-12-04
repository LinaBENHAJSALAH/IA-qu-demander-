"""Page d'accueil publique du serveur MCP (GET /) : explique aux humains (jury compris) ce que fait
le serveur et comment y brancher une IA. Elle est construite à partir des VRAIS tools enregistrés,
et ne donne accès à rien : /mcp reste protégé par le jeton."""

from __future__ import annotations

import html
import os
from typing import Any

from mcp.server.mcpserver import MCPServer

SECURITY = [
    ("Jeton obligatoire", "Sans jeton Bearer valide, /mcp répond 401. Le jeton n'est jamais dans le code."),
    ("Confirmation humaine", "Avant toute publication, l'utilisateur coche un formulaire. L'IA ne peut pas répondre à sa place."),
    ("Anti-injection", "Les textes écrits par les visiteurs sont renvoyés comme données, avec une alerte si un piège est détecté."),
    ("Moindre privilège", "Le pseudo de publication est fixé par la configuration, jamais choisi par l'IA."),
    ("Garde-fous", "Validation stricte des paramètres, anti-doublon, limite d'écritures par minute, journal d'audit."),
]

EXAMPLES = [
    "Je suis débutant, où surfer aujourd'hui ?",
    "Quelles sont les conditions à Hossegor ? Quelle combinaison mettre ?",
    "J'ai surfé 60 minutes à Biarritz, note 4/5, publie-le.",
    "J'ai vu une dizaine de bouteilles en plastique à Lacanau, signale-le.",
    "Quel est l'impact de la communauté ?",
]


def _e(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


async def render(mcp: MCPServer, base_url: str) -> str:
    tools = await mcp.list_tools()
    site = os.environ.get("SURFRIDER_URL", "https://surfrider-2046.fly.dev") \
        if os.environ.get("SITE_MODE", "test") == "surfrider" else os.environ.get("SITE_PUBLIC_URL", "")
    endpoint = f"{base_url}/mcp"

    rows = []
    for t in tools:
        ro = bool(getattr(t.annotations, "read_only_hint", False)) if t.annotations else False
        kind = '<span class="tag read">lecture</span>' if ro else '<span class="tag write">action</span>'
        rows.append(f"<tr><td><code>{_e(t.name)}</code><div class=\"sub\">{_e(t.title)}</div></td>"
                    f"<td>{kind}</td><td>{_e(t.description)}</td></tr>")
    n_write = sum(1 for t in tools if not (t.annotations and t.annotations.read_only_hint))
    security = "".join(f"<li><strong>{_e(a)}</strong> : {_e(b)}</li>" for a, b in SECURITY)
    examples = "".join(f"<li>« {_e(x)} »</li>" for x in EXAMPLES)
    cmd = f'claude mcp add --transport http surf-milieu {endpoint} --header "Authorization: Bearer VOTRE_JETON"'
    cursor = ('{\n  "mcpServers": {\n    "surf-milieu": {\n      "url": "' + endpoint + '",\n'
              '      "headers": { "Authorization": "Bearer VOTRE_JETON" }\n    }\n  }\n}')
    site_link = f'<a href="{_e(site)}">{_e(site)}</a>' if site else "site de test local"

    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Surf &amp; Milieu MCP</title>
<style>
:root {{ --bg:#f6f8fa; --card:#fff; --text:#13202b; --muted:#5b6b78; --line:#dbe3ea; --accent:#0b7a8f;
        --read:#e3f4ea; --read-t:#1d6b3c; --write:#fdeee0; --write-t:#9a4a07; --code:#eef2f5; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg:#0d1419; --card:#141e25; --text:#e4edf3; --muted:#93a4b1; --line:#24323c; --accent:#4fc3d6;
          --read:#173826; --read-t:#8ee0ad; --write:#3d2814; --write-t:#f6b77c; --code:#1b2830; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }}
main {{ max-width:980px; margin:0 auto; padding:32px 16px 64px; }}
header h1 {{ font-size:clamp(1.6rem,4vw,2.3rem); margin:0 0 6px; }}
header p {{ color:var(--muted); margin:0; max-width:680px; }}
.status {{ display:flex; flex-wrap:wrap; gap:8px 18px; margin:18px 0 8px; font-size:.92rem; color:var(--muted); }}
.dot {{ display:inline-block; width:9px; height:9px; border-radius:50%; background:#2ea44f; margin-right:6px; }}
section {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:20px; margin-top:20px; }}
h2 {{ font-size:1.15rem; margin:0 0 12px; }}
a {{ color:var(--accent); }}
code, pre {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:.88rem; }}
code {{ background:var(--code); padding:1px 6px; border-radius:5px; }}
pre {{ background:var(--code); padding:12px 14px; border-radius:8px; overflow-x:auto; margin:8px 0 0; white-space:pre; }}
.copy {{ display:flex; gap:8px; align-items:flex-start; }}
.copy button {{ padding:9px 12px; }}
.copy pre {{ flex:1; margin:0; }}
button {{ border:1px solid var(--line); background:var(--card); color:var(--text); border-radius:8px; padding:0 12px; cursor:pointer; font:inherit; font-size:.85rem; }}
button:hover {{ border-color:var(--accent); }}
.table-wrap {{ overflow-x:auto; }}
table {{ width:100%; border-collapse:collapse; font-size:.93rem; }}
th, td {{ text-align:left; vertical-align:top; padding:10px 8px; border-top:1px solid var(--line); }}
th {{ color:var(--muted); font-weight:600; border-top:0; }}
.sub {{ color:var(--muted); font-size:.82rem; margin-top:3px; }}
.tag {{ display:inline-block; padding:1px 8px; border-radius:99px; font-size:.78rem; font-weight:600; white-space:nowrap; }}
.read {{ background:var(--read); color:var(--read-t); }}
.write {{ background:var(--write); color:var(--write-t); }}
ul {{ margin:0; padding-left:20px; }} li {{ margin:4px 0; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:20px; }}
.grid section {{ margin-top:0; }}
.note {{ color:var(--muted); font-size:.88rem; margin:10px 0 0; }}
footer {{ color:var(--muted); font-size:.85rem; margin-top:28px; }}
</style>
</head>
<body>
<main>
<header>
  <h1>🏄 Surf &amp; Milieu : serveur MCP</h1>
  <p>Ce serveur permet à une IA (Claude, Cursor, VS Code…) d'utiliser le site {site_link} en langage naturel :
  trouver un spot adapté et sain, consulter les conditions, publier une session ou signaler une pollution.</p>
  <div class="status"><span><span class="dot"></span>En ligne</span><span>{len(tools)} outils, dont {n_write} actions</span>
  <span>Transport : Streamable HTTP</span><span>Version {_e(getattr(mcp, "version", "") or "")}</span></div>
</header>

<section>
  <h2>Brancher votre IA</h2>
  <p>Adresse du serveur MCP (le jeton est fourni par l'équipe) :</p>
  <div class="copy"><pre id="ep">{_e(endpoint)}</pre><button data-copy="ep">Copier</button></div>
  <p class="note">Claude Code (terminal) :</p>
  <div class="copy"><pre id="cmd">{_e(cmd)}</pre><button data-copy="cmd">Copier</button></div>
  <p class="note">Cursor, VS Code et autres clients (fichier de configuration MCP) :</p>
  <div class="copy"><pre id="cfg">{_e(cursor)}</pre><button data-copy="cfg">Copier</button></div>
  <p class="note">Ouvrir cette adresse dans un navigateur ne suffit pas : elle se branche dans un client IA compatible MCP.</p>
</section>

<section>
  <h2>Les outils</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>Outil</th><th>Type</th><th>Rôle</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table></div>
</section>

<div class="grid" style="margin-top:20px">
  <section><h2>Sécurité</h2><ul>{security}</ul></section>
  <section><h2>À demander à votre IA</h2><ul>{examples}</ul></section>
</div>

<footer>Nuit de l'Info, défi « IA qu'à demander ». Code source :
<a href="https://github.com/LinaBENHAJSALAH/IA-qu-demander-">github.com/LinaBENHAJSALAH/IA-qu-demander-</a></footer>
</main>
<script>
document.querySelectorAll("button[data-copy]").forEach(function (b) {{
  b.addEventListener("click", function () {{
    var t = document.getElementById(b.dataset.copy).textContent;
    (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(function () {{
      b.textContent = "Copié ✓"; setTimeout(function () {{ b.textContent = "Copier"; }}, 1500);
    }}, function () {{ b.textContent = "Sélectionnez le texte"; }});
  }});
}});
</script>
</body>
</html>"""
