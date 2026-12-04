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
    uvicorn.run(PublicPages(BearerAuthMiddleware(app, token), mcp), host=host, port=port, log_level="info")


class PublicPages:
    """Pages publiques, sans jeton : GET /health (hébergeur, réveil) et GET / (page d'accueil pour les humains).
    Tout le reste, dont /mcp, passe par l'authentification."""

    def __init__(self, app, mcp: MCPServer) -> None:
        self.app, self.mcp = app, mcp

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD") and scope["path"] in ("/", "/health"):
            if scope["path"] == "/health":
                body, ctype = b"ok", b"text/plain; charset=utf-8"
            else:
                from .landing import render

                headers = dict(scope.get("headers") or [])
                host = headers.get(b"host", b"localhost").decode("latin-1")
                proto = headers.get(b"x-forwarded-proto", scope.get("scheme", "http").encode()).decode("latin-1")
                # Sur Render, l'adresse officielle prime sur l'en-tête Host (qu'un visiteur peut falsifier).
                base = (f"https://{os.environ['RENDER_EXTERNAL_HOSTNAME']}" if os.environ.get("RENDER_EXTERNAL_HOSTNAME")
                        else f"{proto}://{host}")
                body, ctype = (await render(self.mcp, base)).encode(), b"text/html; charset=utf-8"
            await send({"type": "http.response.start", "status": 200, "headers": [
                (b"content-type", ctype), (b"x-content-type-options", b"nosniff"),
                (b"content-security-policy", b"default-src 'none'; style-src 'unsafe-inline'; "
                                             b"script-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'")]})
            await send({"type": "http.response.body", "body": body if scope["method"] == "GET" else b""})
            return
        await self.app(scope, receive, send)
