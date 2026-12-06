# SPDX-License-Identifier: AGPL-3.0-or-later
"""An application keeps its advert's context, and its sentences follow the READER.

The two halves issue **#231** left open in writing, measured together because
they are two properties of the same row and the same three actors:

  1. **Migration 0104.** Accepting marks an advert `filled`, and a `filled`
     advert is one only its own studio can read (`job_postings_lectura`), so the
     person who was just accepted lost the date, the region and the requirements
     of the thing they applied to. The advert's PUBLIC facts are now frozen into
     the application when it is sent.
  2. **`credential_sentence` takes a locale.** The sentence describes the
     CANDIDATE's archive and is read by the OFFERER, who is a different person
     with their own account language (0096). It used to exist only in Spanish.

Four things make this file measure THOSE and not something else:

  - **THREE actors from TWO studios**, and the third is deliberately a COLLEAGUE
    of the candidate. A stranger is refused by the tenant frontier, which every
    cross-tenant test already proves; Carla shares Bruno's studio, so the only
    thing that can refuse her is the AUTHOR half of `job_applications_read`'s
    `OR` — and the frozen facts travel with the row, so «who can read the freeze»
    is the same question as «who can read the row».
  - **The whole case, driven**: apply → seen → accept → the advert turns `filled`
    → the candidate can no longer open it → and still reads its facts.
  - **Through the ASGI stack and with the `aerset_app` role**, because half of
    this lives in 0093's and 0104's policies and constraint and a fake session
    executes neither.
  - **A probe that goes RED**: the `CHECK` of 0104 is fired at directly, with the
    owner role, to prove it refuses a snapshot carrying the pin. A constraint
    nobody has seen refuse anything is a comment.

With no database in front it is skipped. It never silently passes.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.job_board import (
    POSTING_FACTS_FORBIDDEN_KEYS,
    POSTING_PUBLIC_FACTS,
    REGIONS,
    DeclaredHours,
)
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

REGION = REGIONS[5]  # Cantabria
A2 = "PILOT:PILOT_COMPETENCE_A2"
INSURANCE = "PILOT:INSURANCE"


@pytest_asyncio.fixture
async def owner():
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
async def app_engine(owner):
    """The application role: `NOSUPERUSER NOBYPASSRLS`, as in production."""
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"rol de la aplicación no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def world(owner):
    """Two studios and three people, and ANA READS ENGLISH.

    Ana is the offerer and her `preferredLanguage` is `en` (migration 0096), which
    is the whole point: she is the one who reads a sentence about somebody else's
    archive. Bruno applies and has chosen nothing, so he is the default language —
    which is also what keeps the Spanish half of this file honest, because it is
    the same answer the product gave before any of this existed.

    Seeded with the owner role: `organization`, `user`, `member` and `session` are
    Better Auth's in production, and what is being measured is what the
    application role can do, so the setup cannot lean on it.
    """
    sfx = uuid.uuid4().hex[:10]
    d = {
        "alpha": f"alpha-{sfx}",
        "beta": f"beta-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "carla": f"carla-{sfx}",
    }
    people = (
        (d["ana"], d["alpha"], "owner", "en"),
        (d["bruno"], d["beta"], "owner", None),
        (d["carla"], d["beta"], "member", None),
    )
    async with owner.begin() as c:
        for tenant, plan in ((d["alpha"], "PRO"), (d["beta"], "FREE")):
            await c.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'
                ),
                {"t": tenant},
            )
            await c.execute(
                text(
                    "INSERT INTO tenant_settings(tenant_id,plan,pil_first_name,"
                    "pil_first_surname,pil_second_surname) "
                    "VALUES (:t,:p,'Nombre','Primero','Segundo')"
                ),
                {"t": tenant, "p": plan},
            )
        for who, tenant, role, locale in people:
            await c.execute(
                text('INSERT INTO "user"(id,name,email,"preferredLanguage") VALUES (:u,:n,:e,:l)'),
                {
                    "u": who,
                    "n": who.split("-")[0].capitalize(),
                    "e": f"{who}@ejemplo.test",
                    "l": locale,
                },
            )
            await c.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:id,:org,:u,:r, now())"
                ),
                {"id": f"m-{who}", "org": tenant, "u": who, "r": role},
            )
            await c.execute(
                text(
                    'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :tk, :u, :org)"
                ),
                {"id": f"s-{who}", "tk": f"tk-{who}", "u": who, "org": tenant},
            )
        # ONE archived paper for Bruno, so the projection has something to
        # describe. The other requested slot stays empty on purpose: the two
        # branches of the sentence — «tiene archivado» and «no aporta» — are both
        # exercised without a second application.
        await c.execute(
            text(
                "INSERT INTO documents(tenant_id,title,filename,category,kind,storage_key,"
                "expires_on,confirmed,ocr_status) "
                "VALUES (:t,'Competencia A2','a2.pdf','PILOT',"
                "'PILOT_COMPETENCE_A2',:k,:d,true,'PENDING')"
            ),
            {"t": d["beta"], "k": f"{d['beta']}/doc/{sfx}.pdf", "d": date(2027, 4, 30)},
        )

    yield d

    async with owner.begin() as c:
        await c.execute(
            text('DELETE FROM "organization" WHERE id = ANY(:ids)'),
            {"ids": [d["alpha"], d["beta"]]},
        )
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [d["ana"], d["bruno"], d["carla"]]},
        )


@pytest.fixture
def client():
    """The real ASGI stack, with no development shortcut.

    `DEV_AUTH_BYPASS` mints ONE owner principal of `dev-tenant` — and, measured in
    `session.ts`, always the default locale. Three identities and two languages
    have to come out of the `session` and `user` tables.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["DEV_AUTH_BYPASS"] = "false"
    os.environ["ENVIRONMENT"] = "local"
    try:
        with TestClient(app) as c:
            yield c
    finally:
        get_settings.cache_clear()


