# SPDX-License-Identifier: AGPL-3.0-or-later
"""The handler's procedure, the paper and the file (#239, F2 and F3).

`test_occurrences.py` pins the PROJECTION — who is served which half of a row.
This file pins what F2 and F3 added on top of it, and every one of its
assertions is about the same frontier seen from a different surface:

- **the three acts**: who may take each step, from where, and what a close has
  to carry with it;
- **the PDF**, which is the projection on paper — a colleague gets the sheet
  WITHOUT the private half and WITH the line saying so, never a 404 and never a
  silently shortened document;
- **the CSV**, which is the projection line by line, with the four filters that
  are literally the listing's;
- **the attachments envelope**, which answers «not yet» rather than a 500 while
  the table has not shipped.

## Two studios and THREE people in one of them

Same shape and same reason as `test_occurrences.py`: with a single tenant every
statement looks isolated, and the whole of decision 1 is a three-way split that
two accounts cannot show. The third member is the studio's OWNER on purpose —
article 6(1) asks for occurrences to be managed «de manera independiente», so
being the boss is not a way in and it is not a way to close a report either.

## It skips, it never passes silently

Same criterion as the rest of the isolation suite: with no PostgreSQL in front
this cannot be asserted, so it skips with the migration named.
"""

from __future__ import annotations

import csv
import io
import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_domain.enums import MemberRole
from aerset_domain.messages import refusal
from aerset_domain.occurrences import TRANSITIONS, OccurrenceAct

pytestmark = pytest.mark.asyncio

A_REPORT = {
    "occurred_at": "2026-09-01T10:30:00Z",
    "place": "Comillas",
    "title": "Se perdió el enlace de mando",
    "section": "TECHNICAL",
    "occurrence_code": "2.1.4",
    "narrative_private": "Nombre y detalle de quien iba a los mandos.",
    "narrative_public": "El enlace de mando se perdió doce segundos.",
}


@pytest_asyncio.fixture
async def studios(black_box_admin_engine):
    """Two studios, three people in the first, and `member` rows for all of them.

    The `member` rows are not decoration: `app_occurrence_handler()` falls back to
    the organisation's `owner` when nobody has been named, and
    `_member_or_refuse` checks that a handler belongs to the studio. Without them
    the handler would resolve to `NULL` and half of this file would pass for the
    wrong reason.
    """
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'occurrences'"
                )
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0109 is not applied: run `alembic upgrade head`")

    mark = uuid.uuid4().hex[:8]
    tenants = [f"flow-{mark}-a", f"flow-{mark}-b"]
    author, handler, third, outsider = (
        f"flow-{mark}-{n}" for n in ("author", "handler", "third", "out")
    )
    async with black_box_admin_engine.begin() as conn:
        for tid in tenants:
            await conn.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") '
                    "VALUES (:id,:id,:id,now())"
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


async def _write(engine, studios, **extra):
    async with as_(
        engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER
    ) as http:
        answer = await http.post("/occurrences", json={**A_REPORT, **extra})
        assert answer.status_code == 201, answer.text
        return answer.json()


def _as_author(engine, studios):
    return as_(engine, studios["tenants"][0], studios["author"], role=MemberRole.MEMBER)


def _as_handler(engine, studios):
    return as_(engine, studios["tenants"][0], studios["handler"], role=MemberRole.MEMBER)


def _as_third(engine, studios):
    return as_(engine, studios["tenants"][0], studios["third"], role=MemberRole.OWNER)


# ---------------------------------------------------------------------------
# 1 · The three acts
# ---------------------------------------------------------------------------


