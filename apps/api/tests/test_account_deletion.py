# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting an account: what it takes with it, what it respects and what it refuses to do.

These tests exist because deletion is the only operation of the product that
cannot be undone, and because the four things it fixes **do not fail loudly when
they break**: an orphaned organization keeps charging in silence, a badly
recomputed average keeps showing a believable number, a `DELETE` that skips the
brake leaves a team with no owner without saying anything, and a subscription
nobody cancels **keeps charging** with a 204 in front of it.

That fourth one is #158 and it is the one that makes the end of the file
required reading: everything else measures a person with ONE organization, which
is exactly where the query capped by RLS was right by accident.

The cascade, moreover, **does not go through RLS**. Measured during development:
with the application role and the context set to another tenant, `DELETE FROM
organization` took that organization's documents away without a complaint. That
is why the raw privilege was withdrawn in 0039 and the only path is
`app_delete_account()` — and it is why `test_app_role_cannot_delete_organizations`
is the most important test in the file, even though it looks like the dullest.

It needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_api.auth import Principal
from aerset_api.routes import account as ruta_cuenta
from aerset_domain.enums import MemberRole
from aerset_domain.errors import ConflictError
from aerset_domain.extensions import CancelResult, get_extensions, reset_extensions
from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def admin():
    engine = build_engine(ADMIN_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def app_engine():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield engine
    await engine.dispose()


async def _create_person(conn, uid: str, org_id: str, role: str = "owner") -> None:
    await conn.execute(
        text("INSERT INTO \"user\" (id, name, email) VALUES (:id, :id, :id || '@example.test')"),
        {"id": uid},
    )
    await conn.execute(
        text(
            'INSERT INTO member (id, "organizationId", "userId", role, "createdAt") '
            "VALUES (:m, :org, :id, :rol, now())"
        ),
        {"m": f"m-{uid}-{org_id}", "org": org_id, "id": uid, "rol": role},
    )


async def _create_org(conn, org_id: str) -> None:
    await conn.execute(
        text(
            'INSERT INTO organization (id, name, slug, "createdAt") VALUES (:id, :id, :id, now())'
        ),
        {"id": org_id},
    )
    await conn.execute(text("INSERT INTO tenant_settings (tenant_id) VALUES (:id)"), {"id": org_id})


@pytest_asyncio.fixture
async def scenario(admin):
    """Ana alone in her organization, with a document and a spot of her own.

    She also rates Luis's spot, so that his average can be checked to be
    recomputed when Ana disappears.
    """
    suf = uuid.uuid4().hex[:8]
    ana, luis = f"u-ana-{suf}", f"u-luis-{suf}"
    org_ana, org_luis = f"org-ana-{suf}", f"org-luis-{suf}"

    async with admin.begin() as conn:
        for org in (org_ana, org_luis):
            await _create_org(conn, org)
        await _create_person(conn, ana, org_ana)
        await _create_person(conn, luis, org_luis)

        await conn.execute(
            text(
                # `category` and `kind` with values from the real vocabulary. The
                # ones that used to be here —`operador` / `licencia`— do not
                # exist in any enum of the product and went in all the same,
                # because until migration 0066 the column was free text. It is
                # the same hole that `CHECK` closes, found in the least
                # suspicious place: a test row written by hand.
                "INSERT INTO documents (tenant_id, category, kind, title, storage_key, filename) "
                "VALUES (:org, 'PILOT', 'QUALIFICATION', 'Licencia', :key, 'l.pdf')"
            ),
            {"org": org_ana, "key": f"{org_ana}/doc-1"},
        )
        await conn.execute(
            text(
                "INSERT INTO spots (id, slug, name, lat, lon, created_by, status) "
                "VALUES (:id, :slug, 'De Luis', 43.4, -3.9, :luis, 'published')"
            ),
            {"id": (spot := uuid.uuid4()), "slug": f"de-luis-{suf}", "luis": luis},
        )
        # Two ratings: Ana's (4) and Luis's (2). Average 3.
        for who, note in ((ana, 4), (luis, 2)):
            await conn.execute(
                text("INSERT INTO spot_ratings (spot_id, user_id, rating) VALUES (:s, :u, :r)"),
                {"s": spot, "u": who, "r": note},
            )
        await conn.execute(
            text("UPDATE spots SET rating_avg = 3.00, rating_count = 2 WHERE id = :s"),
            {"s": spot},
        )

    yield {"ana": ana, "luis": luis, "org_ana": org_ana, "org_luis": org_luis, "spot": spot}

    async with admin.begin() as conn:
        await conn.execute(
            text("DELETE FROM spots WHERE created_by = ANY(:ids) OR created_by IS NULL"),
            {"ids": [ana, luis]},
        )
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})
        await conn.execute(
            text("DELETE FROM organization WHERE id = ANY(:ids)"), {"ids": [org_ana, org_luis]}
        )


