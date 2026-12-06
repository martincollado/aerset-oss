# SPDX-License-Identifier: AGPL-3.0-or-later
"""The commission belongs to whoever brought the account — the studio, not the link.

Two issues live here because they are two halves of one rule and the second one
is only reachable through the first.

**#198, migration 0078.** `app_attribution_for_customer()` closed with `LIMIT 1`
**and no `ORDER BY`**: with two members each arriving through a different
partner's link there are two rows for the same tenant, and **which one the
`LIMIT 1` returns was decided by the execution plan**. Money going out to the
wrong person, with no error and with no reason for two identical runs to agree.

**#199, migration 0103.** «The first attribution of the tenant» is the first
member who landed through a link, which is **almost always** the founder and does
not have to be: a founder who signed up on their own plus a late invitee who
arrived through a `?ref=` means a partner gets paid the commission of a studio
they never brought. Since 0103 an attribution counts only if the person who
landed is the **genesis member** of the studio (`member."createdAt" =
organization."createdAt"`) **and** landed inside the **one-hour window** in which
the studio was created. Each indicator covers the gap of the other; the whole
reasoning is in 0103's header.

## Why this cannot be proven with a fake session

Two reasons, and either one alone would be enough:

1. **`FORCE`.** The function is `SECURITY DEFINER` and enters through
   `tenant_settings`. A definer runs as the OWNER and `FORCE` binds the owner, so
   without the 0063 switch it returns **zero rows and no error** — and then
   «devuelve la primera» would be true vacuously, and so would every «cero filas»
   this file asserts for #199. As in `test_definer_under_force.py`, the local
   owner is a SUPERUSER and reproduces nothing: the function is CLONED under a
   `NOSUPERUSER NOBYPASSRLS` role, and the body comes out of
   `pg_get_functiondef()`, never transcribed by hand.
2. **The non-determinism belongs to the PLANNER.** It does not exist outside
   PostgreSQL.

## The two probes that go red on purpose

Besides the faithful clone there are two **controls**, each the same body with
one thing removed:

- `control` drops the `ORDER BY` line (#198). Over two competing attributions it
  answers the wrong row.
- `sin_filtro` drops the genesis and window predicates (#199). Over the issue's
  own data — a founder who came through nobody and an invitee who came through a
  partner four months later — it answers the invitee's row, i.e. it pays a
  partner who brought nothing.

If either control starts getting it right, what that reads as is «this file has
stopped reproducing the failure», not «the code is broken» — the `assert`
messages say so.

## It skips, it never passes in silence

With no PostgreSQL in front this cannot be asserted. Same criterion as the rest
of the isolation tests — and CI does not bring up a database, so green there does
not mean it ran.
"""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: Lives as long as the test session and only listens on the development database.
PROBE_PASSWORD = "probe"

FUNCTION_NAME = "app_attribution_for_customer"

#: The line 0078 puts in and that this file removes for the `control` clone.
#: It is looked up by its text because that is what needs watching: if somebody
#: rewrites it another way, the control stops being built and the test says so.
ORDER_BY_LINE = "ORDER BY t.landed_at, t.id"

#: The two predicates 0103 puts in, and that this file removes for the
#: `sin_filtro` clone. Same reasoning as above: written out so that rewording
#: either one in the migration makes this file fail loudly instead of quietly
#: building a control identical to the faithful clone.
GENESIS_LINE = 'AND m."createdAt" = o."createdAt"'
WINDOW_LINE = "AND t.landed_at <= o.\"createdAt\" + interval '1 hour'"

