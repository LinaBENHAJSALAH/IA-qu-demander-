"""python -m mcp_server : SITE_MODE choisit le site visé.

  SITE_MODE=test       (défaut) site de test SurfWatch (site_test/, comptes + confirmation sur le site)
  SITE_MODE=surfrider  site de la compétition https://surfrider-2046.fly.dev
"""

import os

if os.environ.get("SITE_MODE", "test").strip().lower() == "surfrider":
    from .surfrider_server import main
else:
    from .server import main

main()