# ─────────────────────────────────────────────── the withdrawn privilege ──


async def test_app_role_cannot_delete_organizations(app_engine, scenario):
    """The dull test and the most important one.

    A cascading deletion does not go through RLS, so while the role held
    `DELETE` on `organization` it could take ANY tenant's data away without any
    policy saying a word. 0039 took the privilege away from it.
    """
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM organization WHERE id = :org"), {"org": scenario["org_luis"]}
            )


async def test_app_role_cannot_delete_users(app_engine, scenario):
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": scenario["luis"]})


# ─────────────────────────────────────────────────────────── the deletion ──


async def test_deleting_takes_the_org_and_its_documents(app_engine, admin, scenario):
    """What mine number one left alive: the organization and everything of its own."""
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": scenario["ana"]})

    async with admin.begin() as conn:
        orgs = (
            await conn.execute(
                text("SELECT count(*) FROM organization WHERE id = :o"),
                {"o": scenario["org_ana"]},
            )
        ).scalar_one()
        docs = (
            await conn.execute(
                text("SELECT count(*) FROM documents WHERE tenant_id = :o"),
                {"o": scenario["org_ana"]},
            )
        ).scalar_one()
        user = (
            await conn.execute(
                text('SELECT count(*) FROM "user" WHERE id = :u'), {"u": scenario["ana"]}
            )
        ).scalar_one()
    assert (orgs, docs, user) == (0, 0, 0)


async def test_deleting_recomputes_other_peoples_averages(app_engine, admin, scenario):
    """Mine number two: the spot is LUIS'S, and his average included Ana's rating.

    Without the recomputation it would stay at 3.00 over two ratings when there
    is only one left, of 2 — a believable number, on somebody else's screen, for
    ever.
    """
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": scenario["ana"]})

    async with admin.begin() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT rating_avg, rating_count FROM spots WHERE id = :s"),
                    {"s": scenario["spot"]},
                )
            )
            .mappings()
            .one()
        )
    assert float(row["rating_avg"]) == 2.00
    assert row["rating_count"] == 1


async def test_a_spot_left_with_no_votes_goes_back_to_unrated(app_engine, admin, scenario):
    """The likeliest case in a young community: the only rating was hers."""
    async with admin.begin() as conn:
        await conn.execute(
            text("DELETE FROM spot_ratings WHERE spot_id = :s AND user_id = :u"),
            {"s": scenario["spot"], "u": scenario["luis"]},
        )
        await conn.execute(
            text("UPDATE spots SET rating_avg = 4.00, rating_count = 1 WHERE id = :s"),
            {"s": scenario["spot"]},
        )

    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": scenario["ana"]})

    async with admin.begin() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT rating_avg, rating_count FROM spots WHERE id = :s"),
                    {"s": scenario["spot"]},
                )
            )
            .mappings()
            .one()
        )
    assert row["rating_avg"] is None
    assert row["rating_count"] == 0


