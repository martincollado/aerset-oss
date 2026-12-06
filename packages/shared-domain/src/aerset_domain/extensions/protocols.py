# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extension points of ADR-065: small interfaces the core asks, never `if edition == ...`.

Contract for every implementation (Community here; `aerset_cloud` and `ee/` elsewhere):

- The core only ever talks to these Protocols through `aerset_domain.extensions.get_extensions()`.
- Methods are cheap and safe to call on every request. Anything slow (a licence check, a Stripe
  lookup) is cached by the implementation.
- Nothing here raises for "no": answers are values (`False`, a `Limit`, `None` for unlimited).
  The core measures usage, compares, and turns a "no" into the right domain error.
- Only additions are ever refused: what a tenant already has is never removed or blocked.
- Stripe is never part of the core. Whatever an edition bills with stays behind
  `BillingProvider`, `UsageMetering` and the routers it adds.

The protocols carry no plan logic: a "plan" is Cloud's way of answering `Entitlements`, not a
concept the core knows. The only trace is `Limit.plan`/`Capability.plan`, an opaque label the core
prints in a refusal; the `plan` column of `tenant_settings` is Cloud's to read and write.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

# Sign-in method ids (the ones Better Auth knows, plus the enterprise ones).
EMAIL = "email"
GOOGLE = "google"
APPLE = "apple"
META = "meta"
OIDC = "oidc"
SAML = "saml"  # enterprise (ee/)
SCIM = "scim"  # enterprise (ee/): provisioning, not a login, offered through the same point

# Quota resource ids the core asks `Entitlements.limit` about. They are the keys of today's
# `tenancy.COUNTED` plus the monthly figures; an edition answers any id it does not know with
# `UNLIMITED`.
PROJECTS = "projects"
LOCATIONS = "locations"
EQUIPMENT = "equipment"
PORTFOLIO_PIECES = "portfolio_pieces"
CLIENTS = "clients"
SHOOTS_PER_MONTH = "shoots_per_month"
AGENT_QUERIES_PER_MONTH = "agent_queries_per_month"
DRONE_BRIEFINGS_PER_MONTH = "drone_briefings_per_month"
STORAGE_BYTES = "storage_bytes"

# Feature ids the core asks `Entitlements.capability` about. Community allows them all, except
# the opt-in ones below.
AGENT = "agent"
STORYBOARD = "storyboard"
MEDIA_LIBRARY = "media_library"
JOB_POSTING = "job_posting"

# Opt-in capabilities (F4, #294 and #295): the studio's public REST API with signed webhooks, and
# the authenticated studio MCP. Unlike the ones above they are CLOSED by default in Community:
# the operator opens them with an environment variable (`API_REST_ENABLED`, `STUDIO_MCP_ENABLED`,
# see `extensions.community`) and Cloud opens them for Productora. They are asked on EVERY request
# a key makes (a lapsed plan closes the door on the next call), and the answer is cheap.
API_REST = "api_rest"
STUDIO_MCP = "studio_mcp"


@dataclass(frozen=True)
class Limit:
    """A numeric allowance. `value` `None` is unlimited; `upgradable` says some plan or licence
    gives more, so a refusal may offer an upgrade."""

    value: int | None = None
    upgradable: bool = False
    #: The plan's name as the invoice prints it, when the allowance comes from a plan. The core
    #: puts it in the refusal sentence; `None` makes it say «this instance» and offer no upgrade.
    plan: str | None = None


@dataclass(frozen=True)
class Capability:
    """Whether a capability is allowed, and whether a higher plan or licence would allow it."""

    allowed: bool = True
    upgradable: bool = False
    plan: str | None = None  # see `Limit.plan`


UNLIMITED = Limit()
PERMITTED = Capability()


@dataclass(frozen=True)
class DeletionBlocker:
    """Why an account cannot be deleted yet. `code` is stable (the web words it); `tenant_id`
    names the studio in the way, or is None when the reason is not about one."""

    code: str
    tenant_id: str | None = None


@runtime_checkable
class Edition(Protocol):
    """Which edition runs and its static limits."""

    @property
    def name(self) -> str:
        """Stable id: `community`, `enterprise` or `cloud`."""
        ...

    @property
    def max_workspaces(self) -> int | None:
        """Organizations (studios) one instance may hold; `None` is unlimited."""
        ...

    @property
    def editor_seats(self) -> int | None:
        """Default members per organization; `None` is unlimited."""
        ...

    @property
    def features(self) -> frozenset[str]:
        """Ids of the `ee` features the edition ships (empty in Community)."""
        ...


