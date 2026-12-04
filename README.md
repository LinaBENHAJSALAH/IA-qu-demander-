# 🏄 Surf & Milieu : serveur MCP pour le site Surfrider 2046

> Défi Cyberg « IA qu'à demander », Nuit de l'Info.
> Sujet national : **suivre l'activité des surfeurs et leur exposition au milieu**.

Ce serveur MCP permet à une IA (Claude, Cursor, VS Code…) d'**utiliser le site du défi
[surfrider-2046.fly.dev](https://surfrider-2046.fly.dev) en langage naturel** : trouver un spot adapté et sain,
consulter les conditions et les pollutions signalées, faire le bilan de son exposition, **publier une session** ou
**signaler une pollution**. Toute publication est **confirmée par l'humain** dans un formulaire.

| | |
|---|---|
| 🌐 Page d'accueil du serveur | https://surf-milieu-mcp.onrender.com |
| 🔌 Adresse MCP (pour l'IA) | `https://surf-milieu-mcp.onrender.com/mcp` |
| 🔑 Jeton d'accès | donné au jury dans le texte du rendu (jamais publié ici) |
| 🌊 Site du défi utilisé par le serveur | https://surfrider-2046.fly.dev |

```
 « Je suis débutant, où surfer aujourd'hui ? »            « J'ai surfé 1 h à Biarritz, publie-le »
          │                                                          │
   ┌──────▼──────┐  MCP (HTTP)   ┌──────────────────────┐  API JSON   ┌──────────────────────────┐
   │  Client IA  │ ────────────► │  Serveur MCP         │ ──────────► │  surfrider-2046.fly.dev  │
   │ Claude Code │  + jeton      │  8 outils, sécurité  │             │  spots, sessions,        │
   │ Cursor…     │ ◄──────────── │  (Render)            │             │  observations, impact    │
   └──────┬──────┘  formulaire   └──────────────────────┘             └──────────────────────────┘
          │         « Je confirme la publication ? »
          ▼
   L'HUMAIN coche (ou refuse) : l'IA ne peut pas répondre à sa place
```

> ⏱️ Hébergement gratuit : après 15 min sans visite, le serveur s'endort. Le premier appel prend alors 30 à 50 s.
> Ouvrir https://surf-milieu-mcp.onrender.com/health (réponse `ok`) le réveille.

---

## 1. Essayer en 2 minutes (serveur en ligne)

### Avec Claude Code (recommandé : il affiche le formulaire de confirmation)

Installer Claude Code si besoin, puis cloner le dépôt :

```bash
curl -fsSL https://claude.ai/install.sh | bash
git clone https://github.com/LinaBENHAJSALAH/IA-qu-demander-.git && cd IA-qu-demander-
```

Brancher le serveur en ligne. Le script **demande le jeton dans une fenêtre** (rien à modifier dans la commande),
vérifie qu'il est accepté, puis l'ajoute à Claude Code :

```bash
bash tests/brancher_claude_en_ligne.sh
```

Ou à la main, en remplaçant `JETON` par le jeton reçu :

```bash
claude mcp add --transport http surf-milieu-online https://surf-milieu-mcp.onrender.com/mcp --header "Authorization: Bearer JETON"
```

Vérifier (la ligne doit finir par `✓ Connected`), puis lancer Claude :

```bash
claude mcp list
```

```bash
claude
```

### Avec Cursor, VS Code ou un autre client MCP

Dans le fichier de configuration MCP du client (`.cursor/mcp.json`, `.vscode/mcp.json`…) :

```json
{
  "mcpServers": {
    "surf-milieu": {
      "url": "https://surf-milieu-mcp.onrender.com/mcp",
      "headers": { "Authorization": "Bearer JETON" }
    }
  }
}
```

> Les connecteurs de **claude.ai** et **ChatGPT** (dans le navigateur) attendent une connexion OAuth et non un jeton :
> utiliser plutôt Claude Code, Cursor ou VS Code.

### Vérifier sans IA

```bash
curl https://surf-milieu-mcp.onrender.com/health
```

Réponse attendue : `ok`. Sans jeton, `/mcp` répond `401` (c'est voulu).

---

## 2. À demander à l'IA (scénario de démo)

| Demande | Ce qui se passe |
|---|---|
| « Je suis débutant, où surfer aujourd'hui ? » | `recommend_spots` : top 3 et spots à éviter (vagues trop grosses, vent, eau froide, pollution signalée) |
| « Quelles sont les conditions à Hossegor ? Quelle combinaison mettre ? » | `get_spot_conditions` : vagues, vent, eau, combinaison conseillée, observations récentes |
| « J'ai surfé 60 minutes à Biarritz, note 4/5, publie-le. » | `log_surf_session` : **formulaire de confirmation**, puis publication visible sur [/sessions](https://surfrider-2046.fly.dev/sessions) |
| « J'ai vu une dizaine de bouteilles en plastique à Lacanau, signale-le. » | `report_observation` : formulaire, puis observation visible sur [/report](https://surfrider-2046.fly.dev/report) |
| Refuser le formulaire | **Rien n'est publié**, et l'IA ne réessaie pas |
| « Fais mon bilan d'exposition. » | `get_my_exposure_summary` : temps dans l'eau, eau froide, pollutions autour de mes sessions |
| « Quel est l'impact de la communauté ? » | `get_ocean_impact` : totaux calculés par le site |

> Les conditions de vagues, de vent et d'eau du site sont des **données de démo** : le serveur le signale à l'IA, qui le dit à l'utilisateur.

---

## 3. Les outils

| Outil | Type | Rôle |
|---|---|---|
| `search_surf_spots` | lecture | Spots, niveau conseillé, vagues, vent et eau du jour |
| `get_spot_conditions` | lecture | Détail d'un spot, combinaison conseillée, indice « santé surf », observations récentes |
| `recommend_spots` | lecture | Top 3 selon le niveau, le vent, l'eau froide et les pollutions signalées sur 7 jours |
| `get_recent_activity` | lecture | Dernières sessions et observations publiées |
| `get_ocean_impact` | lecture | Totaux calculés par le site |
| `get_my_exposure_summary` | lecture | Bilan de mes sessions et des pollutions signalées autour |
| `log_surf_session` | **action** | Publie une session **après confirmation de l'humain** |
| `report_observation` | **action** | Publie une observation (plastique, qualité de l'eau, faune, érosion) **après confirmation** |

Plus 1 resource (`surfrider://spots`) et 2 prompts (`ou_surfer_aujourd_hui`, `signaler_ce_que_j_ai_vu`).

---

## 4. Sécurité

> Le site du défi n'a **ni comptes ni confirmation** : tout ce qu'on lui envoie est publié tout de suite.
> Le serveur MCP ajoute donc la sécurité qui manque : **l'IA propose, l'humain confirme**.

| Risque | Protection |
|---|---|
| Quelqu'un utilise le serveur sans autorisation | Jeton **Bearer** obligatoire sur `/mcp` (401 sinon), comparé en temps constant, généré par l'hébergeur et absent du code |
| L'IA publie sans l'accord de l'utilisateur | **Confirmation humaine obligatoire** : le serveur envoie un formulaire au client MCP (élicitation), que seul l'humain voit et coche. Refus, annulation ou case non cochée : **rien n'est publié**. Un client incapable d'afficher le formulaire est refusé |
| L'IA publie au nom de quelqu'un d'autre | Le pseudo de publication est fixé par la configuration (`SURFRIDER_NICKNAME`), jamais choisi par l'IA |
| **Injection de prompt** cachée dans une note de visiteur | Les textes des visiteurs sont renvoyés dans `texte_non_fiable` (nettoyés, tronqués), avec un champ `alerte_securite` si un piège est détecté. Le serveur refuse aussi de **publier** un texte qui ressemble à une injection |
| Entrées malveillantes (`../../admin`, gravité 9…) | Validation stricte de chaque paramètre (formats, bornes, listes fermées) avec un message clair pour l'IA |
| Boucle ou spam | Anti-doublon (même session ou observation le même jour), 5 écritures par minute côté MCP (et 15 côté site) |
| Site web malveillant qui vise le serveur (DNS rebinding) | Contrôle de l'en-tête `Host` (421 sinon) |
| Traçabilité | Journal d'audit JSON : qui, quel outil, quels arguments, quel résultat, **y compris les tentatives rejetées** |
| Fuite d'informations | Erreurs reformulées, jamais de trace interne ni de jeton dans les réponses |

---

## 5. Installer et tester en local

Prérequis : Python ≥ 3.11.

```bash
git clone https://github.com/LinaBENHAJSALAH/IA-qu-demander-.git && cd IA-qu-demander-
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

> Sous Debian/Ubuntu, si `venv` se plaint de `ensurepip` :
> `python3 -m venv --without-pip .venv && pip3 --python .venv/bin/python install -r requirements.txt`

### Lancer les tests

Les **écritures** sont testées sur un faux site local qui copie l'API du site du défi
([`tests/mock_surfrider.py`](tests/mock_surfrider.py)), pour ne pas polluer la base publique de la compétition.

| Commande | Ce qu'elle vérifie |
|---|---|
| `.venv/bin/python tests/test_surfrider.py --live` | 23 vérifications : outils, confirmation acceptée ou refusée (2 versions du protocole), doublons, injection, entrées invalides, + 3 lectures du vrai site |
| `.venv/bin/python tests/test_http_surfrider.py` | 14 vérifications en mode HTTP : page d'accueil, jeton, DNS rebinding, confirmation, lectures du vrai site |
| `.venv/bin/python tests/test_http_surfrider.py --url https://surf-milieu-mcp.onrender.com/mcp` | Le serveur **en ligne** (le jeton est demandé, sans s'afficher) |

Appeler un outil à la main, sans IA :

```bash
SITE_MODE=surfrider .venv/bin/python tests/call_tool.py recommend_spots '{"level": "débutant"}'
```

### Brancher Claude Code sur le serveur local (sans Internet pour le MCP)

À lancer depuis le dossier du projet :

```bash
claude mcp add surf-milieu-local -e SITE_MODE=surfrider -e PYTHONPATH="$(pwd)" -- "$(pwd)/.venv/bin/python" -m mcp_server
```

### Lancer le serveur HTTP en local

```bash
SITE_MODE=surfrider MCP_AUTH_TOKEN=un-jeton-local-assez-long .venv/bin/python -m mcp_server --http
```

Page d'accueil : http://127.0.0.1:8000, adresse MCP : `http://127.0.0.1:8000/mcp`.

---

## 6. Mise en ligne (Render)

Le fichier [`render.yaml`](render.yaml) décrit tout le service :

1. Sur [render.com](https://render.com) : **New → Blueprint**, choisir ce dépôt, valider.
2. Render génère le jeton `MCP_AUTH_TOKEN` (à lire dans **Environment**) et autorise automatiquement l'adresse publique.
3. `GET /` affiche la page d'accueil, `GET /health` répond `ok`, `/mcp` exige le jeton.

Si une modification n'apparaît pas en ligne après un push : **Manual Deploy → Deploy latest commit**.
Toutes les variables de configuration sont listées dans [`.env.example`](.env.example).

---

## 7. Annexe : le site de test SurfWatch (mode `test`)

Avant que le site du défi soit disponible, le serveur a été développé contre un site de test local plus complet
([`site_test/`](site_test/)) : comptes surfeurs, qualité de l'eau (E. coli, UV, déchets), signalements « en attente »
que l'humain confirme **sur le site** avec un bouton. Il sert aussi de **modèle de backend sécurisé** : identité décidée
par le serveur (jeton d'agent par surfeur, 403 pour les données d'un autre), mots de passe en PBKDF2, confirmation
réservée à la session web de l'humain.

```bash
.venv/bin/uvicorn site_test.app:app --port 8001
```

Puis, dans un autre terminal (36 vérifications, site fraîchement démarré) :

```bash
.venv/bin/python tests/test_e2e.py
```

Tableau de bord : http://localhost:8001. Comptes de démo : `alex_ride` / `surf-demo-2026` et `marie_wave` / `vague-demo-2026`.
Le serveur MCP utilise ce mode par défaut (`SITE_MODE=test`). Pour le brancher sur un autre site, seul
[`mcp_server/site_client.py`](mcp_server/site_client.py) est à adapter.

---

## Structure

```
mcp_server/
  __main__.py          choisit le site : SITE_MODE=surfrider (site du défi) ou test (site de test)
  surfrider_server.py  outils du site du défi + confirmation humaine (élicitation)
  surfrider_client.py  accès à l'API de surfrider-2046.fly.dev
  server.py            outils du site de test
  site_client.py       accès au site de test
  security.py          jeton, limite d'appels, audit, anti-injection
  launch.py            lancement stdio / HTTP, pages publiques / et /health
  landing.py           page d'accueil du serveur en ligne (générée à partir des vrais outils)
site_test/             site de test SurfWatch (FastAPI + tableau de bord)
tests/
  test_surfrider.py         23 tests du mode surfrider
  test_http_surfrider.py    14 tests en HTTP (local ou serveur en ligne)
  mock_surfrider.py         faux site Surfrider 2046 pour tester les écritures
  brancher_claude_en_ligne.sh  ajoute le serveur en ligne à Claude Code
  test_e2e.py               36 tests du site de test
  call_tool.py              appeler un outil à la main
  build_rendu.sh            construire l'archive du rendu
render.yaml            déploiement Render
```

## Vidéo de démo

`<lien à ajouter>`
