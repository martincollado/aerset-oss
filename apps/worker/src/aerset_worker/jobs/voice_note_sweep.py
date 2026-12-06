# SPDX-License-Identifier: AGPL-3.0-or-later
"""The crew's voice notes let go of their AUDIO after 30 days (#372, migration 0158).

A push-to-talk note from Rodando's tower is a person's VOICE. The owner's term
(2026-10-01, written in the privacy policy): the audio is kept
`session_channel.VOICE_NOTE_RETENTION_DAYS` days; the row and its TRANSCRIPT stay with
the session, because what was said is part of the day's record and the voice that
said it is not. This is what executes that term — a period nothing executes is a
promise, not a policy (#155).

## Rows → COMMIT → bucket, and why that order

For each studio with due notes the row's `audio_key` is cleared and `audio_expired_at`
stamped, the transaction commits, and only THEN are the objects deleted. A crash
between the two leaves an object with no row — an orphan, which `storage_sweep`
denounces the next morning — and never a row pointing at audio that is gone, which is
the state every deletion in this repository forbids (the screen would offer «play» on
nothing). The audio route answers 410 with the term once the key is cleared.

## Reads as the PLATFORM, writes as the STUDIO

`shoot_session_messages` is `FORCE` and this worker connects as the owner, so the
measured shape of `history_export_sweep` applies: the platform switch opens the
`platform_select` policy for the COUNT and the list of studios, and the `UPDATE` runs
under `tenant_isolation` with `app.tenant_id` set, one statement per studio. The widest
thing it can touch is one studio's rows, whatever its `WHERE` says.

## A zero cannot mean two things

«Nothing was due» and «the UPDATE saw nothing» look the same in a log, and on a
`FORCE` table the second is what a forgotten context produces. So the due count uses
the same condition as the `UPDATE`, and «there were due notes and none expired» is
ERROR as `voice_note_sweep_no_effect`.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.persistence.storage import get_storage
from aerset_domain.session_channel import VOICE_NOTE_RETENTION_DAYS
from aerset_worker.settings import get_settings

log = structlog.get_logger()

#: «This note's audio is past its term», written ONCE for the count and the UPDATE.
_DUE = "audio_key IS NOT NULL AND created_at < now() - make_interval(days => :days)"


async def sweep_voice_notes(factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    """Expire the audio of every note older than the term. Returns the pass's figures."""
    term = {"days": VOICE_NOTE_RETENTION_DAYS}
    keys: list[str] = []
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
        counted = (
            await session.execute(
                text(
                    "SELECT count(*) FILTER (WHERE audio_key IS NOT NULL) AS kept, "
                    f"count(*) FILTER (WHERE {_DUE}) AS due FROM shoot_session_messages"
                ),
                term,
            )
        ).one()
        studios = (
            (
                await session.execute(
                    text(
                        f"SELECT tenant_id FROM shoot_session_messages WHERE {_DUE} "
                        "GROUP BY tenant_id ORDER BY tenant_id"
                    ),
                    term,
                )
            )
            .scalars()
            .all()
        )
        for tenant_id in studios:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )
            keys.extend(
                (
                    await session.execute(
                        text(
                            "WITH gone AS (SELECT id, audio_key FROM shoot_session_messages "
                            f"WHERE tenant_id = :t AND {_DUE} FOR UPDATE) "
                            "UPDATE shoot_session_messages m SET audio_key = NULL, "
                            "audio_bytes = NULL, audio_expired_at = now() FROM gone "
                            "WHERE m.id = gone.id RETURNING gone.audio_key"
                        ),
                        {**term, "t": tenant_id},
                    )
                )
                .scalars()
                .all()
            )
        # Left as found: a pooled connection carrying a tenant is the next bug.
        await session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        await session.execute(text("SELECT set_config('app.platform', '', true)"))
        await session.commit()

    deleted = orphaned = 0
    if keys:
        settings = get_settings()
        store = get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
        for key in keys:
            try:
                await store.delete(key)
                deleted += 1
            except Exception:
                orphaned += 1
                # `delete` is idempotent in both backends: this is a real outage, and
                # the object is an orphan the storage sweep will name tomorrow.
                log.exception(
                    "session_voice_note_orphan",
                    store="documents",
                    kind="session_voice",
                    key=key,
                    reason="expired",
                )

    result = {
        "kept": int(counted.kept),
        "due": int(counted.due),
        "expired": len(keys),
        "objects_deleted": deleted,
        "orphans": orphaned,
        "studios": len(studios),
    }
    if result["due"] and not result["expired"]:
        log.error("voice_note_sweep_no_effect", **result, days=VOICE_NOTE_RETENTION_DAYS)
    else:
        log.info("voice_note_sweep_done", **result, days=VOICE_NOTE_RETENTION_DAYS)
    return result
