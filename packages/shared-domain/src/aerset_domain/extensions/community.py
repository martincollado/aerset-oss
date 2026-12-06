# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Community edition (AGPL): one organization, a capped number of members, the instance's own AI.

No Stripe, no plans, no credits. Everything the instance serves is the operator's to pay and to
limit; the only numbers here are the member cap and the organization cap.
"""

import os
from collections.abc import Sequence
from typing import Any

from aerset_domain.extensions.protocols import (
    API_REST,
    APPLE,
    EMAIL,
    GOOGLE,
    META,
    OIDC,
    PERMITTED,
    STUDIO_MCP,
    UNLIMITED,
    AIUsage,
    AuditRecord,
    Capability,
    Charge,
    DeletionBlocker,
    Edition,
    Limit,
    WorkspaceRequest,
)

#: Members per organization in Community. Not stated in #609 (D1..D8): it is Lightwake's number,
#: kept until the owner decides otherwise. The operator may LOWER it with `COMMUNITY_SEATS`.
COMMUNITY_SEATS = 5

#: Optional operator caps, read when the registry is built. They can only lower the edition's own
#: figure; empty or unset keeps it. A typo must not silently lift (or zero) a limit.
ENV_MAX_WORKSPACES = "MAX_WORKSPACES"
ENV_SEATS = "COMMUNITY_SEATS"

#: The opt-in capabilities (F4) and the operator switch that opens each one for EVERY organization of
#: the instance. Unlike the caps above, these RAISE what Community allows (default: closed), so a
#: value that is not a clear yes or no is a startup error and never a silently open door.
ENV_API_REST = "API_REST_ENABLED"
ENV_STUDIO_MCP = "STUDIO_MCP_ENABLED"
OPT_IN_ENV: dict[str, str] = {API_REST: ENV_API_REST, STUDIO_MCP: ENV_STUDIO_MCP}

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"", "0", "false", "no", "off"})


def operator_opens(capability: str) -> bool:
    """Whether the operator opened an opt-in capability with its environment variable.

    Read at call time (a dictionary lookup) so a process restart is the only thing that changes
    it, and a typo is refused loudly: `maybe` raises instead of guessing in either direction.
    """
    name = OPT_IN_ENV[capability]
    raw = os.environ.get(name, "").strip().lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ValueError(f"{name} must be one of 1/true/yes/on or 0/false/no/off, got {raw!r}")


def check_opt_in_environment() -> None:
    """Startup check: a bad value must stop the process, not the first request that asks."""
    for capability in OPT_IN_ENV:
        operator_opens(capability)


def _positive_int_env(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise ValueError(f"{name} must be a whole number of 1 or more, got {raw!r}")
    return value


def _lowest(*figures: int | None) -> int | None:
    known = [n for n in figures if n is not None]
    return min(known) if known else None


class CommunityEdition:
    name = "community"
    max_workspaces: int | None = 1
    editor_seats: int | None = COMMUNITY_SEATS
    features: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self.max_workspaces = _lowest(
            type(self).max_workspaces, _positive_int_env(ENV_MAX_WORKSPACES)
        )
        self.editor_seats = _lowest(type(self).editor_seats, _positive_int_env(ENV_SEATS))


class UnlimitedEntitlements:
    """Quotas and capabilities answered "no limit, everything allowed". An edition that does not
    meter by plan inherits this and keeps its own seats and `allows`."""

    async def limit(self, session: Any, tenant_id: str, resource: str) -> Limit:
        return UNLIMITED

    async def capability(self, session: Any, tenant_id: str, capability: str) -> Capability:
        if capability in OPT_IN_ENV:
            return Capability(allowed=operator_opens(capability), upgradable=False)
        return PERMITTED


class CommunityEntitlements(UnlimitedEntitlements):
    """Answers from the edition in force at call time, so a plugin may replace only `edition`."""

    def __init__(self, edition: Edition) -> None:
        self._edition = edition

    async def seat_limit(self, session: Any, tenant_id: str) -> int | None:
        return self._edition.editor_seats

    async def allows(self, session: Any, tenant_id: str, feature: str) -> bool:
        return feature in self._edition.features

    async def account_deletion_blockers(
        self, session: Any, user_id: str, owned_tenant_ids: Sequence[str]
    ) -> Sequence[DeletionBlocker]:
        return ()  # nothing is billed. A subclass has to answer for itself.


class CommunityUsageMetering:
    """Community charges nothing: no credits, no plans."""

    async def charge(self, usage: AIUsage) -> Charge:
        return Charge()

    async def refund(self, tenant_id: str, reference: str) -> None:
        return None


class CommunityAuthProviders:
    """Email, Google, Apple, Meta and generic OIDC. SAML and SCIM are `ee/`."""

    def methods(self) -> frozenset[str]:
        return frozenset({EMAIL, GOOGLE, APPLE, META, OIDC})


class SingleWorkspaceProvisioning:
    """Organizations of an instance under the edition's limit (Community: one).

    The first sign-up finds an empty instance and may create the organization; after that nobody
    can, people join by invitation. The limit is the edition's, lowered by `MAX_WORKSPACES`.
    """

    def __init__(self, edition: Edition) -> None:
        self._edition = edition

    async def may_create_workspace(self, request: WorkspaceRequest) -> Capability:
        limit = self._edition.max_workspaces
        if limit is not None and request.instance_total >= limit:
            return Capability(allowed=False, upgradable=False)
        return PERMITTED


class StructlogAuditSink:
    """Community audits to the log only: a structured line per action, nothing exported."""

    def emit(self, record: AuditRecord) -> None:
        import structlog

        structlog.get_logger("aerset.audit").info(
            "audit",
            tenant_id=record.tenant_id,
            actor=record.actor,
            action=record.action,
            target=record.target,
            detail=dict(record.detail),
        )
