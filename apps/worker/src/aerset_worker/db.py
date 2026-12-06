# SPDX-License-Identifier: AGPL-3.0-or-later
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from aerset_worker.settings import get_settings

# Owner role — see settings.admin_database_url for why.
_engine = create_async_engine(
    get_settings().admin_database_url,
    pool_pre_ping=True,
    pool_size=4,
    max_overflow=6,
)

_session_factory = async_sessionmaker(
    bind=_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return _session_factory
