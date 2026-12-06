# SPDX-License-Identifier: AGPL-3.0-or-later
"""An error body from Open-Meteo's elevation leaves its REASON in the log.

`geo._terrain_elevation` degrades to `None` on purpose (an AMSL floor stays
undecidable and nothing else breaks). Until 2026-10-21 it did so in silence, so a
429 limit and a provider outage looked the same: nothing at all. Pure: the single
door is replaced, no database and no network.
"""

from __future__ import annotations

import contextlib
from typing import cast

import httpx2
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from aerset_api.routes import geo


class _Response:
    status_code = 429

    def json(self) -> dict:
        return {"error": True, "reason": "Minutely API request limit exceeded"}


class _Session:
    @contextlib.asynccontextmanager
    async def begin_nested(self):
        yield


async def test_the_error_body_degrades_to_none_and_says_why(monkeypatch) -> None:
    async def door(*args, **kwargs):
        return _Response()

    monkeypatch.setattr(geo, "_open_meteo", door)
    with capture_logs() as logs:
        # The door is replaced, so neither the client nor the session is ever used.
        got = await geo._terrain_elevation(
            cast(httpx2.AsyncClient, None),
            43.46,
            -3.80,
            session=cast(AsyncSession, _Session()),
            tenant_id="t",
        )

    assert got is None
    (line,) = [e for e in logs if e["event"] == "terrain_elevation_error_body"]
    assert line["status"] == 429
    assert line["reason"] == "Minutely API request limit exceeded"
