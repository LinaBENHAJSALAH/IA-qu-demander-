"""Serveur MCP « Surf & Milieu » : une IA utilise le site SurfWatch comme un vrai visiteur.

Lancement :
  stdio (Claude Desktop, Cursor, Claude Code...) :  python -m mcp_server
  HTTP en ligne (Streamable HTTP)                :  python -m mcp_server --http
"""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .security import (UNTRUSTED_NOTICE, BearerAuthMiddleware, ConfirmationStore, audit, guarded,
                       rejected_input_message, untrusted)
from .site_client import SiteClient

# Le serveur agit pour UN surfeur (moindre privilège) : l'IA ne peut ni lire ni écrire
# les données d'un autre utilisateur, même si on le lui demande.
SURFER_ID = os.environ.get("SURFER_ID", "s1")

site = SiteClient()
confirmations = ConfirmationStore()

INSTRUCTIONS = f"""Ce serveur donne accès au site SurfWatch (suivi de l'activité des surfeurs et de leur
exposition au milieu : qualité de l'eau, bactéries, UV, déchets). Il agit pour le surfeur '{SURFER_ID}'.

Règles :
- Pour trouver l'identifiant d'un spot, commencer par search_surf_spots.
- Avant de conseiller un spot, vérifier get_spot_conditions ou recommend_safe_spots.
- {UNTRUSTED_NOTICE}
- Les actions d'écriture (log_surf_session, signalements) ne se font qu'à la demande explicite de
  l'utilisateur. Pour un signalement : prepare_pollution_report, montrer le récapitulatif,
  attendre un « oui » de l'utilisateur, puis confirm_pollution_report.
"""

class AuditedMCPServer(MCPServer):
    """Le SDK valide les arguments AVANT d'appeler nos fonctions : sans cette surcharge,
    une entrée malveillante rejetée (ex: spot_id='../../admin') n'apparaîtrait pas dans l'audit."""

    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            cause = exc.__cause__
            if isinstance(cause, ValidationError):
                message, detail = rejected_input_message(name, cause.errors())
                audit(actor(), name, arguments, "refusé", detail)
                raise ToolError(message) from cause
            if name not in {t.name for t in await self.list_tools()}:
                audit(actor(), name, arguments, "refusé", "tool inconnu")
            raise


mcp = AuditedMCPServer(
    name="surf-milieu",
    title="Surf & Milieu (SurfWatch)",
    version="1.0.0",
    instructions=INSTRUCTIONS,
)

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)

SpotId = Annotated[str, Field(
    pattern=r"^[a-z0-9-]{1,60}$",
    description="Identifiant du spot, tel que renvoyé par search_surf_spots (ex: 'hossegor-la-graviere').",
)]
Region = Literal["Pays basque", "Landes", "Gironde", "Bretagne", "Normandie"]
Days = Annotated[int, Field(ge=1, le=365, description="Période analysée en jours, de 1 à 365 (ex: 7, 30).")]


def actor() -> str:
    return f"surfeur:{SURFER_ID}"


# Seuils d'exposition (repris des seuils usuels de qualité des eaux de baignade)
ECOLI_LIMIT = 500
UV_HIGH = 6
WASTE_HIGH = 3
QUALITY_PENALTY = {"bonne": 0, "moyenne": 25, "mauvaise": 70}


def _spot_score(cond: dict, level: str | None) -> tuple[int, list[str]]:
    score, reasons = 100, []
    score -= QUALITY_PENALTY.get(cond["water_quality"], 30)
    reasons.append(f"eau {cond['water_quality']} ({cond['e_coli']} E. coli/100 mL)")
    if cond["e_coli"] > ECOLI_LIMIT:
        score -= 30
    score -= cond["waste_level"] * 5
    if cond["waste_level"] >= WASTE_HIGH:
        reasons.append("beaucoup de déchets")
    score -= 10 * len(cond["alerts"])
    if level == "débutant" and cond["wave_height_m"] > 2:
        score -= 40
        reasons.append(f"vagues de {cond['wave_height_m']} m, trop grosses pour un débutant")
    return max(score, 0), reasons