async def test_the_author_submits_and_the_handler_takes_and_closes(black_box_engine, studios):
    """The whole procedure, in the order a person walks it.

    Written as ONE test rather than three because what is being asserted is the
    sequence: a `TAKE` is only reachable from `OPEN`, and a `CLOSE` from a report
    somebody took. Three tests would each have to fabricate the state before
    them, i.e. assert the transitions by writing them a second way.
    """
    written = await _write(black_box_engine, studios)
    assert written["status"] == "DRAFT"
    # The author is served the one act that is theirs, and only that one.
    assert written["available_acts"] == ["SUBMIT"]

    async with _as_author(black_box_engine, studios) as http:
        sent = await http.post(f"/occurrences/{written['id']}/transition", json={"act": "SUBMIT"})
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "OPEN"

    async with _as_handler(black_box_engine, studios) as http:
        taken = await http.post(f"/occurrences/{written['id']}/transition", json={"act": "TAKE"})
        assert taken.status_code == 200, taken.text
        body = taken.json()
        assert body["status"] == "UNDER_REVIEW"
        # Taking a report IS assigning it: two clicks for one act is how a report
        # ends up under review with nobody's name on it.
        assert body["handler_user_id"] == studios["handler"]

        closed = await http.post(
            f"/occurrences/{written['id']}/transition",
            json={"act": "CLOSE", "conclusion": "Se cambió el mando y se repitió la prueba."},
        )
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["status"] == "CLOSED"
    # The conclusion lives in `follow_up`, which is in `PRIVATE_COLUMNS`.
    assert body["follow_up"] == "Se cambió el mando y se repitió la prueba."
    # And a closed report offers nothing else: reopening is not a transition.
    assert body["available_acts"] == []


async def test_the_author_cannot_close_their_own_report(black_box_engine, studios):
    """The one arrangement the independence of article 6(1) exists to prevent.

    The screen does not paint the button — `available_acts` is `["SUBMIT"]` for
    the author — and this is the other half: a client that sends it anyway is
    refused with a sentence, not with a row count.
    """
    written = await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        await http.post(f"/occurrences/{written['id']}/transition", json={"act": "SUBMIT"})
        refused = await http.post(
            f"/occurrences/{written['id']}/transition",
            json={"act": "CLOSE", "conclusion": "Nada que ver aquí."},
        )
    assert refused.status_code == 422
    assert refused.json()["detail"] == refusal("occurrence.transition_not_yours", "es")


async def test_closing_with_nothing_written_is_refused(black_box_engine, studios):
    """A report closed with nothing written down cannot be told from one that was
    forgotten about, and six months later that difference is the whole value of
    the file."""
    written = await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        await http.post(f"/occurrences/{written['id']}/transition", json={"act": "SUBMIT"})
    async with _as_handler(black_box_engine, studios) as http:
        blank = await http.post(
            f"/occurrences/{written['id']}/transition",
            json={"act": "CLOSE", "conclusion": "   "},
        )
    assert blank.status_code == 422
    assert blank.json()["detail"] == refusal("occurrence.conclusion_required", "es")


async def test_a_step_from_the_wrong_state_says_the_report_MOVED(black_box_engine, studios):
    """The ordinary race on a shared surface: somebody took it while this screen
    was open. It is told apart from «that step is not yours» because the two send
    a person to two different places — one reloads, the other cannot act at all.

    The order also matters and it is the safe one: what the report IS comes
    before who the caller is, so probing acts on a report you cannot move teaches
    you only its status, which any member already reads off the row.
    """
    written = await _write(black_box_engine, studios)
    async with _as_handler(black_box_engine, studios) as http:
        early = await http.post(f"/occurrences/{written['id']}/transition", json={"act": "TAKE"})
    assert early.status_code == 422
    assert early.json()["detail"] == refusal("occurrence.transition_not_available", "es")


async def test_a_third_member_is_offered_no_act_at_all(black_box_engine, studios):
    """Empty is what lets the screen paint nothing rather than three buttons that
    all refuse — and the third member here is the studio's OWNER."""
    written = await _write(black_box_engine, studios)
    async with _as_third(black_box_engine, studios) as http:
        seen = (await http.get(f"/occurrences/{written['id']}")).json()
    assert seen["identified"] is False
    assert seen["available_acts"] == []


