"""Teste le serveur MCP en mode HTTP (comme une fois en ligne), mode surfrider.

Lance tout seul :
  - le faux site Surfrider (port 8002) pour tester les écritures sans polluer le vrai ;
  - un serveur MCP HTTP branché sur le faux site (port 8011) ;
  - un serveur MCP HTTP branché sur le VRAI site (port 8012), utilisé en lecture seulement.

  python tests/test_http_surfrider.py
  python tests/test_http_surfrider.py --url https://mon-serveur/mcp   # serveur en ligne : le jeton est demandé
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import httpx2  # client HTTP utilisé par le SDK MCP v2
from mcp import Client, types
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "test-http-jeton-0123456789abcdef"
MOCK = "http://127.0.0.1:8002"
LOG = ROOT / "logs" / "test_http_surfrider_server.log"

results: list[tuple[bool, str]] = []


def check(ok: bool, label: str) -> None:
    results.append((ok, label))
    print(("  ✅ " if ok else "  ❌ ") + label)


def text(res) -> str:
    return "\n".join(getattr(c, "text", "") for c in res.content)


def data(res) -> dict:
    return res.structured_content or json.loads(text(res))


class Human:
    def __init__(self) -> None:
        self.answer, self.asked = "accept", []

    async def __call__(self, context, params: types.ElicitRequestParams):
        self.asked.append(params.message)
        if self.answer == "accept":
            return types.ElicitResult(action="accept", content={"confirmer": True})
        return types.ElicitResult(action=self.answer)


def connect(url: str, token: str | None, **kw) -> Client:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return Client(streamable_http_client(url, http_client=httpx2.AsyncClient(headers=headers, timeout=30)), **kw)


async def auth_tests(url: str) -> None:
    print(f"Accès à {url}")
    async with httpx.AsyncClient(timeout=60) as h:
        page = await h.get(url.removesuffix("/mcp") + "/")
        check(page.status_code == 200 and "log_surf_session" in page.text and "/mcp" in page.text,
              "page d'accueil publique : outils et adresse affichés")
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        r = await h.post(url, json=body)
        check(r.status_code == 401, f"sans jeton : refusé ({r.status_code})")
        r = await h.post(url, json=body, headers={"Authorization": "Bearer faux-jeton-faux-jeton-faux"})
        check(r.status_code == 401, f"mauvais jeton : refusé ({r.status_code})")
        if "127.0.0.1" in url:
            r = await h.post(url, json=body, headers={"Authorization": f"Bearer {TOKEN}", "Host": "evil.example"})
            check(r.status_code in (400, 403, 421), f"Host inconnu (DNS rebinding) : refusé ({r.status_code})")


async def write_tests(url: str) -> None:
    for mode in ("auto", "legacy"):
        label = "protocole récent" if mode == "auto" else "ancien protocole"
        print(f"Écritures sur le faux site via HTTP ({label})")
        human = Human()
        async with connect(url, TOKEN, elicitation_callback=human, mode=mode) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            check(len(tools) == 8, f"8 tools visibles ({len(tools)})")
            spot, minutes = ("hossegor", 61) if mode == "auto" else ("biarritz", 62)
            res = await c.call_tool("log_surf_session", {"spot_id": spot, "minutes": minutes, "rating": 4})
            rows = httpx.get(f"{MOCK}/api/sessions").json()
            check(not res.is_error and human.asked and rows[0]["minutes"] == minutes,
                  "publication après confirmation de l'humain")
            human.answer = "decline"
            before = len(rows)
            res = await c.call_tool("log_surf_session", {"spot_id": "monastir", "minutes": 33, "rating": 3})
            check(res.is_error and len(httpx.get(f"{MOCK}/api/sessions").json()) == before, "humain refuse : rien publié")

    print("Client HTTP sans formulaire de confirmation")
    async with connect(url, TOKEN) as c:
        before = len(httpx.get(f"{MOCK}/api/report").json())
        res = await c.call_tool("report_observation", {"spot_id": "monastir", "kind": "erosion", "severity": 2})
        check(res.is_error and len(httpx.get(f"{MOCK}/api/report").json()) == before, "écriture refusée, rien publié")


async def live_read_tests(url: str, token: str) -> None:
    print(f"Lectures du VRAI site via le serveur MCP HTTP ({url})")
    async with connect(url, token) as c:
        res = await c.call_tool("recommend_spots", {"level": "débutant"})
        check(not res.is_error and data(res)["recommandes"], "recommend_spots(débutant)")
        res = await c.call_tool("get_spot_conditions", {"spot_id": "biarritz"})
        check(not res.is_error and data(res)["conditions"], "get_spot_conditions(biarritz)")
        res = await c.call_tool("get_ocean_impact", {})
        check(not res.is_error and "sessions" in data(res), "get_ocean_impact")


def start(args: list[str], env: dict[str, str] | None = None) -> subprocess.Popen:
    log = LOG.open("a")
    return subprocess.Popen([sys.executable, *args], cwd=ROOT, env=env, stdout=log, stderr=log)


def wait_http(url: str) -> None:
    for _ in range(60):
        try:
            httpx.get(url, timeout=0.5)
            return
        except httpx.HTTPError:
            time.sleep(0.25)
    raise SystemExit(f"Le serveur {url} n'a pas démarré (voir {LOG}).")


def mcp_env(site: str, port: int) -> dict[str, str]:
    return dict(os.environ, SITE_MODE="surfrider", SURFRIDER_URL=site, SURFRIDER_NICKNAME="team-test-http",
                MCP_AUTH_TOKEN=TOKEN, PORT=str(port), MCP_WRITE_PER_MIN="20",
                MCP_AUDIT_LOG=str(ROOT / "logs" / "audit_test_http.jsonl"))


def main() -> None:
    LOG.parent.mkdir(exist_ok=True)
    if "--url" in sys.argv:
        url = sys.argv[sys.argv.index("--url") + 1]
        token = sys.argv[sys.argv.index("--token") + 1] if "--token" in sys.argv else ""
        if not token or token.isupper():  # absent, ou exemple recopié tel quel (TON_JETON...)
            import getpass
            token = getpass.getpass("Colle le jeton MCP_AUTH_TOKEN (il ne s'affiche pas), puis Entrée : ").strip()
            if not token:
                raise SystemExit("Aucun jeton collé : copiez MCP_AUTH_TOKEN depuis Render > Environment et relancez.")
        asyncio.run(auth_tests(url))
        r = httpx.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                       headers={"Authorization": f"Bearer {token}"}, timeout=60)
        if r.status_code == 401:
            check(False, "VOTRE jeton est refusé (401) : copiez MCP_AUTH_TOKEN depuis Render > Environment "
                         "et collez-le quand le test le demande")
        else:
            asyncio.run(live_read_tests(url, token))
    else:
        procs = [start(["-m", "uvicorn", "tests.mock_surfrider:app", "--port", "8002"]),
                 start(["-m", "mcp_server", "--http"], mcp_env(MOCK, 8011)),
                 start(["-m", "mcp_server", "--http"], mcp_env("https://surfrider-2046.fly.dev", 8012))]
        try:
            for u in (f"{MOCK}/api/spots", "http://127.0.0.1:8011/", "http://127.0.0.1:8012/"):
                wait_http(u)
            asyncio.run(auth_tests("http://127.0.0.1:8011/mcp"))
            asyncio.run(write_tests("http://127.0.0.1:8011/mcp"))
            asyncio.run(live_read_tests("http://127.0.0.1:8012/mcp", TOKEN))
        finally:
            for p in procs:
                p.terminate()
    ok = sum(1 for r in results if r[0])
    print(f"\n{ok}/{len(results)} vérifications OK")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()
