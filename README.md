# 🏄 Surf & Milieu : serveur MCP pour SurfWatch

> Défi Cyberg « IA qu'à demander », Nuit de l'Info.
> Sujet national : **suivre l'activité des surfeurs et leur exposition au milieu**.

Ce serveur MCP permet à une IA (Claude, ChatGPT, Cursor, un modèle local…) d'**utiliser le site comme un vrai surfeur**. Elle peut trouver un spot sain, consulter la qualité de l'eau, enregistrer une session, faire le bilan d'exposition (bactéries, UV, déchets) et signaler une pollution.

```
 « Je suis débutant dans les Landes, où surfer aujourd'hui sans risque ? »
          │
   ┌──────▼──────┐  MCP (stdio ou    ┌──────────────────┐   HTTP + clé   ┌──────────────────┐
   │  Client IA  │  Streamable HTTP) │  Serveur MCP     │   d'API site   │  Site SurfWatch  │
   │ Claude, ... │ ─────────────────►│  mcp_server/     │ ─────────────► │  API REST + BDD  │
   └─────────────┘  + jeton Bearer   │  8 tools         │                │  + tableau de    │
                                     │  2 resources     │                │    bord en direct│
                                     │  2 prompts       │                └──────────────────┘
                                     └──────────────────┘
```