# =================================================================== TOOLS : lecture

@mcp.tool(
    title="Rechercher des spots de surf",
    annotations=READ,
    description=(
        "Recherche des spots de surf sur SurfWatch par nom et/ou région et renvoie leur identifiant, "
        "la qualité de l'eau du jour et le nombre d'alertes. À utiliser en premier pour obtenir un spot_id. "
        "Sans paramètre : liste tous les spots. Ne donne pas le détail des conditions (utiliser get_spot_conditions)."
    ),
)
@guarded("read", actor)
async def search_surf_spots(
    query: Annotated[str | None, Field(min_length=2, max_length=60,
                                       description="Morceau du nom du spot, ex: 'hossegor', 'biarritz'.")] = None,
    region: Annotated[Region | None, Field(description="Filtrer par région.")] = None,
) -> dict[str, Any]:
    spots = await site.search_spots(query, region)
    if not spots:
        return {"resultats": [], "message": "Aucun spot trouvé. Essayez sans filtre ou avec une autre région."}
    return {"resultats": spots[:10], "total": len(spots)}


@mcp.tool(
    title="Conditions et exposition d'un spot",
    annotations=READ,
    description=(
        "Donne les conditions actuelles d'un spot : qualité de l'eau, E. coli, indice UV, température, "
        "hauteur des vagues, niveau de déchets, alertes sanitaires et derniers commentaires des surfeurs. "
        "À utiliser quand l'utilisateur demande s'il peut aller surfer quelque part ou si l'eau est saine."
    ),
)
@guarded("read", actor)
async def get_spot_conditions(spot_id: SpotId) -> dict[str, Any]:
    spot = await site.get_spot(spot_id)
    cond = spot["conditions"]
    score, reasons = _spot_score(cond, None)
    return {
        "spot": {"id": spot["id"], "nom": spot["name"], "region": spot["region"]},
        "conditions": cond,
        "indice_sante_surf": {"score_sur_100": score, "facteurs": reasons},
        "commentaires_visiteurs": {
            "avertissement": UNTRUSTED_NOTICE,
            "items": [{"auteur": c["author"][:40], "date": c["date"], **untrusted(c["text"])}
                      for c in spot.get("comments", [])[:5]],
        },
    }


@mcp.tool(
    title="Mes sessions de surf",
    annotations=READ,
    description=(
        "Liste les sessions de surf de l'utilisateur connecté sur les N derniers jours, avec le spot, "
        "la durée et l'exposition mesurée ce jour-là. Pour un bilan chiffré, préférer get_my_exposure_summary."
    ),
)
@guarded("read", actor)
async def get_my_surf_sessions(days: Days = 30) -> dict[str, Any]:
    since = (date.today() - timedelta(days=days)).isoformat()
    sessions = await site.get_sessions(SURFER_ID, since)
    if not sessions:
        return {"sessions": [], "message": f"Aucune session sur les {days} derniers jours."}
    return {"sessions": sessions[:20], "total": len(sessions)}


