# SPDX-License-Identifier: AGPL-3.0-or-later
"""A crew record's filed papers, counted by state — `GET /v1/crew`.

Wave **70**. `apps/mobile/src/crew/model.ts` had written down, in prose, why its
cards wore no validity chip for a person's competencies: «`competency_cert` and
`training_accreditation` are FREE TEXT with no expiry column anywhere in the
contract», so the only date a card could show was the insurance's. These three
fields read the dates that DO exist — the ones on the `documents` filed in that
person's name since 0068.

## What is asserted, and the last one is the point of the file

  1. **The three numbers separate three states.** `UNVERIFIED` is neither expired
     nor valid, and a reader has to be able to tell «no consta» from «ya no vale».
     One number could not, so the shapes are seeded to make each one non-zero and
     the assertion is on all three at once.
  2. **Nothing is stored.** The answer changes with the calendar and not with a
     write, so it is measured by moving a date under a row that nobody has edited
     and reading the route again.
  3. **They are the CALLER's studio's papers**, and a document of another studio
     hanging off a name is not counted — which the composite FK of 0068 already
     forbids, so this is the belt over it.
  4. **The verdict is `dossier.state_of` and is not re-implemented.** That is what
     the extraction in wave 70 was for: three lines comparing a date against today
     would have been shorter and would have been a second copy of the rule the
     cover page of every dossier applies. The two are crossed on the same dates,
     including the boundary at `==`, because that is the one somebody moves.

Through the real ASGI stack with the `aerset_app` role: `documents` is `FORCE`,
so a query that reads it without the tenant context answers zero rows and no
error, and that is exactly the shape this could fail in.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_domain.dossier import DocumentState, state_of

pytestmark = pytest.mark.asyncio

TODAY = date.today()


@pytest_asyncio.fixture
async def crew_with_papers(wave70_owner, wave70_studio):
    """One person with four papers —expired, undated, and two ahead— plus a
    colleague with none and a stranger in the other studio with one.

    Four states in one record because the three counters are read together: with
    one paper each, a route that answered its own field by accident would pass.
    """
    mark = uuid.uuid4().hex[:8]
    tenant, other = wave70_studio["tenant"], wave70_studio["other"]
    papers = {
        "expired": TODAY - timedelta(days=30),
        "undated": None,
        "soon": TODAY + timedelta(days=10),
        "later": TODAY + timedelta(days=200),
    }
    async with wave70_owner.begin() as conn:
        ana = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname) "
                    "VALUES (:t, 'Ana', 'Ruiz') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        luis = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname) "
                    "VALUES (:t, 'Luis', 'Saez') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        theirs = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name) "
                    "VALUES (:t, 'Bruno') RETURNING id"
                ),
                {"t": other},
            )
        ).scalar_one()
        ids = {}
        for name, expires in papers.items():
            ids[name] = (
                await conn.execute(
                    text(
                        "INSERT INTO documents(tenant_id, category, kind, title, "
                        "storage_key, filename, expires_on, crew_member_id) "
                        "VALUES (:t, 'PILOT', 'QUALIFICATION', :n, :k, 'x.pdf', :e, :c) "
                        "RETURNING id"
                    ),
                    {
                        "t": tenant,
                        "n": f"w70-{name}-{mark}",
                        "k": f"{tenant}/w70-{name}-{mark}.pdf",
                        "e": expires,
                        "c": ana,
                    },
                )
            ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO documents(tenant_id, category, kind, title, storage_key, "
                "filename, expires_on, crew_member_id) "
                "VALUES (:t, 'PILOT', 'QUALIFICATION', :n, :k, 'x.pdf', :e, :c)"
            ),
            {
                "t": other,
                "n": f"w70-theirs-{mark}",
                "k": f"{other}/w70-theirs-{mark}.pdf",
                "e": TODAY - timedelta(days=1),
                "c": theirs,
            },
        )
    yield {"ana": ana, "luis": luis, "theirs": theirs, "papers": ids, "mark": mark}
    async with wave70_owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM documents WHERE crew_member_id = ANY(:ids)"),
            {"ids": [ana, luis, theirs]},
        )
        await conn.execute(
            text("DELETE FROM crew_members WHERE id = ANY(:ids)"),
            {"ids": [ana, luis, theirs]},
        )


async def _crew(app_engine, studio) -> dict[str, dict]:
    async with as_(app_engine, studio["tenant"], studio["ana"]) as client:
        answer = await client.get("/crew")
    assert answer.status_code == 200
    return {row["id"]: row for row in answer.json()}


class TestTheThreeNumbers:
    async def test_they_separate_expired_undated_and_ahead(
        self, wave70_app_engine, wave70_studio, crew_with_papers
    ):
        ana = (await _crew(wave70_app_engine, wave70_studio))[str(crew_with_papers["ana"])]
        assert ana["document_count"] == 4
        assert ana["documents_expired"] == 1
        assert ana["documents_unverified"] == 1
        # The NEAREST one still ahead, not the last and not the first filed.
        assert ana["next_document_expiry_on"] == (TODAY + timedelta(days=10)).isoformat()

    async def test_a_record_with_no_papers_reads_as_nothing_filed(
        self, wave70_app_engine, wave70_studio, crew_with_papers
    ):
        """`None` on the date means two things and the counters are what tell them
        apart: nothing is filed at all, or everything filed is undated or gone.
        This is the first."""
        luis = (await _crew(wave70_app_engine, wave70_studio))[str(crew_with_papers["luis"])]
        assert luis["document_count"] == 0
        assert luis["documents_expired"] == 0
        assert luis["documents_unverified"] == 0
        assert luis["next_document_expiry_on"] is None

    async def test_another_studios_paper_is_not_counted(
        self, wave70_app_engine, wave70_studio, crew_with_papers
    ):
        crew = await _crew(wave70_app_engine, wave70_studio)
        assert str(crew_with_papers["theirs"]) not in crew

    async def test_NOTHING_is_stored_and_the_calendar_decides(
        self, wave70_app_engine, wave70_owner, wave70_studio, crew_with_papers
    ):
        """Moving a date under a row nobody edited changes the answer.

        A stored column would be wrong the next morning with nothing having
        written to it, which is the shape `app_refresh_spot_rating` exists to
        avoid in the one place where the input really is a write.
        """
        async with wave70_owner.begin() as conn:
            await conn.execute(
                text("UPDATE documents SET expires_on = :e WHERE id = :i"),
                {"e": TODAY - timedelta(days=1), "i": crew_with_papers["papers"]["soon"]},
            )
        ana = (await _crew(wave70_app_engine, wave70_studio))[str(crew_with_papers["ana"])]
        assert ana["documents_expired"] == 2
        assert ana["next_document_expiry_on"] == (TODAY + timedelta(days=200)).isoformat()


class TestTheVerdictIsNotReImplemented:
    """`dossier.state_of` and the crew route have to agree on every boundary.

    They are two callers with two reference days —the dossier asks as of the SHOOT
    date, a roster has no shoot and asks as of today— and ONE rule. Had the roster
    written its own three-way comparison, the day somebody moved the boundary at
    `==` would have moved it in one place only, and the symptom would be a paper
    the dossier lets into a shoot and the phone calls expired.
    """

    #: The two below are `async def` for the reason `test_me_preferences.py`
    #: writes out: a module-level `asyncio` mark reaches every item and a class
    #: cannot undo it.
    @pytest.mark.parametrize(
        "expires,expected",
        [
            pytest.param(None, DocumentState.UNVERIFIED, id="no date on record"),
            pytest.param(TODAY - timedelta(days=1), DocumentState.EXPIRED, id="yesterday"),
            pytest.param(TODAY, DocumentState.VALID, id="today, the boundary"),
            pytest.param(TODAY + timedelta(days=1), DocumentState.VALID, id="tomorrow"),
        ],
    )
    async def test_the_three_states_and_the_boundary_at_today(self, expires, expected):
        assert state_of(expires, TODAY) is expected

    async def test_assess_answers_the_SAME_state_as_state_of(self):
        """The cover page's wording still derives its verdict from the one rule.

        `assess` keeps reading the dates itself, and it does it for the NOTE and
        not for the verdict — «caduca el mismo día del rodaje» is a different
        sentence from «vigente hasta», and both are the same `VALID`.
        """
        from aerset_domain.dossier import AvailableDocument, assess

        for expires in (None, TODAY - timedelta(days=1), TODAY, TODAY + timedelta(days=1)):
            doc = AvailableDocument(
                id="d",
                category="PILOT",
                kind="QUALIFICATION",
                title="t",
                filename="x.pdf",
                content_type=None,
                storage_key="k",
                expires_on=expires,
            )
            assert assess(doc, TODAY).state is state_of(expires, TODAY)
