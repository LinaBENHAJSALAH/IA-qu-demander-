"""Appeler un tool du serveur MCP à la main (alternative à MCP Inspector, sans Node).

  python tests/call_tool.py                       -> liste les tools, resources et prompts
  python tests/call_tool.py NOM_DU_TOOL '{json}'  -> appelle le tool avec ces arguments

Exemples :
  python tests/call_tool.py search_surf_spots '{"region": "Landes"}'
  python tests/call_tool.py get_spot_conditions '{"spot_id": "anglet-chambre-d-amour"}'
  python tests/call_tool.py get_my_exposure_summary '{"days": 30}'

Enchaîner des appels dans le même serveur ($JETON = dernier jeton de confirmation reçu) :
  python tests/call_tool.py prepare_pollution_report '{"spot_id": "lacanau-ocean", "pollution_type": "dechets", "description": "Granulés plastiques"}' confirm_pollution_report '{"confirmation_token": "$JETON"}'
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server"], cwd=str(ROOT))
    async with Client(params) as client:
        if len(sys.argv) < 2:
            print("TOOLS")
            for t in (await client.list_tools()).tools:
                args = ", ".join(t.input_schema.get("properties", {}))
                print(f"  - {t.name}({args})\n      {t.description[:110]}…")
            print("RESOURCES")
            for r in (await client.list_resources()).resources:
                print(f"  - {r.uri}")
            print("PROMPTS")
            for p in (await client.list_prompts()).prompts:
                print(f"  - {p.name}")
            return
        # Plusieurs appels possibles dans le MÊME serveur : NOM '{json}' NOM '{json}' ...
        # « $JETON » est remplacé par le dernier jeton_confirmation reçu.
        argv, token = sys.argv[1:], None
        for i in range(0, len(argv), 2):
            name = argv[i]
            raw = argv[i + 1] if i + 1 < len(argv) else "{}"
            if token:
                raw = raw.replace("$JETON", token)
            res = await client.call_tool(name, json.loads(raw))
            print(f"\n>>> {name}  {'❌ ERREUR' if res.is_error else '✅ OK'}")
            for c in res.content:
                txt = getattr(c, "text", str(c))
                print(txt)
                try:
                    token = json.loads(txt).get("jeton_confirmation") or token
                except (ValueError, AttributeError):
                    pass


if __name__ == "__main__":
    asyncio.run(main())
