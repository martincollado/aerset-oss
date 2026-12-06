# SPDX-License-Identifier: AGPL-3.0-or-later
"""What was on record the DAY OF THE FLIGHT, over the real routes and database.

Issue **#244**, phase 3. `packages/shared-domain/tests/test_dossier.py` already
proves the arithmetic of an expiry against a date; this file proves the four
things only a database and two studios in front of it can show:

**1. The date that is used is the FLIGHT's and not today's.** The fixture files a
licence that expired last month and a policy that is good today, and the flight
is older than both — so «vigente» and «caducado» come out the other way round
from what a screen reading today's dates would say. A test with one date cannot
fail this way.

**2. A missing expiry is `null` and never `false`.** It is the sentence #244's
checklist puts first: a `bool` that defaults to `false` turns «nobody typed the
date» into «the paper had expired», which is an accusation. Pinned on the wire,
not on a Python object, because the wire is what a screen reads.

**3. The pilot is matched by NAME, and two matches attribute nothing.** Both
halves are driven: the accents and the double space that a real logbook carries,
and the duplicate crew file that makes the answer fail closed.

**4. Nothing crosses a studio.** Two studios are alive at once with a document, a
crew file, an aircraft serial and a client each, and the assertions are on
ABSENCE: not one of the other studio's strings may appear in any byte of the
answer. This route walks seven tables that hang off each other, which is the
shape `test_logbook_export.py` was written for — the one where the frontier goes
down without raising anything.

It skips —never silently passes— when the database is not there.
"""

from __future__ import annotations

import ast
import re
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from black_box import as_
from sqlalchemy import text

from aerset_domain.enums import MemberRole

ROOT = Path(__file__).resolve().parents[3]
#: Where the #223 catalogue LIVES since wave 89 lane B: it came out of
#: `packages/shared-domain/tests/test_no_promises.py` and down into the domain,
#: because `apps/agent` enforces the rule at RUNTIME and may not import an
#: application (ADR-057). The sweep is still over there; the TABLE is here, and
#: this file reads the table.
NO_PROMISES = ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "no_promises.py"

#: The four catalogues of #223/#226, by the names they are declared under. Read
#: from the file with `ast` — see `test_no_sentence_of_the_answer_grants_permission`.
FORBIDDEN_CATALOGUES = ("PERMISSION", "COMPLETENESS", "PERMISSION_EN", "COMPLETENESS_EN")


def forbidden_shapes() -> list[tuple[str, str, str]]:
    """`(name, pattern, destination form)` for every forbidden construction.

    `ast` and not a regex over the text: half of those patterns are written
    across two source lines with a comment in between, so the rule this module
    needs does not appear verbatim anywhere in the file. Comparing raw text
    teaches whoever hits it to weaken the comparison, which is how a replica
    starts drifting for real.
    """
    tree = ast.parse(NO_PROMISES.read_text(encoding="utf-8"))
    shapes: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for node in tree.body:
        targets = (
            [node.target]
            if isinstance(node, ast.AnnAssign)
            else node.targets
            if isinstance(node, ast.Assign)
            else []
        )
        names = {t.id for t in targets if isinstance(t, ast.Name)}
        if not names & set(FORBIDDEN_CATALOGUES):
            continue
        seen |= names
        assert isinstance(node.value, ast.Dict), f"{names} is no longer a dict literal"
        for key, value in zip(node.value.keys, node.value.values, strict=True):
            pattern, destination = ast.literal_eval(value)
            shapes.append((ast.literal_eval(key), pattern, destination))
    missing = set(FORBIDDEN_CATALOGUES) - seen
    assert not missing, f"{sorted(missing)} no longer exists in {NO_PROMISES.name}"
    return shapes


#: The flight is in the PAST and the two dates around it are what make the test
#: mean something: `EXPIRED_BEFORE` is a paper that had already lapsed when the
#: flight was flown, `VALID_THEN` one that was still running that day and has
#: lapsed since. A route that answered «hoy» would call the first valid and the
#: second expired — exactly backwards, and green on a naive assertion.
FLOWN = date(2026, 5, 14)
EXPIRED_BEFORE = date(2026, 2, 1)
VALID_THEN = date(2026, 6, 30)

PILOT = "Lucía Ortega"
#: The same person as a logbook really carries them: no accents, another case
#: and a double space, because that is what a keyboard in a hurry produces.
PILOT_AS_TYPED = "LUCIA  ORTEGA"


