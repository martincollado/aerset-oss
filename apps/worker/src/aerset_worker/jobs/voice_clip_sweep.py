# SPDX-License-Identifier: AGPL-3.0-or-later
"""The phrase cache of the premium voice forgets what nobody hears (#341, wave D).

`voice_clips` (migration 0151) keeps every announcer phrase ElevenLabs synthesised, so
the same sentence is never paid twice. The phrases that repeat (a light threshold, a
lost connection, a NOTAM that stays active) are served again and again; the ones with
a distance or a gust in them almost never are. Without this sweep the table only
grows. With it, a clip nobody has served in `UNSERVED_DAYS` goes, and if it is said
again it is paid again — a few cents against a table that would otherwise hold every
gust of wind ever announced.

The worker connects as the owner and the table has no RLS (platform data, no tenant),
so a plain `DELETE` is the whole of it; the app role has no `DELETE` on purpose (0151).
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = structlog.get_logger()

#: A clip not served for this many days is forgotten. A month of shoots covers the
#: phrases that do repeat — the daily light thresholds, the fixed data alerts.
UNSERVED_DAYS = 30


async def sweep_voice_clips(factory: async_sessionmaker[AsyncSession]) -> dict:
    async with factory() as session:
        before = (
            await session.execute(
                text(
                    "SELECT count(*) AS total, count(*) FILTER ("
                    "  WHERE served_at < now() - make_interval(days => :days)"
                    ") AS stale FROM voice_clips"
                ),
                {"days": UNSERVED_DAYS},
            )
        ).one()
        deleted = len(
            (
                await session.execute(
                    text(
                        "DELETE FROM voice_clips "
                        "WHERE served_at < now() - make_interval(days => :days) RETURNING 1"
                    ),
                    {"days": UNSERVED_DAYS},
                )
            ).all()
        )
        await session.commit()
    result = {"total": int(before.total), "stale": int(before.stale), "deleted": int(deleted)}
    if result["stale"] and not result["deleted"]:
        log.error("voice_clip_sweep_no_effect", **result, unserved_days=UNSERVED_DAYS)
    else:
        log.info("voice_clip_sweep_done", **result, unserved_days=UNSERVED_DAYS)
    return result
