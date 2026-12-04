# Rendu du défi « IA qu'à demander » : à copier dans le formulaire

Le formulaire a 3 champs. Le texte est lu par le jury dans le tableau de synthèse :
n'y mettre **que des accès de démonstration**, jamais d'identifiants personnels.

---

## Champ « Rendu » (texte à coller)

```
Serveur MCP « Surf & Milieu » pour notre site du sujet national (suivi de l'activité des surfeurs et de leur exposition au milieu).
Une IA (Claude, Cursor, ChatGPT…) utilise le site en langage naturel : trouver un spot sain, consulter la qualité de l'eau (E. coli, UV, déchets, alertes), enregistrer une session, calculer son bilan d'exposition santé, signaler une pollution.

8 tools (5 lecture + 3 action), 2 resources, 2 prompts. Python, SDK MCP officiel, transports stdio et Streamable HTTP.

Sécurité : « l'IA demande, le backend décide ». Le serveur MCP agit avec le jeton d'agent d'un seul surfeur ; le site en déduit l'identité et refuse (403) toute donnée d'un autre. Les actions sensibles sont créées « en attente » et seul l'humain connecté au site peut cliquer sur « Confirmer » (le site refuse la confirmation venant de l'IA, aucun tool ne le permet). Plus : jeton Bearer en HTTP, validation stricte des paramètres, anti-doublon, rate limiting, journal d'audit (y compris les attaques rejetées), protection contre l'injection de prompt (un commentaire piégé est présent sur le site pour la démo).

Tester : README → installation en 3 commandes, comptes de démo, config JSON prête pour Claude Desktop / Cursor / Claude Code, exemples de prompts, 36 tests automatiques.
Compte de démo du site : alex_ride / surf-demo-2026
Endpoint MCP : <URL>/mcp — jeton de test : <JETON_DE_DEMO>
Vidéo : <LIEN_VIDEO>
```

> Si le serveur n'est pas en ligne, supprimer la ligne « Endpoint MCP ».

## Champ « Adresse »

L'URL du **dépôt Git public**, ex : `https://github.com/<equipe>/<depot>`

(une seule URL possible : le dépôt est la plus importante, l'endpoint et la vidéo sont dans le texte)

## Champ « Document »

`rendu-ia-qu-a-demander.zip` : le code du serveur MCP, le site de test, les tests et le README
(un seul fichier, 10 Mo max). Il sert de copie de secours si le dépôt ou le serveur est indisponible.

---

## À faire avant d'envoyer

- [ ] Brancher le serveur sur le **vrai site du sujet national** (seul `mcp_server/site_client.py` change) : le jury refuse une démo à part
- [ ] Créer le dépôt Git **public** et vérifier qu'il s'ouvre sans être connecté
- [ ] (bonus) Déployer le serveur HTTP, générer un **jeton de démo dédié** (pas celui de dev)
- [ ] Enregistrer la vidéo (3 min max) et mettre le lien en « non répertorié » si YouTube
- [ ] Remplacer `<URL>`, `<JETON_DE_DEMO>`, `<LIEN_VIDEO>` dans le texte
- [ ] Régénérer l'archive juste avant l'envoi : `bash tests/build_rendu.sh`
