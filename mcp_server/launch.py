"""Lancement commun aux deux serveurs (site de test et site Surfrider 2046) : stdio ou HTTP."""

from __future__ import annotations

import argparse
import os

from mcp.server.mcpserver import MCPServer

from .security import BearerAuthMiddleware


def run(mcp: MCPServer, description: str) -> None:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--http", action="store_true", help="Transport Streamable HTTP (sinon stdio)")
    args = parser.parse_args()

    if not args.http:
        mcp.run("stdio")
        return

    import uvicorn
    from mcp.server.transport_security import TransportSecuritySettings

    token = os.environ.get("MCP_AUTH_TOKEN")
    if not token:
        raise SystemExit("MCP_AUTH_TOKEN est obligatoire en mode HTTP (au moins 16 caractères).")
    host = os.environ.get("MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    allowed = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    # Hébergé sur Render : l'adresse publique est fournie automatiquement.
    if not allowed and os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
        allowed = [os.environ["RENDER_EXTERNAL_HOSTNAME"]]
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed or [f"127.0.0.1:{port}", f"localhost:{port}"],
        allowed_origins=[],
    )
    app = mcp.streamable_http_app(transport_security=security, host=host)
    uvicorn.run(HealthCheck(BearerAuthMiddleware(app, token)), host=host, port=port, log_level="info")


class HealthCheck:
    """GET /health -> 200 « ok », sans jeton : pour l'hébergeur (et pour réveiller le serveur)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"] == "/health":
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"ok"})
            return
        await self.app(scope, receive, send)