@runtime_checkable
class Entitlements(Protocol):
    """What a given tenant may do right now: quotas, features and seat limits. Community answers
    from `Edition`; Enterprise from the licence; Cloud from the plan.

    Every method takes the request's `session`: an answer that comes from a row (Cloud's plan) has
    to be read on the same transaction as the count that follows, or it misses a row flushed a
    moment ago. `session` may be `None` only in code that has no database (tests of the defaults).
    """

    async def seat_limit(self, session: Any, tenant_id: str) -> int | None:
        """Members the tenant may hold; `None` is unlimited. Counting and refusing is the core's
        job: people already in are never removed."""
        ...

    async def limit(self, session: Any, tenant_id: str, resource: str) -> Limit:
        """The allowance of a counted or monthly `resource` (ids above). The core counts what
        the tenant has and refuses an addition at the limit. An unknown id is `UNLIMITED`."""
        ...

    async def capability(self, session: Any, tenant_id: str, capability: str) -> Capability:
        """Whether the tenant may use `capability` (ids above). An unknown id is `PERMITTED`.
        `API_REST` and `STUDIO_MCP` are the exception: opt-in, closed unless the edition opens
        them."""
        ...

    async def allows(self, session: Any, tenant_id: str, feature: str) -> bool:
        """Whether the tenant may use the `ee` feature `feature`. Opt-in: `False` for anything
        unknown, the opposite of `capability`."""
        ...

    async def account_deletion_blockers(
        self, session: Any, user_id: str, owned_tenant_ids: Sequence[str]
    ) -> Sequence[DeletionBlocker]:
        """What the edition needs settled before `user_id` deletes their account. Cloud answers a
        studio they own whose subscription would keep billing. `owned_tenant_ids` is EVERY studio
        they own, including co-owned ones they would only leave. `session` is read only.

        **Fails closed.** An implementation that does not define this method ITSELF (an inherited
        one does not count) makes the core refuse the deletion (`billing_unchecked`): guessing
        could leave somebody paying for nothing."""
        ...


@dataclass(frozen=True)
class AuditRecord:
    """One audited action, as an edition hands it to its sink. Nothing here is personal data
    beyond what the caller puts in `actor` and `target`: no tokens, no secrets in `detail`."""

    tenant_id: str
    #: Who did it, as `<via>:<id>` (`user:abc`, `scim:scim_x`).
    actor: str
    #: Stable, dotted verb (`scim.user_created`, `scim_token.revoked`).
    action: str
    #: What it was done to (an email, a token prefix); free text, may be empty.
    target: str = ""
    detail: Mapping[str, object] = field(default_factory=dict)
    #: UTC instant; `None` lets the sink stamp it.
    at: datetime | None = None


@runtime_checkable
class AuditSink(Protocol):
    """Where audited actions go. Community only writes them to the log; Enterprise (`audit_export`
    feature) also exports them to a JSONL file or a signed webhook.

    `emit` is synchronous and must be cheap and safe: it never raises into the caller (a broken
    sink must not break the request that was being audited), and a slow destination is the sink's
    to queue. Callers go through `aerset_domain.extensions.emit_audit`, which also swallows."""

    def emit(self, record: AuditRecord) -> None: ...


@runtime_checkable
class AuthProviders(Protocol):
    """Which sign-in methods the instance offers (ids above). Whether one is *configured* (keys
    present) stays the web app's business; this says whether it is *allowed*."""

    def methods(self) -> frozenset[str]: ...


@dataclass(frozen=True)
class WorkspaceRequest:
    """Someone asking to create an organization."""

    user_id: str
    #: Organizations the person already owns.
    owned: int
    #: Organizations the instance already holds (Community counts these).
    instance_total: int


@runtime_checkable
class WorkspaceProvisioning(Protocol):
    """Creating organizations. The organization row itself is written by Better Auth (the web
    app); this is the question it asks first, through the API, so the rule lives in one place."""

    async def may_create_workspace(self, request: WorkspaceRequest) -> Capability:
        """Whether the person may create another organization now. A refusal is a value;
        `upgradable` says a higher plan or licence would allow it."""
        ...


@dataclass(frozen=True)
class AIUsage:
    """One unit of metered AI work, as the core hands it to the metering."""

    tenant_id: str
    #: Idempotency key, stable per unit of work: charging it twice charges once.
    reference: str
    kind: str
    estimated_cost: Decimal
    cost_unit: str = "EUR"
    #: The instance serves the AI (Vertex, LiteLLM) and so it may cost the tenant. The tenant's
    #: own key (BYOK, F2) is never charged and never stopped.
    instance_served: bool = True
    #: The cost is already incurred (a turn is metered once the model answered). The metering
    #: records it instead of gating it: a refusal cannot undo a spent turn.
    settled: bool = False
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    #: Who asked, as `<via>:<user id>`.
    actor: str | None = None


