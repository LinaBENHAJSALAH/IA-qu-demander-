#!/usr/bin/env bash
# Construit l'archive pour le champ « Document » du formulaire de rendu (1 fichier, 10 Mo max).
# Exclut l'environnement Python, les journaux et la config locale (chemins de la machine).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="rendu-ia-qu-a-demander.zip"
rm -f "$OUT"
python3 - "$OUT" <<'EOF'
import sys, zipfile, pathlib
out = sys.argv[1]
skip_dirs = {".venv", "logs", "__pycache__", ".git"}
skip_files = {out, ".mcp.json", ".env"}
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(pathlib.Path(".").rglob("*")):
        if p.is_file() and not (set(p.parts) & skip_dirs) and p.name not in skip_files:
            z.write(p, pathlib.Path("ia-qu-a-demander") / p)
EOF
SIZE=$(stat -c %s "$OUT")
echo "$OUT : $((SIZE / 1024)) Ko"
[ "$SIZE" -lt $((10 * 1024 * 1024)) ] && echo "OK : sous la limite de 10 Mo" || { echo "TROP GROS (> 10 Mo)"; exit 1; }