async def seed(engine, tenant: str, *, tag: str, pilot_name: str | None = PILOT_AS_TYPED) -> dict:
    """One studio with a flight and everything that hangs off it.

    Written as the OWNER role and not through the routes: half of these rows have
    no route that creates them the way this test needs them (a document with a
    storage key, a flight with a serial from a record), and driving six routes to
    arrange one fixture would report a failure in this file when any of the six
    breaks.
    """
    ids = {
        name: uuid.uuid4()
        for name in ("equipment", "crew", "client", "project", "location", "shoot", "flight")
    }
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, weight_g, "
                "                       status, registration) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', :model, :serial, 249, 'OPERATIONAL', :reg)"
            ),
            {
                "id": ids["equipment"],
                "t": tenant,
                "model": f"Mini 3 Pro {tag}",
                "serial": f"SN-INVENTORY-{tag}",
                "reg": f"ESP.OP.{tag}",
            },
        )
        await conn.execute(
            text(
                "INSERT INTO crew_members (id, tenant_id, first_name, first_surname, "
                "                          competency_cert, insurance_valid_until) "
                "VALUES (:id, :t, :first, :last, :cert, :until)"
            ),
            {
                "id": ids["crew"],
                "t": tenant,
                "first": "Lucía" if tag == "mine" else f"Otra {tag}",
                "last": "Ortega" if tag == "mine" else f"Persona {tag}",
                "cert": f"CERT-{tag}",
                "until": VALID_THEN,
            },
        )
        for name, kind, category, expires, crew, equipment in (
            (
                f"Competencia A2 {tag}",
                "PILOT_COMPETENCE_A2",
                "PILOT",
                VALID_THEN,
                ids["crew"],
                None,
            ),
            (f"Seguro RC {tag}", "INSURANCE", "PILOT", EXPIRED_BEFORE, ids["crew"], None),
            (f"Registro de operador {tag}", "OPERATOR_REGISTRATION", "PILOT", None, None, None),
            (
                f"Certificado de aeronave {tag}",
                "OTHER",
                "PILOT",
                VALID_THEN,
                None,
                ids["equipment"],
            ),
        ):
            await conn.execute(
                text(
                    "INSERT INTO documents (tenant_id, category, kind, title, expires_on, "
                    "                       crew_member_id, equipment_id, storage_key, filename, "
                    "                       confirmed) "
                    "VALUES (:t, :c, :k, :title, :expires, :crew, :eq, :key, :file, true)"
                ),
                {
                    "t": tenant,
                    "c": category,
                    "k": kind,
                    "title": name,
                    "expires": expires,
                    "crew": crew,
                    "eq": equipment,
                    "key": f"{tenant}/documents/{uuid.uuid4()}.pdf",
                    "file": f"{name}.pdf",
                },
            )
        await conn.execute(
            text("INSERT INTO clients (id, tenant_id, name) VALUES (:id, :t, :name)"),
            {"id": ids["client"], "t": tenant, "name": f"Cliente {tag}"},
        )
        await conn.execute(
            text(
                "INSERT INTO projects (id, tenant_id, title, slug, status, client_id) "
                "VALUES (:id, :t, :title, :slug, 'IDEA', :client)"
            ),
            {
                "id": ids["project"],
                "t": tenant,
                "title": f"Proyecto {tag}",
                "slug": f"proyecto-{tag}",
                "client": ids["client"],
            },
        )
        await conn.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, :name, 'RURAL', 43.46, -3.80)"
            ),
            {"id": ids["location"], "t": tenant, "name": f"Sitio {tag}"},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots (id, tenant_id, project_id, location_id, scheduled_date, "
                "                    status) "
                "VALUES (:id, :t, :p, :l, :d, 'PLANNED')"
            ),
            {
                "id": ids["shoot"],
                "t": tenant,
                "p": ids["project"],
                "l": ids["location"],
                "d": FLOWN,
            },
        )
        await conn.execute(
            text("INSERT INTO shoot_equipment (shoot_id, equipment_id) VALUES (:s, :e)"),
            {"s": ids["shoot"], "e": ids["equipment"]},
        )
        await conn.execute(
            text(
                "INSERT INTO storyboard_frames (tenant_id, project_id, shoot_id, position, "
                "                               description) "
                "VALUES (:t, :p, :s, 1, :d)"
            ),
            {"t": tenant, "p": ids["project"], "s": ids["shoot"], "d": f"Plano {tag}"},
        )
        await conn.execute(
            text(
                "INSERT INTO storyboard_frames (tenant_id, project_id, position, description) "
                "VALUES (:t, :p, 2, :d)"
            ),
            {"t": tenant, "p": ids["project"], "d": f"Plano suelto {tag}"},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, shoot_id, flown_on, "
                "                     duration_min, pilot_name, log_source, aircraft_sn) "
                "VALUES (:id, :t, :e, :s, :d, 27, :pilot, 'DJI', :sn)"
            ),
            {
                "id": ids["flight"],
                "t": tenant,
                "e": ids["equipment"],
                "s": ids["shoot"],
                "d": FLOWN,
                "pilot": pilot_name,
                # NOT the inventory's: the discrepancy is the interesting case and
                # the fixture carries it on purpose.
                "sn": f"SN-FROM-THE-RECORD-{tag}",
            },
        )
        await conn.execute(
            text(
                "UPDATE tenant_settings SET op_legal_name = :name, op_registration_number = :reg, "
                "       pil_insurance_valid_until = :until WHERE tenant_id = :t"
            ),
            {
                "t": tenant,
                "name": f"Estudio {tag} SL",
                "reg": f"ESP-OP-{tag}",
                "until": VALID_THEN,
            },
        )
    return {k: str(v) for k, v in ids.items()}


