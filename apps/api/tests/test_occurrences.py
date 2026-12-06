# SPDX-License-Identifier: AGPL-3.0-or-later
"""An occurrence report is NOT the studio's: the projection, measured (#239, F1).

Migration **0109**. This file exists because the frontier it checks is the only
one in the schema that PostgreSQL cannot enforce on its own: article 16(2) of
Regulation (EU) 376/2014 asks for COLUMNS to be withheld from a row the studio is
otherwise entitled to see, and RLS is row-level. The migration's header records
the three exits that were measured and why the projection in the route was taken;
what compensates for that choice is this file.

## Two studios and THREE people in one of them

Two studios because a test with one cannot fail the way this route fails — with a
single tenant in the database every statement looks isolated. Three people because
the whole of decision 1 is a three-way split that two accounts cannot show: the
AUTHOR, the designated HANDLER of article 6(1), and a third member who is neither.
The assertion that matters is about the third one, and it is written as a list of
names rather than as `identified is False`: a projection that regressed would very
plausibly keep the boolean right and start carrying a column.

## It skips, it never passes silently

Same criterion as the rest of the isolation suite: with no PostgreSQL in front
this cannot be asserted, so it skips with the migration named.
"""

from __future__ import annotations

import ast
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from black_box import a_replay, as_
from sqlalchemy import text

from aerset_api.routes.occurrences import REQUIRED_ON_A_REPORT, OccurrencePatch
from aerset_domain.enums import MemberRole

pytestmark = pytest.mark.asyncio

#: `apps/api/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
ROUTE = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes" / "occurrences.py"

A_REPORT = {
    "occurred_at": "2026-09-01T10:30:00Z",
    "place": "Comillas",
    "title": "Juan perdió el enlace de mando",
    "section": "TECHNICAL",
    "occurrence_code": "2.1.4",
    "narrative_private": "Juan no vio el cable y el enlace se cayó doce segundos.",
    "narrative_public": "El enlace de mando se perdió doce segundos.",
}

#: Every field of the identifying half that must NOT reach a third member. Written
#: out as names because that is the failure being guarded: a projection can regress
#: by carrying ONE column while every boolean around it stays right.
MUST_NOT_TRAVEL = (
    "created_by",
    "narrative_private",
    "title",
    "follow_up",
    "flight_id",
    "equipment_id",
    "pilot_name",
    "lat",
    "lon",
    "injuries_fatal",
    "injuries_serious",
    "reported_to_authority",
)


@pytest_asyncio.fixture
async def studios(black_box_admin_engine):
    """Two studios, three people in the first, and `member` rows for all of them.

    The `member` rows are not decoration: `app_occurrence_handler()` falls back to
    the organisation's `owner` when nobody has been named, and
    `_member_or_refuse` checks that a handler belongs to the studio. Without them
    the handler would resolve to `NULL` and half of this file would pass for the
    wrong reason.
    """
    tables = ("occurrences", "flight_shares")
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = ANY(:names)"
                ),
                {"names": list(tables)},
            )
        ).scalar_one()
    if present != len(tables):
        pytest.skip("migration 0109 is not applied: run `alembic upgrade head`")

    mark = uuid.uuid4().hex[:8]
    tenants = [f"occ-{mark}-a", f"occ-{mark}-b"]
    author, handler, third, outsider = (
        f"occ-{mark}-{n}" for n in ("author", "handler", "third", "out")
    )
    async with black_box_admin_engine.begin() as conn:
        for tid in tenants:
            await conn.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:id,:id,:id,now())'
                ),
                {"id": tid},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
            )
        for uid in (author, handler, third, outsider):
            await conn.execute(
                text(
                    'INSERT INTO "user"(id,name,email,"emailVerified","createdAt","updatedAt") '
                    "VALUES (:u,:u,:e,true,now(),now())"
                ),
                {"u": uid, "e": f"{uid}@example.test"},
            )
        # The OWNER of studio A is the third member on purpose: it is what proves
        # the handler is not just «whoever runs the studio». Naming somebody else
        # as handler has to take the whole row away from the owner.
        for tid, uid, role in (
            (tenants[0], third, "owner"),
            (tenants[0], author, "member"),
            (tenants[0], handler, "member"),
            (tenants[1], outsider, "owner"),
        ):
            await conn.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:i,:t,:u,:r,now())"
                ),
                {"i": uuid.uuid4().hex, "t": tid, "u": uid, "r": role},
            )
        await conn.execute(
            text("UPDATE tenant_settings SET occurrence_handler_user_id = :u WHERE tenant_id = :t"),
            {"u": handler, "t": tenants[0]},
        )
    yield {
        "tenants": tenants,
        "author": author,
        "handler": handler,
        "third": third,
        "outsider": outsider,
    }
    async with black_box_admin_engine.begin() as conn:
        for tid in tenants:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
        for uid in (author, handler, third, outsider):
            await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})