async def test_contributions_survive_their_author(app_engine, admin, scenario):
    """What 0029 decided and this cannot break: the map keeps what that person
    contributed, even if she leaves."""
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                "VALUES (:slug, 'De Ana', 43.4, -3.9, :ana, 'published')"
            ),
            {"slug": f"de-ana-{uuid.uuid4().hex[:8]}", "ana": scenario["ana"]},
        )

    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": scenario["ana"]})

    async with admin.begin() as conn:
        live_ones = (
            await conn.execute(
                text("SELECT count(*) FROM spots WHERE name = 'De Ana' AND created_by IS NULL")
            )
        ).scalar_one()
    assert live_ones == 1


# ─────────────────────────────────────────────────────────────── the brake ──


async def test_refuses_when_sole_owner_of_a_shared_org(app_engine, admin, scenario):
    """Leaving cannot strand a team with no owner and no way to be billed."""
    async with admin.begin() as conn:
        await _create_person(conn, f"{scenario['ana']}-socio", scenario["org_ana"], "member")

    with pytest.raises(DBAPIError, match="sole_owner_with_members"):
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": scenario["ana"]})

    # And it has deleted nothing along the way.
    async with admin.begin() as conn:
        still_there = (
            await conn.execute(
                text('SELECT count(*) FROM "user" WHERE id = :u'), {"u": scenario["ana"]}
            )
        ).scalar_one()
        await conn.execute(
            text('DELETE FROM "user" WHERE id = :u'), {"u": f"{scenario['ana']}-socio"}
        )
    assert still_there == 1


async def test_leaves_a_shared_org_alone_when_someone_else_owns_it(app_engine, admin, scenario):
    """If there is another owner, the person leaves and the organization stays."""
    other = f"{scenario['ana']}-jefe"
    async with admin.begin() as conn:
        await _create_person(conn, other, scenario["org_ana"], "owner")

    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": scenario["ana"]})

    async with admin.begin() as conn:
        live_org = (
            await conn.execute(
                text("SELECT count(*) FROM organization WHERE id = :o"),
                {"o": scenario["org_ana"]},
            )
        ).scalar_one()
        members = (
            await conn.execute(
                text('SELECT count(*) FROM member WHERE "organizationId" = :o'),
                {"o": scenario["org_ana"]},
            )
        ).scalar_one()
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": other})
    assert live_org == 1
    assert members == 1


# ────────────────────────────────────── two organizations, and the money ──
#
# Issue #158. Everything above measures a person with ONE organization, which is
# where the capped query was right by accident.


#: The query `delete_account` used to make before 0069, verbatim. It is kept
#: here because it is the reproduction: while `tenant_settings` carries `FORCE`,
#: asking this from the request's session returns the active organization and no
#: other.
_QUERY_THE_ROUTE_USED_TO_RUN = """
SELECT ts.tenant_id, ts.stripe_subscription_id
FROM tenant_settings ts
WHERE ts.tenant_id IN (
    SELECT o.id FROM member m
    JOIN organization o ON o.id = m."organizationId"
    WHERE m."userId" = :u
      AND (SELECT count(*) FROM member x WHERE x."organizationId" = o.id) = 1
)
ORDER BY ts.tenant_id
"""

#: Its subquery, on its own. `member` and `organization` belong to Better Auth
#: and carry no RLS, so this half ALWAYS saw both: the bug comes in through the
#: outer table, which is the one nobody looks at when reading the SQL.
_THE_SUBQUERY_ALONE = """
SELECT o.id FROM member m
JOIN organization o ON o.id = m."organizationId"
WHERE m."userId" = :u
  AND (SELECT count(*) FROM member x WHERE x."organizationId" = o.id) = 1
ORDER BY o.id
"""


