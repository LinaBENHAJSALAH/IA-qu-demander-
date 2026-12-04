"""Couche d'accès au site (siteClient).

C'est le SEUL fichier à adapter pour brancher le serveur MCP sur le vrai site du
sujet national : les tools ne connaissent que les méthodes ci-dessous et le format
de données « normalisé » qu'elles renvoient.

Authentification : le serveur MCP utilise un JETON D'AGENT propre à un surfeur.
C'est le site (backend) qui en déduit l'identité et vérifie chaque autorisation ;
le serveur MCP n'envoie jamais d'identifiant de surfeur pour écrire.

Pour passer du site de test au vrai site :
  1. changer SITE_API_URL, SITE_PUBLIC_URL et SITE_AGENT_TOKEN dans l'environnement ;
  2. si les routes ou les noms de champs diffèrent, les adapter ici.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

# Une ligne par requête HTTP noierait le journal d'audit : on ne garde que les problèmes.
logging.getLogger("httpx").setLevel(logging.WARNING)

SITE_API_URL = os.environ.get("SITE_API_URL", "http://127.0.0.1:8001").rstrip("/")
# Adresse à donner à l'utilisateur pour confirmer une action (peut différer de l'URL interne).
SITE_PUBLIC_URL = os.environ.get("SITE_PUBLIC_URL", "http://localhost:8001").rstrip("/")
SITE_AGENT_TOKEN = os.environ.get("SITE_AGENT_TOKEN", "agent-s1-demo-7f3a9c2e5b1d4086")
TIMEOUT_S = float(os.environ.get("SITE_TIMEOUT_S", "10"))


class SiteError(Exception):
    """Erreur lisible par l'IA (et par un humain)."""


class SiteClient:
    def __init__(self, base_url: str = SITE_API_URL, agent_token: str = SITE_AGENT_TOKEN) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=TIMEOUT_S,
            headers={"Authorization": f"Bearer {agent_token}", "User-Agent": "surf-mcp/2.0"},
            follow_redirects=False,
        )
        self._me: dict | None = None

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = await self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise SiteError("Le site ne répond pas (délai dépassé). Réessayez dans un instant.") from exc
        except httpx.HTTPError as exc:
            raise SiteError("Impossible de joindre le site SurfWatch. Vérifiez qu'il est démarré.") from exc

        if resp.status_code == 401:
            # Ne jamais renvoyer le jeton ni les détails d'auth à l'IA.
            raise SiteError("Le serveur MCP n'est pas autorisé par le site (jeton d'agent invalide ou absent).")
        if resp.status_code in (403, 404, 409):
            raise SiteError(_detail(resp) or "Refusé par le site.")
        if resp.status_code == 422:
            raise SiteError(f"Données refusées par le site : {_detail(resp)}")
        if resp.status_code >= 400:
            raise SiteError(f"Erreur du site (HTTP {resp.status_code}).")
        return resp.json()

    # ---------- Identité (décidée par le site, pas par l'IA) ----------

    @property
    def cached_me(self) -> dict | None:
        return self._me

    async def me(self) -> dict:
        if self._me is None:
            self._me = await self._request("GET", "/api/me")
        return self._me

    # ---------- Lecture ----------

    async def search_spots(self, query: str | None = None, region: str | None = None) -> list[dict]:
        params = {k: v for k, v in {"q": query, "region": region}.items() if v}
        return await self._request("GET", "/api/spots", params=params)

    async def get_spot(self, spot_id: str) -> dict:
        return await self._request("GET", f"/api/spots/{spot_id}")

    async def get_my_sessions(self, since: str | None = None) -> list[dict]:
        surfer_id = (await self.me())["id"]
        params = {"since": since} if since else {}
        return await self._request("GET", f"/api/surfers/{surfer_id}/sessions", params=params)

    async def get_report(self, report_id: str) -> dict:
        return await self._request("GET", f"/api/reports/{report_id}")

    # ---------- Écriture (le site vérifie l'autorisation et les doublons) ----------

    async def create_session(self, spot_id: str, day: str, duration_min: int) -> dict:
        body = {"spot_id": spot_id, "date": day, "duration_min": duration_min}
        return await self._request("POST", "/api/sessions", json=body)

    async def create_pending_report(self, spot_id: str, kind: str, description: str) -> dict:
        """Crée un signalement EN ATTENTE : seul l'humain connecté au site peut le confirmer."""
        body = {"spot_id": spot_id, "type": kind, "description": description}
        return await self._request("POST", "/api/reports", json=body)


def _detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return ""
    if isinstance(detail, list):  # erreurs de validation FastAPI
        return "; ".join(str(d.get("msg", d)) for d in detail)[:300]
    return str(detail or "")[:300]
