# SPDX-License-Identifier: AGPL-3.0-or-later
"""The daily reconciliation: the proxy's rows of one UTC day against the ledger (aerset#610)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, cast

import httpx2
import pytest
from aerset_worker.jobs import ai_gateway as job
from structlog.testing import capture_logs

from aerset_domain.ai_gateway import alias_for

DAY = date(2026, 12, 3)


def _row(tenant, spend, started="2026-12-03T10:00:00.000+00:00"):
    return {
        "spend": spend,
        "startTime": started,
        "metadata": {"user_api_key_alias": alias_for("YOUR_PROJECT_STG", tenant)},
    }


class _Settings:
    ai_backend = "litellm"
    litellm_read_key = "sk-read"
    litellm_admin_url = "http://backend:4001"
    litellm_key_alias_prefix = "YOUR_PROJECT_STG"
    ai_reconcile_tolerance_usd = 0.01


@pytest.mark.asyncio
async def test_pages_are_read_and_drift_is_reported_per_studio(monkeypatch):
    pages = {
        1: {"data": [_row("a", "0.50"), _row("a", "0.25")], "total_pages": 2},
        2: {
            "data": [_row("b", "0.10"), _row("a", "9", started="2026-12-02T23:59:00.000+00:00")],
            "total_pages": 2,
        },
    }
    seen = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(dict(request.url.params))
        assert request.headers["authorization"] == "Bearer sk-read"
        return httpx2.Response(200, json=pages[int(request.url.params["page"])])

    async def ledger(_factory, _day):
        return {"a": Decimal("0.75"), "b": Decimal("0.50")}  # b drifted

    monkeypatch.setattr(job, "get_settings", lambda: _Settings())
    monkeypatch.setattr(job, "_ledger_usd", ledger)
    with capture_logs() as logs:
        result = await job.reconcile_ai_spend(
            cast("Any", None), day=DAY, transport=httpx2.MockTransport(handler)
        )
    assert result == {"studios": 2, "drifted": 1}
    assert [p["page"] for p in seen] == ["1", "2"]
    assert seen[0]["start_date"] == "2026-12-03" and seen[0]["end_date"] == "2026-12-04"
    drift = [e for e in logs if e["event"] == "ai_spend_drift"]
    assert [e["tenant_id"] for e in drift] == ["b"]


@pytest.mark.asyncio
async def test_it_is_a_no_op_without_the_gateway(monkeypatch):
    class Off(_Settings):
        ai_backend = "direct"

    monkeypatch.setattr(job, "get_settings", lambda: Off())
    assert await job.reconcile_ai_spend(cast("Any", None), day=DAY) == {"studios": 0, "drifted": 0}


@pytest.mark.asyncio
async def test_a_refusing_proxy_fails_the_run_and_never_prints_its_body(monkeypatch):
    def handler(request):
        return httpx2.Response(403, text="key sk-read is not allowed")

    monkeypatch.setattr(job, "get_settings", lambda: _Settings())
    with pytest.raises(RuntimeError) as exc:
        await job.reconcile_ai_spend(
            cast("Any", None), day=DAY, transport=httpx2.MockTransport(handler)
        )
    assert "sk-read" not in str(exc.value) and "403" in str(exc.value)