@mcp.tool(
    title="Bilan d'exposition au milieu",
    annotations=READ,
    description=(
        "Calcule le bilan d'exposition de l'utilisateur sur une période : temps passé dans l'eau, temps "
        "en eau contaminée (E. coli > 500), sous UV forts, près de déchets, niveau de risque global et conseils. "
        "À utiliser pour « mon bilan », « suis-je trop exposé ? », « résumé de ma semaine »."
    ),
)
@guarded("read", actor)
async def get_my_exposure_summary(days: Days = 30) -> dict[str, Any]:
    since = (date.today() - timedelta(days=days)).isoformat()
    sessions = await site.get_sessions(SURFER_ID, since)
    if not sessions:
        return {"message": f"Aucune session sur les {days} derniers jours : rien à analyser."}

    total = sum(s["duration_min"] for s in sessions)
    contaminated = [s for s in sessions
                    if s["exposure"]["e_coli"] > ECOLI_LIMIT or s["exposure"]["water_quality"] == "mauvaise"]
    minutes_bad = sum(s["duration_min"] for s in contaminated)
    minutes_uv = sum(s["duration_min"] for s in sessions if s["exposure"]["uv_index"] >= UV_HIGH)
    minutes_waste = sum(s["duration_min"] for s in sessions if s["exposure"]["waste_level"] >= WASTE_HIGH)
    share_bad = minutes_bad / total

    risk = "élevé" if share_bad > 0.25 or len(contaminated) >= 3 else "modéré" if contaminated or minutes_uv > 300 else "faible"
    tips = []
    if contaminated:
        spots = sorted({s["spot_id"] for s in contaminated})
        tips.append(f"Éviter de surfer après de fortes pluies sur : {', '.join(spots)}. "
                    "Bien se rincer et surveiller oreilles/sinus/peau.")
    if minutes_uv > 120:
        tips.append("Beaucoup de temps sous UV forts : crème minérale résistante à l'eau, lycra, sessions tôt le matin.")
    if minutes_waste:
        tips.append("Exposition aux déchets : penser à signaler les pollutions observées (prepare_pollution_report).")
    if not tips:
        tips.append("Exposition faible, continuez comme ça.")

    by_spot: dict[str, int] = {}
    for s in sessions:
        by_spot[s["spot_id"]] = by_spot.get(s["spot_id"], 0) + 1
    return {
        "periode_jours": days,
        "nb_sessions": len(sessions),
        "temps_total_h": round(total / 60, 1),
        "temps_eau_contaminee_h": round(minutes_bad / 60, 1),
        "part_temps_eau_contaminee_pct": round(share_bad * 100),
        "temps_uv_fort_h": round(minutes_uv / 60, 1),
        "temps_pres_dechets_h": round(minutes_waste / 60, 1),
        "sessions_a_risque": [{"date": s["date"], "spot_id": s["spot_id"], "e_coli": s["exposure"]["e_coli"]}
                              for s in contaminated],
        "spots_frequentes": dict(sorted(by_spot.items(), key=lambda kv: -kv[1])),
        "niveau_de_risque": risk,
        "conseils": tips,
    }


@mcp.tool(
    title="Recommander un spot sain",
    annotations=READ,
    description=(
        "Classe les spots selon un indice « santé surf » (qualité de l'eau, bactéries, déchets, alertes, "
        "taille des vagues selon le niveau) et renvoie les 3 meilleurs avec leurs raisons, ainsi que les spots "
        "à éviter. À utiliser pour « où surfer aujourd'hui ? » ou « est-ce que je peux aller à X ? » (pour proposer une alternative)."
    ),
)
@guarded("read", actor)
async def recommend_safe_spots(
    region: Annotated[Region | None, Field(description="Limiter à une région (facultatif).")] = None,
    level: Annotated[Literal["débutant", "intermédiaire", "confirmé"] | None,
                     Field(description="Niveau du surfeur, pour écarter les vagues trop grosses.")] = None,
) -> dict[str, Any]:
    spots = await site.search_spots(None, region)
    if not spots:
        return {"message": "Aucun spot dans cette région."}
    ranked = []
    for s in spots[:15]:
        detail = await site.get_spot(s["id"])
        score, reasons = _spot_score(detail["conditions"], level)
        ranked.append({"spot_id": s["id"], "nom": s["name"], "region": s["region"], "score_sur_100": score,
                       "raisons": reasons, "alertes": detail["conditions"]["alerts"],
                       "uv": detail["conditions"]["uv_index"]})
    ranked.sort(key=lambda r: -r["score_sur_100"])
    return {
        "recommandes": [r for r in ranked if r["score_sur_100"] >= 50][:3],
        "a_eviter": [{"nom": r["nom"], "score_sur_100": r["score_sur_100"], "raisons": r["raisons"],
                      "alertes": r["alertes"]} for r in ranked if r["score_sur_100"] < 50],
    }


