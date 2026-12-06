# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extension registry (ADR-065): Community by default, plugins by entry point or env var."""

import sys
import types
from decimal import Decimal

import pytest

from aerset_domain import extensions
from aerset_domain.extensions import (
    Extensions,
    community,
    get_extensions,
    optional_call,
    reset_extensions,
)
from aerset_domain.extensions.protocols import (
    AIUsage,
    AuthProviders,
    Capability,
    Edition,
    Entitlements,
    Limit,
    UsageMetering,
    WorkspaceProvisioning,
    WorkspaceRequest,
)


@pytest.fixture(autouse=True)
def _fresh_registry(monkeypatch):
    monkeypatch.delenv(extensions.ENV_VAR, raising=False)
    monkeypatch.delenv(community.ENV_MAX_WORKSPACES, raising=False)
    monkeypatch.delenv(community.ENV_SEATS, raising=False)
    # These tests are about the registry itself, so an installed `aerset_cloud` must
    # not leak in: the entry points are what a test controls, not what the env has.
    monkeypatch.setattr(extensions, "entry_points", lambda group: [])
    reset_extensions()
    yield
    reset_extensions()


def test_community_satisfies_every_protocol():
    ext = get_extensions()
    assert isinstance(ext.edition, Edition)
    assert isinstance(ext.entitlements, Entitlements)
    assert isinstance(ext.auth_providers, AuthProviders)
    assert isinstance(ext.provisioning, WorkspaceProvisioning)
    assert isinstance(ext.metering, UsageMetering)
    assert ext.billing is None
    assert ext.api_routers == []
    assert ext.loaded == []


async def test_community_has_no_plans_and_no_charges():
    ext = get_extensions()
    assert ext.edition.name == "community"
    assert await ext.entitlements.limit(None, "t", "projects") == Limit(None)
    assert await ext.entitlements.capability(None, "t", "agent") == Capability(True)
    assert await ext.entitlements.allows(None, "t", "sso") is False
    assert await ext.entitlements.seat_limit(None, "t") == community.COMMUNITY_SEATS
    assert await ext.entitlements.account_deletion_blockers(None, "u", ["t"]) == ()
    usage = AIUsage(tenant_id="t", reference="r", kind="agent", estimated_cost=Decimal("0.01"))
    assert (await ext.metering.charge(usage)).allowed
    assert await ext.metering.refund("t", "r") is None
    assert optional_call(ext.metering, "gateway_key") is None


async def test_community_allows_one_organization_only():
    ext = get_extensions()
    first = WorkspaceRequest(user_id="u", owned=0, instance_total=0)
    second = WorkspaceRequest(user_id="u2", owned=0, instance_total=1)
    assert (await ext.provisioning.may_create_workspace(first)).allowed
    assert not (await ext.provisioning.may_create_workspace(second)).allowed


def test_operator_caps_only_lower_the_edition(monkeypatch):
    monkeypatch.setenv(community.ENV_SEATS, "3")
    monkeypatch.setenv(community.ENV_MAX_WORKSPACES, "50")
    edition = community.CommunityEdition()
    assert edition.editor_seats == 3
    assert edition.max_workspaces == 1  # 50 cannot lift Community's one


@pytest.mark.parametrize("raw", ["0", "-2", "many"])
def test_a_typo_in_a_cap_fails_loudly(monkeypatch, raw):
    monkeypatch.setenv(community.ENV_SEATS, raw)
    with pytest.raises(ValueError):
        community.CommunityEdition()


