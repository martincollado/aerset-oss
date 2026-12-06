# SPDX-License-Identifier: AGPL-3.0-or-later
"""The single Open-Meteo gate switches to the commercial host (issue #182).

The Standard plan was contracted on 2026-08-14 (29 EUR/month, 1M calls/month).
What this file pins is the property that makes the contract WORTH something:
with the key set, no call can leave through the non-commercial host — and the
switch lives inside `_open_meteo`, the same single gate that counts and brakes,
so a new call site cannot reach the provider on the wrong licence.

Without the key (a laptop), the free host is used and nothing breaks: the
deployment makes the secret required in stg/pro, so the degraded path can only
exist locally, where use is non-commercial by definition.
"""

from unittest.mock import AsyncMock, patch

import pytest

from aerset_api.routes import geo


class _Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def get(self, url: str, params: dict) -> str:
        self.calls.append((url, params))
        return "response"


@pytest.mark.asyncio
async def test_with_key_every_call_uses_the_customer_host_and_carries_it() -> None:
    client = _Client()
    with (
        patch.object(geo, "_frenar_al_proveedor", AsyncMock()),
        patch.object(geo, "record_usage", AsyncMock()),
        patch.object(geo.get_settings(), "open_meteo_api_key", "test-key"),
    ):
        await geo._open_meteo(
            client,
            geo.OPEN_METEO_URL,
            {"latitude": 1},
            session=None,
            tenant_id="t",
            kind="weather_forecast",
        )
        await geo._open_meteo(
            client,
            geo.OPEN_METEO_ELEVATION_URL,
            {"latitude": 1},
            session=None,
            tenant_id="t",
            kind="terrain_elevation",
        )
    for url, params in client.calls:
        assert url.startswith("https://customer-api.open-meteo.com/"), url
        assert params["apikey"] == "test-key"


@pytest.mark.asyncio
async def test_without_key_the_free_host_is_used_and_no_apikey_travels() -> None:
    client = _Client()
    with (
        patch.object(geo, "_frenar_al_proveedor", AsyncMock()),
        patch.object(geo, "record_usage", AsyncMock()),
        patch.object(geo.get_settings(), "open_meteo_api_key", ""),
    ):
        await geo._open_meteo(
            client,
            geo.OPEN_METEO_URL,
            {"latitude": 1},
            session=None,
            tenant_id="t",
            kind="weather_forecast",
        )
    url, params = client.calls[0]
    assert url == geo.OPEN_METEO_URL
    assert "apikey" not in params


@pytest.mark.asyncio
async def test_the_callers_params_object_is_not_mutated() -> None:
    """`params` is rebuilt, never edited in place: a caller that reuses its
    dict across retries must not accumulate an `apikey` it did not put there."""
    client = _Client()
    original: dict = {"latitude": 1}
    with (
        patch.object(geo, "_frenar_al_proveedor", AsyncMock()),
        patch.object(geo, "record_usage", AsyncMock()),
        patch.object(geo.get_settings(), "open_meteo_api_key", "test-key"),
    ):
        await geo._open_meteo(
            client,
            geo.OPEN_METEO_URL,
            original,
            session=None,
            tenant_id="t",
            kind="weather_forecast",
        )
    assert original == {"latitude": 1}
