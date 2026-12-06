# SPDX-License-Identifier: AGPL-3.0-or-later
"""Row-Level Security regression tests for the COMMUNITY tables.

The sibling of `test_tenant_isolation.py`, for the data that is deliberately not
tenant-scoped. The frontier here is the AUTHOR, not the organisation, so the
properties worth pinning are different:

  - the public map must be readable with NO session at all
  - a draft or hidden spot must not leak to anyone but its author
  - points are minted through ONE door: the application role must not be able
    to write them

That last one is not hypothetical. The first version of migration 0029 wrote
`REVOKE UPDATE (points_total, credits_balance) ON community_profile`, which
executes without error **and does nothing** — a column-level revoke does not
subtract from the table-level grant that migration 0026 hands to every new
table. Measured during development: `UPDATE community_profile SET
credits_balance = 999999` from the app role returned `UPDATE 1`. The fix is the
`tenant_settings` shape (revoke the table, re-grant the harmless columns), and
`test_app_role_cannot_mint_credits` is here so it can never regress quietly.

**And there is a SECOND currency that no longer exists** (issue #77, migration
0079). Community credits were spent on the assistant, that is, on model calls we
pay for, and every contribution handed them out. They were withdrawn whole. What
is tested here is no longer that they are spent correctly: it is that **they
cannot be spent**, that the balance was closed with its ledger entry, and that
the column's locks are still in place anyway — a column at zero with no
privileges is a column at zero tomorrow as well.

Requires the local stack: `docker compose up -d postgres` and
`alembic upgrade head`. Skipped when the app role cannot be reached.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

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
async def people():
    """Two community members, each with one published spot, plus a draft for the
    first one. Created by the owner role."""
    suffix = uuid.uuid4().hex[:8]
    ana, luis = f"u-ana-{suffix}", f"u-luis-{suffix}"
    engine = build_engine(ADMIN_URL)
    async with engine.begin() as conn:
        for uid in (ana, luis):
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email) '
                    "VALUES (:id, :id, :id || '@example.test')"
                ),
                {"id": uid},
            )
            await conn.execute(
                text("INSERT INTO community_profile (user_id) VALUES (:id)"), {"id": uid}
            )
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                    "VALUES (:slug, :name, 43.44, -3.97, :id, 'published')"
                ),
                {"slug": f"publicado-{uid}", "name": f"Spot de {uid}", "id": uid},
            )
        await conn.execute(
            text(
                "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                "VALUES (:slug, 'Borrador', 43.44, -3.97, :id, 'draft')"
            ),
            {"slug": f"borrador-{ana}", "id": ana},
        )
    yield ana, luis
    async with engine.begin() as conn:
        # The spots FIRST and by hand. `spots.created_by` is ON DELETE SET NULL
        # —so that withdrawing an account does not delete what it contributed to
        # the community—, so deleting the user leaves their spots orphaned
        # instead of taking them away. Without this every run left ten rows of
        # rubbish in the development database: sixty piled up before anyone
        # noticed.
        await conn.execute(
            text("DELETE FROM spots WHERE created_by = ANY(:ids)"), {"ids": [ana, luis]}
        )
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})
    await engine.dispose()


@pytest_asyncio.fixture
async def newcomer():
    """Somebody with an account and NO profile yet — the normal state of whoever
    has just joined, because the community is opt-in and you get in by
    contributing.

    It has its own fixture instead of being created inside each test for the
    same reason the comment on `people` gives: a stray user left uncleaned stays
    in the development database for ever.
    """
    user_id = f"u-nuevo-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO \"user\" (id, name, email) VALUES (:id, :id, :id || '@example.test')"
            ),
            {"id": user_id},
        )
    yield user_id
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = :id'), {"id": user_id})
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


async def _as(conn, user_id: str | None):
    """Bind the transaction to a community member, or to nobody."""
    await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id or ""})


# ───────────────────────────────────────────────────────── the public map ──


async def test_published_spots_are_readable_with_no_session(app_engine, people):
    """The public map is served to visitors who never signed in. If this breaks,
    the map renders empty for everyone who is not logged in."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, None)
        slugs = (
            (await conn.execute(text("SELECT slug FROM spots WHERE created_by = :u"), {"u": ana}))
            .scalars()
            .all()
        )
    assert slugs == [f"publicado-{ana}"]


async def test_draft_is_invisible_to_others(app_engine, people):
    ana, luis = people
    async with app_engine.begin() as conn:
        await _as(conn, luis)
        slugs = (
            (await conn.execute(text("SELECT slug FROM spots WHERE created_by = :u"), {"u": ana}))
            .scalars()
            .all()
        )
    assert slugs == [f"publicado-{ana}"]


