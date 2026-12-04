#!/usr/bin/env bash
# Branche Claude Code sur le serveur MCP en ligne.
# Le jeton est demandé dans une petite fenêtre (ou au clavier), vérifié auprès du serveur, et jamais affiché.
#   bash tests/brancher_claude_en_ligne.sh [URL] [NOM]
set -euo pipefail
URL="${1:-https://surf-milieu-mcp.onrender.com/mcp}"
NAME="${2:-surf-milieu-online}"
CLAUDE="$(command -v claude || echo "$HOME/.local/bin/claude")"

if command -v zenity >/dev/null && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  T=$(zenity --password --title="Collez le jeton MCP_AUTH_TOKEN (Render > Environment)" 2>/dev/null) \
    || { echo "Annulé : rien n'a été ajouté."; exit 1; }
else
  read -rsp "Colle le jeton MCP_AUTH_TOKEN puis Entrée : " T; echo
fi
T=$(printf '%s' "$T" | tr -d '[:space:]')
[ -n "$T" ] || { echo "Aucun jeton collé : rien n'a été ajouté."; exit 1; }

echo "Vérification du jeton auprès de $URL (jusqu'à 1 min si le serveur se réveille)…"
code=$(curl -s -o /dev/null -w '%{http_code}' -m 90 -X POST "$URL" \
  -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"ping"}' || true)
case "$code" in
  401) echo "❌ Jeton refusé par le serveur : recopiez MCP_AUTH_TOKEN sur Render (Environment) et relancez."; exit 1 ;;
  000) echo "❌ Serveur injoignable : ouvrez ${URL%/mcp}/health puis relancez."; exit 1 ;;
esac

"$CLAUDE" mcp remove "$NAME" -s local >/dev/null 2>&1 || true
"$CLAUDE" mcp add --transport http "$NAME" "$URL" --header "Authorization: Bearer $T" >/dev/null
unset T
echo "✅ Jeton accepté, serveur « $NAME » ajouté à Claude Code."
"$CLAUDE" mcp list 2>/dev/null | grep -F "$NAME" || true