async def papers_of(client, flight_id: str) -> dict:
    response = await client.get(f"/flights/{flight_id}/papers")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_every_paper_is_judged_against_the_date_of_the_flight(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """The whole feature, in one assertion pair.

    The insurance lapsed BEFORE the flight and the qualification lapsed AFTER it
    and before today. A route that judged «hoy» would answer the opposite of this
    on both, and every other test in this file would still pass.
    """
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    assert body["flown_on"] == FLOWN.isoformat()
    assert FLOWN.isoformat() in body["as_of"]
    by_title = {p["title"]: p for p in body["pilot"]["papers"]}
    assert by_title["Competencia A2 mine"]["valid_on_flight_date"] is True
    assert VALID_THEN.isoformat() in by_title["Competencia A2 mine"]["note"]
    assert by_title["Seguro RC mine"]["valid_on_flight_date"] is False
    assert EXPIRED_BEFORE.isoformat() in by_title["Seguro RC mine"]["note"]


@pytest.mark.asyncio
async def test_a_paper_with_no_expiry_on_record_is_null_and_never_false(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """«No consta la fecha» is not «caducó», and the wire has to keep them apart."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    registrations = [p for p in body["operator"]["papers"] if p["kind"] == "OPERATOR_REGISTRATION"]
    assert registrations, "the operator registration is not on the answer"
    assert registrations[0]["expires_on"] is None
    assert registrations[0]["valid_on_flight_date"] is None, (
        "a paper with no expiry on record came back as a verdict"
    )
    note = registrations[0]["note"]
    assert note, "the null case is the one that most needs its sentence"
    # It says the DATE is not on record; it does not say the paper lapsed. The
    # word «caducidad» is in the sentence and «caducó» must not be: that is the
    # difference between describing an absence and making an accusation.
    assert "no consta" in note
    assert "caducó" not in note


@pytest.mark.asyncio
async def test_the_pilot_is_matched_across_accents_case_and_double_spaces(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    assert body["pilot"]["available"] is True
    assert body["pilot"]["name_on_the_flight"] == PILOT_AS_TYPED
    assert body["pilot"]["crew_member_id"] == seeded["crew"]
    assert body["pilot"]["crew_member_name"] == PILOT
    assert body["pilot"]["competency_cert"] == "CERT-mine"
    assert body["pilot"]["candidates"] == []


@pytest.mark.asyncio
async def test_two_crew_files_with_the_same_name_attribute_nothing(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """Fails closed, and NAMES the two so the cause can be fixed.

    Picking one would print a stranger's qualification under somebody's flight,
    which is the one failure this block exists to avoid.
    """
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO crew_members (tenant_id, first_name, first_surname) "
                "VALUES (:t, 'Lucia', 'Ortega')"
            ),
            {"t": tenant},
        )

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    assert body["pilot"]["available"] is False
    assert body["pilot"]["crew_member_id"] is None
    assert body["pilot"]["papers"] == []
    assert len(body["pilot"]["candidates"]) == 2
    assert {c["name"] for c in body["pilot"]["candidates"]} == {PILOT, "Lucia Ortega"}


@pytest.mark.asyncio
async def test_a_flight_that_names_nobody_says_so_instead_of_guessing(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine", pilot_name=None)

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    assert body["pilot"]["available"] is False
    assert body["pilot"]["name_on_the_flight"] is None
    assert body["pilot"]["papers"] == []
    assert body["pilot"]["reason"]


@pytest.mark.asyncio
async def test_the_two_serial_numbers_are_compared_and_the_difference_is_said(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """The record's serial against the inventory's — the one discrepancy #244 asks
    for by name, and it is SAID rather than resolved."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    aircraft = body["aircraft"]
    assert aircraft["serial"] == "SN-INVENTORY-mine"
    assert aircraft["serial_in_the_record"] == "SN-FROM-THE-RECORD-mine"
    assert aircraft["serial_matches"] is False
    assert "SN-INVENTORY-mine" in aircraft["discrepancy"]
    assert "SN-FROM-THE-RECORD-mine" in aircraft["discrepancy"]
    # And the aircraft's own paper is attached to the aircraft and to nothing else.
    assert [p["title"] for p in aircraft["papers"]] == ["Certificado de aeronave mine"]


@pytest.mark.asyncio
async def test_a_policy_that_NAMES_the_aircraft_is_one_of_its_papers(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """Issue #302: the aircraft's papers are the ones tied to it by EITHER tie —
    the legacy `documents.equipment_id` and a policy that names it
    (`document_equipment`, 0142). A policy that names only another aircraft of the
    same studio is not this machine's paper."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")
    other = uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Inspire 2 mine', 3440, 'OPERATIONAL')"
            ),
            {"id": other, "t": tenant},
        )
        for title, kit in (
            ("Póliza que nombra el Mini mine", seeded["equipment"]),
            ("Póliza que nombra el Inspire mine", str(other)),
        ):
            doc = uuid.uuid4()
            await conn.execute(
                text(
                    "INSERT INTO documents (id, tenant_id, category, kind, title, expires_on, "
                    "                       storage_key, filename, confirmed) "
                    "VALUES (:id, :t, 'PILOT', 'INSURANCE', :title, :until, :key, 'p.pdf', true)"
                ),
                {
                    "id": doc,
                    "t": tenant,
                    "title": title,
                    "until": VALID_THEN,
                    "key": f"{tenant}/documents/{doc}.pdf",
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO document_equipment (tenant_id, document_id, equipment_id) "
                    "VALUES (:t, :d, :e)"
                ),
                {"t": tenant, "d": doc, "e": kit},
            )

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    titles = [p["title"] for p in body["aircraft"]["papers"]]
    assert sorted(titles) == ["Certificado de aeronave mine", "Póliza que nombra el Mini mine"]


@pytest.mark.asyncio
async def test_a_serial_only_the_inventory_knows_is_not_a_discrepancy(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """`null` and not `false`, the same rule as the expiry: with one of the two
    missing there is nothing to compare, and answering «no coinciden» would invent
    a discrepancy out of a flight that was typed by hand."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE flights SET aircraft_sn = NULL WHERE id = :f"),
            {"f": seeded["flight"]},
        )

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    assert body["aircraft"]["serial_matches"] is None
    assert body["aircraft"]["discrepancy"] is None


@pytest.mark.asyncio
async def test_the_shoot_the_client_and_the_storyboard_travel_with_their_ids(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """Ids AND names, which is what lets a screen link instead of search."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    shoot = body["shoot"]
    assert shoot["available"] is True
    assert shoot["shoot_id"] == seeded["shoot"]
    assert shoot["project_id"] == seeded["project"]
    assert shoot["project_title"] == "Proyecto mine"
    assert shoot["client_id"] == seeded["client"]
    assert shoot["client_name"] == "Cliente mine"
    assert shoot["storyboard"]["available"] is True
    assert shoot["storyboard"]["frames"] == 2
    assert shoot["storyboard"]["frames_for_this_shoot"] == 1
    # The engine ran over the shoot and answered with the catalogue's own codes.
    assert body["permits"]["available"] is True
    assert body["permits"]["requirements"], "the engine computed nothing for a real shoot"


@pytest.mark.asyncio
async def test_a_flight_with_no_shoot_computes_no_procedures_and_says_why(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """A test flight is a real flight. The block does not disappear: it explains."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE flights SET shoot_id = NULL WHERE id = :f"), {"f": seeded["flight"]}
        )

    async with as_(black_box_engine, tenant, user) as client:
        body = await papers_of(client, seeded["flight"])

    assert body["shoot"]["available"] is False
    assert body["shoot"]["shoot_id"] is None
    assert body["shoot"]["storyboard"] is None
    assert body["permits"]["available"] is False
    assert body["permits"]["requirements"] == []
    assert body["permits"]["reason"]
    # And the rest of the sheet is unaffected: the pilot and the aircraft are the
    # flight's own and do not come from a shoot.
    assert body["pilot"]["available"] is True
    assert body["aircraft"]["available"] is True