async def _write_a_report(engine, studios, **extra):
    async with as_(
        engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        r = await http.post("/occurrences", json={**A_REPORT, **extra})
        assert r.status_code == 201, r.text
        return r.json()


# ---------------------------------------------------------------------------
# The projection
# ---------------------------------------------------------------------------


async def test_a_third_member_gets_the_row_without_a_single_identifying_field(
    black_box_engine, studios
):
    """The assertion of the whole issue.

    The third member is the studio's OWNER here, and that is the sharpest version
    of it: article 6(1) asks for occurrences to be managed «de manera
    independiente», so being the boss is not a way in.
    """
    written = await _write_a_report(black_box_engine, studios)
    async with as_(
        black_box_engine, studios["tenants"][0], studios["third"], role=MemberRole.OWNER
    ) as http:
        seen = (await http.get(f"/occurrences/{written['id']}")).json()

    assert seen["identified"] is False
    for field in MUST_NOT_TRAVEL:
        assert seen[field] is None, f"{field} reached a third member"
    # And what they DO get, which is the other half of article 16(2): the
    # de-identified information is divulged, not withheld.
    assert seen["narrative_public"] == A_REPORT["narrative_public"]
    assert seen["place"] == "Comillas"
    assert seen["occurrence_code"] == "2.1.4"
    assert "enlace de mando" in seen["occurrence_code_text"]


async def test_the_author_and_the_handler_see_it_whole(black_box_engine, studios):
    written = await _write_a_report(black_box_engine, studios)
    for user in (studios["author"], studios["handler"]):
        async with as_(
            black_box_engine, studios["tenants"][0], user, role=MemberRole.MEMBER
        ) as http:
            seen = (await http.get(f"/occurrences/{written['id']}")).json()
        assert seen["identified"] is True, user
        assert seen["narrative_private"] == A_REPORT["narrative_private"]
        assert seen["created_by"] == studios["author"]
        assert seen["title"] == A_REPORT["title"]


async def test_the_linked_flight_shows_its_date_and_never_its_pilot(
    black_box_engine, black_box_admin_engine, studios
):
    """Decision 2, option (ii). The leak this closes is one click wide."""
    tenant = studios["tenants"][0]
    flight_id = uuid.uuid4()
    equipment_id = uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                "VALUES (:e, :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', 'ACTIVE')"
            ),
            {"e": equipment_id, "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, place, "
                "duration_min, pilot_name) "
                "VALUES (:f, :t, :e, DATE '2026-09-01', 'Comillas', 12, 'Juan Pérez')"
            ),
            {"f": flight_id, "t": tenant, "e": equipment_id},
        )
    written = await _write_a_report(black_box_engine, studios, flight_id=str(flight_id))

    async with as_(black_box_engine, tenant, studios["third"], role=MemberRole.OWNER) as http:
        seen = (await http.get(f"/occurrences/{written['id']}")).json()
    # Date and place yes; the ficha, the id and the pilot no.
    assert seen["flight_date"] == "2026-09-01"
    assert seen["flight_place"] == "Comillas"
    assert seen["flight_id"] is None
    assert seen["pilot_name"] is None

    async with as_(black_box_engine, tenant, studios["author"], role=MemberRole.MEMBER) as http:
        mine = (await http.get(f"/occurrences/{written['id']}")).json()
    assert mine["flight_id"] == str(flight_id)
    assert mine["pilot_name"] == "Juan Pérez"

    # And the flight's own list of reports is projected the same way: one frontier
    # with two answers is not a frontier.
    async with as_(black_box_engine, tenant, studios["third"], role=MemberRole.OWNER) as http:
        listed = (await http.get(f"/flights/{flight_id}/occurrences")).json()
    assert [row["identified"] for row in listed] == [False]
    assert listed[0]["pilot_name"] is None