def test_a_plugin_by_env_var_replaces_a_point(monkeypatch):
    plugin = types.ModuleType("fake_aerset_plugin")

    class Paid:
        async def charge(self, usage):
            return community.Charge(allowed=False, code="credits_insufficient", upgradable=True)

        async def refund(self, tenant_id, reference):
            return None

        async def gateway_key(self, tenant_id):
            return "sk-virtual"

    def register(ext: Extensions) -> None:
        ext.metering = Paid()
        ext.api_routers.append(lambda ctx: "router")

    plugin.__dict__["register"] = register
    monkeypatch.setitem(sys.modules, "fake_aerset_plugin", plugin)
    monkeypatch.setenv(extensions.ENV_VAR, "fake_aerset_plugin")
    ext = get_extensions()
    assert ext.loaded == ["module:fake_aerset_plugin"]
    assert ext.api_routers[0](None) == "router"
    assert optional_call(ext.metering, "gateway_key") is not None


def test_a_broken_plugin_fails_loudly(monkeypatch):
    monkeypatch.setenv(extensions.ENV_VAR, "does_not_exist_anywhere")
    with pytest.raises(ModuleNotFoundError):
        get_extensions()


def test_the_registry_is_not_built_at_import_time():
    reset_extensions()
    assert extensions._current is None


# -- AuditSink (F4): Community logs, a plugin may replace it, a broken sink never propagates --


def test_community_audit_sink_is_the_default_and_satisfies_the_protocol():
    from aerset_domain.extensions.protocols import AuditSink

    ext = get_extensions()
    assert isinstance(ext.audit, AuditSink)
    assert type(ext.audit).__name__ == "StructlogAuditSink"


def test_community_audit_sink_only_logs():
    from structlog.testing import capture_logs

    from aerset_domain.extensions import AuditRecord, emit_audit

    with capture_logs() as logs:
        emit_audit(
            AuditRecord("t1", "user:u1", "scim.user_created", "a@example.com", {"active": True})
        )
    assert [(r["event"], r["action"], r["tenant_id"]) for r in logs] == [
        ("audit", "scim.user_created", "t1")
    ]


def test_a_plugin_can_replace_the_audit_sink():
    from aerset_domain.extensions import AuditRecord, emit_audit

    seen: list[AuditRecord] = []

    class Sink:
        def emit(self, record: AuditRecord) -> None:
            seen.append(record)

    get_extensions().audit = Sink()
    record = AuditRecord("t1", "scim:x", "scim_token.created")
    emit_audit(record)
    assert seen == [record]


def test_a_broken_audit_sink_never_breaks_the_caller():
    from aerset_domain.extensions import AuditRecord, emit_audit

    class Broken:
        def emit(self, record: AuditRecord) -> None:
            raise RuntimeError("disk full")

    get_extensions().audit = Broken()
    emit_audit(AuditRecord("t1", "scim:x", "scim.user_deleted"))  # does not raise


# ---------------------------------------------------------------------------
# The two opt-in capabilities of the studio's integrations (#294, #295)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("capability", [community.API_REST, community.STUDIO_MCP])
async def test_the_integrations_are_closed_in_community_by_default(monkeypatch, capability):
    monkeypatch.delenv(community.OPT_IN_ENV[capability], raising=False)
    answer = await get_extensions().entitlements.capability(None, "t", capability)
    assert answer.allowed is False


@pytest.mark.parametrize("capability", [community.API_REST, community.STUDIO_MCP])
async def test_the_operator_can_open_them_for_the_instance(monkeypatch, capability):
    monkeypatch.setenv(community.OPT_IN_ENV[capability], "true")
    assert (await get_extensions().entitlements.capability(None, "t", capability)).allowed is True
    # ...and only that one: the other stays closed.
    other = next(c for c in community.OPT_IN_ENV if c != capability)
    monkeypatch.delenv(community.OPT_IN_ENV[other], raising=False)
    assert (await get_extensions().entitlements.capability(None, "t", other)).allowed is False


def test_a_value_that_is_not_a_clear_yes_or_no_stops_startup(monkeypatch):
    monkeypatch.setenv(community.ENV_API_REST, "maybe")
    with pytest.raises(ValueError):
        community.check_opt_in_environment()
    for check in get_extensions().startup_checks:
        with pytest.raises(ValueError):
            check("test")