@pytest.mark.asyncio
async def test_nothing_of_the_other_studio_appears_in_the_answer(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """The RLS sweep, on ABSENCE and over the bytes.

    Two studios with the same shape of data, and the assertion is that no string
    of the second one appears in the first one's answer — a document title, a
    crew name, an aircraft serial, a client, a project. This is the failure that
    does not raise: a join that lost its `tenant_id` answers 200 with somebody
    else's papers on it.
    """
    mine, theirs = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, mine, tag="mine")
    other = await seed(black_box_admin_engine, theirs, tag="theirs")

    async with as_(black_box_engine, mine, user) as client:
        response = await client.get(f"/flights/{seeded['flight']}/papers")
        assert response.status_code == 200, response.text
        raw = response.text
        # And the other studio's flight is not even addressable from here.
        crossed = await client.get(f"/flights/{other['flight']}/papers")

    assert crossed.status_code == 404, crossed.text
    for forbidden in (
        "Competencia A2 theirs",
        "Seguro RC theirs",
        "Registro de operador theirs",
        "Certificado de aeronave theirs",
        "SN-INVENTORY-theirs",
        "SN-FROM-THE-RECORD-theirs",
        "Cliente theirs",
        "Proyecto theirs",
        "Estudio theirs SL",
        "Otra theirs",
        other["crew"],
        other["shoot"],
        other["project"],
        other["client"],
        other["equipment"],
    ):
        assert forbidden not in raw, f"«{forbidden}» crossed a studio"
    # The probe: the answer really is about the first studio, so the absences
    # above are not the absence of an empty body.
    assert "Competencia A2 mine" in raw
    assert "Cliente mine" in raw