# ---------------------------------------------------------------------------
# Writing, and who may
# ---------------------------------------------------------------------------


async def test_a_third_member_cannot_edit_and_is_told_so_without_being_told_whose(
    black_box_engine, studios
):
    written = await _write_a_report(black_box_engine, studios)
    async with as_(
        black_box_engine, studios["tenants"][0], studios["third"], role=MemberRole.OWNER
    ) as http:
        r = await http.patch(f"/occurrences/{written['id']}", json={"status": "CLOSED"})
    assert r.status_code == 422, r.text
    body = r.json()
    assert "quien lo escribió" in body["detail"]
    # The sentence must not name the author: refusing out loud is what the
    # de-identification is for.
    assert studios["author"] not in body["detail"]


async def test_the_author_and_the_handler_may_edit(black_box_engine, studios):
    written = await _write_a_report(black_box_engine, studios)
    for user, status in ((studios["author"], "OPEN"), (studios["handler"], "CLOSED")):
        async with as_(
            black_box_engine, studios["tenants"][0], user, role=MemberRole.MEMBER
        ) as http:
            r = await http.patch(f"/occurrences/{written['id']}", json={"status": status})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == status


async def test_a_null_on_a_required_column_leaves_it_and_never_500s(black_box_engine, studios):
    """2026-10-02 sweep: a form whose vocabulary failed (or a cleared box) sent
    `null` for a NOT NULL column, and the PATCH wrote it to SQL — a bare 500. A
    `null` there now means «leave it», like an absent key."""
    written = await _write_a_report(black_box_engine, studios)
    nulls = dict.fromkeys(sorted(REQUIRED_ON_A_REPORT))
    async with as_(
        black_box_engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        r = await http.patch(
            f"/occurrences/{written['id']}", json={**nulls, "flight_phase": None, "place": None}
        )
    assert r.status_code == 200, r.text
    body = r.json()
    for column in ("place", "title", "section", "occurrence_class"):
        assert body[column] == written[column], column
    # A NULLABLE column still clears: that is a decision somebody can take.
    assert body["flight_phase"] is None


async def test_the_required_set_is_exactly_the_not_null_patchable_columns(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'occurrences' "
                "AND is_nullable = 'NO'"
            )
        )
        not_null = {r[0] for r in rows}
    patchable = set(OccurrencePatch.model_fields)
    assert patchable & not_null == REQUIRED_ON_A_REPORT


