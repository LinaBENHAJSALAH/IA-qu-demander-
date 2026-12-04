"""Accès au site de la compétition « Surfrider 2046 » (https://surfrider-2046.fly.dev).

Le site expose une API JSON sous /api (celle qu'utilisent ses propres formulaires) :
  GET  /api/spots       liste des spots
  GET  /api/conditions  conditions de démo par spot (vagues, période, vent, eau)
  GET  /api/sessions    dernières sessions
  GET  /api/report      dernières observations
  GET  /api/impact      totaux calculés
  POST /api/sessions    {spot, minutes 5-600, rating 1-5, nickname, note}
  POST /api/report      {spot, kind, severity 1-5, items 0-999, note}

Le site n'a NI comptes NI confirmation : chaque POST est publié immédiatement dans une
base publique partagée. La confirmation humaine est donc faite par le serveur MCP
(voir surfrider_server.py), et le pseudo est fixé par la configuration, pas par l'IA.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx

from .site_client import SiteError

logging.getLogger("httpx").setLevel(logging.WARNING)

SURFRIDER_URL = os.environ.get("SURFRIDER_URL", "https://surfrider-2046.fly.dev").rstrip("/")
# Pseudo sous lequel les sessions sont publiées : choisi par l'humain dans la config, jamais par l'IA.
SURFRIDER_NICKNAME = os.environ.get("SURFRIDER_NICKNAME", "team-ia-mcp")[:24]
TIMEOUT_S = float(os.environ.get("SITE_TIMEOUT_S", "10"))
CACHE_S = 60  # spots et conditions changent rarement : on évite de marteler le site


class SurfriderClient:
    def __init__(self, base_url: str = SURFRIDER_URL) -> None:
        self.base_url = base_url
        self._http = httpx.AsyncClient(
            base_url=base_url, timeout=TIMEOUT_S, follow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "surf-mcp/2.1"},
        )
        self._cache: dict[str, tuple[float, Any]] = {}

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = await self._http.request(method, "/api" + path, **kwargs)
        except httpx.TimeoutException as exc:
            raise SiteError("Le site Surfrider 2046 ne répond pas (délai dépassé). Réessayez dans un instant.") from exc
        except httpx.HTTPError as exc:
            raise SiteError("Impossible de joindre le site Surfrider 2046.") from exc

        if resp.status_code == 429:
            raise SiteError("Le site limite les écritures (15 par minute). Réessayez dans une minute.")
        if resp.status_code == 413:
            raise SiteError("Requête trop grosse pour le site (4 Ko maximum).")
        if resp.status_code >= 400:
            try:
                body = resp.json()
                errors = body.get("errors") or [body.get("error") or f"HTTP {resp.status_code}"]
            except ValueError:
                errors = [f"HTTP {resp.status_code}"]
            raise SiteError("Refusé par le site : " + " · ".join(str(e)[:200] for e in errors[:5]))
        try:
            return resp.json()
        except ValueError as exc:
            raise SiteError("Réponse inattendue du site (pas du JSON).") from exc

    async def _cached(self, path: str) -> Any:
        hit = self._cache.get(path)
        if hit and time.monotonic() - hit[0] < CACHE_S:
            return hit[1]
        data = await self._request("GET", path)
        self._cache[path] = (time.monotonic(), data)
        return data

    # ---------- lecture ----------

    async def spots(self) -> list[dict]:
        return await self._cached("/spots")

    async def spot(self, spot_id: str) -> dict:
        for s in await self.spots():
            if s["id"] == spot_id:
                return s
        ids = ", ".join(s["id"] for s in await self.spots())
        raise SiteError(f"Spot inconnu : « {spot_id} ». Identifiants valides : {ids}.")

    async def conditions(self) -> dict[str, dict]:
        return await self._cached("/conditions")

    async def sessions(self) -> list[dict]:
        return await self._request("GET", "/sessions")

    async def reports(self) -> list[dict]:
        return await self._request("GET", "/report")

    async def impact(self) -> dict:
        return await self._request("GET", "/impact")

    # ---------- écriture (publiée immédiatement : appeler APRÈS la confirmation humaine) ----------
    # Même format que les formulaires du site : JSON dont les valeurs sont des chaînes.

    async def create_session(self, spot: str, minutes: int, rating: int, note: str = "") -> dict:
        body = {"spot": spot, "minutes": str(minutes), "rating": str(rating),
                "nickname": SURFRIDER_NICKNAME, "note": note}
        return await self._request("POST", "/sessions", json=body)

    async def create_report(self, spot: str, kind: str, severity: int, items: int, note: str = "") -> dict:
        body = {"spot": spot, "kind": kind, "severity": str(severity), "items": str(items), "note": note}
        return await self._request("POST", "/report", json=body)
