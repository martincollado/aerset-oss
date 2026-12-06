# SPDX-License-Identifier: AGPL-3.0-or-later
"""Extension registry (ADR-065). See docs/extension-points.md for the contract and how
`aerset_cloud` and `ee/` register.

The core calls `get_extensions()`; the first call builds the Community set and then lets plugins
replace any point (and add API routes). Plugins are found two ways, both calling
`register(extensions: Extensions) -> None`:

- the `aerset.extensions` entry-point group (each entry point is that callable, or a module with a
  `register` function), for installed packages such as `aerset_cloud`;
- the `AERSET_EXTENSIONS` environment variable: comma-separated importable module names, each
  with a module-level `register` function.

Loading is lazy (first `get_extensions()`, never at import time). A plugin that fails to import or
register raises there on purpose: running with half of the edition you paid for is worse than a
loud failure. A plugin without a valid licence should call nothing and leave Community in place.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from importlib.metadata import entry_points
from typing import Any

from aerset_domain.extensions.community import (
    CommunityAuthProviders,
    CommunityEdition,
    CommunityEntitlements,
    CommunityUsageMetering,
    SingleWorkspaceProvisioning,
    StructlogAuditSink,
    check_opt_in_environment,
)
from aerset_domain.extensions.protocols import (
    AuditRecord,
    AuditSink,
    AuthProviders,
    BillingProvider,
    CancelResult,
    DeletionBlocker,
    Edition,
    Entitlements,
    UsageMetering,
    WorkspaceProvisioning,
)

ENTRY_POINT_GROUP = "aerset.extensions"
ENV_VAR = "AERSET_EXTENSIONS"

__all__ = [
    "AuditRecord",
    "AuditSink",
    "AuthProviders",
    "BillingProvider",
    "CancelResult",
    "DeletionBlocker",
    "Edition",
    "Entitlements",
    "Extensions",
    "UsageMetering",
    "WorkspaceProvisioning",
    "emit_audit",
    "get_extensions",
    "optional_call",
    "reset_extensions",
]


@dataclass
class Extensions:
    """The points. A plugin assigns the ones it replaces. `entitlements` and `provisioning` of
    Community hold the Community `edition`: replacing `edition` alone does not change them, a
    plugin that changes the limits replaces `entitlements` too."""

    edition: Edition
    entitlements: Entitlements
    auth_providers: AuthProviders
    provisioning: WorkspaceProvisioning
    metering: UsageMetering = field(default_factory=CommunityUsageMetering)
    #: Who bills. Community has none: no billing routes, no plans, nothing to cancel.
    billing: BillingProvider | None = None
    #: Where audited actions go. Community: the log. Enterprise adds JSONL / webhook export.
    audit: AuditSink = field(default_factory=StructlogAuditSink)
    #: HTTP routes a plugin adds to the API: each takes the API's context and returns an
    #: `APIRouter`. Community adds none.
    api_routers: list[Callable[[Any], Any]] = field(default_factory=list)
    #: Called once by the API's lifespan with the environment name (`local`, `stg`, `pro`): an
    #: edition checks its own configuration there and logs or raises. Community has none.
    startup_checks: list[Callable[[str], None]] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)  # plugin names applied, for diagnostics


def _community() -> Extensions:
    edition = CommunityEdition()
    return Extensions(
        edition=edition,
        entitlements=CommunityEntitlements(edition),
        auth_providers=CommunityAuthProviders(),
        provisioning=SingleWorkspaceProvisioning(edition),
        # A bad `API_REST_ENABLED`/`STUDIO_MCP_ENABLED` stops the process at start.
        startup_checks=[lambda _environment: check_opt_in_environment()],
    )


def _plugins() -> list[tuple[str, Callable[[Extensions], None]]]:
    found: list[tuple[str, Callable[[Extensions], None]]] = []
    for ep in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        obj = ep.load()
        found.append((f"entry-point:{ep.name}", getattr(obj, "register", obj)))
    for name in (n.strip() for n in os.environ.get(ENV_VAR, "").split(",")):
        if name:
            found.append((f"module:{name}", import_module(name).register))
    return found


_current: Extensions | None = None


def get_extensions() -> Extensions:
    """The registry, built on first use. Not thread-safe to *mutate* after startup."""
    global _current
    if _current is None:
        ext = _community()
        for label, register in _plugins():
            register(ext)
            ext.loaded.append(label)
        _current = ext
    return _current


def reset_extensions() -> None:
    """Forgets the registry so the next `get_extensions()` rebuilds it (tests, hot reload)."""
    global _current
    _current = None


def optional_call(target: object, name: str) -> Callable[..., Any] | None:
    """An optional companion method of an extension point (`UsageMetering.gateway_key`...), or
    None when the implementation does not have it. The core then behaves as Community."""
    method = getattr(target, name, None)
    return method if callable(method) else None


def emit_audit(record: AuditRecord) -> None:
    """Hands `record` to the edition's sink. Never raises: auditing must not break the action it
    describes (the sink decides what to do with its own failures)."""
    try:
        get_extensions().audit.emit(record)
    except Exception as exc:  # a broken sink is logged, never propagated
        import structlog

        structlog.get_logger("aerset.audit").warning(
            "audit_sink_failed", action=record.action, error=type(exc).__name__
        )