@pytest_asyncio.fixture
async def two_lone_orgs(admin):
    """Ana, alone in two organizations, each with a subscription and a document."""
    suf = uuid.uuid4().hex[:8]
    ana = f"u-ana2-{suf}"
    orgs = [f"org-a2-{suf}", f"org-b2-{suf}"]

    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO \"user\" (id, name, email) VALUES (:id, :id, :id || '@example.test')"
            ),
            {"id": ana},
        )
        for i, org in enumerate(orgs):
            await conn.execute(
                text(
                    'INSERT INTO organization (id, name, slug, "createdAt") '
                    "VALUES (:id, :id, :id, now())"
                ),
                {"id": org},
            )
            await conn.execute(
                text(
                    "INSERT INTO tenant_settings (tenant_id, stripe_subscription_id) "
                    "VALUES (:id, :s)"
                ),
                {"id": org, "s": f"sub_{suf}_{i}"},
            )
            await conn.execute(
                text(
                    'INSERT INTO member (id, "organizationId", "userId", role, "createdAt") '
                    "VALUES (:m, :org, :u, 'owner', now())"
                ),
                {"m": f"m-{org}", "org": org, "u": ana},
            )
            await conn.execute(
                text(
                    "INSERT INTO documents "
                    "(tenant_id, category, kind, title, storage_key, filename) "
                    "VALUES (:org, 'PILOT', 'QUALIFICATION', 'Licencia', :key, 'l.pdf')"
                ),
                {"org": org, "key": f"{org}/doc"},
            )

    yield {
        "ana": ana,
        "orgs": orgs,
        "suscripciones": {f"sub_{suf}_0", f"sub_{suf}_1"},
        "claves": {f"{orgs[0]}/doc", f"{orgs[1]}/doc"},
    }

    async with admin.begin() as conn:
        await conn.execute(text("DELETE FROM organization WHERE id = ANY(:ids)"), {"ids": orgs})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": ana})


async def test_the_query_the_route_made_saw_ONE_organization_out_of_TWO(app_engine, two_lone_orgs):
    """The reproduction, with the application role and a request's context.

    This test does not check a fix: it checks the MECHANISM, and that is why it
    stays even though the fix is done. While `tenant_settings` carries `FORCE`,
    asking this from the request's session returns the active organization and no
    other — so the answer is not to write the query better, it is not to ask it
    from here.

    It runs as `aerset_app`, which is not a superuser even locally, so here it
    can be seen without setting up a probe.
    """
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": two_lone_orgs["orgs"][0]}
        )
        subconsulta = (
            (await conn.execute(text(_THE_SUBQUERY_ALONE), {"u": two_lone_orgs["ana"]}))
            .scalars()
            .all()
        )
        seen_ones = (
            (await conn.execute(text(_QUERY_THE_ROUTE_USED_TO_RUN), {"u": two_lone_orgs["ana"]}))
            .mappings()
            .all()
        )

    assert list(subconsulta) == two_lone_orgs["orgs"], "the subquery does find both of them"
    assert [f["tenant_id"] for f in seen_ones] == [two_lone_orgs["orgs"][0]], (
        "the whole query is capped to the active organization"
    )
    assert len(seen_ones) == 1, "one of the two subscriptions was never cancelled"


async def test_deleting_returns_both_subscriptions_and_both_files(app_engine, two_lone_orgs):
    """The contract the route now depends on.

    Locally this would pass broken too, because the function's owner is a
    superuser and skips RLS: the check that really counts runs in
    `test_definer_under_force.py`, with a copy of the function whose owner is a
    `NOSUPERUSER NOBYPASSRLS` role. This one pins the SHAPE of what is returned,
    which is what `routes/account.py` relies on.
    """
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": two_lone_orgs["orgs"][0]}
        )
        row = (
            (
                await conn.execute(
                    text("SELECT * FROM app_delete_account(:u)"), {"u": two_lone_orgs["ana"]}
                )
            )
            .mappings()
            .one()
        )
    assert row["orgs_borradas"] == 2
    assert set(row["suscripciones"]) == two_lone_orgs["suscripciones"]
    assert set(row["claves_de_fichero"]) == two_lone_orgs["claves"]