@dataclass(frozen=True)
class Charge:
    """The metering's answer. Refusing is a value (`allowed=False`), never an exception."""

    allowed: bool = True
    charged: int = 0  # whatever unit the implementation counts; 0 for Community
    code: str | None = None  # stable code when refused
    upgradable: bool = False


@runtime_checkable
class UsageMetering(Protocol):
    """Charges and gives back AI usage. Separate from `Entitlements` on purpose: those are cheap,
    cacheable questions with no side effects, while a charge writes, must be idempotent and has a
    way back. Community charges nothing."""

    async def charge(self, usage: AIUsage) -> Charge:
        """Called where paid AI work is approved. Idempotent per `usage.reference`. An exception
        is not swallowed: the work fails, so a broken metering cannot hand out free AI."""
        ...

    async def refund(self, tenant_id: str, reference: str) -> None:
        """Gives back what `charge` took for `reference`. Idempotent, a no-op for a reference
        never charged. **A refunded reference may be charged again**: a refund must not leave an
        "already charged" marker that makes the new charge free."""
        ...

    # -- Optional companions (not part of the protocol: an implementation without them still
    # satisfies it, and the core then behaves as Community). Read through `optional_call`.
    #
    # `async def gateway_key(tenant_id: str) -> str | None`: the LiteLLM virtual key the
    # instance-served AI of this tenant must use, or None for the instance's single key. Asked
    # before each unit of AI work, so cache it. An exception is logged and the instance key used.
    #
    # `async def settle(tenant_id: str, reference: str, actual_cost: Decimal, cost_unit: str,
    # request_id: str | None) -> None`: the real cost of work that `charge` took up front is now
    # known (the gateway's `x-litellm-response-cost`, or the provider's own figure). Best effort;
    # idempotent; a no-op for a reference never charged or refunded.
    #
    # `async def revoke_gateway_key(tenant_id: str) -> bool`: the tenant was deleted, so its
    # gateway virtual key must go. Idempotent; True when nothing is left.


@dataclass(frozen=True)
class CancelResult:
    """What cancelling subscriptions came to. Both empty means every one is cancelled (one that
    no longer exists at the provider counts as cancelled)."""

    #: The provider cannot be asked at all right now (no key in this deployment).
    unavailable: bool = False
    #: Subscriptions the provider refused or failed to cancel.
    failed: Sequence[str] = ()

    @property
    def ok(self) -> bool:
        return not self.unavailable and not self.failed


@runtime_checkable
class BillingProvider(Protocol):
    """What the core needs from whoever bills. Today the one call site is account deletion; the
    checkout, portal, catalogue and webhook are routes the edition mounts itself (`api_routers`)
    and never go through here. Community registers none (`Extensions.billing is None`): a
    subscription on record with nobody to cancel it is refused (fail closed), never skipped."""

    @property
    def name(self) -> str:
        """Stable id of the provider (`stripe`)."""
        ...

    async def cancel_subscriptions(self, subscription_ids: Sequence[str]) -> CancelResult:
        """Cancels each subscription. A non-`ok` result makes the core undo the deletion."""
        ...


#: A router factory an edition adds to the API: takes the API's context, returns a FastAPI
#: `APIRouter`. Typed loosely on purpose: the domain package does not depend on FastAPI. A router
#: must check its own entitlement per request (the registry is built lazily).
RouterFactory = Callable[[Any], Any]

#: Marker alias for the optional companions the core reads by name.
OptionalCall = Callable[..., Awaitable[Any]]

__all__ = [
    "AGENT",
    "AGENT_QUERIES_PER_MONTH",
    "API_REST",
    "APPLE",
    "CLIENTS",
    "DRONE_BRIEFINGS_PER_MONTH",
    "EMAIL",
    "EQUIPMENT",
    "GOOGLE",
    "JOB_POSTING",
    "LOCATIONS",
    "MEDIA_LIBRARY",
    "META",
    "OIDC",
    "PERMITTED",
    "PORTFOLIO_PIECES",
    "PROJECTS",
    "SAML",
    "SCIM",
    "SHOOTS_PER_MONTH",
    "STORAGE_BYTES",
    "STORYBOARD",
    "STUDIO_MCP",
    "UNLIMITED",
    "AIUsage",
    "AuditRecord",
    "AuditSink",
    "AuthProviders",
    "BillingProvider",
    "CancelResult",
    "Capability",
    "Charge",
    "DeletionBlocker",
    "Edition",
    "Entitlements",
    "Limit",
    "RouterFactory",
    "UsageMetering",
    "WorkspaceProvisioning",
    "WorkspaceRequest",
]
