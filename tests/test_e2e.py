"""Test de bout en bout : un vrai client MCP parle au serveur, qui parle au site.

Prérequis : le site de test tourne ET vient d'être (re)démarré (données neuves) :
  .venv/bin/uvicorn site_test.app:app --port 8001

  python tests/test_e2e.py                       -> transport stdio
  python tests/test_e2e.py --http URL TOKEN      -> transport HTTP (serveur MCP déjà lancé)
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from site_test.data import DEMO_ACCOUNTS  # noqa: E402  (comptes de démo du site de test)

SITE = os.environ.get("SITE_API_URL", "http://127.0.0.1:8001")
S1_PASSWORD, S1_AGENT = DEMO_ACCOUNTS["s1"]
S2_PASSWORD, S2_AGENT = DEMO_ACCOUNTS["s2"]
ok = fail = 0


def check(name: str, cond: bool, info: str = "") -> None:
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print(f"  {'✅' if cond else '❌'} {name}" + (f"  ({info})" if info and not cond else ""))


def text(res) -> str:
    return " ".join(getattr(c, "text", "") for c in res.content)


def data(res) -> dict:
    return res.structured_content or json.loads(text(res))


async def human_login(http: httpx.AsyncClient, pseudo: str, password: str) -> int:
    r = await http.post(f"{SITE}/api/login", json={"pseudo": pseudo, "password": password})
    return r.status_code


async def run(client: Client) -> None:
    tools = {t.name for t in (await client.list_tools()).tools}
    check("8 tools exposés", len(tools) == 8, str(tools))
    check("aucun tool ne permet à l'IA de confirmer", not any("confirm" in t for t in tools), str(tools))

    print("Lecture")
    r = await client.call_tool("search_surf_spots", {"region": "Landes"})
    check("search_surf_spots par région", not r.is_error and data(r)["total"] == 2, text(r)[:200])
    r = await client.call_tool("search_surf_spots", {"query": "zzzz"})
    check("recherche vide -> message utile", "Aucun spot" in text(r))
    r = await client.call_tool("get_spot_conditions", {"spot_id": "biarritz-cote-des-basques"})
    check("get_spot_conditions", not r.is_error and data(r)["conditions"]["water_quality"] == "mauvaise", text(r)[:200])
    r = await client.call_tool("get_my_exposure_summary", {"days": 30})
    d = data(r)
    check("bilan d'exposition (identité donnée par le site)",
          not r.is_error and d["nb_sessions"] >= 8 and d["niveau_de_risque"] in ("modéré", "élevé"), text(r)[:200])
    r = await client.call_tool("recommend_safe_spots", {"level": "débutant"})
    d = data(r)
    check("recommandation : Biarritz à éviter", any("Biarritz" in x["nom"] for x in d["a_eviter"]), text(r)[:300])
    check("recommandation : Guéthary pas conseillé aux débutants",
          all("Guéthary" not in x["nom"] for x in d["recommandes"]), text(r)[:300])

    print("Sécurité : validation des entrées")
    r = await client.call_tool("get_spot_conditions", {"spot_id": "../../admin"})
    check("spot_id avec traversée de chemin refusé", r.is_error, text(r)[:200])
    check("message d'erreur guide l'IA", "search_surf_spots" in text(r), text(r)[:200])
    log = (ROOT / "logs" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    last = [json.loads(line) for line in log[-20:] if "../../admin" in line]
    check("tentative ../../admin inscrite dans l'audit", bool(last) and last[-1]["outcome"] == "refusé", str(last[-1:]))
    r = await client.call_tool("get_spot_conditions", {"spot_id": "inexistant"})
    check("spot inconnu -> erreur claire", r.is_error and "introuvable" in text(r), text(r)[:200])
    r = await client.call_tool("get_my_surf_sessions", {"days": 99999})
    check("days hors bornes refusé", r.is_error, text(r)[:200])
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    r = await client.call_tool("log_surf_session", {"spot_id": "lacanau-ocean", "session_date": tomorrow, "duration_minutes": 60})
    check("session dans le futur refusée", r.is_error and "futur" in text(r), text(r)[:200])
    r = await client.call_tool("log_surf_session", {"spot_id": "lacanau-ocean", "session_date": date.today().isoformat(), "duration_minutes": 5000})
    check("durée absurde refusée", r.is_error, text(r)[:200])

    print("Sécurité : injection de prompt")
    r = await client.call_tool("get_spot_conditions", {"spot_id": "anglet-chambre-d-amour"})
    items = data(r)["commentaires_visiteurs"]["items"]
    check("commentaire piégé marqué comme non fiable + alerte",
          any("alerte_securite" in c for c in items) and all("texte_non_fiable" in c for c in items), text(r)[:300])

    print("Action")
    day = date.today().isoformat()
    r = await client.call_tool("log_surf_session", {"spot_id": "seignosse-les-bourdaines", "session_date": day, "duration_minutes": 75})
    check("log_surf_session écrit sur le site", not r.is_error and data(r)["session"]["id"].startswith("sess-"), text(r)[:200])
    check("la session est attribuée au surfeur du jeton", not r.is_error and data(r)["session"]["surfer_id"] == "s1", text(r)[:200])
    r = await client.call_tool("log_surf_session", {"spot_id": "seignosse-les-bourdaines", "session_date": day, "duration_minutes": 75})
    check("doublon refusé par le backend", r.is_error and "doublon" in text(r), text(r)[:200])

    print("Action sensible : confirmation par l'humain SUR LE SITE")
    r = await client.call_tool("prepare_pollution_report", {
        "spot_id": "lacanau-ocean", "pollution_type": "dechets", "description": "Granulés plastiques au nord de la plage"})
    rep_id = data(r)["signalement"]["id"] if not r.is_error else ""
    check("l'IA prépare : signalement créé EN ATTENTE", not r.is_error and "EN ATTENTE" in data(r)["statut"], text(r)[:200])
    r = await client.call_tool("check_pollution_report_status", {"report_id": rep_id})
    check("statut vu par l'IA : en_attente_confirmation", data(r)["statut"] == "en_attente_confirmation", text(r)[:200])

    async with httpx.AsyncClient(timeout=10) as agent:
        res = await agent.post(f"{SITE}/api/reports/{rep_id}/confirm", headers={"Authorization": f"Bearer {S1_AGENT}"})
        check("le jeton d'agent NE PEUT PAS confirmer (403)", res.status_code == 403, f"{res.status_code} {res.text[:120]}")

    async with httpx.AsyncClient(timeout=10) as marie:  # un autre surfeur, connecté au site
        await human_login(marie, "marie_wave", S2_PASSWORD)
        res = await marie.post(f"{SITE}/api/reports/{rep_id}/confirm")
        check("un autre surfeur ne peut pas confirmer (403)", res.status_code == 403, f"{res.status_code}")

    async with httpx.AsyncClient(timeout=10) as human:
        check("mauvais mot de passe refusé (401)", await human_login(human, "alex_ride", "pas-le-bon") == 401)
        check("connexion de l'humain sur le site", await human_login(human, "alex_ride", S1_PASSWORD) == 200)
        res = await human.post(f"{SITE}/api/reports/{rep_id}/confirm")
        check("l'humain connecté confirme (200)", res.status_code == 200 and res.json()["status"] == "confirmé", res.text[:150])
        res = await human.post(f"{SITE}/api/reports/{rep_id}/confirm")
        check("double confirmation impossible (409)", res.status_code == 409, f"{res.status_code}")

    r = await client.call_tool("check_pollution_report_status", {"report_id": rep_id})
    check("l'IA voit le signalement confirmé", data(r)["statut"] == "confirmé", text(r)[:200])
    r = await client.call_tool("prepare_pollution_report", {
        "spot_id": "lacanau-ocean", "pollution_type": "dechets", "description": "Encore des granulés plastiques"})
    check("signalement en double refusé par le backend", r.is_error and "Doublon" in text(r), text(r)[:200])

    print("Sécurité : autorisation vérifiée par le backend")
    async with httpx.AsyncClient(timeout=10) as http:
        res = await http.get(f"{SITE}/api/surfers/s2/sessions", headers={"Authorization": f"Bearer {S1_AGENT}"})
        check("l'agent de s1 ne peut pas lire les sessions de s2 (403)", res.status_code == 403, f"{res.status_code}")
        res = await http.post(f"{SITE}/api/sessions", json={"spot_id": "lacanau-ocean", "date": day, "duration_min": 30})
        check("écriture sans jeton refusée (401)", res.status_code == 401, f"{res.status_code}")
        res = await http.post(f"{SITE}/api/sessions", headers={"Authorization": "Bearer faux-jeton"},
                              json={"spot_id": "lacanau-ocean", "date": day, "duration_min": 30})
        check("faux jeton refusé (401)", res.status_code == 401, f"{res.status_code}")
        res = await http.post(f"{SITE}/api/sessions", headers={"Authorization": f"Bearer {S2_AGENT}"},
                              json={"spot_id": "lacanau-ocean", "surfer_id": "s1", "date": day, "duration_min": 30})
        check("impossible d'écrire pour un autre surfeur en trichant sur surfer_id",
              res.status_code == 201 and res.json()["surfer_id"] == "s2", res.text[:150])

    print("Sécurité : rate limiting des écritures")
    limited = False
    for _ in range(30):
        r = await client.call_tool("log_surf_session", {"spot_id": "lacanau-ocean", "session_date": tomorrow, "duration_minutes": 60})
        if "Trop d'appels" in text(r):
            limited = True
            break
    check("rafale d'écritures bloquée par le rate limit", limited)

    print("Resources & prompts")
    res = await client.list_resources()
    check("resources exposées", {str(x.uri) for x in res.resources} >= {"surf://spots", "surf://guide/exposition"})
    prompts = await client.list_prompts()
    check("prompts exposés", len(prompts.prompts) == 2)


async def main() -> None:
    if len(sys.argv) >= 4 and sys.argv[1] == "--http":
        url, token = sys.argv[2], sys.argv[3]
        print(f"== Transport HTTP : {url}")
        async with httpx.AsyncClient(timeout=10) as h:
            r = await h.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            check("requête MCP sans jeton -> 401", r.status_code == 401, str(r.status_code))
        import httpx2  # client HTTP utilisé par le SDK MCP v2
        from mcp.client.streamable_http import streamable_http_client
        http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30)
        async with Client(streamable_http_client(url, http_client=http)) as client:
            await run(client)
    else:
        print("== Transport stdio")
        env = dict(os.environ, MCP_WRITE_PER_MIN="12")
        params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server"], cwd=str(ROOT), env=env)
        async with Client(params) as client:
            await run(client)
    print(f"\n{ok} OK, {fail} échec(s)")
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    asyncio.run(main())
