# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a studio's model calls go: the proxy with ITS key, or straight to the provider.

`gateway_route(app, tenant_id)` is the one door the API and its routes ask. With
`AI_BACKEND=direct` it answers None and every caller keeps the operator's key exactly as
before. With `litellm` it answers the studio's `GatewayRoute` (minting the key on first use)
or raises `AiGatewayDown`, which `main.py` turns into a controlled 503: there is no operator
key to fall back to, and silently using one would spend off the studio's books (decision D5).
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from aerset_api.config import Settings
from aerset_domain.ai_gateway import BACKEND_LITELLM, GatewayRoute, parse_model_map
from aerset_domain.ai_gateway_keys import GatewayKeys, GatewayUnavailable, IssuerSettings

log = structlog.get_logger()


class AiGatewayDown(Exception):
    """The studio's key could not be had. Mapped to a 503 with a stable code."""


def build_keys(settings: Settings, session_factory) -> GatewayKeys | None:
    """None unless `AI_BACKEND=litellm`. Fully configured or it says so and stays off."""
    if settings.ai_backend != BACKEND_LITELLM:
        return None

    @asynccontextmanager
    async def own_session():
        async with session_factory() as session:
            yield session

    from decimal import Decimal

    keys = GatewayKeys(
        IssuerSettings(
            admin_url=settings.litellm_admin_url,
            issuer_key=settings.litellm_issuer_key,
            team_id=settings.litellm_team_id,
            alias_prefix=settings.litellm_key_alias_prefix,
            secret=settings.ai_keys_secret,
            budget_usd=Decimal(str(settings.litellm_key_budget_usd)),
        ),
        own_session,
    )
    if not keys.enabled or not settings.litellm_base_url:
        log.error("ai_gateway_misconfigured", hint="AI_BACKEND=litellm needs every LITELLM_* value")
    return keys


async def gateway_route(app: FastAPI, tenant_id: str) -> GatewayRoute | None:
    keys: GatewayKeys | None = getattr(app.state, "gateway_keys", None)
    if keys is None:
        return None
    settings: Settings = app.state.settings
    try:
        token = await keys.key_for(tenant_id)
    except GatewayUnavailable as exc:
        raise AiGatewayDown(str(exc)) from exc
    return GatewayRoute(
        settings.litellm_base_url, token, parse_model_map(settings.litellm_model_map)
    )


_BOUND_APP: FastAPI | None = None


def bind_app(app: FastAPI) -> None:
    """Remembers the app for callers that have no `Request` (the chat turn is also driven by
    `live_voice`). One app per process; tests that build another bind theirs."""
    global _BOUND_APP
    _BOUND_APP = app


async def current_gateway_route(tenant_id: str) -> GatewayRoute | None:
    return await gateway_route(_BOUND_APP, tenant_id) if _BOUND_APP is not None else None


async def gateway_route_for(request: Request, tenant_id: str) -> GatewayRoute | None:
    return await gateway_route(request.app, tenant_id)


async def ai_gateway_down_handler(_: Request, exc: AiGatewayDown) -> JSONResponse:
    log.error("ai_gateway_down", reason=str(exc))
    return JSONResponse(
        {"detail": "El servicio de IA no está disponible ahora mismo.", "code": "ai.unavailable"},
        status_code=503,
    )


async def revoke_orphan_keys() -> None:
    """Best-effort revocation after an account deletion (aerset#610).

    The organization is already gone (committed); this deletes its key at the proxy and its
    row. It never raises and never blocks the deletion: whatever fails is retried by the
    worker's hourly `ai_keys_prune`. Uses a short-lived OWNER session because the prune reads
    across tenants by design."""
    app = _BOUND_APP
    if app is None:
        return
    keys: GatewayKeys | None = getattr(app.state, "gateway_keys", None)
    if keys is None or not keys.enabled:
        return
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    engine = create_async_engine(app.state.settings.admin_database_url, pool_size=1)
    try:
        async with AsyncSession(engine) as session:
            await keys.prune(session)
    except Exception:
        log.warning("ai_keys_revoke_failed", exc_info=True)
    finally:
        await engine.dispose()