async def test_the_preview_does_not_say_there_is_no_subscription_when_there_is_one(
    app_engine, admin, two_lone_orgs
):
    """What is shown BEFORE asking «¿seguro?».

    Counted with the same capped `FROM tenant_settings`, with the active
    organization having no subscription and the other one having one, the screen
    said there was none and the charge went through all the same.

    The column is set to NULL by the OWNER role because the application's one has
    no `UPDATE` on the Stripe columns (0021) — which is another property of this
    repository and it is right that it gets in the way here.
    """
    async with admin.begin() as conn:
        await conn.execute(
            text("UPDATE tenant_settings SET stripe_subscription_id = NULL WHERE tenant_id = :t"),
            {"t": two_lone_orgs["orgs"][0]},
        )
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": two_lone_orgs["orgs"][0]}
        )
        row = (
            (
                await conn.execute(
                    text("SELECT * FROM app_account_deletion_plan(:u)"), {"u": two_lone_orgs["ana"]}
                )
            )
            .mappings()
            .one()
        )
    assert row["con_suscripcion"] is True
    assert (row["organizaciones"], row["documentos"]) == (2, 2)


# ─────────────────────────────────────────── the order, when Stripe fails ──


class _FakeBilling:
    """A `BillingProvider` that never goes out to the network. It notes what it is asked to
    cancel and, if told to, fails the way a provider fails when it does not answer."""

    name = "fake"

    def __init__(self, calls: list[str], status: dict) -> None:
        self._calls = calls
        self._status = status

    async def cancel_subscriptions(self, subscription_ids):
        failed: list[str] = []
        for sub_id in subscription_ids:
            self._calls.append(sub_id)
            if self._status["falla"]:
                failed.append(sub_id)
                break
        return CancelResult(failed=tuple(failed))


@pytest.fixture
def fake_billing(monkeypatch):
    """Registers a fake `BillingProvider` in the extension registry.

    Without one the route refuses down another path —the one that says «no hay forma de
    cancelar»— and the order would not be measured, which is what matters here. (The Stripe
    implementation of the provider has its own tests in `packages/aerset-cloud`.)
    """
    calls: list[str] = []
    status = {"falla": False}
    reset_extensions()
    monkeypatch.setattr(get_extensions(), "billing", _FakeBilling(calls, status))
    yield {"llamadas": calls, "estado": status}
    reset_extensions()


async def _delete_through_the_route(engine, user_id: str, tenant_id: str) -> None:
    """The real route, with a real session and the request's context."""
    fabrica = async_sessionmaker(engine, expire_on_commit=False)
    async with fabrica() as session:
        await session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
        )
        await ruta_cuenta.delete_account(
            session,
            Principal(
                user_id=user_id,
                email=f"{user_id}@example.test",
                tenant_id=tenant_id,
                role=MemberRole.OWNER,
            ),
        )


async def test_a_failure_cancelling_in_stripe_deletes_nothing(
    app_engine, admin, two_lone_orgs, fake_billing
):
    """The property the previous order bought, and that has to be kept.

    The deletion happens before the call to Stripe, but **without committing**: a
    failure to cancel does a `ROLLBACK`. The opposite —delete, commit and cancel
    afterwards— is literally this issue's damage caused by hand: rows deleted and
    a live subscription.
    """
    fake_billing["estado"]["falla"] = True

    with pytest.raises(ConflictError, match="No hemos borrado nada"):
        await _delete_through_the_route(app_engine, two_lone_orgs["ana"], two_lone_orgs["orgs"][0])

    # Without this, the test would also pass if the route had never reached Stripe.
    assert fake_billing["llamadas"], "no cancellation was even attempted"

    async with admin.begin() as conn:
        user = (
            await conn.execute(
                text('SELECT count(*) FROM "user" WHERE id = :u'), {"u": two_lone_orgs["ana"]}
            )
        ).scalar_one()
        orgs = (
            await conn.execute(
                text("SELECT count(*) FROM organization WHERE id = ANY(:ids)"),
                {"ids": two_lone_orgs["orgs"]},
            )
        ).scalar_one()
        docs = (
            await conn.execute(
                text("SELECT count(*) FROM documents WHERE tenant_id = ANY(:ids)"),
                {"ids": two_lone_orgs["orgs"]},
            )
        ).scalar_one()
    assert (user, orgs, docs) == (1, 2, 2), "the ROLLBACK has to give everything back"