async def test_the_acts_offered_are_the_DOMAINS_table_and_not_a_second_reading(
    black_box_engine, studios
):
    """`available_acts` is `TRANSITIONS` narrowed to a person, and this crosses the
    two rather than pinning a list by hand: a table with a fourth act would
    otherwise pass while the wire kept offering three."""
    written = await _write(black_box_engine, studios)
    from_draft = {
        act.value
        for act, move in TRANSITIONS.items()
        if "DRAFT" in {origin.value for origin in move.origins}
    }
    assert set(written["available_acts"]) <= from_draft
    assert OccurrenceAct.SUBMIT.value in written["available_acts"]


# ---------------------------------------------------------------------------
# 2 · The notice
# ---------------------------------------------------------------------------


async def test_submitting_rings_the_handler_and_the_notice_carries_no_names(
    black_box_engine, black_box_admin_engine, studios
):
    """A bell line is read on a shared screen, so the notice says a report exists
    and where it is, and nothing else. The dedupe key is the report's, on purpose:
    a report written straight into `OPEN` and one written as a draft and then
    submitted are the SAME event, and 0099's unique index makes the second write
    nothing rather than ring twice.
    """
    written = await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        await http.post(f"/occurrences/{written['id']}/transition", json={"act": "SUBMIT"})

    async with black_box_admin_engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT title, body, href, dedupe_key FROM user_notifications "
                        "WHERE user_id = :u AND dedupe_key = :k"
                    ),
                    {"u": studios["handler"], "k": f"occurrence:{written['id']}"},
                )
            )
            .mappings()
            .all()
        )
    assert len(rows) == 1, "one line per report, submitted or written open"
    notice = rows[0]
    assert str(written["id"]) in notice["href"]
    for secret in (A_REPORT["title"], A_REPORT["narrative_private"], studios["author"]):
        assert secret not in (notice["title"] + notice["body"])


async def test_closing_rings_whoever_wrote_it_and_says_no_conclusion(
    black_box_engine, black_box_admin_engine, studios
):
    """The other half of the bell (0116's `app_notify_member`): closing a report
    tells the person who wrote it, in ONE line that carries neither the conclusion
    nor the title — those are in the report, behind the projection. The dedupe key
    is the report's with `:closed`, so a second close (there is none: CLOSED offers
    nothing) could not ring twice either.
    """
    written = await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        await http.post(f"/occurrences/{written['id']}/transition", json={"act": "SUBMIT"})
    async with _as_handler(black_box_engine, studios) as http:
        await http.post(f"/occurrences/{written['id']}/transition", json={"act": "TAKE"})
        closed = await http.post(
            f"/occurrences/{written['id']}/transition",
            json={"act": "CLOSE", "conclusion": "Se cambió el mando y se repitió la prueba."},
        )
    assert closed.status_code == 200, closed.text

    async with black_box_admin_engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT user_id, kind, title, body, href FROM user_notifications "
                        "WHERE dedupe_key = :k"
                    ),
                    {"k": f"occurrence:{written['id']}:closed"},
                )
            )
            .mappings()
            .all()
        )
    assert len(rows) == 1, "one line, to the reporter"
    notice = rows[0]
    assert notice["user_id"] == studios["author"]
    assert notice["kind"] == "OCCURRENCE"
    assert str(written["id"]) in notice["href"]
    for secret in (A_REPORT["title"], "Se cambió el mando", studios["handler"]):
        assert secret not in (notice["title"] + notice["body"])


# ---------------------------------------------------------------------------
# 3 · The paper
# ---------------------------------------------------------------------------


async def test_the_pdf_of_an_author_carries_the_private_half(black_box_engine, studios):
    """The bytes are a PDF and the private account is inside it. Asserted on the
    RAW bytes rather than on a status code: a sheet that composed and printed
    nothing would answer 200 just the same."""
    written = await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        paper = await http.get(f"/occurrences/{written['id']}/parte.pdf")
    assert paper.status_code == 200, paper.text
    assert paper.headers["content-type"] == "application/pdf"
    assert paper.content.startswith(b"%PDF")
    assert "attachment;" in paper.headers["content-disposition"]
    # The file is named for the DAY OF THE OCCURRENCE and not for today: it is
    # what somebody looks for six months later.
    assert "2026-09-01" in paper.headers["content-disposition"]


