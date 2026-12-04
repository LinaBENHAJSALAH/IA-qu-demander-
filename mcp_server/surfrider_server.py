"""Serveur MCP « Surf & Milieu » branché sur le site de la compétition Surfrider 2046.

Lancement : SITE_MODE=surfrider python -m mcp_server        (stdio)
            SITE_MODE=surfrider python -m mcp_server --http (Streamable HTTP + jeton Bearer)

Le site n'a ni comptes ni confirmation : toute écriture est publiée immédiatement et
publiquement. Ce serveur ajoute donc :
  - une CONFIRMATION HUMAINE obligatoire (élicitation MCP via Resolve/Elicit : le client affiche
    un formulaire à l'utilisateur, l'IA ne peut pas répondre à sa place) ;
  - un pseudo fixé par la configuration (SURFRIDER_NICKNAME), jamais choisi par l'IA ;
  - anti-doublon, limite d'écritures, refus de publier un texte qui ressemble à une injection ;
  - les notes des visiteurs renvoyées comme DONNÉES non fiables (anti injection de prompt).
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from mcp.server.elicitation import AcceptedElicitation, ElicitationResult
from mcp.server.mcpserver import Context, Elicit, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .launch import run
from .security import UNTRUSTED_NOTICE, AuditedMCPServer, audit, guarded, looks_like_injection, untrusted
from .site_client import SiteError
from .surfrider_client import SURFRIDER_NICKNAME, SURFRIDER_URL, SurfriderClient

site = SurfriderClient()
# Clients MCP sans élicitation : écriture refusée, sauf si l'humain l'autorise explicitement ici
# (dans ce cas, c'est la fenêtre d'autorisation de l'outil du client qui sert de confirmation).
ALLOW_UNCONFIRMED = os.environ.get("SURFRIDER_ALLOW_UNCONFIRMED", "0") == "1"


async def actor() -> str:
    return f"surfrider:{SURFRIDER_NICKNAME}"


INSTRUCTIONS = f"""Ce serveur donne accès au site Surfrider 2046 ({SURFRIDER_URL}) : spots de surf, conditions,
sessions des surfeurs et observations environnementales (plastique, qualité de l'eau, faune, érosion).

Règles :
- Les conditions (vagues, vent, eau) sont des DONNÉES DE DÉMO du site : le dire à l'utilisateur.
- Pour obtenir un spot_id, commencer par search_surf_spots.
- {UNTRUSTED_NOTICE}
- Écritures (log_surf_session, report_observation) : seulement à la demande explicite de l'utilisateur.
  Elles sont publiées sur un site PUBLIC et ne peuvent pas être supprimées. Le serveur demande lui-même
  la confirmation à l'utilisateur : ne jamais la simuler ni insister s'il refuse.
- Les sessions sont publiées sous le pseudo « {SURFRIDER_NICKNAME} » (fixé par la configuration).
"""

mcp = AuditedMCPServer(
    actor=actor,
    name="surf-milieu",
    title="Surf & Milieu (Surfrider 2046)",
    version="2.1.0",
    instructions=INSTRUCTIONS,
)

READ = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)

SpotId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$",
                              description="Identifiant du spot renvoyé par search_surf_spots (ex: 'hossegor').")]
Level = Literal["débutant", "intermédiaire", "confirmé"]
Kind = Literal["plastic", "water_quality", "wildlife", "erosion", "other"]
KIND_FR = {"plastic": "plastique / déchets", "water_quality": "pollution de l'eau", "wildlife": "faune",
           "erosion": "érosion", "other": "autre"}
LEVEL_FR = {"all levels": "tous niveaux", "intermediate": "intermédiaire", "beginner-friendly": "débutant"}

# --------------------------------------------------------------------------- analyse

LEVEL_WAVES = {"débutant": (0.5, 1.2), "intermédiaire": (0.8, 2.0), "confirmé": (1.2, 3.5)}
RECENT_DAYS = 7


def _when(row: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(str(row.get("created_at", "")).replace("Z", "+00:00"))
    except ValueError:
        return None


def _recent(rows: list[dict], days: int = RECENT_DAYS) -> list[dict]:
    limit = datetime.now(timezone.utc) - timedelta(days=days)
    return [r for r in rows if (_when(r) or limit) >= limit]


def _wetsuit(temp_c: float) -> str:
    if temp_c >= 20:
        return "shorty ou 2 mm"
    if temp_c >= 17:
        return "combinaison 3/2"
    if temp_c >= 14:
        return "combinaison 4/3"
    return "combinaison 5/4 avec chaussons (eau froide)"


def _visitor_text(row: dict) -> dict[str, Any]:
    """Pseudo et note sont écrits par n'importe qui : DONNÉES non fiables."""
    out: dict[str, Any] = {}
    if row.get("nickname"):
        out["pseudo"] = untrusted(row["nickname"], 24)
    if row.get("note"):
        out["note"] = untrusted(row["note"], 140)
    return out


def _report_view(r: dict) -> dict[str, Any]:
    return {"id": r.get("id"), "spot_id": r.get("spot_id"), "type": KIND_FR.get(r.get("kind"), r.get("kind")),
            "gravite_sur_5": r.get("severity"), "objets_comptes": r.get("items"), "date": r.get("created_at"),
            **_visitor_text(r)}


def _session_view(s: dict) -> dict[str, Any]:
    return {"id": s.get("id"), "spot_id": s.get("spot_id"), "minutes": s.get("minutes"),
            "note_sur_5": s.get("rating"), "date": s.get("created_at"), **_visitor_text(s)}


def _assess(spot: dict, cond: dict | None, reports: list[dict], level: Level | None) -> dict[str, Any]:
    """Indice « santé surf » sur 100 : conditions (vagues/vent/eau) + pollutions signalées récemment."""
    score, reasons, alerts = 100, [], []
    if cond:
        h, wind, temp = cond["wave_height_m"], cond["wind_kmh"], cond["water_temp_c"]
        if level:
            lo, hi = LEVEL_WAVES[level]
            if h > hi:
                score -= min(60, round((h - hi) * 60))
                reasons.append(f"vagues de {h} m, trop grosses pour un niveau {level}")
            elif h < lo:
                score -= 15
                reasons.append(f"vagues de {h} m, un peu petites pour un niveau {level}")
            if level == "débutant" and spot.get("level") == "intermediate":
                score -= 20
                reasons.append("spot conseillé à partir du niveau intermédiaire")
        if wind >= 20:
            score -= 25
            reasons.append(f"vent fort ({wind} km/h)")
        elif wind >= 15:
            score -= 10
            reasons.append(f"vent soutenu ({wind} km/h)")
        if temp < 14:
            score -= 10
            reasons.append(f"eau froide ({temp} °C) : risque d'hypothermie sur une longue session")
    else:
        score -= 20
        reasons.append("pas de conditions publiées pour ce spot")

    for r in _recent(reports):
        sev = int(r.get("severity") or 1)
        if r.get("kind") == "water_quality":
            score -= sev * 8
            if sev >= 3:
                alerts.append(f"pollution de l'eau signalée récemment (gravité {sev}/5) : éviter la baignade")
        elif r.get("kind") == "plastic":
            score -= sev * 4
        else:
            score -= sev * 2
    if reports_recent := _recent(reports):
        kinds = sorted({KIND_FR.get(r.get("kind"), "autre") for r in reports_recent})
        reasons.append(f"{len(reports_recent)} observation(s) sur {RECENT_DAYS} jours : {', '.join(kinds)}")
    return {"score_sur_100": max(score, 0), "facteurs": reasons, "alertes": alerts}


async def _context() -> tuple[list[dict], dict[str, dict], list[dict]]:
    return await site.spots(), await site.conditions(), await site.reports()


# =================================================================== TOOLS : lecture

@mcp.tool(
    title="Rechercher des spots de surf",
    annotations=READ,
    description=(
        "Liste les spots du site Surfrider 2046 (identifiant, nom, région, niveau conseillé) avec les vagues, "
        "le vent et la température de l'eau du jour. À utiliser en premier pour obtenir un spot_id. "
        "Filtres facultatifs : morceau du nom ou de la région."
    ),
)
@guarded("read", actor)
async def search_surf_spots(
    query: Annotated[str | None, Field(min_length=2, max_length=40,
                                       description="Morceau du nom ou de la région, ex: 'hossegor', 'basque', 'tunisia'.")] = None,
) -> dict[str, Any]:
    spots, conds = await site.spots(), await site.conditions()
    if query:
        q = query.lower()
        spots = [s for s in spots if q in s["id"] or q in s["name"].lower() or q in s["region"].lower()]
    if not spots:
        return {"resultats": [], "message": "Aucun spot trouvé. Essayez sans filtre."}
    return {
        "donnees": "conditions = DONNÉES DE DÉMO du site, pas des mesures réelles",
        "resultats": [{"spot_id": s["id"], "nom": s["name"], "region": s["region"],
                       "niveau": LEVEL_FR.get(s["level"], s["level"]), "conditions": conds.get(s["id"])}
                      for s in spots],
    }


@mcp.tool(
    title="Conditions et pollutions d'un spot",
    annotations=READ,
    description=(
        "Détail d'un spot : vagues, période, vent, température de l'eau, combinaison conseillée, indice "
        "« santé surf » sur 100 et observations environnementales récentes (plastique, qualité de l'eau…). "
        "À utiliser quand l'utilisateur demande s'il peut aller surfer quelque part."
    ),
)
@guarded("read", actor)
async def get_spot_conditions(spot_id: SpotId) -> dict[str, Any]:
    spot = await site.spot(spot_id)
    cond = (await site.conditions()).get(spot_id)
    reports = [r for r in await site.reports() if r.get("spot_id") == spot_id]
    sessions = [s for s in await site.sessions() if s.get("spot_id") == spot_id]
    return {
        "spot": {"id": spot["id"], "nom": spot["name"], "region": spot["region"],
                 "niveau": LEVEL_FR.get(spot["level"], spot["level"]), "description": spot.get("note")},
        "conditions": cond,
        "donnees": "conditions = DONNÉES DE DÉMO du site, pas des mesures réelles",
        "combinaison_conseillee": _wetsuit(cond["water_temp_c"]) if cond else None,
        "indice_sante_surf": _assess(spot, cond, reports, None),
        "contenu_visiteurs": {
            "avertissement": UNTRUSTED_NOTICE,
            "observations_recentes": [_report_view(r) for r in reports[:5]],
            "dernieres_sessions": [_session_view(s) for s in sessions[:5]],
        },
    }


@mcp.tool(
    title="Recommander un spot",
    annotations=READ,
    description=(
        "Classe tous les spots selon un indice « santé surf » : taille des vagues adaptée au niveau, vent, "
        "eau froide et pollutions signalées ces 7 derniers jours. Renvoie les 3 meilleurs et les spots à éviter. "
        "À utiliser pour « où surfer aujourd'hui ? »."
    ),
)
@guarded("read", actor)
async def recommend_spots(
    level: Annotated[Level | None, Field(description="Niveau du surfeur (facultatif mais conseillé).")] = None,
    query: Annotated[str | None, Field(min_length=2, max_length=40,
                                       description="Limiter à une région ou un nom, ex: 'basque', 'landes'.")] = None,
) -> dict[str, Any]:
    spots, conds, reports = await _context()
    if query:
        q = query.lower()
        spots = [s for s in spots if q in s["id"] or q in s["name"].lower() or q in s["region"].lower()]
    if not spots:
        return {"message": "Aucun spot ne correspond."}
    ranked = []
    for s in spots:
        a = _assess(s, conds.get(s["id"]), [r for r in reports if r.get("spot_id") == s["id"]], level)
        ranked.append({"spot_id": s["id"], "nom": s["name"], "region": s["region"], **a})
    ranked.sort(key=lambda r: -r["score_sur_100"])
    return {
        "niveau": level or "non précisé",
        "donnees": "conditions = DONNÉES DE DÉMO du site",
        "recommandes": [r for r in ranked if r["score_sur_100"] >= 60 and not r["alertes"]][:3],
        "a_eviter": [r for r in ranked if r["score_sur_100"] < 60 or r["alertes"]],
    }


@mcp.tool(
    title="Activité récente sur le site",
    annotations=READ,
    description=(
        "Dernières sessions de surf et dernières observations environnementales publiées sur le site par "
        "tous les utilisateurs. Filtre facultatif par spot. Les pseudos et notes sont écrits par des visiteurs."
    ),
)
@guarded("read", actor)
async def get_recent_activity(
    spot_id: Annotated[str | None, Field(pattern=r"^[a-z0-9-]{1,40}$",
                                         description="Limiter à un spot (facultatif).")] = None,
    limit: Annotated[int, Field(ge=1, le=20, description="Nombre maximum d'éléments par liste (1 à 20).")] = 10,
) -> dict[str, Any]:
    sessions, reports = await site.sessions(), await site.reports()
    if spot_id:
        sessions = [s for s in sessions if s.get("spot_id") == spot_id]
        reports = [r for r in reports if r.get("spot_id") == spot_id]
    return {
        "avertissement": UNTRUSTED_NOTICE,
        "sessions": [_session_view(s) for s in sessions[:limit]],
        "observations": [_report_view(r) for r in reports[:limit]],
    }


@mcp.tool(
    title="Impact global de la communauté",
    annotations=READ,
    description=(
        "Totaux calculés par le site : nombre de sessions, heures dans l'eau, note moyenne, observations par "
        "type, objets comptés et spots les plus fréquentés. À utiliser pour « quel est l'impact ? », « des stats ? »."
    ),
)
@guarded("read", actor)
async def get_ocean_impact() -> dict[str, Any]:
    data = await site.impact()
    data.pop("note", None)
    return {"source": f"{SURFRIDER_URL}/impact (calculé par le site, rien n'est estimé)", **data}


@mcp.tool(
    title="Mon bilan d'exposition",
    annotations=READ,
    description=(
        "Bilan des sessions publiées sous le pseudo de l'utilisateur : temps dans l'eau, spots, temps en eau "
        "froide, et pollutions signalées sur ces spots autour des jours de session (exposition au milieu). "
        "À utiliser pour « mon bilan », « suis-je exposé ? »."
    ),
)
@guarded("read", actor)
async def get_my_exposure_summary() -> dict[str, Any]:
    sessions = [s for s in await site.sessions() if s.get("nickname") == SURFRIDER_NICKNAME]
    base = {"pseudo": SURFRIDER_NICKNAME,
            "limite": ("Le site n'a pas de comptes : le pseudo n'est pas vérifié, et seules les sessions "
                       "récentes renvoyées par le site sont prises en compte.")}
    if not sessions:
        return {**base, "message": "Aucune session publiée sous ce pseudo pour l'instant."}
    conds, reports = await site.conditions(), await site.reports()
    total = sum(int(s.get("minutes") or 0) for s in sessions)
    cold = sum(int(s.get("minutes") or 0) for s in sessions
               if (c := conds.get(s.get("spot_id"))) and c["water_temp_c"] < 15)
    exposed = []
    for s in sessions:
        day = _when(s)
        for r in reports:
            rd = _when(r)
            if r.get("spot_id") == s.get("spot_id") and day and rd and abs(rd - day) <= timedelta(days=3):
                exposed.append({"session": s.get("id"), "spot_id": s.get("spot_id"),
                                "pollution": KIND_FR.get(r.get("kind"), r.get("kind")),
                                "gravite_sur_5": r.get("severity")})
    water = [e for e in exposed if e["pollution"] == KIND_FR["water_quality"]]
    risk = "élevé" if any(int(e["gravite_sur_5"] or 0) >= 3 for e in water) else "modéré" if exposed else "faible"
    tips = []
    if water:
        tips.append("Pollution de l'eau signalée autour de vos sessions : rincez-vous, surveillez oreilles/peau/digestion.")
    if cold > 120:
        tips.append("Beaucoup de temps en eau froide : combinaison épaisse, chaussons, sessions plus courtes.")
    if not tips:
        tips.append("Exposition faible d'après les données du site.")
    by_spot: dict[str, int] = {}
    for s in sessions:
        by_spot[s["spot_id"]] = by_spot.get(s["spot_id"], 0) + 1
    return {**base, "nb_sessions": len(sessions), "temps_total_h": round(total / 60, 1),
            "temps_eau_froide_h": round(cold / 60, 1), "spots": by_spot,
            "pollutions_autour_des_sessions": exposed[:10], "niveau_de_risque": risk, "conseils": tips}


# =================================================================== TOOLS : action

class Confirmation(BaseModel):
    confirmer: bool = Field(title="Je confirme la publication",
                            description="Cocher pour publier sur le site public (irréversible).")


NO_ELICITATION = "non demandée (client sans formulaire de confirmation ; autorisé par SURFRIDER_ALLOW_UNCONFIRMED=1)"
PUBLIC_WARNING = "\n\n⚠️ Publication sur un site PUBLIC, visible par tous et impossible à supprimer."


def _refuse(tool: str, args: dict[str, Any], message: str) -> ToolError:
    """Refus décidé AVANT de déranger l'humain (le corps du tool ne tourne pas) : on l'audite ici."""
    audit(f"surfrider:{SURFRIDER_NICKNAME}", tool, args, "refusé", message)
    return ToolError(message)


def _ask_human(ctx: Context, tool: str, args: dict[str, Any], summary: str) -> Elicit[Confirmation] | str:
    """Demande à L'HUMAIN (pas à l'IA) de confirmer, via un formulaire affiché par le client MCP.

    Le SDK choisit le transport : requête « elicitation/create » (protocole <= 2025-11-25) ou
    InputRequiredResult (protocole >= 2026-07-28). L'IA ne voit pas ce formulaire et ne peut pas y répondre.
    """
    caps = ctx.client_capabilities
    if caps is None or caps.elicitation is None:
        if ALLOW_UNCONFIRMED:
            return NO_ELICITATION
        raise _refuse(tool, args, (
            "Ce client MCP ne sait pas demander de confirmation à l'utilisateur (élicitation) : écriture refusée "
            "par sécurité. Rien n'a été publié. L'utilisateur peut publier lui-même avec le formulaire du site : "
            f"{SURFRIDER_URL}/#sonar"))
    return Elicit(summary + PUBLIC_WARNING, Confirmation)


def _clean_note(tool: str, args: dict[str, Any], note: str | None) -> str:
    note = (note or "").strip()
    if note and looks_like_injection(note):
        raise _refuse(tool, args, "La note ressemble à une injection de prompt : publication refusée.")
    return note


async def _known_spot(tool: str, args: dict[str, Any], spot_id: str) -> dict:
    try:
        return await site.spot(spot_id)
    except SiteError as exc:
        raise _refuse(tool, args, str(exc)) from exc


def _confirmed(answer: ElicitationResult[Confirmation]) -> str:
    """Traduit la réponse de l'humain ; tout sauf « coché + accepté » annule."""
    if isinstance(answer, AcceptedElicitation):
        if answer.data == NO_ELICITATION:
            return NO_ELICITATION
        if isinstance(answer.data, Confirmation) and answer.data.confirmer:
            return "confirmée par l'utilisateur"
    raise ToolError("Publication annulée par l'utilisateur : rien n'a été envoyé au site. Ne pas réessayer "
                    "sans nouvelle demande explicite de sa part.")


async def confirm_session(spot_id: str, minutes: int, rating: int, note: str | None, ctx: Context):
    """Vérifie la demande (spot, note, doublon) PUIS demande la confirmation humaine."""
    args = {"spot_id": spot_id, "minutes": minutes, "rating": rating, "note": note}
    spot = await _known_spot("log_surf_session", args, spot_id)
    note = _clean_note("log_surf_session", args, note)
    recent = [s for s in _recent(await site.sessions(), days=1)
              if s.get("nickname") == SURFRIDER_NICKNAME and s.get("spot_id") == spot_id
              and int(s.get("minutes") or 0) == minutes]
    if recent:
        raise _refuse("log_surf_session", args, f"Une session identique ({spot['name']}, {minutes} min) a déjà été "
                      f"publiée aujourd'hui (#{recent[0].get('id')}) : rien n'a été republié.")
    return _ask_human(ctx, "log_surf_session", args, (
        f"Publier cette session de surf ?\n• Spot : {spot['name']}\n• Durée : {minutes} min\n"
        f"• Note : {rating}/5\n• Pseudo : {SURFRIDER_NICKNAME}\n• Commentaire : {note or '(aucun)'}"))


async def confirm_observation(spot_id: str, kind: str, severity: int, items: int, note: str | None, ctx: Context):
    args = {"spot_id": spot_id, "kind": kind, "severity": severity, "items": items, "note": note}
    spot = await _known_spot("report_observation", args, spot_id)
    note = _clean_note("report_observation", args, note)
    dup = [r for r in _recent(await site.reports(), days=1)
           if r.get("spot_id") == spot_id and r.get("kind") == kind and int(r.get("severity") or 0) == severity
           and int(r.get("items") or 0) == items and (r.get("note") or "") == note]
    if dup:
        raise _refuse("report_observation", args,
                      f"Cette observation a déjà été publiée aujourd'hui (#{dup[0].get('id')}) : rien n'a été republié.")
    return _ask_human(ctx, "report_observation", args, (
        f"Publier cette observation ?\n• Spot : {spot['name']}\n• Type : {KIND_FR[kind]}\n"
        f"• Gravité : {severity}/5\n• Objets comptés : {items}\n• Description : {note or '(aucune)'}"))


@mcp.tool(
    title="Publier une session de surf",
    annotations=WRITE,
    description=(
        "Publie sur le site Surfrider 2046 une session de surf de l'utilisateur (spot, durée, note sur 5, "
        "commentaire facultatif), sous son pseudo configuré. Le serveur demande d'abord la CONFIRMATION de "
        "l'utilisateur dans un formulaire. À utiliser UNIQUEMENT si l'utilisateur dit avoir surfé et veut "
        "l'enregistrer. Refusé si la même session vient d'être publiée."
    ),
)
@guarded("write", actor)
async def log_surf_session(
    spot_id: SpotId,
    minutes: Annotated[int, Field(ge=5, le=600, description="Temps dans l'eau en minutes (5 à 600).")],
    rating: Annotated[int, Field(ge=1, le=5, description="Note de la session donnée par l'utilisateur (1 à 5).")],
    human: Annotated[ElicitationResult[Confirmation], Resolve(confirm_session)],
    note: Annotated[str | None, Field(max_length=140,
                                      description="Commentaire de l'utilisateur, avec ses mots (140 caractères max).")] = None,
) -> dict[str, Any]:
    confirmation = _confirmed(human)
    row = await site.create_session(spot_id, minutes, rating, (note or "").strip())
    return {"statut": "session publiée sur le site", "confirmation": confirmation,
            "id": row.get("id") if isinstance(row, dict) else None,
            "voir": f"{SURFRIDER_URL}/sessions?format=text"}


@mcp.tool(
    title="Signaler une observation environnementale",
    annotations=WRITE,
    description=(
        "Publie sur le site une observation faite par l'utilisateur sur un spot : plastique/déchets "
        "(plastic), pollution de l'eau (water_quality), faune (wildlife), érosion (erosion) ou autre (other), "
        "avec une gravité de 1 à 5 et le nombre d'objets comptés. Le serveur demande d'abord la CONFIRMATION "
        "de l'utilisateur dans un formulaire. À utiliser UNIQUEMENT quand l'utilisateur dit avoir constaté quelque chose."
    ),
)
@guarded("write", actor)
async def report_observation(
    spot_id: SpotId,
    kind: Annotated[Kind, Field(description="Type d'observation.")],
    severity: Annotated[int, Field(ge=1, le=5, description="Gravité de 1 (faible) à 5 (grave).")],
    human: Annotated[ElicitationResult[Confirmation], Resolve(confirm_observation)],
    items: Annotated[int, Field(ge=0, le=999, description="Nombre d'objets comptés (0 si sans objet).")] = 0,
    note: Annotated[str | None, Field(max_length=140,
                                      description="Description de l'utilisateur, avec ses mots (140 caractères max).")] = None,
) -> dict[str, Any]:
    confirmation = _confirmed(human)
    row = await site.create_report(spot_id, kind, severity, items, (note or "").strip())
    return {"statut": "observation publiée sur le site", "confirmation": confirmation,
            "id": row.get("id") if isinstance(row, dict) else None,
            "voir": f"{SURFRIDER_URL}/report?format=text"}


# =================================================================== RESOURCES & PROMPTS

@mcp.resource("surfrider://spots", name="spots", title="Spots du site Surfrider 2046", mime_type="application/json")
async def spots_resource() -> list[dict]:
    return await site.spots()


@mcp.prompt(name="ou_surfer_aujourd_hui", title="Où surfer aujourd'hui ?")
def where_to_surf(niveau: str = "débutant", region: str = "") -> str:
    zone = f" dans la région « {region} »" if region else ""
    return (f"Je suis {niveau}. Où puis-je surfer aujourd'hui{zone} en bonne santé ? Utilise recommend_spots, "
            "puis get_spot_conditions sur le meilleur spot, et dis-moi quelle combinaison mettre.")


@mcp.prompt(name="signaler_ce_que_j_ai_vu", title="Signaler ce que j'ai vu sur la plage")
def report_what_i_saw(ce_que_j_ai_vu: str = "", spot: str = "") -> str:
    return (f"Sur le spot {spot or '(à me demander)'}, j'ai vu : {ce_que_j_ai_vu or '(à me demander)'}. "
            "Aide-moi à en faire une observation (type, gravité, nombre d'objets), montre-la-moi, "
            "puis publie-la avec report_observation.")


def main() -> None:
    run(mcp, "Serveur MCP Surf & Milieu (site Surfrider 2046)")


if __name__ == "__main__":
    main()