async def test_assigning_the_handler_freezes_it_on_the_row(black_box_engine, studios):
    """The report's handler and the studio's setting are two different facts."""
    written = await _write_a_report(black_box_engine, studios)
    async with as_(
        black_box_engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        r = await http.put(
            f"/occurrences/{written['id']}/handler",
            json={"handler_user_id": studios["third"]},
        )
    assert r.status_code == 200, r.text
    assert r.json()["handler_user_id"] == studios["third"]
    # And the person just assigned now sees it whole and can write on it, which is
    # the half the RLS policy of 0109 had to be corrected for.
    async with as_(
        black_box_engine, studios["tenants"][0], studios["third"], role=MemberRole.OWNER
    ) as http:
        seen = (await http.get(f"/occurrences/{written['id']}")).json()
        edited = await http.patch(f"/occurrences/{written['id']}", json={"status": "CLOSED"})
    assert seen["identified"] is True
    assert edited.status_code == 200, edited.text


async def test_a_handler_from_another_studio_is_refused(black_box_engine, studios):
    written = await _write_a_report(black_box_engine, studios)
    async with as_(
        black_box_engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        r = await http.put(
            f"/occurrences/{written['id']}/handler",
            json={"handler_user_id": studios["outsider"]},
        )
    assert r.status_code == 422, r.text
    assert r.json()["title"] or True
    assert "este estudio" in r.json()["detail"]


async def test_naming_the_studios_handler_is_the_owners(black_box_engine, studios):
    tenant = studios["tenants"][0]
    async with as_(black_box_engine, tenant, studios["author"], role=MemberRole.ADMIN) as http:
        refused = await http.put("/occurrences/handler", json={"handler_user_id": None})
    assert refused.status_code == 403, refused.text
    async with as_(black_box_engine, tenant, studios["third"], role=MemberRole.OWNER) as http:
        allowed = await http.put(
            "/occurrences/handler", json={"handler_user_id": studios["author"]}
        )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json() == {"handler_user_id": studios["author"], "is_default": False}


# ---------------------------------------------------------------------------
# The tenant frontier
# ---------------------------------------------------------------------------


async def test_the_other_studio_sees_nothing_at_all(black_box_engine, studios):
    written = await _write_a_report(black_box_engine, studios)
    async with as_(
        black_box_engine, studios["tenants"][1], studios["outsider"], role=MemberRole.OWNER
    ) as http:
        assert (await http.get("/occurrences")).json() == []
        assert (await http.get(f"/occurrences/{written['id']}")).status_code == 404
        assert (
            await http.patch(f"/occurrences/{written['id']}", json={"status": "CLOSED"})
        ).status_code == 404


async def test_the_table_has_force_and_no_platform_path_at_all(black_box_admin_engine):
    """The MECHANISM and not the count, and the difference is measured.

    0109's header says the back office and the worker will see zero rows over this
    table and that this is what is wanted. **That count cannot be asserted on a
    laptop**: here the owner role is a SUPERUSER, so `FORCE` does not bite and a
    plain `SELECT` returns every row — which is exactly the trap
    `test_definer_under_force.py` was written for, and the reason 0021, 0048 and
    0039 shipped tests that passed green with the bug in front of them.

    So what is asserted is what actually produces the zero in production, and it is
    checkable from anywhere: `relforcerowsecurity` is on, and there is no policy on
    this table aimed at any role other than the tenant's own — no `app_platform_*`,
    no `TO aerset`. Article 15(2) confines occurrence data to safety purposes;
    a platform path is the door that would undo it, and the absence has to be
    pinned or it reads as an oversight and gets «fixed».
    """
    async with black_box_admin_engine.connect() as conn:
        forced = (
            await conn.execute(
                text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'occurrences'")
            )
        ).scalar_one()
        policies = (
            (
                await conn.execute(
                    text(
                        "SELECT policyname, qual, roles::text FROM pg_policies "
                        "WHERE tablename = 'occurrences'"
                    )
                )
            )
            .mappings()
            .all()
        )
    assert forced is True
    assert {p["policyname"] for p in policies} == {
        "occurrences_read",
        "occurrences_insert",
        "occurrences_write",
        "occurrences_delete",
    }
    for policy in policies:
        assert policy["roles"] == "{public}", policy["policyname"]
        assert "app_platform_read" not in (policy["qual"] or "")


async def test_no_function_in_the_catalogue_names_occurrences(black_box_admin_engine):
    """The POSITIVE form of §3.3 of the dossier, and the reason it is positive.

    `test_definer_under_force.py` sweeps the definers it knows about; this asks
    the other question — that the list of functions naming this table is EMPTY —
    because an absence that is only implied gets filled in by the next migration.
    `app_occurrence_handler()` is the one exception and it does not read the table:
    it answers who the studio's handler is, out of `tenant_settings` and `member`.

    `app_platform_flight_readings()` (0113, issue #250) is the second, and it is
    allowed for the opposite reason: it DOES read the table — a `count(*)` of
    reports with a flight linked, per tenant, with `app.tenant_id` set and the
    tenant filtered explicitly — and returns that number and nothing else. A
    count is not a row; the narrative, the reporter and the annex heading never
    leave the door, and `apps/backoffice-api/tests/test_black_box_frontier.py`
    is what keeps the panel's SQL from ever asking for them.
    """
    async with black_box_admin_engine.connect() as conn:
        naming = (
            (
                await conn.execute(
                    text(
                        "SELECT p.proname FROM pg_proc p "
                        "JOIN pg_namespace n ON n.oid = p.pronamespace "
                        "WHERE n.nspname = 'public' AND p.prokind = 'f' "
                        "AND pg_get_functiondef(p.oid) ILIKE '%occurrences%'"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert set(naming) <= {"app_occurrence_handler", "app_platform_flight_readings"}, naming


# ---------------------------------------------------------------------------
# The vocabulary
# ---------------------------------------------------------------------------


async def test_an_annex_code_that_is_not_in_the_list_is_refused_by_the_route(
    black_box_engine, studios
):
    """And by the ROUTE and not by a `CHECK`. 0109's header says why: the annex
    belongs to a regulation that gets amended, and a `CHECK` over 74 strings would
    one day refuse, in production only, a heading somebody read in the current
    text."""
    async with as_(
        black_box_engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        # `1.5.2` is a REAL heading of the annex and one of the four that were
        # pruned, which makes it the right probe: it fails because of our decision
        # and not because it does not exist.
        r = await http.post("/occurrences", json={**A_REPORT, "occurrence_code": "1.5.2"})
    assert r.status_code == 422, r.text
    assert "1.5.2" in r.json()["detail"]


async def test_the_annex_route_serves_74_with_its_provenance(black_box_engine, studios):
    async with as_(
        black_box_engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        body = (await http.get("/occurrences/annex-vi")).json()
    assert body["count"] == 74
    assert body["full_count"] == 78
    assert body["pruned_count"] == 4
    assert body["pruned_subsection"] == "1.5"
    # The provenance travels with the list, always: a screen painting 74 normative
    # sentences with no citation is this product asserting them.
    assert "2026/1821" in body["vintage"]
    assert body["source_url"].startswith("http://data.europa.eu/eli/")
    assert "2018/1139" in body["remark_2"]


async def test_reported_needs_its_date_and_the_other_way_round(black_box_engine, studios):
    async with as_(
        black_box_engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        r = await http.post(
            "/occurrences", json={**A_REPORT, "reported_to_authority": "REPORTED_AESA"}
        )
        assert r.status_code == 422, r.text
        ok = await http.post(
            "/occurrences",
            json={
                **A_REPORT,
                "reported_to_authority": "REPORTED_AESA",
                "reported_at": "2026-09-02T09:00:00Z",
            },
        )
    assert ok.status_code == 201, ok.text


# ---------------------------------------------------------------------------
# The notice, and the black box
# ---------------------------------------------------------------------------


async def test_the_handler_is_told_and_the_notice_carries_no_names(
    black_box_engine, black_box_admin_engine, studios
):
    written = await _write_a_report(black_box_engine, studios)
    async with black_box_admin_engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT user_id, kind, title, body FROM user_notifications "
                        "WHERE dedupe_key = :k"
                    ),
                    {"k": f"occurrence:{written['id']}"},
                )
            )
            .mappings()
            .all()
        )
    assert len(rows) == 1, rows
    assert rows[0]["user_id"] == studios["handler"]
    assert rows[0]["kind"] == "OCCURRENCE"
    # A bell line is read on a shared screen. Neither the author, nor the title,
    # nor a word of either narrative may be in it.
    written_text = f"{rows[0]['title']} {rows[0]['body']}"
    for secret in (studios["author"], A_REPORT["title"], "Juan", "cable"):
        assert secret not in written_text


async def test_a_draft_comes_off_the_track_and_only_SUGGESTS_a_heading(
    black_box_engine, black_box_admin_engine, studios
):
    tenant = studios["tenants"][0]
    flight_id, equipment_id = uuid.uuid4(), uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                "VALUES (:e, :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', 'ACTIVE')"
            ),
            {"e": equipment_id, "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, place, "
                "duration_min, start_time) "
                "VALUES (:f, :t, :e, DATE '2026-09-01', 'Comillas', 12, TIME '10:00')"
            ),
            {"f": flight_id, "t": tenant, "e": equipment_id},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_telemetry (flight_id, tenant_id, sample_hz, point_count, blob) "
                "VALUES (:f, :t, 10.0, 8, :b)"
            ),
            {"f": flight_id, "t": tenant, "b": a_replay()},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_events (tenant_id, flight_id, t_ms, kind, severity, code, message) "
                "VALUES (:t, :f, 0, 'flight_mode', 'info', 'AutoTakeoff', 'Modo de vuelo: AutoTakeoff')"
            ),
            {"t": tenant, "f": flight_id},
        )
    async with as_(black_box_engine, tenant, studios["author"], role=MemberRole.MEMBER) as http:
        r = await http.post(
            f"/flights/{flight_id}/occurrence-draft",
            json={"t_ms": 300, "kind": "link_loss", "code": "LINK_LOST"},
        )
    assert r.status_code == 200, r.text
    draft = r.json()
    assert draft["flight_phase"] == "TAKEOFF"
    assert draft["flight_mode"] == "AutoTakeoff"
    assert draft["lat"] is not None and draft["lon"] is not None
    assert draft["occurred_at"].startswith("2026-09-01T10:00:00")
    # SUGGESTED, never fixed: it is offered and the person decides.
    assert draft["suggested_code"] == "2.1.4"
    assert "enlace de mando" in draft["suggested_code_text"]
    # And NOTHING was written by asking for a draft.
    async with as_(black_box_engine, tenant, studios["author"], role=MemberRole.MEMBER) as http:
        assert (await http.get("/occurrences")).json() == []


async def test_a_flight_with_no_black_box_says_so_and_says_what_still_works(
    black_box_engine, black_box_admin_engine, studios
):
    tenant = studios["tenants"][0]
    flight_id, equipment_id = uuid.uuid4(), uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                "VALUES (:e, :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', 'ACTIVE')"
            ),
            {"e": equipment_id, "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min) "
                "VALUES (:f, :t, :e, DATE '2026-09-01', 12)"
            ),
            {"f": flight_id, "t": tenant, "e": equipment_id},
        )
    async with as_(black_box_engine, tenant, studios["author"], role=MemberRole.MEMBER) as http:
        r = await http.post(
            f"/flights/{flight_id}/occurrence-draft",
            json={"t_ms": 0, "kind": "app_serious_warn", "code": "X"},
        )
    assert r.status_code == 422, r.text
    assert "a mano" in r.json()["detail"]