async def test_the_pdf_of_a_colleague_is_SERVED_and_de_identified(black_box_engine, studios):
    """Article 16(2) has two halves and this is the second: the de-identified
    information is DIVULGED. Refusing the document to a colleague would break the
    half that asks for it to circulate, so what they get is the sheet plus the
    line saying it is a de-identified copy.

    The two sheets are compared by SIZE because the text of a PDF is compressed
    and not greppable: what is asserted is that they are not the same document,
    which is the property a regression would break — a `_paper` that stopped
    reading `identified` would make them identical.
    """
    written = await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        whole = await http.get(f"/occurrences/{written['id']}/parte.pdf")
    async with _as_third(black_box_engine, studios) as http:
        short = await http.get(f"/occurrences/{written['id']}/parte.pdf")

    assert short.status_code == 200, short.text
    assert short.content.startswith(b"%PDF")
    assert len(short.content) != len(whole.content), "the two copies are the same document"


async def test_the_paper_of_another_studio_is_a_404(black_box_engine, studios):
    """A 404 and never a 403: telling a stranger that a report exists is the
    answer the whole table is written against."""
    written = await _write(black_box_engine, studios)
    async with as_(
        black_box_engine, studios["tenants"][1], studios["outsider"], role=MemberRole.OWNER
    ) as http:
        answer = await http.get(f"/occurrences/{written['id']}/parte.pdf")
    assert answer.status_code == 404


# ---------------------------------------------------------------------------
# 4 · The history as a file
# ---------------------------------------------------------------------------


def _rows(body: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(body)))


async def test_the_csv_carries_the_projection_line_by_line(black_box_engine, studios):
    """The file is not a snapshot of the table, it is a snapshot of what the
    CALLER may read — which is the whole design of this export and the reason it
    is composed inside the request instead of being parked in a bucket."""
    first = await _write(black_box_engine, studios)
    await _write(black_box_engine, studios, place="Santander", occurred_at="2026-09-02T09:00:00Z")

    async with _as_author(black_box_engine, studios) as http:
        mine = await http.get("/occurrences/export.csv")
    assert mine.status_code == 200, mine.text
    assert mine.headers["content-type"].startswith("text/csv")
    lines = _rows(mine.text)
    assert len(lines) == 2
    assert {row["identified"] for row in lines} == {"true"}
    assert any(row["narrative_private"] == A_REPORT["narrative_private"] for row in lines)
    assert any(row["id"] == str(first["id"]) for row in lines)

    async with _as_third(black_box_engine, studios) as http:
        theirs = await http.get("/occurrences/export.csv")
    lines = _rows(theirs.text)
    assert len(lines) == 2, "the de-identified rows are served, not withheld"
    assert {row["identified"] for row in lines} == {"false"}
    for row in lines:
        # A ragged row is not a thing a CSV can have, so the identifying columns
        # are EMPTY rather than absent — and `identified` says which it is.
        assert row["narrative_private"] == ""
        assert row["created_by"] == ""
        assert row["pilot_name"] == ""
        # And the de-identified half is there, which is the other half of 16(2).
        assert row["narrative_public"] == A_REPORT["narrative_public"]


async def test_the_four_filters_narrow_the_file_and_the_listing_alike(black_box_engine, studios):
    """One clause, two callers. Two copies of a narrowing are two answers to one
    question, and the one nobody checks is the file."""
    await _write(black_box_engine, studios)
    await _write(black_box_engine, studios, place="Santander", occurred_at="2026-10-05T09:00:00Z")

    async with _as_author(black_box_engine, studios) as http:
        listed = (await http.get("/occurrences?since=2026-10-01")).json()
        narrowed = await http.get("/occurrences/export.csv?since=2026-10-01")
        by_section = await http.get("/occurrences/export.csv?section=AIR_OPS")
        by_status = (await http.get("/occurrences?status=DRAFT")).json()

    assert len(listed) == 1
    assert len(_rows(narrowed.text)) == 1
    assert _rows(narrowed.text)[0]["place"] == "Santander"
    # A filter that caught nothing is a refusal with a way out, never an empty
    # file: a download containing a header row teaches somebody it is broken.
    assert by_section.status_code == 422
    assert by_section.json()["detail"] == refusal("occurrence.nothing_matches", "es")
    assert len(by_status) == 2