async def test_with_no_billing_provider_a_subscription_on_record_refuses_the_deletion(
    app_engine, admin, two_lone_orgs, monkeypatch
):
    """Community has no `BillingProvider`: a subscription on record that nobody can cancel is
    refused (fail closed, ADR-065), never skipped. Deleting would leave a live charge behind."""
    reset_extensions()
    monkeypatch.setattr(get_extensions(), "billing", None)

    with pytest.raises(ConflictError) as refused:
        await _delete_through_the_route(app_engine, two_lone_orgs["ana"], two_lone_orgs["orgs"][0])
    assert refused.value.code == "account.subscription_cannot_be_cancelled"

    async with admin.begin() as conn:
        user = (
            await conn.execute(
                text('SELECT count(*) FROM "user" WHERE id = :u'), {"u": two_lone_orgs["ana"]}
            )
        ).scalar_one()
    assert user == 1, "the ROLLBACK has to give everything back"


async def test_the_route_cancels_BOTH_subscriptions(app_engine, admin, two_lone_orgs, fake_billing):
    """The end of the chain: what the function returns is what gets cancelled."""
    await _delete_through_the_route(app_engine, two_lone_orgs["ana"], two_lone_orgs["orgs"][0])

    assert set(fake_billing["llamadas"]) == two_lone_orgs["suscripciones"]
    async with admin.begin() as conn:
        live = (
            await conn.execute(
                text("SELECT count(*) FROM organization WHERE id = ANY(:ids)"),
                {"ids": two_lone_orgs["orgs"]},
            )
        ).scalar_one()
    assert live == 0


async def test_the_brake_trips_before_calling_stripe(
    app_engine, admin, two_lone_orgs, fake_billing
):
    """Cancelling the subscription of an organization that afterwards is NOT
    deleted is the same damage from the other side.

    With the deletion inside the transaction, the brake —the route's and the
    function's own— always happens before the first call to Stripe. Here it is
    measured down the path that can be set up: somebody who is the sole owner of
    an organization with more people in it cannot leave, and nothing of hers is
    cancelled.
    """
    socio = f"{two_lone_orgs['ana']}-socio"
    async with admin.begin() as conn:
        await _create_person(conn, socio, two_lone_orgs["orgs"][1], "member")

    with pytest.raises(ConflictError, match="única persona propietaria"):
        await _delete_through_the_route(app_engine, two_lone_orgs["ana"], two_lone_orgs["orgs"][0])

    assert fake_billing["llamadas"] == [], "nothing that is not going to be deleted gets cancelled"
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": socio})


# ──────────────────────────────────────────────── the black box goes too ──
#
# Issue **#248**, wave 64. The other half of «borrado fino»: a person can now
# throw away one flight's telemetry, its pilot trace or its photos, and the
# question this section answers is the one underneath that — **does all of it go
# when the account does?**
#
# Nine tables hang off a studio's flights and every one of them is somebody's
# position, second by second: `flight_import_jobs`, `flight_telemetry`,
# `flight_events`, `flight_photos`, `flight_context`, `flight_tags`,
# `occurrences`, `flight_shares` and `history_export_jobs`. They are checked
# TOGETHER and by name rather than one test per table, because what fails here is
# never one table — it is a table added in a later wave that nobody added to this
# list, and a list is the only shape that can say so.

#: The nine, in the order migrations created them. Written out rather than
#: discovered, on purpose: a sweep of «every table with a `tenant_id`» would go
#: green the day somebody adds a tenth and forgets it, because it would sweep the
#: tenth too and find it empty in a database where nothing wrote to it.
BLACK_BOX_TABLES = (
    "flight_import_jobs",
    "flight_telemetry",
    "flight_events",
    "flight_photos",
    "flight_context",
    "flight_tags",
    "occurrences",
    "flight_shares",
    "history_export_jobs",
)