#: How many times the call is repeated. A query's plan can change between runs,
#: and a single green call does not tell «deterministic» from «this time it
#: happened to pick the good one».
REPETITIONS = 20

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def clones(owner_engine):
    """Three copies of the function under an owner shaped like production's.

    `<prefix>` is the faithful one; `<prefix>sin_orden_` is #198's control and
    `<prefix>sin_filtro_` is #199's. Role attributes are not inherited through
    `GRANT`, but privileges and policy targeting are — which is exactly what it
    takes for `tenant_settings` to behave as it does in stg and in pro.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"rls_atrib_{mark}"
    faithful = f"clon_{mark}_{FUNCTION_NAME}"
    control = f"clon_{mark}_sin_orden_{FUNCTION_NAME}"
    unfiltered = f"clon_{mark}_sin_filtro_{FUNCTION_NAME}"

    async with owner_engine.begin() as conn:
        owner_role = (await conn.execute(text("SELECT current_user"))).scalar_one()
        await conn.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await conn.execute(text(f'GRANT "{owner_role}" TO "{role}"'))

        definition, signature = (
            await conn.execute(
                text(
                    "SELECT pg_get_functiondef(p.oid), "
                    "pg_get_function_identity_arguments(p.oid) "
                    "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public' AND p.proname = :n"
                ),
                {"n": FUNCTION_NAME},
            )
        ).one()

        assert ORDER_BY_LINE in definition, (
            "the deployed function does not order: the planner is the one that "
            "resolves the `LIMIT 1`, and who gets paid the commission is undefined "
            "(issue #198, migration 0078)"
        )
        # The `LIMIT` goes AFTER the order, or the order bounds nothing. `rindex`
        # because the body's own comment names the `LIMIT 1` to explain why the
        # order is there — and that prose has to be able to say it.
        assert definition.index(ORDER_BY_LINE) < definition.rindex("LIMIT 1")

        assert GENESIS_LINE in definition, (
            "the deployed function does not check the genesis member: an attribution "
            "of any member at all attributes the whole studio, so a partner can be "
            "paid the commission of a studio they did not bring (issue #199, "
            "migration 0103)"
        )
        assert WINDOW_LINE in definition, (
            "the deployed function does not bound the landing window: a founder who "
            "clicks a partner's link months after founding the studio would attribute "
            "it (issue #199, migration 0103)"
        )

        kinds = ", ".join(a.split()[-1] for a in signature.split(", ")) if signature else ""
        for name, body in (
            (faithful, definition),
            (control, definition.replace(ORDER_BY_LINE, "")),
            (
                unfiltered,
                definition.replace(GENESIS_LINE, "").replace(WINDOW_LINE, ""),
            ),
        ):
            # The header only: `count=1`, so nothing in the body is touched.
            await conn.execute(
                text(
                    body.replace(f"FUNCTION public.{FUNCTION_NAME}(", f"FUNCTION public.{name}(", 1)
                )
            )
            await conn.execute(text(f'ALTER FUNCTION public.{name}({kinds}) OWNER TO "{role}"'))

    yield {"fiel": faithful, "control": control, "sin_filtro": unfiltered, "rol": role}

    async with owner_engine.begin() as conn:
        for name in (faithful, control, unfiltered):
            await conn.execute(text(f"DROP FUNCTION IF EXISTS public.{name} CASCADE"))
        await conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


@pytest_asyncio.fixture
async def two_partners(owner_engine):
    """ONE tenant with TWO attributions: the scenario the invitations opened.

    Ana founds the studio arriving through PRIMERO's link; Bea joins by
    invitation three days later through SEGUNDO's. The 0045 unique index is per
    PERSON, so the two rows coexist perfectly.

    **They are inserted the other way round from how they landed**, the last one
    first. That is what makes a `LIMIT 1` resolved by physical order answer what
    it must not: without that, the right row would come out by chance and the
    test would measure nothing.

    **Both members carry the organization's own `createdAt`, and that is not how
    the product writes them** — a studio has ONE genesis member. It is done here
    on purpose: since 0103 an attribution only counts if its person is the
    genesis member, so pinning both is what keeps the two rows of #198 coexisting
    and keeps these tests measuring the `ORDER BY`, which after 0103 is a belt
    rather than the only guard. The rule 0103 added is measured by the scenarios
    below, which are shaped like production.
    """
    mark = uuid.uuid4().hex[:8]
    tenant = f"at-{mark}"
    ana, bea = f"at-ana-{mark}", f"at-bea-{mark}"
    client = f"cus_at_{mark}"
    partners = {"primero": f"at-p1-{mark}", "segundo": f"at-p2-{mark}"}
    agreements = {"primero": uuid.uuid4(), "segundo": uuid.uuid4()}
    attributions = {"primero": uuid.uuid4(), "segundo": uuid.uuid4()}

    now = datetime.now(tz=UTC)
    landings = {"primero": now - timedelta(days=30), "segundo": now - timedelta(days=27)}

    async with owner_engine.begin() as conn:
        for uid, name in ((ana, "Ana"), (bea, "Bea")):
            await conn.execute(
                text(
                    'INSERT INTO "user"(id,name,email,"emailVerified","createdAt","updatedAt") '
                    "VALUES (:u,:n,:mail,true,now(),now())"
                ),
                {"u": uid, "n": name, "mail": f"{uid}@example.test"},
            )
        for org in (tenant, *partners.values()):
            await conn.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:o,:o,:o,now())'
                ),
                {"o": org},
            )
        # Read back from the organization instead of writing `now()` again: the
        # equality is the whole point, and `now()` twice in one transaction only
        # happens to agree.
        for uid in (ana, bea):
            await conn.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "SELECT :i,:o,:u,'owner',o.\"createdAt\" "
                    'FROM "organization" o WHERE o.id = :o'
                ),
                {"i": uuid.uuid4().hex, "o": tenant, "u": uid},
            )
        await conn.execute(
            text(
                "INSERT INTO tenant_settings(tenant_id,plan,stripe_customer_id) "
                "VALUES (:t,'PRO',:c)"
            ),
            {"t": tenant, "c": client},
        )
        # Two LIVE, `outbound` agreements with different rates: the rate is what
        # makes visible in the `assert` who gets paid.
        for who, rate in (("primero", "0.20"), ("segundo", "0.10")):
            await conn.execute(
                text(
                    "INSERT INTO partner_agreements"
                    "(id,organization_id,direction,code,rate,status) "
                    f"VALUES (:id,:o,'outbound',:code,{rate},'active')"
                ),
                {"id": agreements[who], "o": partners[who], "code": f"{who[:2].upper()}{mark}"},
            )
        # The other way round: the SECOND to land is written first.
        for who, user in (("segundo", bea), ("primero", ana)):
            await conn.execute(
                text(
                    "INSERT INTO partner_attributions(id,agreement_id,tenant_id,user_id,landed_at) "
                    "VALUES (:id,:ag,:t,:u,:cuando)"
                ),
                {
                    "id": attributions[who],
                    "ag": agreements[who],
                    "t": tenant,
                    "u": user,
                    "cuando": landings[who],
                },
            )

    yield {
        "cliente": client,
        "tenant": tenant,
        "primera": attributions["primero"],
        "ultima": attributions["segundo"],
        "usuarios": [ana, bea],
        "orgs": [tenant, *partners.values()],
        "acuerdos": list(agreements.values()),
    }

    async with owner_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM partner_attributions WHERE id = ANY(:ids)"),
            {"ids": list(attributions.values())},
        )
        await conn.execute(
            text("DELETE FROM partner_agreements WHERE id = ANY(:ids)"),
            {"ids": list(agreements.values())},
        )
        await conn.execute(
            text('DELETE FROM "organization" WHERE id = ANY(:o)'),
            {"o": [tenant, *partners.values()]},
        )
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:u)'), {"u": [ana, bea]})


# --- #199: a studio, its people, and when each of them landed -----------------


@pytest_asyncio.fixture
async def studio_factory(owner_engine):
    """Builds a studio the way the product builds one, and hands back a factory.

    Each person is `(label, member_delta, landing_delta)` measured from the
    organization's own `createdAt`:

    - `member_delta = timedelta(0)` is the GENESIS member — the founder. It is
      written by reading the organization's timestamp back rather than by calling
      `now()` twice, because equality to the microsecond is the thing under test
      and two `now()` in one transaction only happen to agree.
    - `landing_delta = None` means that person never came through anybody's link,
      which is how the issue's founder signs up.

    Everyone gets their own partner organization and their own live `outbound`
    agreement, so the row that comes back names who would be paid.
    """
    made: list[dict] = []

    async def build(people, *, founded_days_ago: int = 200):
        mark = uuid.uuid4().hex[:8]
        tenant = f"e199-{mark}"
        client = f"cus_e199_{mark}"
        founded = datetime.now(tz=UTC) - timedelta(days=founded_days_ago)
        made_here = {
            "cliente": client,
            "tenant": tenant,
            "fundado": founded,
            "usuarios": [],
            "orgs": [tenant],
            "acuerdos": [],
            "atribuciones": {},
            "miembros": {},
        }

        async with owner_engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:o,:o,:o,:c)'),
                {"o": tenant, "c": founded},
            )
            await conn.execute(
                text(
                    "INSERT INTO tenant_settings(tenant_id,plan,stripe_customer_id) "
                    "VALUES (:t,'PRO',:c)"
                ),
                {"t": tenant, "c": client},
            )

            for label, member_delta, landing_delta in people:
                user = f"e199-{label}-{mark}"
                member_id = uuid.uuid4().hex
                made_here["usuarios"].append(user)
                made_here["miembros"][label] = member_id
                await conn.execute(
                    text(
                        'INSERT INTO "user"(id,name,email,"emailVerified","createdAt","updatedAt") '
                        "VALUES (:u,:n,:mail,true,now(),now())"
                    ),
                    {"u": user, "n": label, "mail": f"{user}@example.test"},
                )
                if member_delta == timedelta(0):
                    await conn.execute(
                        text(
                            'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                            "SELECT :i,:o,:u,'owner',o.\"createdAt\" "
                            'FROM "organization" o WHERE o.id = :o'
                        ),
                        {"i": member_id, "o": tenant, "u": user},
                    )
                else:
                    await conn.execute(
                        text(
                            'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                            "VALUES (:i,:o,:u,'member',:c)"
                        ),
                        {"i": member_id, "o": tenant, "u": user, "c": founded + member_delta},
                    )

                if landing_delta is None:
                    continue

                partner_org = f"e199-p-{label}-{mark}"
                agreement = uuid.uuid4()
                attribution = uuid.uuid4()
                made_here["orgs"].append(partner_org)
                made_here["acuerdos"].append(agreement)
                made_here["atribuciones"][label] = attribution
                await conn.execute(
                    text(
                        'INSERT INTO "organization"(id,name,slug,"createdAt") '
                        "VALUES (:o,:o,:o,now())"
                    ),
                    {"o": partner_org},
                )
                await conn.execute(
                    text(
                        "INSERT INTO partner_agreements"
                        "(id,organization_id,direction,code,rate,status) "
                        "VALUES (:id,:o,'outbound',:code,0.20,'active')"
                    ),
                    {
                        "id": agreement,
                        "o": partner_org,
                        "code": f"{label[:3].upper()}{mark}",
                    },
                )
                await conn.execute(
                    text(
                        "INSERT INTO partner_attributions"
                        "(id,agreement_id,tenant_id,user_id,landed_at) "
                        "VALUES (:id,:ag,:t,:u,:cuando)"
                    ),
                    {
                        "id": attribution,
                        "ag": agreement,
                        "t": tenant,
                        "u": user,
                        "cuando": founded + landing_delta,
                    },
                )

        made.append(made_here)
        return made_here

    yield build

    async with owner_engine.begin() as conn:
        for one in made:
            await conn.execute(
                text("DELETE FROM partner_agreements WHERE id = ANY(:ids)"),
                {"ids": one["acuerdos"]},
            )
            await conn.execute(
                text('DELETE FROM "organization" WHERE id = ANY(:o)'), {"o": one["orgs"]}
            )
            await conn.execute(
                text('DELETE FROM "user" WHERE id = ANY(:u)'), {"u": one["usuarios"]}
            )


async def _attribution_for(engine, function: str, client: str):
    async with engine.begin() as conn:
        return (
            (
                await conn.execute(
                    text(f"SELECT * FROM {function}(:c)"),
                    {"c": client},
                )
            )
            .mappings()
            .first()
        )


# --- The premise: if this fails, nothing below measures production -----------


async def test_the_clone_owner_is_not_a_superuser_and_does_not_bypass_rls(owner_engine, clones):
    async with owner_engine.connect() as conn:
        attributes = (
            await conn.execute(
                text("SELECT (rolsuper, rolbypassrls)::text FROM pg_roles WHERE rolname = :r"),
                {"r": clones["rol"]},
            )
        ).scalar_one()
    assert attributes == "(f,f)"


async def test_the_0063_switch_is_still_in_place(owner_engine, clones, two_partners):
    """`tenant_settings` is `FORCE` and binds the owner too. Without turning
    `app.platform` on this is zero rows and no error — that is, no commission
    ever accrued, which is literally the failure 0048 existed to prevent.
    «Devuelve la primera» over zero rows would be true vacuously, and so would
    every «cero filas» the #199 tests assert.
    """
    row = await _attribution_for(owner_engine, clones["fiel"], two_partners["cliente"])
    assert row is not None, "not a single commission would be accrued, and without one single error"


# --- The decision: THE FIRST ONE, i.e. whoever brought the account -----------


async def test_the_commission_belongs_to_whoever_brought_the_account(
    owner_engine, clones, two_partners
):
    row = await _attribution_for(owner_engine, clones["fiel"], two_partners["cliente"])
    assert row["attribution_id"] == two_partners["primera"]
    # The rate of the FIRST one's agreement, not the second one's.
    assert float(row["rate"]) == 0.20


async def test_twenty_identical_calls_give_the_same_answer(owner_engine, clones, two_partners):
    """What was broken was not «it gives the wrong one»: it was «it can change
    between two identical runs without anything failing»."""
    seen_ones = set()
    for _ in range(REPETITIONS):
        row = await _attribution_for(owner_engine, clones["fiel"], two_partners["cliente"])
        seen_ones.add(row["attribution_id"])
    assert seen_ones == {two_partners["primera"]}


@pytest.mark.xfail(
    strict=False,
    reason=(
        "THE PROBE, not a test of the code: it reproduces the planner's non-determinism "
        "and goes red whenever the planner happens to pick the right row (seen in 5 of "
        "the last 6 full runs, 2026-09-09; green in isolation). The two tests above are "
        "what says the code is right. Kept non-strict so a lucky plan is not a red pipeline."
    ),
)
async def test_without_the_order_it_answers_the_other_row(owner_engine, clones, two_partners):
    """THE PROBE. The same body without the `ORDER BY` line, over the same data,
    answers the row of whoever did NOT bring the account.

    If this test goes red, what it says is that this file has stopped
    reproducing the non-determinism —the planner changed its mind— and the data
    has to be rebuilt until it tells them apart again. **It does not say the code
    is broken**: the two tests above say that.
    """
    row = await _attribution_for(owner_engine, clones["control"], two_partners["cliente"])
    assert row["attribution_id"] == two_partners["ultima"], (
        "the UNORDERED clone no longer answers with the wrong row: this probe has "
        "stopped measuring the planner's non-determinism, there is no bug in "
        "the function"
    )


# --- The tiebreak: `landed_at` is `now()`, i.e. the transaction's stamp -------


async def test_two_attributions_in_the_same_instant_do_not_tie(owner_engine, clones, two_partners):
    """`landed_at` is written by the route with `now()`, which is the
    TRANSACTION's stamp: two rows written together are worth the same to the
    microsecond and a tie has no order — the trap that already cost the
    assistant's history. `id` is `uuidv7()`, which is generated per ROW.

    The two `landed_at` are equalised and explicit uuids are forced: the LARGER
    one is written first, so physical order and order by `id` disagree.
    """
    lower = uuid.UUID("00000000-0000-7000-8000-000000000001")
    higher = uuid.UUID("00000000-0000-7000-8000-000000000002")
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE partner_attributions SET id = :nuevo WHERE id = :viejo"),
            {"nuevo": higher, "viejo": two_partners["ultima"]},
        )
        await conn.execute(
            text("UPDATE partner_attributions SET id = :nuevo WHERE id = :viejo"),
            {"nuevo": lower, "viejo": two_partners["primera"]},
        )
        await conn.execute(
            text("UPDATE partner_attributions SET landed_at = now() WHERE id = ANY(:ids)"),
            {"ids": [lower, higher]},
        )

    try:
        seen_ones = set()
        for _ in range(REPETITIONS):
            row = await _attribution_for(owner_engine, clones["fiel"], two_partners["cliente"])
            seen_ones.add(row["attribution_id"])
        assert seen_ones == {lower}
    finally:
        async with owner_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM partner_attributions WHERE id = ANY(:ids)"),
                {"ids": [lower, higher]},
            )


# --- #199: the studio, not the link ------------------------------------------

#: The issue's own case: the founder came through nobody, and four months later
#: invited somebody who had arrived through a partner's `?ref=`.
CASO_DE_LA_ISSUE = [
    ("fundadora", timedelta(0), None),
    ("invitado", timedelta(days=120), timedelta(days=120)),
]


async def test_the_late_invitee_does_not_attribute_the_studio(owner_engine, clones, studio_factory):
    """THE CASE IN THE ISSUE, reproduced against the database: NOBODY gets paid.

    Before 0103 this answered the invitee's row, and a partner who had brought
    one employee collected the commission of a studio that signed up on its own.
    Zero rows is the right answer and it is the whole shape of the fix: the
    invitee is neither the genesis member nor inside the window.
    """
    studio = await studio_factory(CASO_DE_LA_ISSUE)
    row = await _attribution_for(owner_engine, clones["fiel"], studio["cliente"])
    assert row is None, (
        "a partner is being paid the commission of a studio they did not bring: "
        "the founder signed up through nobody's link and the only attribution is "
        "a later invitee's (issue #199)"
    )


async def test_without_the_filter_the_late_invitee_does_collect(
    owner_engine, clones, studio_factory
):
    """THE RED PROBE for #199. The same body with the genesis and window
    predicates removed — i.e. the function as 0078 left it — answers the late
    invitee's row over this very data.

    If this goes green-by-accident (no row, or a different one), what it says is
    that this file has stopped reproducing the bug #199 describes, not that the
    function is broken: the test above is the one that says that.
    """
    studio = await studio_factory(CASO_DE_LA_ISSUE)
    row = await _attribution_for(owner_engine, clones["sin_filtro"], studio["cliente"])
    assert row is not None and row["attribution_id"] == studio["atribuciones"]["invitado"], (
        "the UNFILTERED clone no longer pays the late invitee: this probe has stopped "
        "reproducing what migration 0103 fixes, there is no bug in the function"
    )


async def test_the_founder_who_arrived_through_a_link_does_collect(
    owner_engine, clones, studio_factory
):
    """The other half, and the one that matters more: the rule must not stop
    paying the partner who DID bring the account.

    The founder is the genesis member and the attribution lands thirty seconds
    after the studio exists — which is what the product does, since the row is
    written on the first authenticated request and not in the signup hook.
    """
    studio = await studio_factory([("fundadora", timedelta(0), timedelta(seconds=30))])
    row = await _attribution_for(owner_engine, clones["fiel"], studio["cliente"])
    assert row is not None, (
        "the partner who brought the account is not being paid: this is the "
        "regression that would make 0103 worse than the bug it fixes"
    )
    assert row["attribution_id"] == studio["atribuciones"]["fundadora"]
    assert float(row["rate"]) == 0.20


async def test_the_cofounder_invited_the_same_minute_does_not_collect(
    owner_engine, clones, studio_factory
):
    """A real shape — two people opening a studio together — and the one the
    window alone would let through: the co-founder lands one minute in, well
    inside any sane window. Only the genesis test excludes them.

    The founder here came through nobody, so the right answer is zero rows.
    """
    studio = await studio_factory(
        [
            ("fundadora", timedelta(0), None),
            ("cofundador", timedelta(minutes=1), timedelta(minutes=1)),
        ]
    )
    row = await _attribution_for(owner_engine, clones["fiel"], studio["cliente"])
    assert row is None, (
        "a co-founder invited in the same minute attributed the studio: the window "
        "does not tell WHO, only the genesis member does (issue #199)"
    )


async def test_the_founder_who_clicks_a_link_months_later_does_not_collect(
    owner_engine, clones, studio_factory
):
    """The mirror case, and the one the genesis test alone would let through: the
    founder is the genesis member for ever, so without the window a partner's
    link clicked eight months after the studio was founded would attribute an
    account nobody brought. Only the window excludes it.
    """
    studio = await studio_factory([("fundadora", timedelta(0), timedelta(days=240))])
    row = await _attribution_for(owner_engine, clones["fiel"], studio["cliente"])
    assert row is None, (
        "the founder clicked a partner's link eight months after founding the studio "
        "and it attributed the account: the genesis test does not tell WHEN, only "
        "the window does (issue #199)"
    )


async def test_an_hour_and_a_bit_late_is_already_outside_the_window(
    owner_engine, clones, studio_factory
):
    """Where the window actually closes, so that changing the number breaks a
    test instead of changing the answer quietly. Fifty-nine minutes counts,
    sixty-one does not."""
    inside = await studio_factory([("fundadora", timedelta(0), timedelta(minutes=59))])
    outside = await studio_factory([("fundadora", timedelta(0), timedelta(minutes=61))])
    assert await _attribution_for(owner_engine, clones["fiel"], inside["cliente"]) is not None
    assert await _attribution_for(owner_engine, clones["fiel"], outside["cliente"]) is None


async def test_the_founder_leaving_the_studio_stops_the_commission(
    owner_engine, clones, studio_factory
):
    """RATIFIED, not a side effect (#184 + #199).

    Removing the founder from the studio deletes their `member` row, the join
    matches nothing and the commission stops accruing from that moment. It is the
    natural consequence of joining `member`, and it is also the decision: it
    fails towards NOT paying, because a commission rewards having brought a
    customer that is still ours to serve. This test exists so nobody later reads
    it as a bug and «fixes» it — settled rows are untouched, only future accrual
    stops.
    """
    studio = await studio_factory([("fundadora", timedelta(0), timedelta(seconds=30))])
    before = await _attribution_for(owner_engine, clones["fiel"], studio["cliente"])
    assert before is not None

    async with owner_engine.begin() as conn:
        removed = (
            await conn.execute(
                text('DELETE FROM "member" WHERE id = :i RETURNING id'),
                {"i": studio["miembros"]["fundadora"]},
            )
        ).first()
    assert removed is not None, "nothing was removed, so the assertion below proves nothing"

    after = await _attribution_for(owner_engine, clones["fiel"], studio["cliente"])
    assert after is None, (
        "the commission keeps accruing after the founder was removed from the studio: "
        "the decision (#199, ratifying what #184 makes possible) is that it stops"
    )

    # And the attribution row is still there: what stopped is the accrual, not
    # the record of who brought whom.
    async with owner_engine.connect() as conn:
        still = (
            await conn.execute(
                text("SELECT count(*) FROM partner_attributions WHERE id = :i"),
                {"i": studio["atribuciones"]["fundadora"]},
            )
        ).scalar_one()
    assert still == 1