async def test_an_unknown_filter_value_is_refused_and_never_ignored(black_box_engine, studios):
    """Silently dropping it would answer «here is your history» about a file that
    covers more than was asked for."""
    await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        answer = await http.get("/occurrences?status=NOT_A_STATUS")
    assert answer.status_code == 422


async def test_a_studio_with_no_reports_is_refused_with_its_own_sentence(black_box_engine, studios):
    """Two sentences and not one: «no has escrito ninguno» and «el filtro no coge
    ninguno» send a person to two different places."""
    async with as_(
        black_box_engine, studios["tenants"][1], studios["outsider"], role=MemberRole.OWNER
    ) as http:
        answer = await http.get("/occurrences/export.csv")
    assert answer.status_code == 422
    assert answer.json()["detail"] == refusal("occurrence.nothing_to_export", "es")


# ---------------------------------------------------------------------------
# 5 · The attachments, and the table that is not there yet
# ---------------------------------------------------------------------------


async def test_the_attachments_answer_NOT_YET_and_never_a_500(black_box_engine, studios):
    """`available: false` is a state and not an error. A 501 would make every
    ficha render something the reader can do nothing about, and a 500 would say
    this build is broken about a feature that has not shipped.

    When the table lands (`ATTACHMENTS_SCHEMA`), this test starts asserting the
    other branch and the envelope does not move — which is why the envelope is
    what is asserted rather than the flag alone.
    """
    written = await _write(black_box_engine, studios)
    async with _as_author(black_box_engine, studios) as http:
        answer = await http.get(f"/occurrences/{written['id']}/attachments")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["items"] == []
    assert body["max_bytes"] > 0
    assert "application/pdf" in body["accepted"]


async def test_the_attachments_of_another_studio_are_a_404(black_box_engine, studios):
    """The 404 comes FIRST: whether this is a report of this studio must not
    depend on whether attachments have shipped."""
    written = await _write(black_box_engine, studios)
    async with as_(
        black_box_engine, studios["tenants"][1], studios["outsider"], role=MemberRole.OWNER
    ) as http:
        answer = await http.get(f"/occurrences/{written['id']}/attachments")
    assert answer.status_code == 404


# ---------------------------------------------------------------------------
# 6 · The vocabulary
# ---------------------------------------------------------------------------


async def test_the_vocabulary_is_served_and_says_what_it_does_not_translate(
    black_box_engine, studios
):
    """Three of the ten lists belong to an authority — Annex VI's headings and
    AESA's two dropdowns — and stay in its language. The screen says why rather
    than looking half-finished, so the names travel."""
    async with _as_author(black_box_engine, studios) as http:
        answer = await http.get("/occurrences/vocabulary")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert len(body["section"]) == 8
    assert len(body["occurrence_class"]) == 7
    assert {"section", "probable_cause", "flight_area"} == set(body["untranslated"])
    for field in body["untranslated"]:
        assert body[field], f"{field} is served empty"


async def test_the_literal_addresses_are_registered_before_the_parameter():
    """Route precedence, asserted rather than left to how the file reads.

    `/v1/occurrences/export.csv` is the one this wave added and it is the sharp
    one: in the space of `/v1/occurrences/{occurrence_id}` it would be parsed as
    an identifier and answer 422 for a malformed UUID — #189's shape with a
    different last mile.
    """
    from aerset_api.routes.occurrences import router

    paths = [route.path for route in router.routes]
    parameterised = paths.index("/occurrences/{occurrence_id}")
    for literal in (
        "/occurrences/annex-vi",
        "/occurrences/handler",
        "/occurrences/vocabulary",
        "/occurrences/export.csv",
    ):
        assert paths.index(literal) < parameterised, literal