async def _tables_are_there(conn) -> bool:
    present = (
        await conn.execute(
            text(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = ANY(:names)"
            ),
            {"names": list(BLACK_BOX_TABLES)},
        )
    ).scalar_one()
    return present == len(BLACK_BOX_TABLES)


@pytest_asyncio.fixture
async def a_studio_with_a_black_box(admin):
    """One person, one studio, one flight, and a row in every one of the nine.

    Written as the OWNER role and not through the routes: what is under test is
    the CASCADE, and going through nine routes would make this test fail whenever
    any of them did. The keys are recognisable strings so the assertion on what
    comes back to be deleted from the bucket can name them.
    """
    suf = uuid.uuid4().hex[:8]
    user, org = f"u-box-{suf}", f"org-box-{suf}"
    flight, equipment = uuid.uuid4(), uuid.uuid4()
    keys = {
        "photo": f"{org}/flight-photo/{suf}.jpg",
        "import": f"{org}/flight-log/{suf}.txt",
        "export": f"{org}/history-export/{suf}.zip",
    }

    async with admin.begin() as conn:
        if not await _tables_are_there(conn):
            pytest.skip("the black box is not migrated: run `alembic upgrade head`")
        await _create_org(conn, org)
        await _create_person(conn, user, org)
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, "
                "                       weight_g, status) "
                "VALUES (:e, :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', :sn, 249, 'OPERATIONAL')"
            ),
            {"e": equipment, "t": org, "sn": f"SN-{suf}"},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "                     log_source) "
                "VALUES (:f, :t, :e, DATE '2026-05-14', 6, 'DJI')"
            ),
            {"f": flight, "t": org, "e": equipment},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_import_jobs "
                "(tenant_id, user_id, object_key, original_filename, log_sha256, status) "
                "VALUES (:t, :u, :k, 'DJIFlightRecord.txt', :sha, 'queued')"
            ),
            {"t": org, "u": user, "k": keys["import"], "sha": "a" * 64},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_telemetry "
                "(flight_id, tenant_id, sample_hz, point_count, blob) "
                "VALUES (:f, :t, 10.0, 8, :blob)"
            ),
            {"f": flight, "t": org, "blob": b"not-a-replay-and-it-does-not-have-to-be"},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_events (flight_id, tenant_id, t_ms, kind, severity, code, "
                "                           message) "
                "VALUES (:f, :t, 300, 'rth', 'warning', 'rth-1', 'Vuelta a casa')"
            ),
            {"f": flight, "t": org},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_photos (flight_id, tenant_id, slot, t_ms, lat, lon, "
                "                           storage_key, size_bytes) "
                "VALUES (:f, :t, 1, 400, 43.46, -3.81, :k, 41234)"
            ),
            {"f": flight, "t": org, "k": keys["photo"]},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_context (flight_id, tenant_id, version, payload) "
                "VALUES (:f, :t, 1, CAST(:payload AS jsonb))"
            ),
            {
                "f": flight,
                "t": org,
                # The two `CHECK`s of 0107, satisfied with the least document that
                # satisfies them: the contract and an object of sections.
                "payload": '{"contract": "flight_context.v1", "sections": {}}',
            },
        )
        await conn.execute(
            text(
                "INSERT INTO flight_tags (tenant_id, flight_id, tag, kind) "
                "VALUES (:t, :f, 'night', 'auto')"
            ),
            {"t": org, "f": flight},
        )
        await conn.execute(
            text(
                "INSERT INTO occurrences (tenant_id, created_by, occurred_at, place, title, "
                "                         section, narrative_private, flight_id) "
                "VALUES (:t, :u, now(), 'Santander', 'Aterrizaje duro', 'AIR_OPS', "
                "        'Se posó fuerte', :f)"
            ),
            {"t": org, "u": user, "f": flight},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_shares (tenant_id, flight_id, token_hash, created_by) "
                "VALUES (:t, :f, :hash, :u)"
            ),
            {"t": org, "f": flight, "hash": "b" * 64, "u": user},
        )
        await conn.execute(
            text(
                "INSERT INTO history_export_jobs (tenant_id, user_id, status, object_key) "
                "VALUES (:t, :u, 'done', :k)"
            ),
            {"t": org, "u": user, "k": keys["export"]},
        )

    yield {"user": user, "org": org, "flight": flight, "keys": keys}

    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": user})
        await conn.execute(text("DELETE FROM organization WHERE id = :o"), {"o": org})


