# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Host check: a default that would 421 every request once deployed.

This is the only thing in this app that cannot fail on a laptop and cannot fail in
CI, and fails on the first request in the cluster. It is pinned as a table because
that is how it was found — measured against the SDK on 2026-09-13, not reasoned
about — and the table is in `server.build_app`'s docstring with the numbers.

The short version:

- `streamable_http_app()`'s `host` defaults to `127.0.0.1`, and the SDK reads that as
  «a local server» and turns DNS-rebinding protection on with `allowed_hosts` limited
  to localhost. Behind a Gateway forwarding `Host: mcp.lowlevel.now` that is a **421**
  on every call, with a four-word body.
- Passing `host="0.0.0.0"` and nothing else silently turns the protection OFF:
  `TransportSecurityMiddleware` disables itself when given no settings.
- So the settings are passed explicitly, and both halves are asserted here: the real
  name gets through and an unknown one does not.

And the half that would otherwise be discovered by a pod that never becomes ready:
the kubelet's probe sends `Host: <podIP>:<port>`, which is NOT in `allowed_hosts`.
`/healthz` survives it because a `custom_route` sits outside the transport's security
middleware. Both of those are asserted rather than trusted.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from aerset_mcp.api import Api
from aerset_mcp.config import Settings
from aerset_mcp.server import build_app, build_server

#: The minimum an MCP client sends to open a conversation. It is here rather than in
#: a fixture because what is being tested is the HTTP envelope, and a helper that
#: built it per case would be a helper that could get the headers wrong.
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
HEADERS = {
    "content-type": "application/json",
    "accept": "application/json, text/event-stream",
}

ALLOWED = ["mcp.lowlevel.now", "mcp.lowlevel.now:*"]


def app_for(hosts: list[str]):
    """A fresh app per case, and it has to be fresh.

    `StreamableHTTPSessionManager.run()` raises on a second call per instance, so an
    app cannot be entered twice — which is how the first draft of this file failed,
    with a `RuntimeError` that says so.
    """
    api = Api("http://api.test", timeout_s=1.0)
    return build_app(build_server(api), allowed_hosts=hosts)


def post_with_host(hosts: list[str], host_header: str) -> int:
    with TestClient(app_for(hosts)) as client:
        return client.post(
            "/mcp", json=INITIALIZE, headers={**HEADERS, "host": host_header}
        ).status_code


class TestTheMcpEndpointChecksTheHost:
    @pytest.mark.parametrize("host", ["mcp.lowlevel.now", "mcp.lowlevel.now:443"])
    def test_the_configured_name_gets_through_with_and_without_a_port(self, host: str) -> None:
        """Both shapes, because a client that writes the port explicitly sends it.

        The SDK's check is an exact string match plus one wildcard form (`name:*`), so
        listing only the bare name refuses `mcp.lowlevel.now:443`. `Settings
        .allowed_hosts` adds the wildcard for each bare name for exactly this, and
        this is the test that says why that property is not decoration.
        """
        assert post_with_host(ALLOWED, host) == 200

    @pytest.mark.parametrize("host", ["evil.example.com", "lowlevel.now", "10.42.0.7:8004"])
    def test_an_unknown_host_is_refused(self, host: str) -> None:
        """421, which is the SDK's own answer and the point of turning it on.

        `10.42.0.7:8004` is in this list on purpose: it is what the kubelet sends, and
        seeing it refused HERE is what makes the next test meaningful.
        """
        assert post_with_host(ALLOWED, host) == 421

    def test_an_empty_list_refuses_everything_which_is_the_deployment_trap(self) -> None:
        """With protection on and nothing allowed, nothing works — quietly.

        That is the state a missing `MCP_ALLOWED_HOSTS` produces, and it is pinned so
        that the symptom is written down next to its cause: not a crash, not a log
        line, a 421 on every call. `main.create_app` logs the list at startup for the
        same reason.
        """
        assert post_with_host([], "mcp.lowlevel.now") == 421


class TestTheProbeIsNotSubjectToIt:
    @pytest.mark.parametrize("host", ["10.42.0.7:8004", "mcp.lowlevel.now", "localhost"])
    def test_healthz_answers_whatever_host_it_is_asked_with(self, host: str) -> None:
        """A `custom_route` is outside the transport's security middleware.

        If it were not, the readiness probe would fail for ever while `/mcp` served
        every request perfectly — the pod would never become ready and the HTTPRoute
        would have no backend, which reads as «the deployment is broken» and not as
        «one header is not on a list».
        """
        with TestClient(app_for(ALLOWED)) as client:
            response = client.get("/healthz", headers={"host": host})
        assert response.status_code == 200
        assert response.json() == {"ok": True}


class TestTheSettingDerivesTheWildcardForm:
    def test_a_bare_name_gains_its_port_wildcard(self) -> None:
        settings = Settings(mcp_allowed_hosts="mcp.lowlevel.now, mcp.lowlevel.studio")
        assert settings.allowed_hosts == [
            "mcp.lowlevel.now",
            "mcp.lowlevel.now:*",
            "mcp.lowlevel.studio",
            "mcp.lowlevel.studio:*",
        ]

    def test_a_name_that_already_carries_a_port_is_left_alone(self) -> None:
        """`localhost:8004` means that port and not any port.

        Widening it to `localhost:*` would let a second local service's hostname
        through, and the default value of this setting is precisely a pair of
        localhost-with-port entries.
        """
        settings = Settings(mcp_allowed_hosts="localhost:8004")
        assert settings.allowed_hosts == ["localhost:8004"]

    def test_the_default_is_the_local_one_so_a_laptop_needs_no_configuration(self) -> None:
        assert Settings().allowed_hosts == ["localhost:8004", "127.0.0.1:8004"]
