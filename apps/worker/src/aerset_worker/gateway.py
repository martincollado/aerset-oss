# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker's door to the AI gateway (aerset#610): the studio's key, or None (direct)."""

from __future__ import annotations

from decimal import Decimal

import structlog

from aerset_domain.ai_gateway import BACKEND_LITELLM, GatewayRoute, parse_model_map
from aerset_domain.ai_gateway_keys import GatewayKeys, GatewayUnavailable, IssuerSettings
from aerset_worker.settings import Settings, get_settings

log = structlog.get_logger(__name__)

_keys: GatewayKeys | None = None


def gateway_keys(factory, settings: Settings | None = None) -> GatewayKeys | None:
    """None unless `AI_BACKEND=litellm`. Built once per process."""
    global _keys
    s = settings or get_settings()
    if s.ai_backend != BACKEND_LITELLM:
        return None
    if _keys is None:
        _keys = GatewayKeys(
            IssuerSettings(
                admin_url=s.litellm_admin_url,
                issuer_key=s.litellm_issuer_key,
                team_id=s.litellm_team_id,
                alias_prefix=s.litellm_key_alias_prefix,
                secret=s.ai_keys_secret,
                budget_usd=Decimal(str(s.litellm_key_budget_usd)),
            ),
            factory,
        )
    return _keys


async def route_for(factory, tenant_id: str) -> GatewayRoute | None:
    """The studio's route. Raises `GatewayUnavailable` when the gateway is on but no key
    can be had: there is no operator key to fall back to (decision D5 of #603)."""
    s = get_settings()
    keys = gateway_keys(factory, s)
    if keys is None:
        return None
    key = await keys.key_for(tenant_id)
    if not s.litellm_base_url:
        raise GatewayUnavailable("LITELLM_BASE_URL is not set")
    return GatewayRoute(s.litellm_base_url, key, parse_model_map(s.litellm_model_map))
