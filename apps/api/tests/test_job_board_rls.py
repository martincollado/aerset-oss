# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job board's frontier, measured against the real database (issue #231, F1).

Four things make this file measure THIS and not something else, and without any
of the four it would be measuring something else:

  1. **THREE actors from TWO tenants**, and the third one is deliberately a
     COLLEAGUE of the candidate rather than a stranger. A stranger is refused by
     the tenant frontier, which every cross-tenant test in this repository
     already proves; Carla shares Bruno's studio, so what refuses her is the
     other half of the `OR` — the author. That is the pair the dossier says must
     never be copied from 0076, and it is the only shape in which the difference
     shows.
  2. **Through the ASGI stack and with the `aerset_app` role.** Half of this
     lives in 0093's policies and a fake session does not execute them. The owner
     role is no good either: in local it is a superuser and skips RLS entirely.
  3. **Two probes that can go RED**, because a probe that cannot is not a
     measurement. One clones the definer under an ordinary owner and takes its
     switch away; the other clones the `OR` policy — read from `pg_policies`,
     never transcribed — next to a relaxed copy of itself.
  4. **The real `app_delete_account`**, not a hand-written `UPDATE` that looks
     like it: owner decision 5 is a change inside the most expensive function in
     this repository, and what has to be true is that IT closes the postings.

With no database in front it is skipped. It never silently passes.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.job_board import REGIONS, DeclaredHours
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

#: A region from the vocabulary, so the `CHECK` is exercised for real.
REGION = REGIONS[5]  # Cantabria
OTHER_REGION = REGIONS[0]  # Andalucía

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
    """Two studios and three people.

    - `alpha` is the OFFERER and is on PRO, because publishing is a plan gate.
    - `beta` is on GRATIS and holds TWO people: Bruno, who applies, and Carla,
      who has nothing to do with any of it. Carla is what makes the `OR`
      measurable — she is inside the candidate's tenant, so only the author half
      can refuse her.
    - `diego` is a MEMBER of `alpha` with no studio of his own: he is the only
      shape in which the closing of decision 5 is OBSERVABLE, because a posting
      whose organisation is deleted goes with it by cascade.

    Seeded with the owner role: `organization`, `user`, `member` and `session`
    are written by Better Auth in production, and what is going to be measured is
    what the application role can do, so the setup cannot depend on it.
    """
    sfx = uuid.uuid4().hex[:10]
    d = {
        "alpha": f"alpha-{sfx}",
        "beta": f"beta-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "carla": f"carla-{sfx}",
        "diego": f"diego-{sfx}",
    }
    people = (
        (d["ana"], d["alpha"], "owner"),
        (d["bruno"], d["beta"], "owner"),
        (d["carla"], d["beta"], "member"),
        (d["diego"], d["alpha"], "member"),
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
        for who, tenant, role in people:
            await c.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {"u": who, "n": who.split("-")[0].capitalize(), "e": f"{who}@ejemplo.test"},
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

    yield d

    async with owner.begin() as c:
        # The posting ids FIRST, because the `DELETE` below cascades them away and
        # afterwards there is nothing left to recognise their bells by. See the note
        # under this fixture for what these bells are and why they outlive the row.
        await c.execute(text("SELECT set_config('app.platform', 'on', true)"))
        postings = [
            str(row[0])
            for row in (
                await c.execute(
                    text("SELECT id FROM job_postings WHERE tenant_id = ANY(:ids)"),
                    {"ids": [d["alpha"], d["beta"]]},
                )
            ).all()
        ]
        await c.execute(
            text('DELETE FROM "organization" WHERE id = ANY(:ids)'),
            {"ids": [d["alpha"], d["beta"]]},
        )
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [d["ana"], d["bruno"], d["carla"], d["diego"]]},
        )
        if postings:
            # **A bell for a posting of THIS suite, named by id.** Not by `kind` and
            # not by a prefix: `JOB_ALERT` is the product's word and there is one
            # standing alert in a local database (`u-bolsa-b`, Cantabria) that belongs
            # to nobody here, so `DELETE … WHERE kind = 'JOB_ALERT'` would take that
            # person's panel with it — the `test_tests_own_their_rows.py` rule exactly.
            #
            # Why it is needed at all: `user_notifications.dedupe_key` is `job:<id>`
            # and there is NO foreign key to `job_postings` — a bell is a person's and
            # a posting is a studio's, so the bell survives the posting by design and
            # nothing in the product retires it. With the worker container up (its
            # sweep runs on its own clock) this suite had left **1.549 bells naming a
            # posting that no longer exists** against 2 honest ones, measured on
            # 2026-09-12. The general case is deferred to §7 of the deletion dossier;
            # what is fixed here is this suite paying for its own.
            await c.execute(
                text(
                    "DELETE FROM user_notifications "
                    " WHERE dedupe_key = ANY(:keys) AND kind = 'JOB_ALERT'"
                ),
                {"keys": [f"job:{pid}" for pid in postings]},
            )