async def test_author_sees_own_draft(app_engine, people):
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        slugs = set(
            (await conn.execute(text("SELECT slug FROM spots WHERE created_by = :u"), {"u": ana}))
            .scalars()
            .all()
        )
    assert slugs == {f"publicado-{ana}", f"borrador-{ana}"}


# ──────────────────────────────────────────────────────── authorship ──────


async def test_cannot_edit_someone_elses_spot(app_engine, people):
    ana, luis = people
    async with app_engine.begin() as conn:
        await _as(conn, luis)
        result = await conn.execute(
            text("UPDATE spots SET name = 'secuestrado' WHERE created_by = :u"), {"u": ana}
        )
    assert result.rowcount == 0


async def test_cannot_create_a_spot_owned_by_someone_else(app_engine, people):
    ana, luis = people
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with app_engine.begin() as conn:
            await _as(conn, luis)
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, created_by) "
                    "VALUES ('suplantado', 'x', 43.4, -3.9, :otro)"
                ),
                {"otro": ana},
            )


async def test_author_can_edit_own_spot(app_engine, people):
    """The counterpart — the policy must not lock people out of their own work."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        result = await conn.execute(
            text("UPDATE spots SET name = 'corregido' WHERE created_by = :u AND status = 'draft'"),
            {"u": ana},
        )
    assert result.rowcount == 1


# ───────────────────────────────────────────────── points are currency ────


async def test_app_role_cannot_mint_credits(app_engine, people):
    """See the module docstring: this exact write returned `UPDATE 1` before the
    grants were fixed.

    Kept after #77 even though the balance is closed at zero: what this test
    defends is the privilege, not the value. If one day there is something to
    count in that column again, the lock has to still be on."""
    ana, _ = people
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await _as(conn, ana)
            await conn.execute(
                text("UPDATE community_profile SET credits_balance = 999999 WHERE user_id = :u"),
                {"u": ana},
            )


async def test_app_role_cannot_write_the_ledger(app_engine, people):
    ana, _ = people
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await _as(conn, ana)
            await conn.execute(
                text(
                    "INSERT INTO point_events (user_id, kind, points) "
                    "VALUES (:u, 'inventado', 9999)"
                ),
                {"u": ana},
            )


async def test_app_role_cannot_mint_credits_on_insert(app_engine, newcomer):
    """The same hole as above, through the other door.

    Migration 0029 locked UPDATE and left INSERT granted on every column. It was
    unreachable while the only insert in the codebase was
    `INSERT (user_id) ... ON CONFLICT DO NOTHING`, and it stopped being
    unreachable the day the profile endpoint became an upsert. Profiles are
    opt-in — the row does not exist until you contribute — so "I have no row
    yet" is the NORMAL state, not an edge case, and it is exactly the state in
    which this insert would have run.

    Fixed in 0037 with the same shape as the UPDATE: revoke the table, re-grant
    the harmless columns.
    """
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await _as(conn, newcomer)
            await conn.execute(
                text(
                    "INSERT INTO community_profile (user_id, credits_balance) VALUES (:u, 999999)"
                ),
                {"u": newcomer},
            )


async def test_app_role_can_edit_its_public_name(app_engine, people):
    """The counterpart: the columns that are not currency stay editable."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        result = await conn.execute(
            text("UPDATE community_profile SET display_name = 'Ana' WHERE user_id = :u"),
            {"u": ana},
        )
    assert result.rowcount == 1


async def test_app_role_can_upsert_its_own_profile(app_engine, newcomer):
    """And the counterpart of the counterpart: the endpoint's actual statement
    has to work for somebody who has never contributed, or the one moment when
    changing your signature matters — before your first spot is published — is
    the one moment it silently does nothing."""
    user_id = newcomer
    async with app_engine.begin() as conn:
        await _as(conn, user_id)
        await conn.execute(
            text(
                """
                INSERT INTO community_profile (user_id, display_name, bio)
                VALUES (:u, 'Firmo así', 'Vuelo por el norte')
                ON CONFLICT (user_id) DO UPDATE
                   SET display_name = EXCLUDED.display_name,
                       bio = EXCLUDED.bio,
                       updated_at = now()
                """
            ),
            {"u": user_id},
        )
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT display_name, bio, credits_balance "
                        "FROM community_profile WHERE user_id = :u"
                    ),
                    {"u": user_id},
                )
            )
            .mappings()
            .one()
        )
    assert row["display_name"] == "Firmo así"
    assert row["bio"] == "Vuelo por el norte"
    # And the balance is still born at zero: the upsert neither touches it nor could.
    assert row["credits_balance"] == 0