@pytest.mark.asyncio
async def test_a_document_of_the_other_studio_is_ABSENT_and_not_refused(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """The narrow half of the sweep above, driven at ONE row.

    The other studio's insurance is filed with the very same title as this
    studio's and tied to a crew file with the very same name, so a query that lost
    its `tenant_id` would attach it to this pilot and the answer would still look
    perfectly well formed. What is asserted is that this flight's pilot carries
    exactly the two papers of their OWN studio.
    """
    mine, theirs = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, mine, tag="mine")
    async with black_box_admin_engine.begin() as conn:
        twin = uuid.uuid4()
        await conn.execute(
            text(
                "INSERT INTO crew_members (id, tenant_id, first_name, first_surname) "
                "VALUES (:id, :t, 'Lucía', 'Ortega')"
            ),
            {"id": twin, "t": theirs},
        )
        await conn.execute(
            text(
                "INSERT INTO documents (tenant_id, category, kind, title, expires_on, "
                "                       crew_member_id, storage_key, filename, confirmed) "
                "VALUES (:t, 'PILOT', 'PILOT_COMPETENCE_A2', 'Competencia A2 mine', :expires, "
                "        :crew, :key, 'twin.pdf', true)"
            ),
            {
                "t": theirs,
                "expires": VALID_THEN,
                "crew": twin,
                "key": f"{theirs}/documents/{uuid.uuid4()}.pdf",
            },
        )

    async with as_(black_box_engine, mine, user) as client:
        body = await papers_of(client, seeded["flight"])

    assert sorted(p["title"] for p in body["pilot"]["papers"]) == [
        "Competencia A2 mine",
        "Seguro RC mine",
    ], "the twin document of the other studio reached this pilot"
    assert body["pilot"]["crew_member_id"] == seeded["crew"]


@pytest.mark.asyncio
async def test_the_application_filters_hold_even_with_RLS_OUT_OF_THE_WAY(
    black_box_admin_engine, black_box_studios
) -> None:
    """The house rule, made to mean something instead of being decoration.

    The two tests above prove the frontier holds — and they would pass with every
    `tenant_id` deleted from every `WHERE` in the module, because PostgreSQL is
    the backstop and it does the refusing. That is the right result and it is not
    the whole guarantee: `CLAUDE.md` records the trap of a connection that
    bypasses RLS (`POSTGRES_USER` does, silently), and this file's whole subject
    is a route that walks seven tables hanging off each other.

    So this one runs the loader over the OWNER connection, which is superuser
    here and therefore not subject to `FORCE ROW LEVEL SECURITY` at all, and
    asserts that the answer is still only this studio's. What it is measuring is
    the application's own filters, one layer above the one the other tests reach.

    It calls `load_flight_papers` and not the route on purpose: the route is
    reached through the app role by design, and building an HTTP client over a
    superuser session would be a fixture that does not resemble anything.
    """
    from aerset_api.routes.flight_papers import load_flight_papers
    from aerset_domain.persistence.database import build_session_factory
    from aerset_domain.persistence.models import Flight

    mine, theirs = black_box_studios["tenants"]
    seeded = await seed(black_box_admin_engine, mine, tag="mine")
    await seed(black_box_admin_engine, theirs, tag="theirs")

    factory = build_session_factory(black_box_admin_engine)
    async with factory() as session:
        # No `set_tenant_context`: this connection answers everything, which is
        # exactly the condition being tested.
        flight = await session.get(Flight, uuid.UUID(seeded["flight"]))
        assert flight is not None, "the owner connection cannot even see the flight"
        papers = await load_flight_papers(session, mine, flight, generated_at=datetime.now(tz=UTC))

    said = repr(papers)
    for forbidden in ("theirs", "SN-INVENTORY-theirs", "Cliente theirs"):
        assert forbidden not in said, (
            f"«{forbidden}» reached the answer with RLS out of the way: a statement "
            "of this module is missing its tenant_id"
        )
    assert "Competencia A2 mine" in said, "the probe read nothing at all"


