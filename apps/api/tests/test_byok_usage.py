# SPDX-License-Identifier: AGPL-3.0-or-later
"""#612: a turn paid with the studio's own key records its tokens and costs US nothing."""

from __future__ import annotations

from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.tenancy import record_usage
from aerset_domain.costs import TokenUsage

USAGE = TokenUsage(input_tokens=1000, output_tokens=500)


class _Session:
    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        pass


async def _row(payer):
    s = _Session()
    await record_usage(
        cast("AsyncSession", s),
        "t",
        "agent_query",
        model="gemini-3.6-flash",
        usage=USAGE,
        payer=payer,
    )
    return s.added[0]


@pytest.mark.asyncio
async def test_a_byok_turn_keeps_the_tokens_and_costs_the_platform_nothing():
    row = await _row("byok")
    assert (row.input_tokens, row.output_tokens) == (1000, 500)
    assert row.cost_nanoeuros == 0
    assert row.unit_prices["source"] == "byok" and row.unit_prices["payer"] == "byok"


@pytest.mark.asyncio
async def test_the_platforms_turn_is_priced_as_before():
    row = await _row(None)
    assert row.cost_nanoeuros and row.cost_nanoeuros > 0
    assert "payer" not in row.unit_prices


@pytest.mark.asyncio
async def test_the_key_travels_in_headers_never_in_the_body():
    import json

    import httpx2

    from aerset_api.agent_link import relay_turn
    from aerset_domain import byok

    secret = "AIzaSyCANARY00000000000000000000gem1"
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["headers"] = dict(request.headers)
        seen["body"] = request.content.decode()
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b'data: {"type": "done"}\n\n',
        )

    route = byok.ByokRoute(byok.PROVIDER_GEMINI, byok.ProviderKey(secret))
    body = {"locale": "es", "question": "hola"}
    async for _ in relay_turn(
        "http://agent", body, transport=httpx2.MockTransport(handler), byok=route
    ):
        pass
    assert seen["headers"][byok.BYOK_KEY_HEADER] == secret
    assert secret not in seen["body"] and secret not in json.dumps(body)