# ---------------------------------------------------------------------------
# The guard on the guard
# ---------------------------------------------------------------------------


def test_the_route_never_reads_this_table_without_naming_its_columns():
    """The one shape in which the projection would be bypassed by accident.

    A `SELECT *` or a `select(Occurrence)` hands `_project` a row whose private
    half is present whether or not anybody thought about it, so the day a
    migration adds a column the default becomes «it travels». Textual, and its
    blind spot is written down: a string built at runtime escapes it — but the
    point is that the easy way of doing the wrong thing cannot be taken silently.
    """
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # **Docstrings are excluded, and it is the same reason `test_no_promises.py`
    # reads Python through `ast`**: the file that states a rule has to be able to
    # quote the forbidden shape beside it, or the module explaining why there is no
    # `SELECT *` here would accuse itself. Found on the first run, which is what a
    # probe is for.
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            doc = node.body[0] if node.body else None
            if isinstance(doc, ast.Expr) and isinstance(doc.value, ast.Constant):
                docstrings.add(id(doc.value))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            assert "select *" not in node.value.lower(), node.value[:80]
    # And the ORM half, asserted on the IMPORTS rather than on the text — which is
    # both simpler and stronger: `select(Occurrence)` cannot be written in a module
    # that never imports the model, and a textual search for it accused this very
    # file's own docstring on the first run. The route reads named columns through
    # `text()`; the model exists for the schema and for whoever writes the next
    # surface.
    imported = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert "Occurrence" not in imported, imported


def test_the_two_literal_addresses_are_registered_before_the_parameter():
    """Route precedence, asserted rather than left to how the file reads.

    `/v1/occurrences/annex-vi` and `/v1/occurrences/handler` are literals in the
    same space as `/v1/occurrences/{occurrence_id}`, and FastAPI resolves in
    declaration order. This repository has already eaten one route shadowing
    (#189) and it cost twelve days of a convenio detail answering 404.
    """
    from aerset_api.routes.occurrences import router

    paths = [route.path for route in router.routes]
    parameterised = paths.index("/occurrences/{occurrence_id}")
    assert paths.index("/occurrences/annex-vi") < parameterised
    assert paths.index("/occurrences/handler") < parameterised
