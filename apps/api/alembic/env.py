# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import os

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from aerset_domain.persistence.models import Base

config = context.config
target_metadata = Base.metadata


def get_url() -> str:
    """Migrations run as the OWNER role. No fallback, on purpose.

    This used to fall back to `DATABASE_URL`, and that fallback cost an
    afternoon (2026-08-04). `DATABASE_URL` points at `aerset_app`, the
    restricted role, and running a migration as it does NOT fail cleanly — it
    fails *halfway*. The app role can create its own tables, index them, and
    put policies on them, so migration 0034 got as far as creating
    `spot_photos` with its index and both policies, and only then hit
    `ALTER TABLE spots` with «must be owner of table spots».

    Half a migration is far worse than none: `alembic_version` never advances,
    so every retry dies on the first `CREATE TABLE` with «already exists», and
    since the migration job is an ArgoCD PreSync hook, the whole deployment
    wedges until somebody goes into the database by hand.

    The deployment manifest already worked around this by mounting exactly one
    secret key so the fallback had nothing to reach — but the trap stayed armed
    for anyone running alembic anywhere else, which is how it went off in
    `docker compose exec api`. Removing the fallback disarms it everywhere:
    without the owner URL, nothing runs at all.
    """
    url = os.environ.get("ADMIN_DATABASE_URL")
    if not url:
        raise RuntimeError(
            "ADMIN_DATABASE_URL is required to migrate, and there is no fallback: "
            "migrations must run as the owner role. In compose use the `migrate` "
            "service (`docker compose run --rm migrate`), not `exec api`."
        )
    return url


def run_migrations_offline() -> None:
    context.configure(url=get_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(get_url())
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
        await connection.commit()
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
