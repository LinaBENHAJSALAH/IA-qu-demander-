"""Site de test « SurfWatch » : API REST + tableau de bord.

Il imite le site du sujet national en attendant qu'il soit prêt.
Le serveur MCP ne parle à ce site QUE par HTTP (voir mcp_server/site_client.py),
exactement comme il parlera au vrai site.

Lancement :  .venv/bin/uvicorn site_test.app:app --port 8001
"""

from __future__ import annotations

import os
import secrets
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import data

SITE_API_KEY = os.environ.get("SITE_API_KEY", "dev-site-key-change-me")
SpotId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,60}$")]

app = FastAPI(title="SurfWatch (site de test)", version="1.0.0")


def require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    """Les écritures exigent la clé d'API du site (comme le ferait le vrai backend)."""
    if not x_api_key or not secrets.compare_digest(x_api_key, SITE_API_KEY):
        raise HTTPException(status_code=401, detail="Clé d'API invalide ou absente (en-tête X-API-Key).")


def _spot_or_404(spot_id: str) -> dict:
    spot = data.SPOTS.get(spot_id)
    if not spot:
        raise HTTPException(status_code=404, detail=f"Spot '{spot_id}' introuvable.")
    return spot


def _summary(spot: dict) -> dict:
    return {k: spot[k] for k in ("id", "name", "region", "lat", "lon")} | {
        "water_quality": spot["conditions"]["water_quality"],
        "alerts_count": len(spot["conditions"]["alerts"]),
    }


# ---------- Lecture ----------

@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "date": date.today().isoformat()}


@app.get("/api/spots")
def list_spots(q: Annotated[str | None, Query(max_length=60)] = None,
               region: Annotated[str | None, Query(max_length=40)] = None) -> list[dict]:
    spots = data.SPOTS.values()
    if q:
        spots = [s for s in spots if q.lower() in s["name"].lower() or q.lower() in s["id"]]
    if region:
        spots = [s for s in spots if s["region"].lower() == region.lower()]
    return [_summary(s) for s in spots]


@app.get("/api/spots/{spot_id}")
def get_spot(spot_id: str) -> dict:
    spot = _spot_or_404(spot_id)
    return spot | {"comments": data.COMMENTS.get(spot_id, [])}


@app.get("/api/surfers/{surfer_id}")
def get_surfer(surfer_id: str) -> dict:
    surfer = data.SURFERS.get(surfer_id)
    if not surfer:
        raise HTTPException(status_code=404, detail="Surfeur introuvable.")
    return surfer


@app.get("/api/surfers/{surfer_id}/sessions")
def list_sessions(surfer_id: str, since: date | None = None) -> list[dict]:
    if surfer_id not in data.SURFERS:
        raise HTTPException(status_code=404, detail="Surfeur introuvable.")
    out = [s for s in data.SESSIONS if s["surfer_id"] == surfer_id]
    if since:
        out = [s for s in out if s["date"] >= since.isoformat()]
    return sorted(out, key=lambda s: s["date"], reverse=True)


@app.get("/api/reports")
def list_reports() -> list[dict]:
    return list(reversed(data.REPORTS))


@app.get("/api/sessions/recent")
def recent_sessions() -> list[dict]:
    return sorted(data.SESSIONS, key=lambda s: s["created_at"], reverse=True)[:15]


# ---------- Écriture (clé d'API requise) ----------

class SessionIn(BaseModel):
    surfer_id: Annotated[str, Field(pattern=r"^s\d{1,6}$")]
    spot_id: SpotId
    date: date
    duration_min: Annotated[int, Field(ge=10, le=600)]


class ReportIn(BaseModel):
    surfer_id: Annotated[str, Field(pattern=r"^s\d{1,6}$")]
    spot_id: SpotId
    type: Literal["dechets", "eau_trouble", "hydrocarbures", "rejet_egout", "algues", "autre"]
    description: Annotated[str, Field(min_length=5, max_length=500)]


@app.post("/api/sessions", status_code=201, dependencies=[Depends(require_api_key)])
def create_session(body: SessionIn) -> dict:
    if body.surfer_id not in data.SURFERS:
        raise HTTPException(status_code=404, detail="Surfeur introuvable.")
    _spot_or_404(body.spot_id)
    if body.date > date.today():
        raise HTTPException(status_code=422, detail="Impossible d'enregistrer une session dans le futur.")
    return data.new_session(body.surfer_id, body.spot_id, body.date.isoformat(), body.duration_min)


@app.post("/api/reports", status_code=201, dependencies=[Depends(require_api_key)])
def create_report(body: ReportIn) -> dict:
    if body.surfer_id not in data.SURFERS:
        raise HTTPException(status_code=404, detail="Surfeur introuvable.")
    _spot_or_404(body.spot_id)
    return data.new_report(body.surfer_id, body.spot_id, body.type, body.description)


# ---------- Tableau de bord ----------

@app.get("/")
def dashboard() -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "index.html")
