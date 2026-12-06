# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a studio's own provider key is sealed and opened (issue #612).

The ONLY module of the API that holds a key in plaintext, and only for the length of
a call: `store` seals what a studio pasted, `open_for_turn` opens it for ONE agent
turn. Everything about the format lives in `aerset_domain.byok`; this adds the
database and the instance's key-encryption key.

Cloud swaps the wrapper (a KMS-backed `KeyWrapper`) by replacing `wrapper_for`; no
caller changes.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from aerset_api.config import Settings
from aerset_domain import byok
from aerset_domain.persistence.models import AiProviderKey


def wrapper_for(settings: Settings) -> byok.KeyWrapper:
    """The instance wrapper; raises `byok.NotConfigured` when `BYOK_KEK` is unset."""
    return byok.instance_wrapper(settings.byok_kek.get_secret_value())


async def store(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    provider: str,
    plaintext: byok.ProviderKey,
    status: str,
    wrapper: byok.KeyWrapper,
) -> AiProviderKey:
    sealed = byok.seal(plaintext, tenant_id=tenant_id, provider=provider, wrapper=wrapper)
    row = (
        await session.execute(
            select(AiProviderKey).where(
                AiProviderKey.tenant_id == tenant_id, AiProviderKey.provider == provider
            )
        )
    ).scalar_one_or_none()
    now = datetime.now(tz=UTC)
    if row is None:
        row = AiProviderKey(tenant_id=tenant_id, provider=provider)
        session.add(row)
    row.sealed = sealed
    row.kek_version = wrapper.version
    row.last4 = byok.last4(plaintext)
    row.status = status
    row.checked_at = now if status == byok.STATUS_VALID else None
    row.created_by = user_id
    await session.flush()
    return row


async def remove(session: AsyncSession, *, tenant_id: str, provider: str) -> bool:
    result = await session.execute(
        delete(AiProviderKey)
        .where(AiProviderKey.tenant_id == tenant_id, AiProviderKey.provider == provider)
        .returning(AiProviderKey.provider)
    )
    return result.first() is not None


async def open_for_turn(
    session: AsyncSession, *, tenant_id: str, provider: str, settings: Settings
) -> byok.ProviderKey | None:
    """The studio's key for `provider`, opened, or `None` when it has none that works.

    A key marked `invalid` is NOT returned: it is not retried against the provider on
    every turn, and the turn says the key needs replacing. A blob that no longer opens
    (a rotated instance key, a swapped row) is the same answer, logged by the caller
    without any of its bytes.
    """
    row = (
        await session.execute(
            select(AiProviderKey)
            .options(undefer(AiProviderKey.sealed))
            .where(
                AiProviderKey.tenant_id == tenant_id,
                AiProviderKey.provider == provider,
                AiProviderKey.status != byok.STATUS_INVALID,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    try:
        return byok.open_sealed(
            row.sealed, tenant_id=tenant_id, provider=provider, wrapper=wrapper_for(settings)
        )
    except byok.SealError, byok.NotConfigured:
        return None


async def mark_invalid(session: AsyncSession, *, tenant_id: str, provider: str) -> None:
    """A provider answered 401/403 to this key during a turn: stop offering it."""
    row = (
        await session.execute(
            select(AiProviderKey).where(
                AiProviderKey.tenant_id == tenant_id, AiProviderKey.provider == provider
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        row.status = byok.STATUS_INVALID
        row.checked_at = None
        await session.flush()


class KeyUnusable(Exception):
    """The studio HAS a key and it cannot pay a turn. `reason` is `invalid` (the provider
    rejected it) or `unopenable` (it no longer opens: a rotated instance key, a swapped row).
    Carries no payload."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def byok_route(
    session: AsyncSession, *, tenant_id: str, settings: Settings
) -> byok.ByokRoute | None:
    """The studio's own-key route for a turn.

    `None` ONLY when the studio has no key at all: that is the platform's turn, as before.
    A studio that chose its own key and whose key cannot pay raises `KeyUnusable`: the turn
    never quietly falls to OUR credits (D5), and the studio is told to replace the key.

    Gemini is the primary when the studio gave it (it serves every surface, D5); OpenAI is
    the primary only when it is the only usable key. The other usable key becomes the
    cross-provider reserve ONLY when both work: the platform's key is never a reserve here.
    """
    rows = (
        await session.execute(
            select(AiProviderKey.provider, AiProviderKey.status).where(
                AiProviderKey.tenant_id == tenant_id
            )
        )
    ).all()
    if not rows:
        return None
    opened: dict[str, byok.ProviderKey] = {}
    for provider in byok.PROVIDERS:
        key = await open_for_turn(
            session, tenant_id=tenant_id, provider=provider, settings=settings
        )
        if key is not None:
            opened[provider] = key
    if not opened:
        invalid = all(status == byok.STATUS_INVALID for _, status in rows)
        raise KeyUnusable("invalid" if invalid else "unopenable")
    primary = byok.PROVIDER_GEMINI if byok.PROVIDER_GEMINI in opened else byok.PROVIDER_OPENAI
    others = [p for p in opened if p != primary]
    if others:
        return byok.ByokRoute(primary, opened[primary], others[0], opened[others[0]])
    return byok.ByokRoute(primary, opened[primary])
