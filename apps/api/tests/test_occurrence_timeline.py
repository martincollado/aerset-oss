# SPDX-License-Identifier: AGPL-3.0-or-later
"""The history of a report: who moved it, when, and who may read it (wave 65a).

`test_occurrence_flow.py` pins the three acts — who may take each step and from
where. This file pins what migration 0117 added underneath them: **a row per
act, written in the same transaction as the state it describes**, and served on
the report's own page as a timeline.

Three properties, and each one is a different way of getting this wrong:

- **the acts are recorded, in order, with who did them** — a history that only
  had `updated_at` and the handler's name could not answer «who took it and
  when», which is what article 6(1)'s independence is read against;
- **it carries no narrative** — the conclusion lives in `follow_up`, behind the
  projection of 0109, and a second copy inside a timeline would be the same
  sentence under a different policy;
- **a colleague reads NOTHING of it**, because the policy of
  `occurrence_transitions` is transcribed from `occurrence_attachments` (0116):
  the frontier of the report is the frontier of everything that hangs off it,
  and a timeline of who took and closed a report is the de-identification undone
  by a timestamp.

## Two people of the SAME studio, and a third who is neither

A cross-tenant test would pass here for the wrong reason: the tenant frontier
already refuses everything. What separates this policy from an ordinary one is
the half that asks who the author and the handler are, and only a colleague of
the same studio can measure it.

## It skips, it never passes silently

Asserted of the live database with the application role, like the rest of the
isolation suite.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_domain.enums import MemberRole

pytestmark = pytest.mark.asyncio

A_REPORT = {
    "occurred_at": "2026-09-02T09:15:00Z",
    "place": "Suances",
    "title": "Aviso de batería en vuelo",
    "section": "TECHNICAL",
    "narrative_private": "Quién iba a los mandos y qué se vio.",
    "narrative_public": "Saltó un aviso de batería y se aterrizó.",
}


@pytest_asyncio.fixture
async def studio(black_box_admin_engine):
    """One studio, three people: the author, the studio's handler and a colleague.

    The `member` rows are load-bearing and not decoration: `app_occurrence_handler()`
    falls back to the organisation's owner when nobody has been named, so without
    them the handler would resolve to `NULL` and half of this file would pass for
    a reason that has nothing to do with the policy.
    """
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'occurrence_transitions'"
                )
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0117 is not applied: run `alembic upgrade head`")

    mark = uuid.uuid4().hex[:8]
    tenant = f"tl-{mark}"
    author, handler, colleague = (f"tl-{mark}-{n}" for n in ("author", "handler", "mate"))
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:id,:id,:id,now())'),
            {"id": tenant},
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tenant}
        )
        for uid in (author, handler, colleague):
            await conn.execute(
                text(
                    'INSERT INTO "user"(id,name,email,"emailVerified","createdAt","updatedAt") '
                    "VALUES (:u,:u,:e,true,now(),now())"
                ),
                {"u": uid, "e": f"{uid}@example.test"},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:i,:t,:u,:r,now())"
                ),
                {"i": uuid.uuid4().hex, "t": tenant, "u": uid, "r": "member"},
            )
        await conn.execute(
            text("UPDATE tenant_settings SET occurrence_handler_user_id = :u WHERE tenant_id = :t"),
            {"u": handler, "t": tenant},
        )
    yield {"tenant": tenant, "author": author, "handler": handler, "colleague": colleague}
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tenant})
        for uid in (author, handler, colleague):
            await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})


def _as(engine, studio, who):
    return as_(engine, studio["tenant"], studio[who], role=MemberRole.MEMBER)


async def _a_closed_report(engine, studio):
    async with _as(engine, studio, "author") as http:
        written = await http.post("/occurrences", json=A_REPORT)
        assert written.status_code == 201, written.text
        report = written.json()
        moved = await http.post(f"/occurrences/{report['id']}/transition", json={"act": "SUBMIT"})
        assert moved.status_code == 200, moved.text
    async with _as(engine, studio, "handler") as http:
        taken = await http.post(f"/occurrences/{report['id']}/transition", json={"act": "TAKE"})
        assert taken.status_code == 200, taken.text
        closed = await http.post(
            f"/occurrences/{report['id']}/transition",
            json={"act": "CLOSE", "conclusion": "Se retiró la batería del servicio."},
        )
        assert closed.status_code == 200, closed.text
    return report["id"]


async def test_the_three_acts_are_recorded_in_order_with_who_did_them(black_box_engine, studio):
    """The whole procedure, read back off the timeline.

    One test and not three, for the reason `test_occurrence_flow.py` already
    writes down: what is being asserted is the SEQUENCE, and three tests would
    each have to fabricate the state before them — i.e. write the transitions a
    second way and then assert that second way.
    """
    report_id = await _a_closed_report(black_box_engine, studio)

    async with _as(black_box_engine, studio, "handler") as http:
        seen = await http.get(f"/occurrences/{report_id}")
    assert seen.status_code == 200, seen.text
    timeline = seen.json()["transitions"]

    assert [entry["act"] for entry in timeline] == ["SUBMIT", "TAKE", "CLOSE"]
    assert [(e["from_status"], e["to_status"]) for e in timeline] == [
        ("DRAFT", "OPEN"),
        ("OPEN", "UNDER_REVIEW"),
        ("UNDER_REVIEW", "CLOSED"),
    ]
    assert [entry["actor"] for entry in timeline] == [
        studio["author"],
        studio["handler"],
        studio["handler"],
    ]
    # The name is a courtesy for painting and the id is the fact; both travel so
    # the screen never has to look a person up a second time.
    assert timeline[0]["actor_name"] == studio["author"]
    assert all(entry["at"] for entry in timeline)


async def test_the_timeline_carries_no_narrative(black_box_engine, studio):
    """**The conclusion is not in here and there is no field it could be in.**

    Asserted over the SERIALISED entry and not over a list of field names: what
    would go wrong is a sentence travelling in some field somebody added, and a
    check on names would miss it the moment the name is not the one guessed here.
    """
    report_id = await _a_closed_report(black_box_engine, studio)
    async with _as(black_box_engine, studio, "handler") as http:
        body = (await http.get(f"/occurrences/{report_id}")).json()

    # The report itself does carry it — that is where it lives.
    assert body["follow_up"] == "Se retiró la batería del servicio."
    for entry in body["transitions"]:
        for value in entry.values():
            assert "batería" not in str(value), entry
        assert set(entry) == {"id", "act", "from_status", "to_status", "actor", "actor_name", "at"}


async def test_a_colleague_reads_the_report_and_NOT_its_timeline(black_box_engine, studio):
    """The projection of 0109, applied to the history that hangs off a report.

    The colleague is served the report — this is their studio's file and the
    de-identified half circulates — and an EMPTY timeline, because the policy
    transcribed from `occurrence_attachments` (0116) matches no row for them.
    That is a notch stricter than «the acts are public and the narrative is not»,
    and it is the notch 0116 already chose for a report's attachment: a timeline
    of who took and closed a report, at what hour, is the de-identification
    undone by a timestamp.

    **It is not a 403 and it is not a shortened report**: `identified` is what
    says which half arrived, and the timeline is empty the same way it is empty
    on a report nobody has moved. The screen tells the two apart because it does
    not paint the section at all for a de-identified reader.
    """
    report_id = await _a_closed_report(black_box_engine, studio)
    async with _as(black_box_engine, studio, "colleague") as http:
        seen = await http.get(f"/occurrences/{report_id}")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["identified"] is False
    assert body["follow_up"] is None
    assert body["transitions"] == []


async def test_a_report_nobody_has_moved_has_an_empty_timeline(black_box_engine, studio):
    """A draft is not a gap: nothing has happened to it yet, and the history says
    so by being empty rather than by carrying a row that means «written»."""
    async with _as(black_box_engine, studio, "author") as http:
        written = (await http.post("/occurrences", json=A_REPORT)).json()
        seen = await http.get(f"/occurrences/{written['id']}")
    assert seen.status_code == 200, seen.text
    assert seen.json()["transitions"] == []


async def test_the_act_and_the_status_are_written_in_the_SAME_transaction(
    black_box_engine, black_box_admin_engine, studio
):
    """One row of history per act, and the row it describes agrees with it.

    Read back with the OWNER role — `occurrence_transitions` is `FORCE`, so this
    is the only way to count them without setting a person's context, and
    counting them as the person would be asserting the policy twice instead of
    the write once.
    """
    report_id = await _a_closed_report(black_box_engine, studio)
    async with black_box_admin_engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT act, to_status FROM occurrence_transitions "
                        "WHERE occurrence_id = :id AND tenant_id = :t ORDER BY at, id"
                    ),
                    {"id": report_id, "t": studio["tenant"]},
                )
            )
            .mappings()
            .all()
        )
        status = (
            await conn.execute(
                text("SELECT status FROM occurrences WHERE id = :id"), {"id": report_id}
            )
        ).scalar_one()
    assert [row["act"] for row in rows] == ["SUBMIT", "TAKE", "CLOSE"]
    # The last act's destination IS the state of the row: the two are written in
    # one transaction precisely so this can never come apart.
    assert rows[-1]["to_status"] == status
