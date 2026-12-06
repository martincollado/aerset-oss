# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's key to its Lightwake space, and the two calls it opens (issue #616, F5b).

With a key, «Crear en Lightwake» makes the project in the studio's own space through
Lightwake's API (`POST /v1/external/projects`) and sends the browser to it; without one,
or when anything goes wrong, the F5a form (`routes/lightwake_handoff.py`) takes over.

## Where the key is, and where it is not

Sealed with `aerset_domain.byok` under the name `lightwake` (AAD), in
`lightwake_connections`. The plaintext exists in this process for the length of one
request. It never goes into a response, a log line, an exception message or a URL: the
only strings of it that leave are its last four characters.

## Where it is sent: ONLY the instance's address

`LIGHTWAKE_URL` (+ `/api`, the path every Lightwake host routes to its API). The address
is never taken from a request, so a studio admin cannot make this server send a key, or
a brief, to a host of their choosing.

## Errors are classified, not forwarded

401/403 → `LinkRejected` (the key is dead: mark it invalid, fall back to the form).
410 → `LinkGone` (the project of that shoot was deleted in Lightwake). 429 → `LinkBusy`
(quota or rate: fall back). Anything else, a timeout included → `LinkUnavailable`.
Nothing here quotes a response body: a body that echoed the key would reach a log.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx2
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from aerset_api.config import Settings
from aerset_domain import byok
from aerset_domain.persistence.models import LightwakeConnection

#: Part of the AAD of the sealed blob; never a provider of `byok.PROVIDERS`.
SEAL_NAME = "lightwake"
KEY_PREFIX = "lws_"
MIN_KEY_LENGTH = 16
MAX_KEY_LENGTH = 200
TIMEOUT_SECONDS = 8.0

STATUS_VALID = byok.STATUS_VALID
STATUS_INVALID = byok.STATUS_INVALID


class LinkError(Exception):
    """Base of the classified failures; carries no detail on purpose."""


class LinkRejected(LinkError):
    """Lightwake does not accept the key (401/403): wrong, revoked, or its maker is no owner."""


class LinkGone(LinkError):
    """410: the project this shoot made was deleted in Lightwake."""


class LinkBusy(LinkError):
    """429: the key's monthly quota or the rate limit."""


class LinkUnavailable(LinkError):
    """Timeout, refused connection, 5xx, an answer that is not what the contract says."""


def api_base(settings: Settings) -> str | None:
    """The instance's Lightwake API address, or none when this environment has no Lightwake."""
    web = settings.lightwake_url.strip().rstrip("/")
    return f"{web}/api" if web else None


def web_base(settings: Settings) -> str | None:
    return settings.lightwake_url.strip().rstrip("/") or None


def looks_like_key(plaintext: str) -> bool:
    s = plaintext.strip()
    return (
        s.startswith(KEY_PREFIX)
        and MIN_KEY_LENGTH <= len(s) <= MAX_KEY_LENGTH
        and s.isascii()
        and not any(c.isspace() for c in s)
    )


@dataclass(frozen=True)
class Whoami:
    workspace: str
    used: int | None
    monthly: int | None


@dataclass(frozen=True)
class Created:
    path: str
    created: bool


def _headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "Accept": "application/json"}


def _classify(status: int) -> LinkError:
    if status in (401, 403):
        return LinkRejected()
    if status == 410:
        return LinkGone()
    if status == 429:
        return LinkBusy()
    return LinkUnavailable()


def _client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)


async def whoami(base: str, key: str) -> Whoami:
    """The connection test: which space the key opens and what is left of its quota."""
    try:
        async with _client() as client:
            resp = await client.get(f"{base}/v1/external/whoami", headers=_headers(key))
    except httpx2.HTTPError:
        raise LinkUnavailable from None
    if resp.status_code != 200:
        raise _classify(resp.status_code)
    try:
        body = resp.json()
        quota = body.get("quota") or {}
        return Whoami(
            workspace=str(body.get("workspace") or "")[:120],
            used=quota.get("used") if isinstance(quota.get("used"), int) else None,
            monthly=quota.get("monthly") if isinstance(quota.get("monthly"), int) else None,
        )
    except ValueError, AttributeError:
        raise LinkUnavailable from None


async def create_project(base: str, key: str, brief: dict[str, Any]) -> Created:
    """Make the project of a brief; a retry with the same `external_ref` answers the same one."""
    try:
        async with _client() as client:
            resp = await client.post(
                f"{base}/v1/external/projects", json=brief, headers=_headers(key)
            )
    except httpx2.HTTPError:
        raise LinkUnavailable from None
    if resp.status_code not in (200, 201):
        raise _classify(resp.status_code)
    try:
        body = resp.json()
        path = str(body["path"])
        created = bool(body.get("created", True))
    except ValueError, KeyError, TypeError:
        raise LinkUnavailable from None
    # A path on Lightwake's own host, nothing else: never an absolute address.
    if not path.startswith("/") or path.startswith("//") or "\\" in path:
        raise LinkUnavailable
    return Created(path=path, created=created)


# --- the sealed row ------------------------------------------------------------


async def get(session: AsyncSession, tenant_id: str) -> LightwakeConnection | None:
    return (
        await session.execute(
            select(LightwakeConnection)
            .options(undefer(LightwakeConnection.sealed))
            .where(LightwakeConnection.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()


async def store(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str | None,
    plaintext: str,
    workspace: str,
    status: str,
    wrapper: byok.KeyWrapper,
) -> LightwakeConnection:
    sealed = byok.seal(plaintext, tenant_id=tenant_id, provider=SEAL_NAME, wrapper=wrapper)
    row = await get(session, tenant_id)
    if row is None:
        row = LightwakeConnection(tenant_id=tenant_id)
        session.add(row)
    row.sealed = sealed
    row.kek_version = wrapper.version
    row.last4 = byok.last4(plaintext)
    row.workspace_name = workspace
    row.status = status
    row.checked_at = datetime.now(tz=UTC) if status == STATUS_VALID else None
    row.created_by = user_id
    await session.flush()
    return row


async def remove(session: AsyncSession, tenant_id: str) -> bool:
    result = await session.execute(
        delete(LightwakeConnection)
        .where(LightwakeConnection.tenant_id == tenant_id)
        .returning(LightwakeConnection.id)
    )
    return result.first() is not None


def open_key(row: LightwakeConnection, wrapper: byok.KeyWrapper) -> str | None:
    """The plaintext, or none when the blob no longer opens (a rotated instance key)."""
    try:
        return byok.open_sealed(
            row.sealed, tenant_id=row.tenant_id, provider=SEAL_NAME, wrapper=wrapper
        ).reveal()
    except byok.SealError:
        return None


async def mark(session: AsyncSession, row: LightwakeConnection, *, valid: bool) -> None:
    row.status = STATUS_VALID if valid else STATUS_INVALID
    row.checked_at = datetime.now(tz=UTC) if valid else None
    await session.flush()
