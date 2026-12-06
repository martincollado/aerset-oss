# SPDX-License-Identifier: AGPL-3.0-or-later
"""Minting, storing and revoking the virtual key of an organization (aerset#610).

The impure half of `ai_gateway`. One row per organization in `ai_gateway_keys`
(migration 0169), the token sealed with `AI_KEYS_SECRET` and bound to the organization.

- **Own short transactions.** Resolving a key never rides the caller's session: a request
  that streams for a minute would hold the advisory lock for a minute and every other pod
  asking for the same studio would wait on it. `session_factory` opens its own session, the
  tenant context is set for it, and it commits before the call goes on.
- **Never two keys.** The first use takes `pg_advisory_xact_lock` on the organization,
  re-reads, mints and stores in that one transaction. A crash between mint and store leaves a
  key at the proxy with no row: the next mint answers 400 "already exists", and that is
  recovered by deleting the alias and minting once more.
- **No fallback to an operator key.** Without a key there is nothing to call with; the caller
  gets `GatewayUnavailable` and fails in a controlled way (decision D5 of #603).
- **Never leaks.** Failures are logged by status only, never by response body.
- **A failed revoke never blocks anything**: deleting an account must not wait for the proxy.
  The row stays (its organization is gone, so it is an orphan) and `prune` retries.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from decimal import Decimal

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.ai_gateway import (
    METADATA_ORG,
    UndecryptableKey,
    alias_for,
    decrypt_token,
    encrypt_token,
    tenant_of_alias,
)

log = structlog.get_logger()

TIMEOUT = httpx2.Timeout(8.0, connect=3.0)
BUDGET_DURATION = "1mo"

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class GatewayUnavailable(RuntimeError):
    """The studio has no key and none could be minted (feature off, proxy down, refused)."""


@dataclass(frozen=True)
class IssuerSettings:
    admin_url: str
    issuer_key: str
    team_id: str
    alias_prefix: str
    secret: str
    budget_usd: Decimal

    @property
    def enabled(self) -> bool:
        return all((self.admin_url, self.issuer_key, self.team_id, self.alias_prefix, self.secret))


class GatewayKeys:
    def __init__(
        self,
        settings: IssuerSettings,
        session_factory: SessionFactory,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._s = settings
        self._factory = session_factory
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return self._s.enabled

    async def key_for(self, tenant_id: str) -> str:
        """The organization's token, minted on first use. Raises `GatewayUnavailable`."""
        if not self.enabled:
            raise GatewayUnavailable("gateway keys are not configured")
        token = await self._read(tenant_id)
        if token is not None:
            return token
        token = await self._mint_and_store(tenant_id)
        if token is None:
            raise GatewayUnavailable("could not mint the organization's key")
        return token

    # -- the table --------------------------------------------------------------------------

    async def _read(self, tenant_id: str) -> str | None:
        async with self._factory() as session:
            await _tenant(session, tenant_id)
            row = (
                await session.execute(
                    text("SELECT token_ciphertext FROM ai_gateway_keys WHERE tenant_id = :t"),
                    {"t": tenant_id},
                )
            ).first()
        if row is None:
            return None
        try:
            return decrypt_token(self._s.secret, tenant_id, row[0])
        except UndecryptableKey:
            log.error("gateway_key_undecryptable", tenant_id=tenant_id)
            return None

    async def _mint_and_store(self, tenant_id: str) -> str | None:
        async with self._factory() as session:
            await _tenant(session, tenant_id)
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"ai_gateway_keys:{tenant_id}"},
            )
            row = (
                await session.execute(
                    text("SELECT token_ciphertext FROM ai_gateway_keys WHERE tenant_id = :t"),
                    {"t": tenant_id},
                )
            ).first()
            if row is not None:
                try:
                    return decrypt_token(self._s.secret, tenant_id, row[0])
                except UndecryptableKey:
                    await session.execute(
                        text("DELETE FROM ai_gateway_keys WHERE tenant_id = :t"), {"t": tenant_id}
                    )
            alias = alias_for(self._s.alias_prefix, tenant_id)
            token = await self._generate(tenant_id, alias)
            if token is None:
                return None
            await session.execute(
                text(
                    "INSERT INTO ai_gateway_keys "
                    "(tenant_id, key_alias, token_ciphertext, max_budget_usd) "
                    "VALUES (:t, :a, :c, :b)"
                ),
                {
                    "t": tenant_id,
                    "a": alias,
                    "c": encrypt_token(self._s.secret, tenant_id, token),
                    "b": self._s.budget_usd,
                },
            )
            await session.commit()
            log.info("ai_gateway_key_minted", tenant_id=tenant_id)
            return token

    # -- the proxy --------------------------------------------------------------------------

    async def _post(self, path: str, body: dict) -> httpx2.Response | None:
        url = self._s.admin_url.rstrip("/") + path
        headers = {"Authorization": f"Bearer {self._s.issuer_key}"}
        try:
            async with httpx2.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
                return await client.post(url, json=body, headers=headers)
        except httpx2.HTTPError as exc:
            log.error("gateway_request_failed", path=path, kind=type(exc).__name__)
            return None

    async def _generate(self, tenant_id: str, alias: str) -> str | None:
        body = {
            "team_id": self._s.team_id,
            "key_alias": alias,
            "key_type": "llm_api",
            "max_budget": float(self._s.budget_usd),
            "budget_duration": BUDGET_DURATION,
            "metadata": {METADATA_ORG: tenant_id, "app": "aerset"},
        }
        response = await self._post("/key/generate", body)
        if response is not None and response.status_code == 400 and _exists(response):
            if not await self.delete_alias(alias):
                return None
            response = await self._post("/key/generate", body)
        if response is None or response.status_code != 200:
            log.error(
                "gateway_key_mint_failed",
                tenant_id=tenant_id,
                status=response.status_code if response is not None else None,
            )
            return None
        try:
            token = response.json().get("key")
        except ValueError:
            token = None
        return token if isinstance(token, str) and token else None

    async def delete_alias(self, alias: str) -> bool:
        """True when the key is gone (or never was)."""
        response = await self._post("/key/delete", {"key_aliases": [alias]})
        if response is None:
            return False
        if response.status_code in (200, 404) or (
            response.status_code == 400 and _not_found(response)
        ):
            return True
        log.error("gateway_key_delete_failed", status=response.status_code)
        return False

    # -- retiring ---------------------------------------------------------------------------

    async def prune(self, admin_session: AsyncSession) -> int:
        """Revokes the keys of organizations that no longer exist (account deletion), then
        their rows. `admin_session` is the OWNER's: it reads across tenants by design.
        Returns how many were removed; a refused delete leaves its row for the next run."""
        if not self.enabled:
            return 0
        rows = (
            await admin_session.execute(
                text(
                    "SELECT k.tenant_id, k.key_alias FROM ai_gateway_keys k "
                    "LEFT JOIN organization o ON o.id = k.tenant_id WHERE o.id IS NULL"
                )
            )
        ).all()
        removed = 0
        for tenant_id, alias in rows:
            if tenant_of_alias(self._s.alias_prefix, alias) != tenant_id:
                log.error("gateway_key_alias_mismatch", tenant_id=tenant_id)
                continue
            if not await self.delete_alias(alias):
                continue
            await admin_session.execute(
                text("DELETE FROM ai_gateway_keys WHERE tenant_id = :t"), {"t": tenant_id}
            )
            removed += 1
            log.info("gateway_key_pruned", tenant_id=tenant_id)
        await admin_session.commit()
        return removed


async def _tenant(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


def _exists(response: httpx2.Response) -> bool:
    return "already exist" in response.text.lower()


def _not_found(response: httpx2.Response) -> bool:
    body = response.text.lower()
    return "not found" in body or "does not exist" in body
