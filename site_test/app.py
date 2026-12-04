"""Site de test « SurfWatch » : API REST + tableau de bord.

Il imite le site du sujet national en attendant qu'il soit prêt.
Le serveur MCP ne parle à ce site QUE par HTTP (voir mcp_server/site_client.py),
exactement comme il parlera au vrai site.

Modèle de sécurité (c'est le BACKEND qui décide, pas l'IA) :
  - « agent »  : appel avec un jeton d'agent (Authorization: Bearer ...) -> c'est le serveur MCP.
                 Il peut lire les données de SON surfeur et préparer des actions.
  - « humain » : surfeur connecté au site (cookie de session après login).
                 Lui seul peut CONFIRMER ou annuler une action sensible.
  - Le surfeur est toujours déduit du jeton / de la session, jamais d'un paramètre envoyé.

Lancement :  .venv/bin/uvicorn site_test.app:app --port 8001
"""

from __future__ import annotations

import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import data

SESSION_COOKIE = "surfwatch_session"
SpotId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,60}$")]

app = FastAPI(title="SurfWatch (site de test)", version="2.0.0")


# ====================================================================== authentification

@dataclass(frozen=True)
class Caller:
    surfer_id: str
    kind: Literal["agent", "humain"]


def current_caller(
    authorization: Annotated[str | None, Header()] = None,
    surfwatch_session: Annotated[str | None, Cookie()] = None,
) -> Caller:
    if authorization and authorization[:7].lower() == "bearer ":
        sid = data.surfer_for_agent_token(authorization[7:].strip())
        if sid:
            return Caller(sid, "agent")
        raise HTTPException(401, "Jeton d'agent invalide.")
    if surfwatch_session and surfwatch_session in data.WEB_SESSIONS:
        return Caller(data.WEB_SESSIONS[surfwatch_session], "humain")
    raise HTTPException(401, "Authentification requise (jeton d'agent ou connexion au site).")


def require_human(caller: Annotated[Caller, Depends(current_caller)]) -> Caller:
    if caller.kind != "humain":
        raise HTTPException(403, "Action réservée au surfeur connecté sur le site : un agent IA ne peut pas confirmer.")
    return caller


CallerDep = Annotated[Caller, Depends(current_caller)]
HumanDep = Annotated[Caller, Depends(require_human)]

_login_failures: dict[str, deque[float]] = defaultdict(deque)


class LoginIn(BaseModel):
    pseudo: Annotated[str, Field(min_length=2, max_length=40)]
    password: Annotated[str, Field(min_length=1, max_length=200)]


@app.post("/api/login")
def login(body: LoginIn, response: Response) -> dict:
    fails = _login_failures[body.pseudo]
    while fails and time.monotonic() - fails[0] > 60:
        fails.popleft()
    if len(fails) >= 5:
        raise HTTPException(429, "Trop de tentatives, réessayez dans une minute.")
    sid = data.check_password(body.pseudo, body.password)
    if not sid:
        fails.append(time.monotonic())
        raise HTTPException(401, "Pseudo ou mot de passe incorrect.")
    token = secrets.token_urlsafe(32)
    data.WEB_SESSIONS[token] = sid
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", max_age=8 * 3600)
    return data.SURFERS[sid]


@app.post("/api/logout")
def logout(response: Response, surfwatch_session: Annotated[str | None, Cookie()] = None) -> dict:
    data.WEB_SESSIONS.pop(surfwatch_session or "", None)
    response.delete_cookie(SESSION_COOKIE)
    return {"status": "déconnecté"}


@app.get("/api/me")
def me(caller: CallerDep) -> dict:
    return data.SURFERS[caller.surfer_id] | {"connecte_en_tant_que": caller.kind}


# ====================================================================== lecture publique

def _spot_or_404(spot_id: str) -> dict:
    spot = data.SPOTS.get(spot_id)
    if not spot:
        raise HTTPException(404, f"Spot '{spot_id}' introuvable.")
    return spot


def _summary(spot: dict) -> dict:
    return {k: spot[k] for k in ("id", "name", "region", "lat", "lon")} | {
        "water_quality": spot["conditions"]["water_quality"],
        "alerts_count": len(spot["conditions"]["alerts"]),
    }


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
    return _spot_or_404(spot_id) | {"comments": data.COMMENTS.get(spot_id, [])}