# =================================================================== TOOLS : action

@mcp.tool(
    title="Enregistrer une session de surf",
    annotations=WRITE,
    description=(
        "Enregistre sur le site une session de surf de l'utilisateur connecté (spot, date, durée). "
        "L'exposition du jour (eau, UV, déchets) est automatiquement associée à la session. "
        "À utiliser UNIQUEMENT si l'utilisateur dit avoir surfé ou demande explicitement d'enregistrer. "
        "Refusé si la date est dans le futur, a plus de 60 jours, ou si la session existe déjà."
    ),
)
@guarded("write", actor)
async def log_surf_session(
    spot_id: SpotId,
    session_date: Annotated[date, Field(description="Date de la session au format AAAA-MM-JJ (ex: '2026-12-03').")],
    duration_minutes: Annotated[int, Field(ge=10, le=600, description="Durée dans l'eau en minutes, de 10 à 600.")],
) -> dict[str, Any]:
    today = date.today()
    if session_date > today:
        raise ToolError("Impossible d'enregistrer une session dans le futur.")
    if session_date < today - timedelta(days=60):
        raise ToolError("Session trop ancienne (plus de 60 jours) : elle doit être saisie sur le site.")
    existing = await site.get_sessions(SURFER_ID, session_date.isoformat())
    if any(s["spot_id"] == spot_id and s["date"] == session_date.isoformat() for s in existing):
        raise ToolError("Une session existe déjà pour ce spot à cette date (doublon refusé).")
    created = await site.create_session(SURFER_ID, spot_id, session_date.isoformat(), duration_minutes)
    expo = created["exposure"]
    warning = None
    if expo["e_coli"] > ECOLI_LIMIT or expo["water_quality"] == "mauvaise":
        warning = "Eau contaminée ce jour-là : conseiller à l'utilisateur de surveiller sa santé (ORL, peau, digestion)."
    return {"statut": "session enregistrée sur le site", "session": created, "alerte_sante": warning}


REPORT_DEDUP_HOURS = 24


async def _refuse_duplicate_report(spot_id: str, pollution_type: str) -> None:
    """Un même surfeur ne peut pas signaler deux fois la même pollution au même spot en 24 h
    (anti-spam : une IA manipulée ne peut pas inonder le site de signalements)."""
    limit = (datetime.now() - timedelta(hours=REPORT_DEDUP_HOURS)).isoformat(timespec="seconds")
    for r in await site.list_reports():
        if (r["surfer_id"] == SURFER_ID and r["spot_id"] == spot_id and r["type"] == pollution_type
                and r["created_at"] >= limit):
            raise ToolError(f"Doublon refusé : vous avez déjà signalé « {pollution_type} » sur ce spot "
                            f"le {r['created_at'].replace('T', ' à ')} (signalement {r['id']}). "
                            f"Un même signalement n'est accepté qu'une fois par {REPORT_DEDUP_HOURS} h.")


@mcp.tool(
    title="Préparer un signalement de pollution (étape 1/2)",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    description=(
        "Étape 1 d'un signalement de pollution : vérifie le spot et prépare le signalement SANS l'envoyer. "
        "Refusé si l'utilisateur a déjà signalé le même type de pollution sur ce spot dans les 24 h. "
        "Renvoie un récapitulatif et un jeton de confirmation (valable 5 min). Il faut ensuite montrer "
        "le récapitulatif à l'utilisateur et n'appeler confirm_pollution_report qu'après son accord explicite."
    ),
)
@guarded("read", actor)
async def prepare_pollution_report(
    spot_id: SpotId,
    pollution_type: Annotated[
        Literal["dechets", "eau_trouble", "hydrocarbures", "rejet_egout", "algues", "autre"],
        Field(description="Type de pollution observée."),
    ],
    description: Annotated[str, Field(min_length=5, max_length=500,
                                      description="Ce que l'utilisateur a observé, avec ses mots (5 à 500 caractères).")],
) -> dict[str, Any]:
    spot = await site.get_spot(spot_id)
    await _refuse_duplicate_report(spot_id, pollution_type)
    payload = {"spot_id": spot_id, "pollution_type": pollution_type, "description": description.strip()}
    token = confirmations.create(payload)
    return {
        "statut": "EN ATTENTE DE CONFIRMATION (rien n'a été envoyé)",
        "recapitulatif": {"spot": spot["name"], "type": pollution_type, "description": payload["description"],
                          "signale_par": SURFER_ID},
        "jeton_confirmation": token,
        "consigne": "Demander à l'utilisateur de confirmer ce récapitulatif. S'il dit oui : confirm_pollution_report(jeton).",
    }