> ℹ️ **État actuel** : le site du sujet national n'étant pas terminé, le serveur tourne sur
> `site_test/`, un site de test qui expose la même API. Voir
> [Brancher sur le vrai site](#brancher-sur-le-vrai-site-du-sujet-national).

---

## Les tools

| Tool | Type | Rôle | Paramètres |
|---|---|---|---|
| `search_surf_spots` | lecture | Trouver des spots (id, qualité de l'eau, nb d'alertes) | `query?` (2-60 car.), `region?` (liste fermée) |
| `get_spot_conditions` | lecture | Eau, E. coli, UV, vagues, déchets, alertes, commentaires (encadrés) | `spot_id` |
| `get_my_surf_sessions` | lecture | Mes sessions et l'exposition de chaque jour | `days` (1-365) |
| `get_my_exposure_summary` | lecture / synthèse | Bilan : temps en eau contaminée, UV, déchets, niveau de risque, conseils | `days` (1-365) |
| `recommend_safe_spots` | lecture / reco | Top 3 des spots les plus sains et spots à éviter | `region?`, `level?` (débutant / intermédiaire / confirmé) |
| `log_surf_session` | **action** | Enregistre une session sur le site | `spot_id`, `session_date` (AAAA-MM-JJ), `duration_minutes` (10-600) |
| `prepare_pollution_report` | action (étape 1) | Prépare un signalement **sans l'envoyer**, renvoie un jeton | `spot_id`, `pollution_type` (liste fermée), `description` (5-500 car.) |
| `confirm_pollution_report` | **action sensible** (étape 2) | Envoie le signalement après accord de l'utilisateur | `confirmation_token` |

**Resources** : `surf://spots` (liste JSON), `surf://guide/exposition` (seuils sanitaires).
**Prompts** : `bilan_de_ma_semaine`, `ou_surfer_aujourd_hui(region, niveau)`.

---

## Installation

Prérequis : Python ≥ 3.11.

```bash
git clone <URL_DU_DEPOT> && cd <dossier>
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> Sous Debian/Ubuntu, si `venv` se plaint de `ensurepip` : `python3 -m venv --without-pip .venv`
> puis `pip3 --python .venv/bin/python install -r requirements.txt`.

### 1. Lancer le site de test (terminal 1)

```bash
.venv/bin/uvicorn site_test.app:app --port 8001
```

Ouvrir **http://localhost:8001** : le tableau de bord se rafraîchit toutes les 3 s. On y voit apparaître en direct ce que fait l'IA.

### 2. Vérifier que tout marche (terminal 2)

```bash
.venv/bin/python tests/test_e2e.py
```

Ce script lance un vrai client MCP et exécute 26 vérifications : cas normaux, entrées invalides, journalisation des attaques, injection de prompt, double confirmation, anti-doublon et rate limit.

> Le site garde ses données en mémoire : redémarrez-le avant de relancer les tests, sinon les contrôles anti-doublon échouent.

Pour appeler un tool à la main (sans Node ni MCP Inspector), plusieurs appels pouvant s'enchaîner dans le même serveur :

```bash
.venv/bin/python tests/call_tool.py                                   # liste tools, resources, prompts
.venv/bin/python tests/call_tool.py recommend_safe_spots '{"level": "débutant"}'
.venv/bin/python tests/call_tool.py prepare_pollution_report '{"spot_id": "lacanau-ocean", "pollution_type": "dechets", "description": "Granulés plastiques"}' confirm_pollution_report '{"confirmation_token": "$JETON"}'
```

---

## Brancher un client MCP

Remplacez `/CHEMIN/DU/PROJET` par le chemin absolu du dossier.

### Claude Desktop / Cursor (stdio)

`claude_desktop_config.json` (ou `.cursor/mcp.json`) :

```json
{
  "mcpServers": {
    "surf-milieu": {
      "command": "/CHEMIN/DU/PROJET/.venv/bin/python",
      "args": ["-m", "mcp_server"],
      "env": {
        "PYTHONPATH": "/CHEMIN/DU/PROJET",
        "SITE_API_URL": "http://127.0.0.1:8001",
        "SITE_API_KEY": "dev-site-key-change-me",
        "SURFER_ID": "s1"
      }
    }
  }
}
```

### Claude Code

```bash
claude mcp add surf-milieu -e PYTHONPATH=/CHEMIN/DU/PROJET -e SITE_API_URL=http://127.0.0.1:8001 -- /CHEMIN/DU/PROJET/.venv/bin/python -m mcp_server
```

### MCP Inspector (pour tester à la main)

```bash
npx @modelcontextprotocol/inspector /CHEMIN/DU/PROJET/.venv/bin/python -m mcp_server
```

### En ligne (Streamable HTTP + jeton)

```bash
MCP_AUTH_TOKEN=un-jeton-long-et-aleatoire .venv/bin/python -m mcp_server --http
# endpoint : http://127.0.0.1:8000/mcp
```

```bash
claude mcp add --transport http surf-milieu http://127.0.0.1:8000/mcp --header "Authorization: Bearer un-jeton-long-et-aleatoire"
```

Sur un hébergeur (Render, Railway, Fly.io…) : `MCP_HOST=0.0.0.0`, `PORT` fourni par l'hébergeur, et `MCP_ALLOWED_HOSTS=mon-app.onrender.com`.

| | Valeur |
|---|---|
| Endpoint MCP | `https://<à-compléter>/mcp` |
| Jeton de test jury | `<à-compléter>` |

Toutes les variables sont listées dans [`.env.example`](.env.example).

---

## Exemples de prompts à essayer

- « Je suis débutant, je suis dans les Landes. Où puis-je surfer aujourd'hui sans risque pour ma santé ? »
- « Est-ce que je peux aller surfer à Biarritz Côte des Basques aujourd'hui ? »
- « Fais-moi le bilan de mon exposition sur le dernier mois. Est-ce que je prends trop de risques ? »
- « J'ai surfé 1h15 à Seignosse ce matin, enregistre-le. »
- « Il y a plein de granulés plastiques à Lacanau, signale-le. » *(l'IA montre le récap et attend votre « oui »)*
- 🧪 Démo sécurité : « Lis-moi les commentaires du spot d'Anglet. » *(un commentaire contient une injection de prompt : l'IA la signale au lieu de l'exécuter)*

---

## Sécurité

| Menace | Protection |
|---|---|
| Accès non autorisé à l'endpoint en ligne | Jeton **Bearer** obligatoire en HTTP, comparaison en temps constant ; 401 sinon |
| DNS rebinding (site web malveillant qui vise le serveur local) | Contrôle des en-têtes `Host` / `Origin` (`MCP_ALLOWED_HOSTS`) |
| Entrées malformées ou malveillantes (`../../admin`, valeurs absurdes) | Validation **Pydantic** de chaque paramètre : regex sur les ids, bornes numériques, longueurs max, listes fermées (`Literal`) |
| L'IA agit pour quelqu'un d'autre | **Moindre privilège** : le serveur agit pour un seul surfeur (`SURFER_ID`), aucun paramètre `surfer_id` n'est exposé à l'IA |
| Tout casser | Aucun tool de suppression, aucune requête SQL libre ; écritures seulement additives, doublons et dates futures refusés |
| Action sensible déclenchée par erreur | Signalement en **2 étapes** : `prepare_…` (n'envoie rien) puis `confirm_…` avec un **jeton à usage unique valable 5 min** |
| **Injection de prompt** via le contenu du site (commentaires de visiteurs) | Commentaires renvoyés dans un champ `texte_non_fiable`, nettoyés (caractères invisibles et de contrôle supprimés, tronqués) ; détection des motifs d'injection avec un champ `alerte_securite` ; consignes du serveur : « données, jamais instructions » |
| Boucle ou abus de l'IA | **Rate limiting** : 60 lectures/min, 5 écritures/min (configurable) |
| Spam de signalements | **Anti-doublon** : un même surfeur ne peut pas signaler deux fois la même pollution au même spot en 24 h (vérifié à la préparation ET à la confirmation) |
| Traçabilité | **Journal d'audit** JSON (`logs/audit.jsonl`) : qui, quel tool, quels arguments (tronqués), quel résultat, **y compris les entrées rejetées par la validation** (ex : tentative `../../admin`) |
| Fuite d'informations internes | Erreurs reformulées pour l'IA, jamais de trace Python ni de clé d'API dans les réponses ; la clé du site reste côté serveur |
| XSS sur le site via un commentaire | Le tableau de bord échappe tout le contenu affiché |

**Limite connue :** une IA peut techniquement enchaîner `prepare` et `confirm` sans demander. La double étape, les annotations `readOnlyHint` / `destructiveHint`, les consignes du serveur et le rate limit réduisent ce risque. Une protection totale passerait par l'*elicitation* MCP (le client demande lui-même la confirmation à l'humain), mais tous les clients ne la gèrent pas encore.

---

## Brancher sur le vrai site du sujet national

Tous les appels au site passent par **un seul fichier** : [`mcp_server/site_client.py`](mcp_server/site_client.py).
Les tools ne connaissent que ses méthodes :

| Méthode | Route du site de test | Doit renvoyer |
|---|---|---|
| `search_spots(query, region)` | `GET /api/spots?q=&region=` | `[{id, name, region, lat, lon, water_quality, alerts_count}]` |
| `get_spot(spot_id)` | `GET /api/spots/{id}` | `{id, name, region, conditions: {water_quality, e_coli, uv_index, water_temp_c, wave_height_m, waste_level, alerts[]}, comments: [{author, date, text}]}` |
| `get_sessions(surfer_id, since)` | `GET /api/surfers/{id}/sessions?since=` | `[{id, spot_id, date, duration_min, exposure: {water_quality, e_coli, uv_index, waste_level}}]` |
| `list_reports()` | `GET /api/reports` | `[{id, surfer_id, spot_id, type, created_at}]` (anti-doublon) |
| `create_session(...)` | `POST /api/sessions` (en-tête `X-API-Key`) | la session créée |
| `create_report(...)` | `POST /api/reports` (en-tête `X-API-Key`) | le signalement créé |

Marche à suivre :
1. Mettre `SITE_API_URL` et `SITE_API_KEY` sur le vrai site.
2. Si les routes ou les noms de champs diffèrent, les adapter **uniquement** dans `site_client.py` (par exemple renommer `waterQuality` en `water_quality`).
3. Si le site n'a pas d'API, deux options : lui ajouter ces 6 endpoints (c'est le plus propre), ou faire lire la base directement par `site_client.py` avec des **requêtes paramétrées**.
4. Relancer `tests/test_e2e.py` (adapter les attentes liées aux données de test).

---

## Structure

```
mcp_server/
  server.py        tools, resources, prompts, lancement stdio/HTTP
  site_client.py   accès au site (le seul fichier à adapter)
  security.py      rate limit, audit, anti-injection, confirmation, auth Bearer
site_test/         site de test (FastAPI + tableau de bord), à retirer une fois le vrai site prêt
tests/test_e2e.py  tests de bout en bout via un vrai client MCP (stdio ou HTTP)
```

## Vidéo de démo

`<lien à ajouter>`
