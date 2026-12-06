# SPDX-License-Identifier: AGPL-3.0-or-later
"""The premium voice's phrase cache forgets what nobody hears (#341, wave D).

Against a real Postgres, both directions: a clip unserved for longer than
`UNSERVED_DAYS` goes, one served yesterday stays. The rows are this file's own,
named by fingerprint, and removed by the same names.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from aerset_worker.jobs.voice_clip_sweep import UNSERVED_DAYS, sweep_voice_clips
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


@pytest.fixture
async def factory():
    engine = create_async_engine(URL, poolclass=None)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("Postgres no está disponible")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _clip(factory, *, served_days_ago: int) -> str:
    key = uuid.uuid4().hex + uuid.uuid4().hex
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO voice_clips (fingerprint, model, voice_id, locale, text, mime, "
                "audio, audio_ms, characters, served_at) VALUES (:k, 'eleven_v4', 'v', 'es', "
                "'Prueba.', 'audio/mpeg', :a, 1000, 7, :at)"
            ),
            {"k": key, "a": b"\xff\xfb", "at": datetime.now(UTC) - timedelta(days=served_days_ago)},
        )
        await session.commit()
    return key


async def test_an_unheard_clip_goes_and_a_heard_one_stays(factory):
    old = await _clip(factory, served_days_ago=UNSERVED_DAYS + 1)
    fresh = await _clip(factory, served_days_ago=1)
    try:
        result = await sweep_voice_clips(factory)
        async with factory() as session:
            left = set(
                (
                    await session.execute(
                        text("SELECT fingerprint FROM voice_clips WHERE fingerprint = ANY(:k)"),
                        {"k": [old, fresh]},
                    )
                ).scalars()
            )
    finally:
        async with factory() as session:
            await session.execute(
                text("DELETE FROM voice_clips WHERE fingerprint = ANY(:k)"), {"k": [old, fresh]}
            )
            await session.commit()
    assert left == {fresh}
    assert result["deleted"] >= 1 and result["stale"] >= 1
