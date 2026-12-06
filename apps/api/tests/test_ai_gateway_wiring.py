# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cost the gateway states reaches the ledger, and the clients go where they should
(aerset#610). No database: the session is a recorder."""

from __future__ import annotations

from typing import cast

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.tenancy import record_usage
from aerset_domain.ai_gateway import GatewayCost, GatewayRoute
from aerset_domain.costs import NANO, USD_TO_EUR, TokenUsage
from aerset_domain.embeddings import GatewayEmbedder, get_embedder
from aerset_domain.gemini_sdk import gemini_client

USAGE = TokenUsage(input_tokens=1000, output_tokens=500)


class _Session:
    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        pass


async def _row(gateway_cost):
    s = _Session()
    await record_usage(
        cast("AsyncSession", s),
        "t",
        "agent_query",
        model="gemini-3.8-flash",
        usage=USAGE,
        gateway_cost=gateway_cost,
    )
    return s.added[0]


@pytest.mark.asyncio
async def test_the_stated_cost_replaces_the_token_estimate_and_says_so():
    row = await _row(GatewayCost(0.001234, "call-1"))
    expected = 0.001234 * USD_TO_EUR * NANO
    assert row.cost_nanoeuros in (int(expected), int(expected) + 1)  # rounded UP
    assert row.cost_nanoeuros >= expected
    assert row.unit_prices["source"] == "litellm"
    assert row.unit_prices["cost_usd"] == 0.001234 and row.unit_prices["call_id"] == "call-1"


@pytest.mark.asyncio
async def test_a_cache_hit_is_a_real_zero_not_the_token_estimate():
    row = await _row(GatewayCost(0.0, "c"))
    assert row.cost_nanoeuros == 0 and row.unit_prices["source"] == "litellm"


@pytest.mark.asyncio
async def test_no_header_prices_by_tokens_and_marks_the_source():
    streamed = await _row(GatewayCost(None, "c"))
    direct = await _row(None)
    assert streamed.cost_nanoeuros == direct.cost_nanoeuros > 0
    assert streamed.unit_prices["source"] == "tokens"
    assert "source" not in direct.unit_prices  # the direct backend leaves rows as they were


def test_the_gemini_client_through_the_gateway_uses_its_address_and_the_native_header():
    route = GatewayRoute("http://gw:4000", "sk-org", {})
    client = gemini_client(gateway=route)
    opts = client._api_client._http_options
    assert opts.base_url == "http://gw:4000"
    assert (opts.headers or {})["x-litellm-api-key"] == "Bearer sk-org"


@pytest.mark.asyncio
async def test_the_litellm_embedder_posts_the_openai_shape_with_the_studios_key(monkeypatch):
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        import json

        n = len(json.loads(request.content)["input"])
        return httpx2.Response(
            200,
            json={
                "data": [{"embedding": [1.0] + [0.0] * 1023} for _ in range(n)],
                "usage": {"prompt_tokens": 7},
            },
            headers={"x-litellm-response-cost": "0.00002"},
        )

    real = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2, "AsyncClient", lambda **kw: real(transport=httpx2.MockTransport(handler), **kw)
    )
    emb = get_embedder("litellm", "http://gw:4000", api_key="sk-org")
    assert isinstance(emb, GatewayEmbedder)
    vectors = await emb.embed(["hola"])
    assert seen["url"] == "http://gw:4000/v1/embeddings" and seen["auth"] == "Bearer sk-org"
    assert len(vectors[0]) == 1024
    assert emb.last_usage.input_tokens == 7 and emb.last_cost_usd == pytest.approx(0.00002)