def _as(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer tk-{who}"}


FLIGHT_DATE = str(date.today() + timedelta(days=20))
DESCRIPTION = "Se pide competencia A2 y seguro de RC vigente."


def _posting_body(**overrides) -> dict:
    body = {
        "flight_date": FLIGHT_DATE,
        "work_hours": 6,
        "at_night": False,
        "operation_type": "VLOS",
        "max_height_m": 100,
        "region": REGION,
        "environment": "URBAN",
        "required_slots": [A2, INSURANCE],
        "operated_by": "PRODUCTORA",
        "description": DESCRIPTION,
    }
    body.update(overrides)
    return body


async def _published(client, world) -> str:
    created = client.post("/v1/bolsa/anuncios", headers=_as(world["ana"]), json=_posting_body())
    assert created.status_code == 201, created.text
    posting_id = created.json()["id"]
    published = client.post(
        f"/v1/bolsa/anuncios/{posting_id}/publicacion", headers=_as(world["ana"])
    )
    assert published.status_code == 200, published.text
    return posting_id


async def _applied(client, world, posting_id: str) -> dict:
    client.put(
        "/v1/bolsa/preferencias",
        headers=_as(world["bruno"]),
        json={
            "share_credentials": True,
            "share_declared_hours": True,
            "declared_hours": DeclaredHours.FROM_200.value,
        },
    )
    sent = client.post(
        f"/v1/bolsa/tablon/{posting_id}/postulacion",
        headers=_as(world["bruno"]),
        json={"message": "Puedo ese día."},
    )
    assert sent.status_code == 201, sent.text
    return sent.json()


# ---------------------------------------------------------------------------
# 1 · The whole case: apply → accept → filled → the context survives
# ---------------------------------------------------------------------------


async def test_the_advert_facts_are_frozen_the_moment_somebody_applies(client, world):
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)
    facts = sent["posting_facts"]
    assert facts is not None, "applying froze nothing"
    assert facts["flight_date"] == FLIGHT_DATE
    assert facts["region"] == REGION
    assert facts["work_hours"] == 6
    # The route normalises the order at publication time, so what is asserted
    # is the SET: this measures that the requirements travelled, not how the
    # `text[]` came back sorted.
    assert sorted(facts["required_slots"]) == sorted([A2, INSURANCE])
    assert facts["description"] == DESCRIPTION


async def test_the_freeze_carries_the_boards_fields_and_NOT_ONE_MORE(client, world):
    """«Exactamente lo que el tablón enseña» as a property of the row.

    The keys are checked as a SET rather than by looking for the forbidden ones:
    a subset test would pass just as happily on a snapshot that grew a field
    nobody decided on, which is the direction that costs something.
    """
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)
    assert set(sent["posting_facts"]) == set(POSTING_PUBLIC_FACTS)
    for forbidden in POSTING_FACTS_FORBIDDEN_KEYS:
        assert forbidden not in sent["posting_facts"]


