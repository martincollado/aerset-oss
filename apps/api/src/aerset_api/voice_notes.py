# SPDX-License-Identifier: AGPL-3.0-or-later
"""The crew's voice notes when a SHOOT (or its project) is deleted (#372, migration 0158).

A note's row goes with the shoot by cascade (`shoots` → `shoot_sessions` →
`shoot_session_messages`), and after that cascade there is nothing left to name its
OBJECT by. So the two deletion routes read the keys FIRST, commit the delete, and only
then delete the objects — rows → COMMIT → bucket, the order of every deletion in this
repository. An outage on the way is an orphan the sweep denounces, never a 500 over a
delete that did happen. The studio's own deletion goes through `app_delete_account()`,
which hands these keys back itself (0158).

A module of its own and not a function of `routes/live_channel.py`: the shoots and
projects routers import it, and that router imports the live view's, which imports
half of the shoot's world — a cycle waiting for the next import.
"""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_domain.persistence.storage import get_storage

log = structlog.get_logger()


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


async def voice_note_keys(
    session,
    tenant_id: str,
    *,
    shoot_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
) -> list[str]:
    """The notes' keys under ONE shoot, or under every shoot of ONE project."""
    if (shoot_id is None) == (project_id is None):
        raise ValueError("name exactly one of shoot_id, project_id")
    where = (
        "s.shoot_id = :id"
        if shoot_id is not None
        else "s.shoot_id IN (SELECT id FROM shoots WHERE project_id = :id AND tenant_id = :t)"
    )
    rows = await session.execute(
        text(
            "SELECT m.audio_key FROM shoot_session_messages m "
            "JOIN shoot_sessions s ON s.id = m.session_id AND s.tenant_id = m.tenant_id "
            f"WHERE m.tenant_id = :t AND {where} AND m.audio_key IS NOT NULL"
        ),
        {"t": tenant_id, "id": str(shoot_id if shoot_id is not None else project_id)},
    )
    return [k for k in rows.scalars() if k]


async def forget_voice_notes(keys: list[str], *, reason: str = "deleted") -> None:
    """The objects, AFTER their rows are committed. An outage is an orphan, not a 500."""
    if not keys:
        return
    store = _storage()
    for key in keys:
        try:
            await store.delete(key)
        except Exception:
            # `delete` is idempotent in both backends, so this is a real outage. The
            # vocabulary is the sweep's: `store` and the `stored_objects.kind`.
            log.exception(
                "session_voice_note_orphan",
                store="documents",
                kind="session_voice",
                key=key,
                reason=reason,
            )
