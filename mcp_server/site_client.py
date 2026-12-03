"""Couche d'accès au site (siteClient).

C'est le SEUL fichier à adapter pour brancher le serveur MCP sur le vrai site du
sujet national : les tools ne connaissent que les méthodes ci-dessous et le format
de données « normalisé » qu'elles renvoient.

Pour passer du site de test au vrai site :
  1. changer SITE_API_URL (et SITE_API_KEY) dans l'environnement ;
  2. si les routes ou les noms de champs diffèrent, les adapter ici (méthodes + _normalize_*).
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

# Une ligne par requête HTTP noierait le journal d'audit : on ne garde que les problèmes.
logging.getLogger("httpx").setLevel(logging.WARNING)

SITE_API_URL = os.environ.get("SITE_API_URL", "http://127.0.0.1:8001").rstrip("/")
SITE_API_KEY = os.environ.get("SITE_API_KEY", "dev-site-key-change-me")
TIMEOUT_S = float(os.environ.get("SITE_TIMEOUT_S", "10"))


class SiteError(Exception):
    """Erreur lisible par l'IA (et par un humain)."""


class SiteClient:
    def __init__(self, base_url: str = SITE_API_URL, api_key: str = SITE_API_KEY) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=TIMEOUT_S,
            headers={"X-API-Key": api_key, "User-Agent": "surf-mcp/1.0"},
            follow_redirects=False,
        )

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = await self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise SiteError("Le site ne répond pas (délai dépassé). Réessayez dans un instant.") from exc
        except httpx.HTTPError as exc:
            raise SiteError("Impossible de joindre le site SurfWatch. Vérifiez qu'il est démarré.") from exc

        if resp.status_code == 404:
            raise SiteError(_detail(resp) or "Élément introuvable sur le site.")
        if resp.status_code in (401, 403):
            # Ne jamais renvoyer la clé ni les détails d'auth à l'IA.
            raise SiteError("Le serveur MCP n'est pas autorisé à écrire sur le site (clé d'API du site invalide).")
        if resp.status_code == 422:
            raise SiteError(f"Données refusées par le site : {_detail(resp)}")
        if resp.status_code >= 400:
            raise SiteError(f"Erreur du site (HTTP {resp.status_code}).")
        return resp.json()

    # ---------- Lecture ----------

    async def search_spots(self, query: str | None = None, region: str | None = None) -> list[dict]:
        params = {k: v for k, v in {"q": query, "region": region}.items() if v}
        return await self._request("GET", "/api/spots", params=params)

    async def get_spot(self, spot_id: str) -> dict:
        return await self._request("GET", f"/api/spots/{spot_id}")

    async def get_sessions(self, surfer_id: str, since: str | None = None) -> list[dict]:
        params = {"since": since} if since else {}
        return await self._request("GET", f"/api/surfers/{surfer_id}/sessions", params=params)

    async def list_reports(self) -> list[dict]:
        """Signalements existants (sert à refuser les doublons)."""
        return await self._request("GET", "/api/reports")

    # ---------- Écriture ----------

    async def create_session(self, surfer_id: str, spot_id: str, day: str, duration_min: int) -> dict:
        body = {"surfer_id": surfer_id, "spot_id": spot_id, "date": day, "duration_min": duration_min}
        return await self._request("POST", "/api/sessions", json=body)

    async def create_report(self, surfer_id: str, spot_id: str, kind: str, description: str) -> dict:
        body = {"surfer_id": surfer_id, "spot_id": spot_id, "type": kind, "description": description}
        return await self._request("POST", "/api/reports", json=body)


def _detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return ""
    if isinstance(detail, list):  # erreurs de validation FastAPI
        return "; ".join(str(d.get("msg", d)) for d in detail)[:300]
    return str(detail or "")[:300]
