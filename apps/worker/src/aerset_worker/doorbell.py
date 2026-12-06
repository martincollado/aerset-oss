# SPDX-License-Identifier: AGPL-3.0-or-later
"""ONE doorbell listener for any queue: `LISTEN` on a channel, run a pass when
it rings, never return.

The shape is `dji_import.listen_for_imports` — notifications coalesced into one
event, a failed pass logged and the loop kept, a dropped connection re-opened
after a pause with a pass on reconnect — lifted out because the THIRD queue
(the catalogue's 3D models, issue #273) would otherwise be the third copy. The
two earlier listeners are not rewritten here: they carry their own measured
docstrings and moving them is a change of its own. A fourth queue uses this.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_worker.settings import get_settings

log = structlog.get_logger()


def _listen_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def listen(
    channel: str,
    factory: async_sessionmaker,
    run: Callable[..., Awaitable[Any]],
    *,
    name: str,
    ready: asyncio.Event | None = None,
) -> None:
    """`LISTEN channel`; every ring runs `run(factory=factory)` once. Never returns."""
    import asyncpg

    dsn = _listen_dsn(get_settings().admin_database_url)
    wake = asyncio.Event()
    wake.set()  # a row written during a restart has its NOTIFY already discarded

    while True:
        connection = None
        try:
            connection = await asyncpg.connect(dsn)
            await connection.add_listener(channel, lambda *_: wake.set())
            log.info(f"{name}_listening", channel=channel)
            if ready is not None:
                ready.set()
            while True:
                await wake.wait()
                wake.clear()
                try:
                    await run(factory=factory)
                except Exception:
                    log.exception(f"{name}_doorbell_pass_failed")
                if connection.is_closed():
                    raise ConnectionError("the listening connection is closed")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception(f"{name}_listener_lost", channel=channel)
            wake.set()
            await asyncio.sleep(5)
        finally:
            if connection is not None:
                with contextlib.suppress(Exception):
                    await connection.close()