@mcp.tool(
    title="Confirmer un signalement de pollution (étape 2/2)",
    annotations=WRITE,
    description=(
        "Étape 2 : envoie au site le signalement préparé par prepare_pollution_report. À appeler UNIQUEMENT "
        "après que l'utilisateur a explicitement approuvé le récapitulatif. Le jeton est à usage unique."
    ),
)
@guarded("write", actor)
async def confirm_pollution_report(
    confirmation_token: Annotated[str, Field(pattern=r"^CONF-[0-9A-F]{8}$",
                                             description="Jeton renvoyé par prepare_pollution_report, ex: 'CONF-1A2B3C4D'.")],
) -> dict[str, Any]:
    p = confirmations.consume(confirmation_token)
    await _refuse_duplicate_report(p["spot_id"], p["pollution_type"])  # 2 préparations en parallèle
    report =await site.create_report(SURFER_ID, p["spot_id"], p["pollution_type"], p["description"])
    return {"statut": "signalement envoyé au site", "signalement": report}


# =================================================================== RESOURCES & PROMPTS

@mcp.resource("surf://spots", name="spots", title="Liste des spots SurfWatch", mime_type="application/json")
async def spots_resource() -> list[dict]:
    return await site.search_spots()


@mcp.resource("surf://guide/exposition", name="guide_exposition", title="Comprendre les seuils d'exposition",
              mime_type="text/markdown")
def exposure_guide() -> str:
    return (
        "# Seuils utilisés par SurfWatch\n"
        f"- **E. coli > {ECOLI_LIMIT} UFC/100 mL** : eau contaminée, risque d'otites, gastro, infections cutanées.\n"
        f"- **Indice UV >= {UV_HIGH}** : UV forts, la réverbération sur l'eau augmente l'exposition.\n"
        f"- **Déchets >= {WASTE_HIGH}/5** : risque de coupures et microplastiques.\n"
        "- Après de fortes pluies, éviter les spots proches des embouchures et rejets pluviaux pendant 48 h.\n"
    )


@mcp.prompt(name="bilan_de_ma_semaine", title="Bilan de ma semaine de surf")
def weekly_review() -> str:
    return ("Fais le bilan de ma dernière semaine de surf avec get_my_exposure_summary(days=7) et "
            "get_my_surf_sessions(days=7). Présente-le comme un coach bienveillant : points forts, "
            "risques pour ma santé, 3 conseils concrets.")


@mcp.prompt(name="ou_surfer_aujourd_hui", title="Où surfer aujourd'hui ?")
def where_to_surf(region: str = "Landes", niveau: str = "intermédiaire") -> str:
    return (f"Je suis {niveau} et je suis dans la région {region}. Où puis-je surfer aujourd'hui sans risque "
            "pour ma santé ? Utilise recommend_safe_spots puis get_spot_conditions sur le meilleur spot.")


# =================================================================== lancement

def main() -> None:
    parser = argparse.ArgumentParser(description="Serveur MCP Surf & Milieu")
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
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed or [f"127.0.0.1:{port}", f"localhost:{port}"],
        allowed_origins=[],
    )
    app = mcp.streamable_http_app(transport_security=security, host=host)
    uvicorn.run(BearerAuthMiddleware(app, token), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