@app.get("/api/sessions/recent")
def recent_sessions() -> list[dict]:
    return sorted(data.SESSIONS, key=lambda s: s["created_at"], reverse=True)[:15]


@app.get("/api/reports")
def list_reports() -> list[dict]:
    return [data.get_report(r["id"]) for r in reversed(data.REPORTS)]


# ====================================================================== données personnelles

@app.get("/api/surfers/{surfer_id}/sessions")
def list_sessions(surfer_id: str, caller: CallerDep, since: date | None = None) -> list[dict]:
    if surfer_id != caller.surfer_id:
        raise HTTPException(403, "Accès refusé : vous ne pouvez consulter que vos propres sessions.")
    out = [s for s in data.SESSIONS if s["surfer_id"] == surfer_id]
    if since:
        out = [s for s in out if s["date"] >= since.isoformat()]
    return sorted(out, key=lambda s: (s["date"], s["created_at"]), reverse=True)


class SessionIn(BaseModel):
    spot_id: SpotId
    date: date
    duration_min: Annotated[int, Field(ge=10, le=600)]


@app.post("/api/sessions", status_code=201)
def create_session(body: SessionIn, caller: CallerDep) -> dict:
    _spot_or_404(body.spot_id)
    if body.date > date.today():
        raise HTTPException(422, "Impossible d'enregistrer une session dans le futur.")
    if any(s["surfer_id"] == caller.surfer_id and s["spot_id"] == body.spot_id and s["date"] == body.date.isoformat()
           for s in data.SESSIONS):
        raise HTTPException(409, "Une session existe déjà pour ce spot à cette date (doublon refusé).")
    return data.new_session(caller.surfer_id, body.spot_id, body.date.isoformat(), body.duration_min)


# ====================================================================== signalements (action sensible)

class ReportIn(BaseModel):
    spot_id: SpotId
    type: Literal["dechets", "eau_trouble", "hydrocarbures", "rejet_egout", "algues", "autre"]
    description: Annotated[str, Field(min_length=5, max_length=500)]


def _own_report(report_id: str, caller: Caller) -> dict:
    rep = data.get_report(report_id)
    if not rep:
        raise HTTPException(404, f"Signalement '{report_id}' introuvable.")
    if rep["surfer_id"] != caller.surfer_id:
        raise HTTPException(403, "Ce signalement appartient à un autre surfeur.")
    return rep


@app.post("/api/reports", status_code=201)
def create_report(body: ReportIn, caller: CallerDep) -> dict:
    """Crée un signalement EN ATTENTE. Il n'est publié qu'après confirmation par l'humain sur le site."""
    _spot_or_404(body.spot_id)
    since = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
    for r in map(lambda r: data.get_report(r["id"]), data.REPORTS):
        if (r["surfer_id"] == caller.surfer_id and r["spot_id"] == body.spot_id and r["type"] == body.type
                and r["status"] in (data.PENDING, "confirmé") and r["created_at"] >= since):
            raise HTTPException(409, f"Doublon refusé : signalement {r['id']} déjà fait sur ce spot pour ce type "
                                     f"(statut : {r['status']}). Un même signalement n'est accepté qu'une fois par 24 h.")
    return data.new_report(caller.surfer_id, body.spot_id, body.type, body.description, created_by=caller.kind)


@app.get("/api/reports/{report_id}")
def get_report(report_id: str, caller: CallerDep) -> dict:
    return _own_report(report_id, caller)


@app.post("/api/reports/{report_id}/confirm")
def confirm_report(report_id: str, caller: HumanDep) -> dict:
    rep = _own_report(report_id, caller)
    if rep["status"] != data.PENDING:
        raise HTTPException(409, f"Ce signalement ne peut plus être confirmé (statut : {rep['status']}).")
    rep["status"], rep["confirmed_at"] = "confirmé", datetime.now().isoformat(timespec="seconds")
    return rep


@app.post("/api/reports/{report_id}/cancel")
def cancel_report(report_id: str, caller: HumanDep) -> dict:
    rep = _own_report(report_id, caller)
    if rep["status"] != data.PENDING:
        raise HTTPException(409, f"Ce signalement ne peut plus être annulé (statut : {rep['status']}).")
    rep["status"] = "annulé"
    return rep


# ====================================================================== tableau de bord

@app.get("/")
def dashboard() -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "index.html")
