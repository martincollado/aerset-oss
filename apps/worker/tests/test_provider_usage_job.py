# SPDX-License-Identifier: AGPL-3.0-or-later
"""The hourly snapshot of each provider's own usage figure (ElevenLabs today).

The network is a `MockTransport` and the rows go to the real
`provider_usage_snapshots` (migration 0153); the rows this file writes are found
by the instant it wrote them and deleted by id.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import httpx2
import pytest
import pytest_asyncio
from aerset_worker.jobs import provider_usage as job
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain import provider_usage as pu

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

SUBSCRIPTION = {
    "tier": "creator",
    "status": "active",
    "character_count": 1200,
    "character_limit": 100000,
    "next_character_count_reset_unix": 1790000000,
    "open_invoices": [{"amount_due_cents": 2200}],
}


def test_the_subscription_becomes_the_figures_the_panel_paints():
    figures = {f["label"]: f["value"] for f in pu.read_elevenlabs_subscription(SUBSCRIPTION)}
    assert figures["Restantes"] == 98800
    assert figures["Plan"] == "creator"
    assert figures["Renovación"].startswith("2026-09-")
    assert "open_invoices" not in str(figures), "only what the panel paints, never the whole answer"


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM provider_usage_snapshots LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible o sin la migración 0153: {exc}")
    sessionmaker = async_sessionmaker(bind=engine, expire_on_commit=False)
    written: list = []
    sessionmaker.written = written  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
    yield sessionmaker
    async with sessionmaker() as session:
        await session.execute(
            text("DELETE FROM provider_usage_snapshots WHERE id = ANY(:ids)"), {"ids": written}
        )
        await session.commit()
    await engine.dispose()


async def _run(factory, monkeypatch, key: str, handler) -> tuple[str, str | None, list, dict]:
    monkeypatch.setattr(job, "get_settings", lambda: SimpleNamespace(elevenlabs_api_key=key))
    seen: dict = {}

    def recording(request):
        seen["key"] = request.headers.get("xi-api-key")
        seen["url"] = str(request.url)
        return handler(request)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(recording)) as client:
        await job.snapshot_provider_usage(factory, client)
    async with factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT id, status, detail, figures FROM provider_usage_snapshots "
                    "WHERE provider = 'elevenlabs' ORDER BY fetched_at DESC, id DESC LIMIT 1"
                )
            )
        ).one()
    factory.written.append(row[0])
    return row[1], row[2], row[3], seen


async def test_a_good_answer_is_kept_and_the_key_travels_in_the_header(factory, monkeypatch):
    status, _, figures, seen = await _run(
        factory, monkeypatch, "secret-key", lambda r: httpx2.Response(200, json=SUBSCRIPTION)
    )
    assert status == "ok" and any(f["label"] == "Restantes" for f in figures)
    assert seen["key"] == "secret-key" and "secret-key" not in seen["url"]


async def test_a_refused_key_names_the_permission(factory, monkeypatch):
    status, detail, figures, _ = await _run(
        factory, monkeypatch, "k", lambda r: httpx2.Response(401, json={"detail": "nope"})
    )
    assert status == "no_access" and "user_read" in (detail or "") and figures == []


async def test_no_key_is_a_row_and_no_call(factory, monkeypatch):
    def boom(request):
        raise AssertionError("no key, no call")

    status, detail, _, seen = await _run(factory, monkeypatch, "", boom)
    assert status == "not_configured" and "ELEVENLABS_API_KEY" in (detail or "") and seen == {}