async def test_the_nine_tables_of_the_black_box_go_with_the_account(
    app_engine, admin, a_studio_with_a_black_box
):
    """Nothing of the black box survives the account. **All nine, by name.**

    The cascade is what does it — every one of these tables hangs off
    `organization.id` with `ON DELETE CASCADE` — and that is precisely why it is
    worth asserting: a cascade is invisible, it is declared once in a migration
    and never mentioned again, and the way it breaks is a table created in a later
    wave whose foreign key was written without it. Nobody would notice, because
    the account deletion would still answer 204.
    """
    studio = a_studio_with_a_black_box

    async with admin.connect() as conn:
        before = {
            table: (
                await conn.execute(
                    text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"),
                    {"t": studio["org"]},
                )
            ).scalar_one()
            for table in BLACK_BOX_TABLES
        }
    # The probe: without it, a fixture that quietly wrote nothing would make the
    # assertion below pass over an empty database.
    assert all(count == 1 for count in before.values()), f"the fixture wrote nothing: {before}"

    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": studio["user"]})

    async with admin.connect() as conn:
        after = {
            table: (
                await conn.execute(
                    text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"),
                    {"t": studio["org"]},
                )
            ).scalar_one()
            for table in BLACK_BOX_TABLES
        }
    assert after == dict.fromkeys(BLACK_BOX_TABLES, 0), (
        f"the black box outlived the account: {[t for t, n in after.items() if n]}"
    )


async def test_the_history_export_ARCHIVE_is_handed_back_to_be_deleted(
    app_engine, a_studio_with_a_black_box
):
    """**The hole of issue #248, closed by migration 0117.**

    `app_delete_account()` returns `claves_de_fichero` and the route deletes every
    key in it from the bucket. It collects four families: the studio's documents,
    the photos a record carried (`flight_photos.storage_key`), the `.txt` of an
    import that is still parked (`flight_import_jobs.object_key`) and — since
    0117 — the archive of a history export (`history_export_jobs.object_key`),
    which is **the whole logbook with its telemetry in one ZIP or one PDF**, every
    position of every flight of that studio.

    Wave 64b measured the gap and left this test asserting the state as it WAS, so
    that the fix would turn it red. It did. Before 0117 the row went by cascade
    and the bytes stayed in the bucket until the ephemeral sweep reached them,
    which for `KIND_HISTORY_EXPORT` is seven days — bounded, and never somebody
    else's data, but «I deleted my account» leaving the densest single file we
    ever built about that person on disk for a week is not what that sentence
    promises, and `flight_import_jobs.object_key` is ephemeral too and was
    collected. The two agree now.
    """
    studio = a_studio_with_a_black_box

    async with app_engine.begin() as conn:
        deleted = (
            (
                await conn.execute(
                    text("SELECT * FROM app_delete_account(:u)"), {"u": studio["user"]}
                )
            )
            .mappings()
            .one()
        )

    keys = list(deleted["claves_de_fichero"])
    # What IS handed back, and this half is the one that must never regress.
    assert studio["keys"]["photo"] in keys, "the photos of a flight stayed in the bucket"
    assert studio["keys"]["import"] in keys, "a parked import record stayed in the bucket"
    # …and the one 0117 added.
    assert studio["keys"]["export"] in keys, (
        "the history export archive stayed in the bucket after the account was deleted. "
        "Migration 0117 is what hands it back: check that app_delete_account() still reads "
        "history_export_jobs inside the platform switch and before the DELETE."
    )