@pytest.fixture
def client():
    """The real ASGI stack. No development shortcut, which is what gives it meaning.

    `DEV_AUTH_BYPASS` would mint an OWNER principal of `dev-tenant` for everybody,
    that is exactly ONE person; here three are needed, so the identity has to come
    out of the `session` table.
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


def _posting_body(**overrides) -> dict:
    body = {
        "flight_date": str(date.today() + timedelta(days=20)),
        "work_hours": 6,
        "at_night": False,
        "operation_type": "VLOS",
        "max_height_m": 100,
        "region": REGION,
        "environment": "URBAN",
        "required_slots": [A2, INSURANCE],
        "operated_by": "PRODUCTORA",
        "description": "Se pide competencia A2 y seguro de RC vigente.",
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


async def _applied(client, world, posting_id: str) -> str:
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
    return sent.json()["id"]


# --- The plan gate ------------------------------------------------------------


async def test_a_free_plan_cannot_publish_and_the_402_says_that_applying_is_free(client, world):
    """The 402 of a shut door has to name what is open next to it.

    `check_feature`'s generic sentence would print an internal column name and
    leave out the half that matters — see `tenancy.enforce_job_posting`.
    """
    refused = client.post("/v1/bolsa/anuncios", headers=_as(world["bruno"]), json=_posting_body())
    assert refused.status_code == 402
    body = refused.json()
    assert "gratis" in body["detail"].lower()
    assert "postulart" in body["detail"].lower()
    assert body["upgradable"] is True


async def test_a_paid_plan_publishes(client, world):
    assert await _published(client, world)


# --- The snapshot is born without the pin and without the schedule ------------


async def test_what_is_published_carries_no_pin_and_no_exact_window(client, world):
    """Owner decisions 1 and 2, checked as an ABSENCE of fields.

    Not «the value is empty»: the columns do not exist, so there is nothing for a
    route to forget to hide. Asserting on the keys is what would fail the day
    somebody adds a `lat` «just for the offerer».
    """
    posting_id = await _published(client, world)
    served = client.get(f"/v1/bolsa/tablon/{posting_id}", headers=_as(world["bruno"])).json()
    for forbidden in ("lat", "lon", "place_name", "start_time", "end_time", "notes"):
        assert forbidden not in served, f"{forbidden} travels in the posting"
    assert served["region"] == REGION
    assert served["work_hours"] == 6


async def test_a_draft_is_not_on_the_board(client, world):
    created = client.post(
        "/v1/bolsa/anuncios", headers=_as(world["ana"]), json=_posting_body()
    ).json()
    board = client.get("/v1/bolsa/tablon", headers=_as(world["bruno"])).json()
    assert created["id"] not in [p["id"] for p in board]


async def test_the_board_reaches_a_candidate_of_another_tenant(client, world):
    posting_id = await _published(client, world)
    board = client.get(
        "/v1/bolsa/tablon", headers=_as(world["bruno"]), params={"region": REGION}
    ).json()
    assert posting_id in [p["id"] for p in board]
    elsewhere = client.get(
        "/v1/bolsa/tablon", headers=_as(world["bruno"]), params={"region": OTHER_REGION}
    ).json()
    assert posting_id not in [p["id"] for p in elsewhere]


async def test_the_board_filters_by_operation_type_before_the_limit(client, world):
    """The second filter of the board, and it belongs in the QUERY.

    Filtering afterwards would ask for the page's fifty rows, show the ones that
    match and hide the rest with nothing saying so — a filter after a limit is a
    filter that lies about what there is.

    An unknown value is a 422 that names it and never an empty board: «no hay
    ofertas de ese tipo» and «me has escrito un tipo que no existe» are two
    different answers and only one of them is about the board.
    """
    vlos = await _published(client, world)
    created = client.post(
        "/v1/bolsa/anuncios", headers=_as(world["ana"]), json=_posting_body(operation_type="BVLOS")
    ).json()
    bvlos = created["id"]
    client.post(f"/v1/bolsa/anuncios/{bvlos}/publicacion", headers=_as(world["ana"]))

    only_vlos = client.get(
        "/v1/bolsa/tablon", headers=_as(world["bruno"]), params={"operation_type": "VLOS"}
    ).json()
    assert vlos in [p["id"] for p in only_vlos]
    assert bvlos not in [p["id"] for p in only_vlos]

    # An empty string is what a `<select>` with nothing chosen posts, and it has
    # to mean «no narrowing» rather than «a type called ''».
    everything = client.get(
        "/v1/bolsa/tablon", headers=_as(world["bruno"]), params={"operation_type": ""}
    ).json()
    assert {vlos, bvlos} <= {p["id"] for p in everything}

    refused = client.get(
        "/v1/bolsa/tablon", headers=_as(world["bruno"]), params={"operation_type": "TELEPATIA"}
    )
    assert refused.status_code == 422
    assert "TELEPATIA" in refused.json()["detail"]


# --- Correcting a draft -------------------------------------------------------


async def test_a_draft_can_be_corrected_and_a_published_one_cannot(client, world):
    """The route migration 0093 already had a policy for, and #211's lesson.

    Without it a draft with a wrong date was a dead end: creating one is a screen
    with decisions and the only way out was closing it and starting again. What
    stays shut is editing a PUBLISHED one, because whoever applied did so against
    what it said.
    """
    created = client.post(
        "/v1/bolsa/anuncios", headers=_as(world["ana"]), json=_posting_body()
    ).json()
    posting_id = created["id"]

    fixed = client.patch(
        f"/v1/bolsa/anuncios/{posting_id}",
        headers=_as(world["ana"]),
        json=_posting_body(work_hours=9, description="Corregido: son nueve horas."),
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["work_hours"] == 9
    assert fixed.json()["status"] == "draft"

    client.post(f"/v1/bolsa/anuncios/{posting_id}/publicacion", headers=_as(world["ana"]))
    late = client.patch(
        f"/v1/bolsa/anuncios/{posting_id}",
        headers=_as(world["ana"]),
        json=_posting_body(work_hours=2),
    )
    assert late.status_code == 409
    # The refusal is the domain's own sentence, so the screen that says it before
    # and the server that says it after cannot drift apart.
    assert "no se edita" in late.json()["detail"]
    still = client.get(f"/v1/bolsa/tablon/{posting_id}", headers=_as(world["bruno"])).json()
    assert still["work_hours"] == 9


async def test_a_draft_that_is_not_yours_is_a_404_and_the_plan_door_comes_first(client, world):
    """The two doors of the correction, and their ORDER.

    404 and not 403 for a posting that is not this studio's: telling «no existe»
    from «no es tuyo» apart is an oracle for enumerating other studios' drafts,
    which is the criterion of #60 and #156.

    And the PLAN is asked first, so a Gratis collects the 402 whether or not the
    posting exists — which is the honest order, because that answer does not
    depend on the posting at all and therefore leaks nothing about it.
    """
    created = client.post(
        "/v1/bolsa/anuncios", headers=_as(world["ana"]), json=_posting_body()
    ).json()
    from_free = client.patch(
        f"/v1/bolsa/anuncios/{created['id']}",
        headers=_as(world["bruno"]),
        json=_posting_body(work_hours=1),
    )
    assert from_free.status_code == 402

    invented = client.patch(
        f"/v1/bolsa/anuncios/{uuid.uuid4()}",
        headers=_as(world["ana"]),
        json=_posting_body(work_hours=1),
    )
    assert invented.status_code == 404


async def test_with_no_author_context_the_board_is_empty(app_engine, client, world):
    """The session requirement lives in the POLICY, not in the route.

    So a route of this board that forgets `set_user_context` sees zero postings
    with no error at all. Measured with the tenant set and the author missing,
    which is exactly the state the tenancy middleware leaves behind.
    """
    posting_id = await _published(client, world)
    async with app_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": world["beta"]}
        )
        await conn.execute(text("SELECT set_config('app.user_id', '', false)"))
        blind = (
            await conn.execute(
                text("SELECT count(*) FROM job_postings WHERE id = :id"), {"id": posting_id}
            )
        ).scalar_one()
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, false)"), {"u": world["bruno"]}
        )
        seeing = (
            await conn.execute(
                text("SELECT count(*) FROM job_postings WHERE id = :id"), {"id": posting_id}
            )
        ).scalar_one()
    assert blind == 0
    assert seeing == 1


# --- The projection -----------------------------------------------------------


async def test_the_projection_carries_states_and_never_the_papers(client, world, owner):
    """States, expiry dates and provenance. Never a PDF, a key or a number."""
    async with owner.begin() as c:
        await c.execute(
            text("""
            INSERT INTO documents
                (tenant_id, category, kind, title, storage_key, filename,
                 expires_on, confirmed, ocr_status, doc_number)
            VALUES (:t,'PILOT','PILOT_COMPETENCE_A2','A2','k/1.pdf','a2.pdf',
                    :expiry, true, 'DONE', 'NUM-123')
            """),
            {"t": world["beta"], "expiry": date.today() + timedelta(days=400)},
        )

    posting_id = await _published(client, world)
    client.put(
        "/v1/bolsa/preferencias",
        headers=_as(world["bruno"]),
        json={
            "share_credentials": True,
            "share_declared_hours": True,
            "declared_hours": DeclaredHours.FROM_200.value,
        },
    )
    projection = client.get(
        f"/v1/bolsa/tablon/{posting_id}/proyeccion", headers=_as(world["bruno"])
    ).json()

    slots = {c["slot"]: c for c in projection["credentials"]}
    assert slots[A2]["present"] is True
    assert slots[A2]["provenance"] == "confirmada_por_su_titular"
    assert slots[INSURANCE]["present"] is False
    # The sentence describes an archive and never judges it (rule #223).
    assert "archivado" in slots[A2]["sentence"]
    for banned in ("cumple", "en regla", "acreditado"):
        assert banned not in slots[A2]["sentence"].lower()
    # Declared, and it says so beside the number and not in a footnote.
    assert "declaradas" in projection["declared_hours"]
    assert "no verificadas" in projection["declared_hours"]

    body = projection["consent_text"] + str(projection)
    for leak in ("k/1.pdf", "NUM-123", "storage_key"):
        assert leak not in body


async def test_the_projection_is_opt_in_and_born_switched_off(client, world):
    posting_id = await _published(client, world)
    projection = client.get(
        f"/v1/bolsa/tablon/{posting_id}/proyeccion", headers=_as(world["carla"])
    ).json()
    assert projection["credentials"] == []
    assert projection["declared_hours"] is None


async def test_sharing_hours_without_declaring_a_band_is_refused(client, world):
    refused = client.put(
        "/v1/bolsa/preferencias",
        headers=_as(world["bruno"]),
        json={"share_credentials": False, "share_declared_hours": True, "declared_hours": None},
    )
    assert refused.status_code == 422


async def test_applying_freezes_the_projection_and_stores_the_consent(client, world, owner):
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)

    async with owner.begin() as c:
        row = (
            (
                await c.execute(
                    text("SELECT profile, consent_text FROM job_applications WHERE id = :id"),
                    {"id": application_id},
                )
            )
            .mappings()
            .one()
        )
    assert row["consent_text"], "the consent is stored with the row, byte for byte"
    assert row["profile"]["declared_hours"], "the snapshot travels frozen on the row"

    # Switching the preference off afterwards does NOT empty what was sent: the
    # application carries a snapshot, and that is the whole of dossier §2.5.
    client.put(
        "/v1/bolsa/preferencias",
        headers=_as(world["bruno"]),
        json={"share_credentials": False, "share_declared_hours": False, "declared_hours": None},
    )
    async with owner.begin() as c:
        after = (
            await c.execute(
                text("SELECT profile FROM job_applications WHERE id = :id"),
                {"id": application_id},
            )
        ).scalar_one()
    assert after["declared_hours"]


async def test_applying_twice_is_a_409_and_not_a_500(client, world):
    posting_id = await _published(client, world)
    await _applied(client, world, posting_id)
    again = client.post(
        f"/v1/bolsa/tablon/{posting_id}/postulacion", headers=_as(world["bruno"]), json={}
    )
    assert again.status_code == 409


# --- The `OR`, proven from the three sides ------------------------------------


async def test_the_two_sides_see_the_application_and_the_colleague_does_not(client, world):
    """The heart of it. Carla is in the CANDIDATE's tenant, so the tenant half of
    the `OR` cannot be what refuses her — only the author half can."""
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)

    offerer = client.get(
        f"/v1/bolsa/anuncios/{posting_id}/postulaciones", headers=_as(world["ana"])
    ).json()
    assert [a["id"] for a in offerer] == [application_id]

    candidate = client.get("/v1/bolsa/postulaciones", headers=_as(world["bruno"])).json()
    assert [a["id"] for a in candidate] == [application_id]

    colleague = client.get("/v1/bolsa/postulaciones", headers=_as(world["carla"])).json()
    assert colleague == []
    not_hers = client.get(
        f"/v1/bolsa/anuncios/{posting_id}/postulaciones", headers=_as(world["carla"])
    ).json()
    assert not_hers == []


async def test_the_colleague_sees_zero_rows_in_the_TABLE_and_not_only_in_the_route(
    app_engine, client, world
):
    """The frontier is in the DATABASE, so it is measured without the route.

    A `WHERE` in a query is what the next refactor drops; this is what survives
    it. And the third read is the trap the header of 0093 exists for: this
    `tenant_id` is the POSTING's, so «mis candidaturas» filtered by the caller's
    tenant answers zero for the candidate too.
    """
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)

    async def rows_for(user_id: str, tenant_id: str) -> int:
        async with app_engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, false)"), {"t": tenant_id}
            )
            await conn.execute(text("SELECT set_config('app.user_id', :u, false)"), {"u": user_id})
            return (
                await conn.execute(
                    text("SELECT count(*) FROM job_applications WHERE id = :id"),
                    {"id": application_id},
                )
            ).scalar_one()

    assert await rows_for(world["ana"], world["alpha"]) == 1
    assert await rows_for(world["bruno"], world["beta"]) == 1
    assert await rows_for(world["carla"], world["beta"]) == 0

    # And the habitual filter, which is the silent one.
    async with app_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": world["beta"]}
        )
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, false)"), {"u": world["bruno"]}
        )
        by_habit = (
            await conn.execute(
                text("SELECT count(*) FROM job_applications WHERE tenant_id = :t"),
                {"t": world["beta"]},
            )
        ).scalar_one()
    assert by_habit == 0, "the `tenant_id` of this table is the one of the JOB POST"
    assert posting_id


async def test_a_candidate_cannot_write_the_offerers_events(client, world):
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)
    refused = client.post(
        f"/v1/bolsa/postulaciones/{application_id}/rechazo", headers=_as(world["bruno"])
    )
    assert refused.status_code == 403
    withdrawn_by_the_offerer = client.post(
        f"/v1/bolsa/postulaciones/{application_id}/retirada", headers=_as(world["ana"])
    )
    assert withdrawn_by_the_offerer.status_code == 403


async def test_the_policy_itself_refuses_the_pairing_without_any_route(app_engine, client, world):
    """The courtesy 403 above is not what protects this: the `WITH CHECK` is.

    Measured by writing straight to the table with the application role, which is
    the only way to prove the guard is not the route's.
    """
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)
    async with app_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": world["beta"]}
        )
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, false)"), {"u": world["bruno"]}
        )
        with pytest.raises(Exception) as refused:
            await conn.execute(
                text(
                    "INSERT INTO job_application_events(application_id, tenant_id, kind, actor) "
                    "VALUES (:a, :t, 'rejected', :u)"
                ),
                {"a": application_id, "t": world["alpha"], "u": world["bruno"]},
            )
    assert "row-level security" in str(refused.value).lower()


# --- Accepting, revealing, withdrawing ----------------------------------------


REVEAL = {
    "lat": 43.4623,
    "lon": -3.8099,
    "place_name": "Azotea del edificio",
    "access_notes": "Llaves en portería",
    "start_time": "09:30",
    "end_time": "13:00",
    "contact_phone": "600000000",
}


async def test_the_reveal_arrives_only_after_accepting_and_only_to_that_candidate(client, world):
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)

    before = client.get("/v1/bolsa/postulaciones", headers=_as(world["bruno"])).json()[0]
    assert before["revealed"] == {}
    assert before["state"] == "sent"

    accepted = client.post(
        f"/v1/bolsa/postulaciones/{application_id}/aceptacion",
        headers=_as(world["ana"]),
        json=REVEAL,
    )
    assert accepted.status_code == 200, accepted.text

    after = client.get("/v1/bolsa/postulaciones", headers=_as(world["bruno"])).json()[0]
    assert after["state"] == "accepted"
    assert after["revealed"]["lat"] == REVEAL["lat"]
    assert after["revealed"]["start_time"] == "09:30"
    # The candidate's e-mail is folded in by the DEFINER, not projected by a
    # route: there is no projection a refactor can forget.
    assert after["revealed"]["candidate_email"] == f"{world['bruno']}@ejemplo.test"

    # And nobody else. Carla is in the same studio as Bruno.
    assert client.get("/v1/bolsa/postulaciones", headers=_as(world["carla"])).json() == []


async def test_accepting_marks_the_posting_as_filled_and_refuses_a_second_time(client, world):
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)
    client.post(
        f"/v1/bolsa/postulaciones/{application_id}/aceptacion",
        headers=_as(world["ana"]),
        json=REVEAL,
    )
    posting = client.get("/v1/bolsa/anuncios", headers=_as(world["ana"])).json()
    assert next(p for p in posting if p["id"] == posting_id)["status"] == "filled"

    again = client.post(
        f"/v1/bolsa/postulaciones/{application_id}/aceptacion",
        headers=_as(world["ana"]),
        json=REVEAL,
    )
    assert again.status_code == 409


async def test_whoever_withdraws_drops_out_of_the_offerers_live_list(client, world):
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)

    withdrawn = client.post(
        f"/v1/bolsa/postulaciones/{application_id}/retirada", headers=_as(world["bruno"])
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["state"] == "withdrawn"

    live = client.get(
        f"/v1/bolsa/anuncios/{posting_id}/postulaciones", headers=_as(world["ana"])
    ).json()
    assert live == []

    # It has not vanished: the thirty-day deadline exists so the offerer can find
    # out WHY somebody is no longer there.
    everything = client.get(
        f"/v1/bolsa/anuncios/{posting_id}/postulaciones",
        headers=_as(world["ana"]),
        params={"withdrawn": "true"},
    ).json()
    assert [a["state"] for a in everything] == ["withdrawn"]

    refused = client.post(
        f"/v1/bolsa/postulaciones/{application_id}/aceptacion",
        headers=_as(world["ana"]),
        json=REVEAL,
    )
    assert refused.status_code == 409


async def test_withdrawing_is_possible_from_accepted(client, world):
    """A pilot who can no longer go has to be able to say so."""
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)
    client.post(
        f"/v1/bolsa/postulaciones/{application_id}/aceptacion",
        headers=_as(world["ana"]),
        json=REVEAL,
    )
    withdrawn = client.post(
        f"/v1/bolsa/postulaciones/{application_id}/retirada", headers=_as(world["bruno"])
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["state"] == "withdrawn"


# --- Owner decision 5: the real `app_delete_account` ---------------------------


async def test_deleting_the_authors_account_closes_the_posting_and_empties_the_author(
    client, world, owner
):
    """SET NULL **and** CLOSE, in the same transaction.

    Diego publishes inside Alpha, which survives him because Ana is in it. That
    is the only shape in which the closing is observable: a posting whose
    organisation is deleted goes with it by cascade, so a solo studio would prove
    nothing.
    """
    created = client.post("/v1/bolsa/anuncios", headers=_as(world["diego"]), json=_posting_body())
    assert created.status_code == 201, created.text
    posting_id = created.json()["id"]
    client.post(f"/v1/bolsa/anuncios/{posting_id}/publicacion", headers=_as(world["diego"]))

    async with owner.begin() as c:
        await c.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": world["diego"]})
        await c.execute(text("SELECT set_config('app.platform', 'on', true)"))
        row = (
            (
                await c.execute(
                    text("SELECT status, created_by, closed_at FROM job_postings WHERE id = :id"),
                    {"id": posting_id},
                )
            )
            .mappings()
            .one()
        )
    assert row["status"] == "closed"
    assert row["created_by"] is None
    assert row["closed_at"] is not None


# --- The two probes, and they are half the value of this file -----------------


async def test_the_definer_cannot_write_without_its_switch(owner, client, world):
    """The probe of 0088, applied here: a clone under an ORDINARY owner.

    The local owner is a superuser and skips RLS entirely, so a probe run as
    `aerset` would pass while the code was broken — which is the shape that
    made this trap survive months. The body is taken from
    `pg_get_functiondef()`, never transcribed: a hand-written copy proves things
    about the copy.

    **The control fails LOUDLY and not with a zero, and that is the measurement.**
    `FORCE` on an `INSERT` is an error and not a row less — 0085 measured that the
    symptom depends on the OPERATION — so what the switchless clone has to do is
    raise `new row violates row-level security policy`. Asserting a zero here
    would be asserting the wrong failure and would pass for the wrong reason.
    """
    posting_id = await _published(client, world)
    application_id = await _applied(client, world, posting_id)
    sfx = uuid.uuid4().hex[:8]
    probe_owner = f"probe_{sfx}"

    async with owner.begin() as c:
        body = (
            await c.execute(
                text(
                    "SELECT pg_get_functiondef(oid) FROM pg_proc "
                    "WHERE proname = 'app_job_application_accept'"
                )
            )
        ).scalar_one()
        await c.execute(text(f"CREATE ROLE {probe_owner} NOSUPERUSER NOBYPASSRLS"))
        await c.execute(text(f"GRANT aerset TO {probe_owner}"))
        await c.execute(text(f"GRANT USAGE ON SCHEMA public TO {probe_owner}"))

    with_switch = body.replace("app_job_application_accept", f"accept_with_switch_{sfx}")
    without_switch = body.replace(
        "app_job_application_accept", f"accept_without_switch_{sfx}"
    ).replace("PERFORM set_config('app.platform', 'on', true);", "")
    assert "set_config('app.platform', 'on'" not in without_switch

    try:
        async with owner.begin() as c:
            for clone in (with_switch, without_switch):
                await c.execute(text(clone))
            for name in (f"accept_with_switch_{sfx}", f"accept_without_switch_{sfx}"):
                await c.execute(text(f"ALTER FUNCTION {name}(uuid, jsonb) OWNER TO {probe_owner}"))

        async def call(name: str) -> int:
            async with owner.begin() as c:
                await c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": world["alpha"]}
                )
                await c.execute(
                    text("SELECT set_config('app.user_id', :u, true)"), {"u": world["ana"]}
                )
                written = (
                    await c.execute(
                        text(f"SELECT {name}(:id, '{{}}'::jsonb)"), {"id": application_id}
                    )
                ).scalar_one()
                await c.execute(
                    text("DELETE FROM job_application_events WHERE application_id = :id"),
                    {"id": application_id},
                )
                return written

        assert await call(f"accept_with_switch_{sfx}") == 1
        with pytest.raises(Exception) as refused:
            await call(f"accept_without_switch_{sfx}")
        assert "row-level security" in str(refused.value).lower(), (
            "the control probe wrote: the switch is no longer what decides"
        )
    finally:
        async with owner.begin() as c:
            for name in (f"accept_with_switch_{sfx}", f"accept_without_switch_{sfx}"):
                await c.execute(text(f"DROP FUNCTION IF EXISTS {name}(uuid, jsonb)"))
            await c.execute(text(f"REVOKE USAGE ON SCHEMA public FROM {probe_owner}"))
            await c.execute(text(f"DROP ROLE IF EXISTS {probe_owner}"))


async def test_relaxing_the_OR_policy_makes_the_colleague_see_it(owner, app_engine, world):
    """The other probe: the `OR` expression, taken from the catalog.

    It runs against a CLONE of the table rather than by altering the live policy,
    and that is deliberate: this database is shared, and a policy relaxed for a
    few milliseconds is a few milliseconds in which another test could read what
    it must not. The expression is READ from `pg_policies` — never transcribed —
    so what is being measured is our policy and not a copy of it.

    The relaxed clone is the red half: with `USING (true)` the colleague sees the
    row, which is what the `OR` exists to prevent and what a sweep that could not
    go red would never tell anybody.
    """
    sfx = uuid.uuid4().hex[:8]
    real = f"probe_real_{sfx}"
    relaxed = f"probe_relaxed_{sfx}"

    async with owner.begin() as c:
        expression = (
            await c.execute(
                text(
                    "SELECT qual FROM pg_policies "
                    "WHERE tablename = 'job_applications' AND policyname = 'job_applications_read'"
                )
            )
        ).scalar_one()
        assert "app_current_user()" in expression and " OR " in expression
        for name, using in ((real, expression), (relaxed, "true")):
            await c.execute(text(f"CREATE TABLE {name} (LIKE job_applications INCLUDING ALL)"))
            await c.execute(text(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY"))
            await c.execute(text(f"CREATE POLICY p ON {name} FOR SELECT USING ({using})"))
            await c.execute(text(f"GRANT SELECT ON {name} TO aerset_app"))
            await c.execute(
                text(
                    f"INSERT INTO {name}(posting_id, tenant_id, created_by, consent_text) "
                    "VALUES (uuidv7(), :t, :u, 'x')"
                ),
                {"t": world["alpha"], "u": world["bruno"]},
            )

    try:
        async with app_engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, false)"), {"t": world["beta"]}
            )
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, false)"), {"u": world["carla"]}
            )
            hidden = (await conn.execute(text(f"SELECT count(*) FROM {real}"))).scalar_one()
            leaked = (await conn.execute(text(f"SELECT count(*) FROM {relaxed}"))).scalar_one()
    finally:
        async with owner.begin() as c:
            for name in (real, relaxed):
                await c.execute(text(f"DROP TABLE IF EXISTS {name}"))

    assert hidden == 0, "the real policy lets somebody who is not a party see the application"
    assert leaked == 1, "the relaxed probe sees nothing: it no longer measures anything"