@pytest.mark.asyncio
async def test_the_answer_is_worded_in_the_language_of_whoever_asks(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """The catalogue's second half, exercised. A sentence added in Spanish and
    forgotten in English answers with its own KEY, which is what this catches."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    async with as_(black_box_engine, tenant, user, locale="es") as client:
        spanish = await papers_of(client, seeded["flight"])
    async with as_(black_box_engine, tenant, user, locale="en") as client:
        english = await papers_of(client, seeded["flight"])

    assert spanish["pilot"]["reason"] != english["pilot"]["reason"]
    assert spanish["as_of"] != english["as_of"]
    for body in (spanish, english):
        for sentence in (body["as_of"], body["pilot"]["reason"], body["aircraft"]["reason"]):
            assert not sentence.startswith("flight_papers."), (
                f"«{sentence}» is a catalogue KEY: that language has no such sentence"
            )


@pytest.mark.asyncio
async def test_no_sentence_of_the_answer_grants_permission(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """#223, over the composed body and in both languages.

    The catalogue's literals are already swept by `test_no_promises.py`; what this
    adds is the INTERPOLATED sentence — a name, a date and a count put into a
    template can compose a shape neither half carried on its own.

    The patterns are READ out of that file and never copied and never imported,
    which is the decision `test_eval_bench_format.py` already took two doors down
    and for the two reasons it writes there: a copy is a second list that parts
    from the first, and an import ties this module to whichever directories a
    given pytest run happens to collect. Both languages, because this route
    answers in both.
    """
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    for locale in ("es", "en"):
        async with as_(black_box_engine, tenant, user, locale=locale) as client:
            response = await client.get(f"/flights/{seeded['flight']}/papers")
        assert response.status_code == 200, response.text
        shapes = forbidden_shapes()
        assert len(shapes) >= 17, (
            f"only {len(shapes)} constructions were read from {NO_PROMISES.name}: a sweep "
            "whose query finds nothing is green for ever"
        )
        for name, pattern, destination in shapes:
            found = re.search(pattern, response.text, re.IGNORECASE)
            assert not found, (
                f"the papers of a flight say «{found.group(0)}» in {locale}: "
                f"«{name}» is forbidden — say «{destination}» instead"
            )


@pytest.mark.asyncio
async def test_the_sheet_carries_the_papers_and_admits_an_uncomputed_context(
    black_box_admin_engine, black_box_engine, black_box_studios
) -> None:
    """The other reader of the same block: the PDF.

    It is driven over the route rather than over `compose_flight_sheet` because
    what is being proved here is the WIRING — that the sheet route resolves the
    papers and the context at all — and the composition itself is pinned without a
    database in `test_flight_sheet_pdf.py`.

    The context section is asserted in its «not computed» state on purpose: the
    row is written by another module and this suite must pass whether or not that
    module's migration has been applied. A sheet that failed to compose because a
    table is not there yet is the failure this guards.
    """
    import io

    from pypdf import PdfReader

    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    seeded = await seed(black_box_admin_engine, tenant, tag="mine")

    async with as_(black_box_engine, tenant, user, role=MemberRole.OWNER) as client:
        response = await client.get(f"/flights/{seeded['flight']}/sheet")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"

    body = re.sub(
        r"\s+",
        " ",
        "".join(page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages),
    )
    assert "PAPELES QUE CONSTABAN ESE DÍA" in body.upper()
    assert "Competencia A2 mine" in body
    assert "CONTEXTO DEL VUELO" in body.upper()
    assert "no está calculado" in body, "the sheet hid the missing context instead of saying it"
    # And the line the whole document exists for is still the first thing it says.
    assert "no es un registro oficial" in body


# ---------------------------------------------------------------------------
# The context row, read as DATA — no database needed for these four
# ---------------------------------------------------------------------------


def test_the_context_payload_is_read_defensively_and_never_raises() -> None:
    """`flight_context.payload` is written by another module, on a schema one
    migration old, and it can be recomputed with a `version` this reader has never
    seen. So every section is read as it comes: one that is not an object is
    skipped, a figure of the wrong type is not printed, and nothing raises. A PDF
    that 500s because a key moved is the failure this shape exists to avoid.

    It also pins the DIVISION OF LABOUR: what a section did not answer is that
    module's own `reason_key`, worded through its own catalogue, and what this one
    composes is the arrangement of figures into a line.
    """
    from aerset_api.routes.flight_papers import CONTEXT_CONTRACT, _context_lines

    context = _context_lines(
        {
            "contract": CONTEXT_CONTRACT,
            "sections": {
                "zones": {
                    "available": True,
                    "reason_key": "flight_context.zones.published_today",
                    "zones": [{"identifier": "ES-CTR-LEXJ"}, {"name": "Dunas"}],
                },
                "notam": {"available": False, "reason_key": "flight_context.notam.unreachable"},
                "protected_areas": {
                    "available": True,
                    "reason_key": None,
                    "areas": [{"name": "LIC Liencres", "authority": "Cantabria"}],
                },
                "height": {
                    "available": True,
                    "limit_m": 120.0,
                    "limit_basis": "CATALOGUE",
                    "height_max_m": 118.5,
                    "flags": {"out_of_limit": False, "near_height_limit": True},
                },
                "weather": {"available": True, "wind_ms": 4.28, "temperature_c": 18},
                "kp": {"available": True, "kp": 3.0, "at": "12:00", "status": "def"},
                # Not an object, and the window/track sections this sheet does not
                # print: both are skipped without a word.
                "terrain": "broken",
                "window": {"available": True},
            },
        },
        uuid.uuid4(),
        computed_at=datetime(2026, 9, 9, 6, 12, tzinfo=UTC),
    )
    assert context is not None
    said = dict(context.lines)
    assert list(said) == ["Zonas ENAIRE", "NOTAM", "Espacios protegidos", "Altura", "Meteo", "Kp"]
    assert "ES-CTR-LEXJ" in said["Zonas ENAIRE"]
    # A section that IS available can still carry a caveat, and both are printed.
    assert said["Zonas ENAIRE"].count(".") >= 2
    # An unavailable one prints its reason and nothing else — never «no hay».
    assert said["NOTAM"] and "NOTAM alcanzaban" not in said["NOTAM"]
    assert "Cantabria" in said["Espacios protegidos"]
    assert "120,0 m" in said["Altura"] and "118,5 m" in said["Altura"]
    assert "cerca del límite de altura" in said["Altura"]
    assert "fuera del límite" not in said["Altura"], "a flag that is false was printed as raised"
    # The Spanish decimal comma, by hand: a PDF has no `Intl` and the API image
    # installs no locale at all, so `@numbers` —the web's— cannot be reached from
    # here and the separator is written by this module (`_spanish`).
    assert "4,3 m/s" in said["Meteo"] and "18 °C" in said["Meteo"]
    assert said["Kp"] == "Kp 3,0 a las 12:00 (def)."
    # The date comes from the COLUMN and is printed in local time.
    assert context.computed_at == "09/09/2026 08:12"


def test_the_sheet_prints_the_wind_with_its_direction_and_the_wind_ALOFT() -> None:
    """The figures #262 added, on the paper that gets shown to somebody.

    Three properties, and each one is a decision this line could get wrong:

    - **The cardinal AND the degrees.** `ONO` alone rounds away up to eleven
      degrees with nothing on the page saying so, and the degrees alone are what
      nobody reads at a glance. Both, always.
    - **The height comes from the PAYLOAD** (`aloft_m`). ERA5 publishes 10 m and
      100 m and has no 80 m level; writing `100` here would be that measured fact
      living in two pieces of copy, and then it gets corrected in one of them.
    - **Still no verdict.** `assess()` is not run over a flight already flown, so
      what comes out is «viento 8,6 m/s del ONO» and never «se podía volar» — the
      shape `test_no_promises.py` polices, and the reason this whole section is
      figures and units.
    """
    from aerset_api.routes.flight_papers import CONTEXT_CONTRACT, _context_lines

    context = _context_lines(
        {
            "contract": CONTEXT_CONTRACT,
            "sections": {
                "weather": {
                    "available": True,
                    "wind_ms": 8.59,
                    "gusts_ms": 16.5,
                    "wind_direction_deg": 286,
                    "temperature_c": 11.3,
                    "precipitation_mm": 1.1,
                    "cloud_cover_pct": 100,
                    "pressure_hpa": 1008.6,
                    "wind_ms_aloft": 13.19,
                    "wind_direction_deg_aloft": 289,
                    "aloft_m": 100,
                }
            },
        },
        uuid.uuid4(),
    )
    assert context is not None
    said = dict(context.lines)["Meteo"]
    assert "viento 8,6 m/s del ONO (286°)" in said
    assert "rachas 16,5 m/s" in said
    assert "a 100 m 13,2 m/s del ONO (289°)" in said
    assert "1009 hPa" in said
    assert "80 m" not in said, "ERA5 has no 80 m level and the sheet must not invent one"


def test_a_context_row_from_BEFORE_the_wind_direction_existed_still_prints() -> None:
    """`flight_context.payload` is STORED, so a flight crossed last month has none
    of #262's fields — and the sheet has to come out anyway.

    What it must not do is fill the hole: a compass at due north and a pressure of
    nothing are two measurements this paper would have invented. The line comes out
    shorter, which is the honest answer, and `_context_lines`'s own contract («a
    figure of the wrong type is not printed, and nothing raises») is what makes it
    possible without a version check.
    """
    from aerset_api.routes.flight_papers import CONTEXT_CONTRACT, _context_lines

    context = _context_lines(
        {
            "contract": CONTEXT_CONTRACT,
            "sections": {"weather": {"available": True, "wind_ms": 4.28, "temperature_c": 18}},
        },
        uuid.uuid4(),
    )
    assert context is not None
    said = dict(context.lines)["Meteo"]
    assert said == "viento 4,3 m/s · 18 °C"


def test_a_payload_of_a_contract_this_sheet_does_not_know_is_refused_whole() -> None:
    """Half a section is worse than «no calculado»: the reader that follows the
    domain's constant instead of its own would silently start claiming to
    understand a document it has never seen."""
    from aerset_api.routes.flight_papers import _context_lines

    assert (
        _context_lines(
            {"contract": "flight_context.v2", "sections": {"kp": {"available": True, "kp": 1}}},
            uuid.uuid4(),
        )
        is None
    )


def test_a_context_row_with_nothing_usable_is_the_same_as_no_row() -> None:
    """Both print «contexto no calculado», and that is deliberate: for whoever
    reads the sheet, a payload whose shape we cannot use and a computation that
    has not run are the same fact — we have nothing to tell them."""
    from aerset_api.routes.flight_papers import CONTEXT_CONTRACT, _context_lines

    assert _context_lines({}, uuid.uuid4()) is None
    assert _context_lines({"contract": CONTEXT_CONTRACT}, uuid.uuid4()) is None
    assert _context_lines({"contract": CONTEXT_CONTRACT, "sections": {}}, uuid.uuid4()) is None
    # A section with neither figures nor a reason says nothing and is not a line.
    assert (
        _context_lines(
            {"contract": CONTEXT_CONTRACT, "sections": {"kp": {"available": False}}},
            uuid.uuid4(),
        )
        is None
    )


def test_a_section_that_answered_NOTHING_says_what_was_asked_and_not_what_there_is() -> None:
    """#223 on the one surface where it is easiest to slip: an empty list.

    «No consta ninguna zona en lo que publica ENAIRE» is what we know; «sin zonas
    UAS» is a claim about the airspace, which is not ours to make. The sweep in
    `test_no_sentence_of_the_answer_grants_permission` reads the served body; this
    reads the composed line, which never travels through that route.
    """
    from aerset_api.routes.flight_papers import CONTEXT_CONTRACT, _context_lines

    context = _context_lines(
        {
            "contract": CONTEXT_CONTRACT,
            "sections": {
                "zones": {"available": True, "zones": []},
                "protected_areas": {"available": True, "areas": []},
            },
        },
        uuid.uuid4(),
    )
    assert context is not None
    said = dict(context.lines)
    for line in said.values():
        assert "no consta" in line.lower()
    assert "sin zonas" not in said["Zonas ENAIRE"].lower()
    assert "sin espacios" not in said["Espacios protegidos"].lower()


def test_a_stamp_that_is_not_there_costs_the_date_and_not_the_section() -> None:
    from aerset_api.routes.flight_papers import CONTEXT_CONTRACT, _context_lines

    context = _context_lines(
        {"contract": CONTEXT_CONTRACT, "sections": {"kp": {"available": True, "kp": 2}}},
        uuid.uuid4(),
    )
    assert context is not None
    assert context.computed_at is None
    assert context.lines[0][0] == "Kp"


def test_a_figure_of_one_agrees_with_its_noun() -> None:
    """«1 espacios protegidos» on a paper somebody shows to an officer takes away
    exactly the seriousness this document is after — `dossier._plural`'s argument,
    on a line that carries a whole verb phrase and not only a noun."""
    from aerset_api.routes.flight_papers import CONTEXT_CONTRACT, _context_lines

    context = _context_lines(
        {
            "contract": CONTEXT_CONTRACT,
            "sections": {
                "zones": {"available": True, "zones": [{"identifier": "ES-CTR"}]},
                "notam": {"available": True, "notams": [{"notam_id": "A1/26"}]},
                "protected_areas": {"available": True, "areas": [{"name": "LIC"}]},
                "terrain": {
                    "available": True,
                    "obstacles": {"available": True, "total": 1, "buffer_m": 500},
                },
            },
        },
        uuid.uuid4(),
    )
    assert context is not None
    said = dict(context.lines)
    assert "1 zona publicada cubre el recorrido" in said["Zonas ENAIRE"]
    assert "1 NOTAM alcanzaba el recorrido" in said["NOTAM"]
    assert "1 espacio protegido bajo el recorrido" in said["Espacios protegidos"]
    assert "1 obstáculo que consta en 500 m alrededor" in said["Terreno y obstáculos"]
