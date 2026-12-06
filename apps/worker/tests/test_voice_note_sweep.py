# SPDX-License-Identifier: AGPL-3.0-or-later
"""The crew's voice notes let go of their AUDIO after 30 days (#372, migration 0158).

Against a real Postgres and the real store, both directions: a note older than
`VOICE_NOTE_RETENTION_DAYS` loses its object and keeps its row and its transcript
(`audio_key` cleared, `audio_expired_at` stamped), and a note from yesterday keeps
everything. A chat line is never touched. The studio, its shoot and its notes are
this file's own (`owning_factory`), and the objects are written and removed by key.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from aerset_worker.jobs.voice_note_sweep import sweep_voice_notes
from aerset_worker.settings import get_settings
from sqlalchemy import text
from structlog.testing import capture_logs

from aerset_domain.persistence.storage import KIND_SESSION_VOICE, build_key, get_storage
from aerset_domain.session_channel import VOICE_NOTE_RETENTION_DAYS
from tests.conftest import owning_factory

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def owned():
    async with owning_factory(
        probes=("SELECT 1 FROM shoot_session_messages LIMIT 0",),
        reason="Postgres o la migración 0158 no están disponibles",
    ) as factory:
        yield factory


def _store():
    settings = get_settings()
    return get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket,
    )


async def _a_session(owned) -> tuple[str, str]:
    tenant = owned.studio(f"vn-{uuid.uuid4().hex[:10]}")
    ids = {k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "session")}
    async with owned() as s:
        await s.execute(
            text('INSERT INTO "organization"(id, name, slug) VALUES (:t, :t, :t)'), {"t": tenant}
        )
        await s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await s.execute(
            text(
                "INSERT INTO projects(id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Notas', :slug, 'ACTIVE')"
            ),
            {"id": ids["project"], "t": tenant, "slug": f"vn-{ids['project'][:8]}"},
        )
        await s.execute(
            text(
                "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, 'Sitio', 'RURAL', 43.4, -3.8)"
            ),
            {"id": ids["location"], "t": tenant},
        )
        await s.execute(
            text(
                "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                "status) VALUES (:id, :t, :p, :l, CURRENT_DATE, 'PLANNED')"
            ),
            {"id": ids["shoot"], "t": tenant, "p": ids["project"], "l": ids["location"]},
        )
        await s.execute(
            text(
                "INSERT INTO shoot_sessions (id, tenant_id, shoot_id, started_at) "
                "VALUES (:id, :t, :s, now() - interval '40 days')"
            ),
            {"id": ids["session"], "t": tenant, "s": ids["shoot"]},
        )
        await s.commit()
    return tenant, ids["session"]


async def _a_note(owned, tenant: str, session: str, *, days_ago: int, transcript: str | None):
    key = build_key(tenant, KIND_SESSION_VOICE, "note.webm")
    await _store().put(key, b"voz" + key.encode(), "audio/webm")
    async with owned() as s:
        await s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        note = (
            await s.execute(
                text(
                    "INSERT INTO shoot_session_messages (tenant_id, session_id, crew_role, kind, "
                    "audio_key, audio_bytes, audio_ms, audio_mime, transcript, "
                    "transcript_status, created_at) VALUES (:t, :s, 'pilot', 'voice', :k, 40, "
                    "1500, 'audio/webm', :said, :status, :at) RETURNING id"
                ),
                {
                    "t": tenant,
                    "s": session,
                    "k": key,
                    "said": transcript,
                    "status": "done" if transcript else "none",
                    "at": datetime.now(UTC) - timedelta(days=days_ago),
                },
            )
        ).scalar_one()
        await s.commit()
    return str(note), key


async def _row(owned, tenant: str, note: str):
    async with owned() as s:
        await s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        return (
            await s.execute(
                text(
                    "SELECT audio_key, audio_bytes, audio_expired_at, transcript "
                    "FROM shoot_session_messages WHERE id = :m"
                ),
                {"m": note},
            )
        ).one()


async def _exists(key: str) -> bool:
    try:
        await _store().get(key)
    except LookupError:
        return False
    return True


async def test_an_old_note_loses_its_audio_and_keeps_its_transcript(owned):
    tenant, session = await _a_session(owned)
    old, old_key = await _a_note(
        owned, tenant, session, days_ago=VOICE_NOTE_RETENTION_DAYS + 1, transcript="Para ya"
    )
    fresh, fresh_key = await _a_note(owned, tenant, session, days_ago=1, transcript=None)
    try:
        with capture_logs() as logs:
            result = await sweep_voice_notes(owned)
        gone = await _row(owned, tenant, old)
        kept = await _row(owned, tenant, fresh)
        assert gone.audio_key is None and gone.audio_bytes is None
        assert gone.audio_expired_at is not None
        assert gone.transcript == "Para ya"
        assert not await _exists(old_key)
        assert kept.audio_key == fresh_key and kept.audio_expired_at is None
        assert await _exists(fresh_key)
        assert result["expired"] >= 1 and result["objects_deleted"] >= 1
        assert result["orphans"] == 0
        assert any(line["event"] == "voice_note_sweep_done" for line in logs)
        # A second pass finds nothing of this studio to do: idempotent.
        again = await sweep_voice_notes(owned)
        assert (await _row(owned, tenant, old)).audio_expired_at == gone.audio_expired_at
        assert again["orphans"] == 0
    finally:
        await _store().delete(fresh_key)
        await _store().delete(old_key)