async def test_awarding_is_idempotent_per_milestone(app_engine, people):
    """Awarding the same milestone for the same spot twice must move the total
    once. Without this, a double form submit is free points.

    `credits_balance` is still checked and is still worth 0: it is how to see
    that the named notation of `AWARD_SQL` really does skip `p_credits` instead
    of passing it something."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        spot_id = (
            await conn.execute(
                text("SELECT id FROM spots WHERE created_by = :u AND status = 'published'"),
                {"u": ana},
            )
        ).scalar_one()
        first = (
            await conn.execute(
                text("SELECT app_award_points(:u, 'spot_created', 25, p_spot_id => :s)"),
                {"u": ana, "s": spot_id},
            )
        ).scalar_one()
        second = (
            await conn.execute(
                text("SELECT app_award_points(:u, 'spot_created', 25, p_spot_id => :s)"),
                {"u": ana, "s": spot_id},
            )
        ).scalar_one()
        balance = (
            await conn.execute(
                text(
                    "SELECT points_total, credits_balance FROM community_profile WHERE user_id = :u"
                ),
                {"u": ana},
            )
        ).one()

    assert (first, second) == (1, 0)
    assert balance == (25, 0)


# ─────────────────────────────────── the currency that can no longer be spent ──
# 0029 left credits COMING IN and nobody spent them; 0030 opened the way out.
# #77 closes both: contributing does not pay for model calls, because platform
# use is paid for with the plan.
#
# What is tested here is the ABSENCE, which is what turns the withdrawal into a
# decision rather than an oversight. Putting it back requires deleting these
# tests by hand.


async def test_there_is_no_longer_a_way_to_spend_a_credit(app_engine, people):
    """`app_spend_credit` went in 0079, and with it the only door.

    It is checked against the catalog rather than by calling it: a call would
    give `UndefinedFunction`, which also proves it, but the catalog says so
    without depending on which error PostgreSQL picks and also catches a version
    recreated with another signature.
    """
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        how_many = (
            await conn.execute(
                text("SELECT count(*) FROM pg_proc WHERE proname = 'app_spend_credit'")
            )
        ).scalar_one()
    assert how_many == 0, "the coin cannot come back in through the exit door"


async def test_the_closure_left_every_balance_at_zero(app_engine, people):
    """The state 0079 leaves: no profile with a balance, in any environment.

    A live balance after this would be a number nobody can spend and no screen
    shows, i.e. exactly what the issue calls decoration in the shape of a
    currency.
    """
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        live_ones = (
            await conn.execute(
                text("SELECT count(*) FROM community_profile WHERE credits_balance <> 0")
            )
        ).scalar_one()
    assert live_ones == 0


async def test_paying_a_contribution_no_longer_moves_the_balance(app_engine, people):
    """The other half: nothing new comes in.

    `app_award_points` keeps its 0052 signature —a `SECURITY DEFINER` over
    `FORCE`d tables is not rewritten for fun—, so what keeps the credits from
    coming back is that nobody fills in `p_credits`. This calls it exactly the
    way the code calls it: with named notation, skipping that parameter.
    """
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        spot_id = (
            await conn.execute(
                text("SELECT id FROM spots WHERE created_by = :u AND status = 'published'"),
                {"u": ana},
            )
        ).scalar_one()
        await conn.execute(
            text("SELECT app_award_points(:u, 'track_added', 20, p_spot_id => :s)"),
            {"u": ana, "s": spot_id},
        )
        points, credit_balance = (
            await conn.execute(
                text(
                    "SELECT points_total, credits_balance FROM community_profile WHERE user_id = :u"
                ),
                {"u": ana},
            )
        ).one()
        creditos = (
            await conn.execute(
                text(
                    "SELECT credits FROM point_events WHERE user_id = :u AND kind = 'track_added'"
                ),
                {"u": ana},
            )
        ).scalar_one()

    assert points == 20, "the points still come in"
    assert credit_balance == 0
    assert creditos == 0


async def _track_de(conn, spot_slug: str, author: str, name: str) -> None:
    await conn.execute(
        text(
            "INSERT INTO spot_tracks (spot_id, name, storage_key, size_bytes, created_by) "
            "SELECT id, :n, 'community/tracks/probe.gpx', 10, :u FROM spots WHERE slug = :s"
        ),
        {"n": name, "u": author, "s": spot_slug},
    )


async def test_somebody_elses_track_is_read_but_not_touched(app_engine, people):
    """The approach GPX belongs to everyone to read and to its author to write.

    The three are checked together because the interesting failure is not that
    one of them fails, it is that UPDATE and DELETE return zero rows —which is
    what RLS does— and the code reads that as «ya estaba hecho».
    """
    ana, luis = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        await _track_de(conn, f"publicado-{ana}", ana, "aproximacion de ana")

    async with app_engine.begin() as conn:
        await _as(conn, luis)
        visible = (
            await conn.execute(
                text("SELECT count(*) FROM spot_tracks WHERE name = 'aproximacion de ana'")
            )
        ).scalar_one()
        deleted = (
            await conn.execute(text("DELETE FROM spot_tracks WHERE name = 'aproximacion de ana'"))
        ).rowcount
        renombradas = (
            await conn.execute(
                text(
                    "UPDATE spot_tracks SET name = 'secuestrado' WHERE name = 'aproximacion de ana'"
                )
            )
        ).rowcount

    assert visible == 1, "the map is public: somebody else's track is readable"
    assert deleted == 0, "RLS has to stop anyone deleting somebody else's track"
    assert renombradas == 0, "nor renaming it"


async def test_a_track_cannot_be_signed_with_somebody_elses_name(app_engine, people):
    """`created_by` is the frontier, so WITH CHECK has to reject impersonation in
    the INSERT itself — trusting the API to fill it in correctly is not
    enough."""
    ana, luis = people
    with pytest.raises(Exception, match="row-level security"):
        async with app_engine.begin() as conn:
            await _as(conn, luis)
            await _track_de(conn, f"publicado-{ana}", ana, "suplantado")


# ─────────────────────────────────────────────── the reviews are read ──────


async def _reviews_seen_by(conn, spot_slug: str, who: str) -> list[dict]:
    """THE SAME query that serves `GET /v1/spots/{id}/ratings`.

    Copied and not imported on purpose: what is being pinned is what the
    database returns to the application role, and a test that called the
    endpoint would come out just as green with the query broken if a cache were
    ever put in front of it.
    """
    rows = (
        await conn.execute(
            text(
                """
                SELECT r.rating, r.comment,
                       CASE
                         WHEN p.public_profile
                          AND p.display_name IS NOT NULL AND p.display_name <> ''
                         THEN p.display_name
                       END AS author_name,
                       CASE
                         WHEN p.public_profile
                          AND p.display_name IS NOT NULL AND p.display_name <> ''
                          AND p.handle IS NOT NULL
                         THEN p.handle
                       END AS author_handle
                FROM spot_ratings r
                LEFT JOIN community_profile p ON p.user_id = r.user_id
                JOIN spots s ON s.id = r.spot_id
                WHERE s.slug = :slug
                ORDER BY r.created_at DESC, r.id DESC
                """
            ),
            {"slug": spot_slug},
        )
    ).mappings()
    return [dict(f) for f in rows]


async def test_ratings_are_readable_by_a_third_party(app_engine, people, newcomer):
    """A spot's reviews are read whole, and signed by whoever chose to sign.

    **The failure this prevents raises no error.** `spot_ratings` and
    `community_profile` have RLS forced; if one day their read policy stopped
    being `USING (true)` —or the role lost SELECT on `community_profile`— the
    query would return zero rows and the page would say «todavía no ha valorado
    nadie» about a spot with twenty reviews. Nobody would see an exception,
    neither in the log nor on the screen. If that policy narrows, the way out is
    a SECURITY DEFINER in the SAME migration.

    And along the way it pins anonymity, which is the other half: whoever did
    not switch their public page on comes out with no name and no handle, even
    with a profile row.
    """
    ana, luis = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        # Ana signs in the community: name, address and the switch turned on.
        await conn.execute(
            text(
                "UPDATE community_profile SET display_name = 'Ana la de la costa', "
                "handle = :h, public_profile = true WHERE user_id = :u"
            ),
            {"u": ana, "h": f"ana-{ana[-8:]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO spot_ratings (spot_id, user_id, rating, comment) "
                "SELECT id, :u, 5, 'Amanece por detrás del cabo' FROM spots WHERE slug = :s"
            ),
            {"u": ana, "s": f"publicado-{luis}"},
        )
    async with app_engine.begin() as conn:
        # Luis has a profile but has it switched off: that is the anonymous case.
        await _as(conn, luis)
        await conn.execute(
            text(
                "INSERT INTO spot_ratings (spot_id, user_id, rating, comment) "
                "SELECT id, :u, 3, 'Se llena los domingos' FROM spots WHERE slug = :s"
            ),
            {"u": luis, "s": f"publicado-{luis}"},
        )

    async with app_engine.begin() as conn:
        # Somebody who wrote neither of the two: the normal case of whoever
        # opens the page, and the one that would come out empty if reading were
        # closed off.
        await _as(conn, newcomer)
        seen_ones = await _reviews_seen_by(conn, f"publicado-{luis}", newcomer)

    assert len(seen_ones) == 2, "a third party has to see everybody else's reviews"
    firmada = next(v for v in seen_ones if v["rating"] == 5)
    anonima = next(v for v in seen_ones if v["rating"] == 3)
    assert firmada["author_name"] == "Ana la de la costa"
    assert firmada["author_handle"] == f"ana-{ana[-8:]}"
    assert anonima["author_name"] is None, "profile switched off = no name"
    assert anonima["author_handle"] is None, "and with no page to link to"
    assert anonima["comment"] == "Se llena los domingos", "the comment itself is readable"
