# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio MCP (#295): a door that wants a key, five read-only tools, nothing written.

Driven over HTTP with the real SDK app and a fake API (`httpx2.MockTransport`), because the
bearer travels in a REQUEST header and the in-process `Client` has none. Pinned: no key = 401
before any tool; the tool list is closed and every tool is `read_only`; the key is forwarded to
`/v1/studio-mcp/*` and to nothing else; what the API says about a refused key becomes a note
with a code (never the key); a malformed id never reaches a path; the draft tool only POSTs to
the draft route; and the public server is the same as before.
"""

from __future__ import annotations

import json
import uuid

import httpx2
from starlette.testclient import TestClient

from aerset_mcp.api import Api
from aerset_mcp.server import build_app, build_server
from aerset_mcp.studio import build_studio_app, build_studio_server, combine

HOST = "mcp.test"
KEY = "aek_" + "a" * 40
HEADERS = {
    "content-type": "application/json",
    "accept": "application/json, text/event-stream",
    "host": HOST,
}
SHOOT = str(uuid.uuid4())


def fake_api(seen: list[httpx2.Request], *, status: int = 200, body: dict | None = None):
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(status, json=body if body is not None else {"items": []})

    return Api("http://api.test", timeout_s=2.0, transport=httpx2.MockTransport(handler))


def studio_app(api: Api):
    return build_studio_app(build_studio_server(api), allowed_hosts=[HOST])


def rpc(client: TestClient, method: str, params: dict, *, key: str | None = KEY):
    headers = dict(HEADERS)
    if key:
        headers["authorization"] = f"Bearer {key}"
    return client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        headers=headers,
    )


def call_tool(client: TestClient, name: str, arguments: dict, *, key: str | None = KEY) -> dict:
    response = rpc(client, "tools/call", {"name": name, "arguments": arguments}, key=key)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


class TestTheDoor:
    def test_no_key_is_a_401_before_any_tool(self) -> None:
        seen: list[httpx2.Request] = []
        with TestClient(studio_app(fake_api(seen))) as client:
            for key in (None, "nope", "aex_" + "b" * 40):
                response = rpc(client, "tools/list", {}, key=key)
                assert response.status_code == 401
                assert "Bearer" in response.headers["www-authenticate"]
        assert seen == []

    def test_a_key_of_the_right_shape_lists_exactly_five_read_only_tools(self) -> None:
        with TestClient(studio_app(fake_api([]))) as client:
            tools = rpc(client, "tools/list", {}).json()["result"]["tools"]
        assert {t["name"] for t in tools} == {
            "list_shoots",
            "get_shoot",
            "shoot_viability",
            "list_fleet",
            "draft_shoot_proposal",
        }
        assert all(t["annotations"]["readOnlyHint"] is True for t in tools)

    def test_the_public_server_still_needs_no_key_and_has_not_grown(self) -> None:
        public_api = fake_api([])
        public = build_app(build_server(public_api), allowed_hosts=[HOST])
        studio = studio_app(public_api)
        with TestClient(combine(public, studio)) as client:
            assert (
                client.post(
                    "/studio/mcp",
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers=HEADERS,
                ).status_code
                == 401
            )
            names = {
                t["name"] for t in rpc(client, "tools/list", {}, key=None).json()["result"]["tools"]
            }
        assert not names & {"list_shoots", "get_shoot", "list_fleet", "draft_shoot_proposal"}


class TestWhatGoesToTheApi:
    def test_the_caller_key_is_forwarded_and_only_to_the_studio_routes(self) -> None:
        seen: list[httpx2.Request] = []
        with TestClient(studio_app(fake_api(seen))) as client:
            call_tool(client, "list_shoots", {})
            call_tool(client, "list_fleet", {})
            call_tool(client, "get_shoot", {"shoot_id": SHOOT})
            call_tool(client, "shoot_viability", {"shoot_id": SHOOT})
        paths = [r.url.path for r in seen]
        assert paths == [
            "/v1/studio-mcp/shoots",
            "/v1/studio-mcp/fleet",
            f"/v1/studio-mcp/shoots/{SHOOT}",
            f"/v1/studio-mcp/shoots/{SHOOT}/viability",
        ]
        assert all(r.headers["authorization"] == f"Bearer {KEY}" for r in seen)

    def test_a_malformed_id_never_reaches_a_path(self) -> None:
        seen: list[httpx2.Request] = []
        with TestClient(studio_app(fake_api(seen))) as client:
            for bad in ("../fleet", "abc", f"{SHOOT}/viability", f"{SHOOT}?x=1"):
                out = call_tool(client, "get_shoot", {"shoot_id": bad})
                assert out["available"] is False and "UUID" in out["note"]
        assert seen == []

    def test_the_draft_tool_only_posts_to_the_draft_route(self) -> None:
        seen: list[httpx2.Request] = []
        body = {"persisted": False, "issues": []}
        with TestClient(studio_app(fake_api(seen, body=body))) as client:
            out = call_tool(
                client,
                "draft_shoot_proposal",
                {
                    "project_id": str(uuid.uuid4()),
                    "location_id": str(uuid.uuid4()),
                    "scheduled_date": "2027-01-10",
                },
            )
        assert out["data"]["persisted"] is False
        assert [(r.method, r.url.path) for r in seen] == [("POST", "/v1/studio-mcp/shoots/draft")]

    def test_every_request_the_server_can_make_is_a_get_except_the_draft(self) -> None:
        seen: list[httpx2.Request] = []
        with TestClient(studio_app(fake_api(seen))) as client:
            call_tool(client, "list_shoots", {})
            call_tool(client, "list_fleet", {})
            call_tool(client, "get_shoot", {"shoot_id": SHOOT})
            call_tool(client, "shoot_viability", {"shoot_id": SHOOT})
        assert {r.method for r in seen} == {"GET"}


class TestWhatTheKeyRefusalsSay:
    def test_a_refusal_becomes_a_note_and_a_code_and_never_echoes_the_key(self) -> None:
        for status, code in (
            (401, "api_key.invalid"),
            (402, "api_key.capability_required"),
            (403, "api_key.scope_missing"),
            (429, "rate.api_key_studio"),
        ):
            with TestClient(studio_app(fake_api([], status=status, body={"code": code}))) as client:
                out = call_tool(client, "list_shoots", {})
            assert out["available"] is False
            assert out["code"] == code
            assert out["note"]
            assert KEY not in json.dumps(out)