async def test_after_accepting_the_advert_404s_to_the_candidate_and_the_facts_do_not(client, world):
    """THE GORDA of F2, and the half 0104 closes.

    Accepting marks the advert `filled`. A `filled` advert is readable only by the
    studio that owns it, so `/tablon/{id}` starts answering 404 **to the person
    who was just accepted** — that is not a regression, it is 0093's frontier
    working, and it is why the context has to travel with the application instead.
    """
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)

    seen = client.post(f"/v1/bolsa/postulaciones/{sent['id']}/vista", headers=_as(world["ana"]))
    assert seen.status_code == 200, seen.text
    accepted = client.post(
        f"/v1/bolsa/postulaciones/{sent['id']}/aceptacion",
        headers=_as(world["ana"]),
        json={"place_name": "Muelle de Raos", "start_time": "09:00", "end_time": "13:00"},
    )
    assert accepted.status_code == 200, accepted.text

    # The advert itself: gone for the candidate, still there for its studio.
    assert (
        client.get(f"/v1/bolsa/tablon/{posting_id}", headers=_as(world["bruno"])).status_code == 404
    )
    assert (
        client.get(f"/v1/bolsa/tablon/{posting_id}", headers=_as(world["ana"])).status_code == 200
    )

    mine = client.get("/v1/bolsa/postulaciones", headers=_as(world["bruno"])).json()
    row = next(a for a in mine if a["id"] == sent["id"])
    assert row["state"] == "accepted"
    assert row["posting_facts"]["flight_date"] == FLIGHT_DATE
    assert row["posting_facts"]["region"] == REGION
    assert sorted(row["posting_facts"]["required_slots"]) == sorted([A2, INSURANCE])
    # And the reveal is still the reveal: the freeze does not carry any of it.
    assert row["revealed"]["place_name"] == "Muelle de Raos"
    for forbidden in POSTING_FACTS_FORBIDDEN_KEYS:
        assert forbidden not in row["posting_facts"]


async def test_the_colleague_of_the_candidate_reads_neither_the_row_nor_its_freeze(client, world):
    """The `OR`'s author half, which is the only thing that can refuse Carla.

    She is inside the candidate's tenant, so the tenant frontier lets her through;
    what stops her is `created_by = app_current_user()`. The frozen facts are a
    COLUMN of that row, so they inherit exactly that answer and need no policy of
    their own — which is the reason 0104 adds none.
    """
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)
    hers = client.get("/v1/bolsa/postulaciones", headers=_as(world["carla"])).json()
    assert [a["id"] for a in hers] == []
    assert sent["id"] not in [a["id"] for a in hers]


async def test_a_row_written_before_0104_keeps_saying_the_advert_is_gone(client, world, owner):
    """Rule 0066: what is stored is not reclassified, and `null` is the fact.

    Written straight to the column with the owner role, because there is no route
    that can produce this state any more — which is the point: it is what every
    row looked like before the migration, and the screen answers it exactly as it
    answered then.
    """
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)
    async with owner.begin() as c:
        await c.execute(text("SET LOCAL app.platform = 'on'"))
        await c.execute(
            text("UPDATE job_applications SET posting_facts = NULL WHERE id = :id"),
            {"id": sent["id"]},
        )
    mine = client.get("/v1/bolsa/postulaciones", headers=_as(world["bruno"])).json()
    row = next(a for a in mine if a["id"] == sent["id"])
    assert row["posting_facts"] is None


# ---------------------------------------------------------------------------
# 2 · The CHECK of 0104, fired directly. A probe that can go red.
# ---------------------------------------------------------------------------


async def test_the_check_refuses_a_snapshot_that_carries_the_pin(client, world, owner):
    """«Ni un campo más» as a property of ROWS and not of intentions.

    Fired with the OWNER role and against the constraint by name, because what is
    being measured is the database's refusal and not a route's care: a route is
    exactly where a `**row` gets written one tired afternoon.
    """
    import sqlalchemy.exc

    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)
    for forbidden in POSTING_FACTS_FORBIDDEN_KEYS:
        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            async with owner.begin() as c:
                await c.execute(text("SET LOCAL app.platform = 'on'"))
                await c.execute(
                    text(
                        "UPDATE job_applications SET posting_facts = CAST(:f AS jsonb) "
                        "WHERE id = :id"
                    ),
                    {"id": sent["id"], "f": json.dumps({"region": REGION, forbidden: "x"})},
                )
        assert "ck_job_applications_posting_facts_are_public" in str(caught.value)


# ---------------------------------------------------------------------------
# 3 · The sentence follows the READER, not the row
# ---------------------------------------------------------------------------


def _sentences(application: dict) -> dict[str, str]:
    return {c["slot"]: c["sentence"] for c in application["profile"]["credentials"]}


async def test_the_offerer_reads_the_projection_in_HER_language(client, world):
    """The gap #231 wrote down: «un ofertante inglés lee en castellano».

    Ana has chosen English and Bruno has chosen nothing. The same row is served to
    the two of them and comes out in two languages, which is only possible because
    the sentence is composed when SERVING out of the frozen facts rather than read
    back as a stored string.
    """
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)

    theirs = client.get(
        f"/v1/bolsa/anuncios/{posting_id}/postulaciones", headers=_as(world["ana"])
    ).json()
    hers = _sentences(next(a for a in theirs if a["id"] == sent["id"]))
    assert hers[A2] == (
        "Has a document on file in the A2 competence slot which states it expires "
        "on 30/04/2027, date confirmed by its holder"
    )
    assert hers[INSURANCE] == "Provides no document on file in the public liability insurance slot"

    mine = client.get("/v1/bolsa/postulaciones", headers=_as(world["bruno"])).json()
    his = _sentences(next(a for a in mine if a["id"] == sent["id"]))
    assert his[A2] == (
        "Tiene archivado un documento en la ranura Competencia A2 que declara "
        "caducar el 30/04/2027, fecha confirmada por su titular"
    )
    assert his[INSURANCE] == (
        "No aporta ningún documento archivado en la ranura Seguro de responsabilidad civil"
    )


async def test_what_is_FROZEN_is_the_facts_and_the_row_stays_in_the_default_language(
    client, world, owner
):
    """The row is the record, and the record has one language.

    Read straight out of the column, with the owner role and the switch on, which
    is the only place the distinction is visible: the API never serves this string
    back — it writes it again for whoever is reading. Keeping the stored one in
    the default language is what makes «lo guardado no se reclasifica» checkable
    and what leaves the Spanish this feature always stored byte for byte where it
    was.
    """
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)
    async with owner.begin() as c:
        await c.execute(text("SET LOCAL app.platform = 'on'"))
        stored = (
            await c.execute(
                text("SELECT profile FROM job_applications WHERE id = :id"),
                {"id": sent["id"]},
            )
        ).scalar_one()
    frozen = {c["slot"]: c for c in stored["credentials"]}
    assert frozen[A2]["sentence"].startswith("Tiene archivado un documento")
    # The FACTS, which are what the sentence gets written again from.
    assert frozen[A2]["expires_on"] == "2027-04-30"
    assert frozen[A2]["provenance"] == "confirmada_por_su_titular"
    assert frozen[INSURANCE]["present"] is False


async def test_changing_a_document_after_applying_does_not_change_what_was_sent(
    client, world, owner
):
    """Recomposing the WORDS must not become re-reading the FACTS.

    The obvious wrong way to make a sentence bilingual is to look the document up
    again when serving. That would quietly undo the freeze — the offerer would
    start seeing today's archive instead of the one that was sent — so the
    property is measured by moving the document underneath and demanding the same
    date come back.
    """
    posting_id = await _published(client, world)
    sent = await _applied(client, world, posting_id)
    async with owner.begin() as c:
        await c.execute(text("SET LOCAL app.platform = 'on'"))
        await c.execute(
            text(
                "UPDATE documents SET expires_on = '2099-01-01', confirmed = false "
                "WHERE tenant_id = :t"
            ),
            {"t": world["beta"]},
        )
    theirs = client.get(
        f"/v1/bolsa/anuncios/{posting_id}/postulaciones", headers=_as(world["ana"])
    ).json()
    hers = _sentences(next(a for a in theirs if a["id"] == sent["id"]))
    assert "30/04/2027" in hers[A2]
    assert "2099" not in hers[A2]
    assert "date confirmed by its holder" in hers[A2]


async def test_the_applying_preview_is_written_in_the_CANDIDATES_language(client, world):
    """The other reader of the same sentence, and the other locale.

    The preview is what goes under the consent button, so it is the candidate's
    language; the frozen row is not. Two callers, two answers, which is why
    `_build_projection` takes the locale instead of reading the principal.
    """
    posting_id = await _published(client, world)
    client.put(
        "/v1/bolsa/preferencias",
        headers=_as(world["bruno"]),
        json={"share_credentials": True, "share_declared_hours": False, "declared_hours": None},
    )
    his = client.get(
        f"/v1/bolsa/tablon/{posting_id}/proyeccion", headers=_as(world["bruno"])
    ).json()
    assert any("Tiene archivado" in c["sentence"] for c in his["credentials"])
