# SPDX-License-Identifier: AGPL-3.0-or-later
"""The flight manual through the REAL route, with the real database. Issue #235.

`test_dossier_pdf.py` composes the PDF by calling `componer` with a hand-made
context, so it tests the layout and not the wiring. This issue adds three pieces
the wiring has to bring from the database —the heaviest aircraft's regime, the
`permit_requests` rows and each pilot's certificate— and no test touched any of
the three: `GET /v1/shoots/{id}/dossier` had not a single one.

What is pinned here is what only fails with the database in front:

- that the route answers a PDF and not a 500,
- that the downloaded file is called `manual-de-vuelo-…`, which is the only
  surface of the rename that lives in an HTTP header,
- that the regime comes from the aircraft and CHANGES when its label's
  confirmation changes (#232), which is the half a hand-made context cannot
  demonstrate,
- and that what is on record comes from `permit_requests`, with its date and its
  reference exactly as a person typed them.

It skips —never silently passes— if the application role is not up, like the rest
of the tests that talk to PostgreSQL.

**It owns its files as well as its rows since wave 80.** The route WRITES the
composed PDF, and with `STORAGE_BACKEND=local` that is a directory named after the
tenant under `storage_local_dir`. The `DELETE FROM organization` below cascades to
`shoots` and `documents` and touches nothing on disk, so this suite had left **540
`manual-…` directories with 720 files and 8,4 MB** on this laptop by 2026-09-12 —
one per test per run. `forget_the_store` is the other half; its rule (one tenant id,
never a prefix, never the root) is in `owning.py`.
"""

from __future__ import annotations

import io
import os
import re
import uuid

import httpx2
import pytest
import pytest_asyncio
from owning import forget_the_store
from pypdf import PdfReader
from sqlalchemy import text

from aerset_api import deps
from aerset_api.auth import Principal, current_principal, set_tenant_context
from aerset_api.main import app
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine, build_session_factory

pytestmark = pytest.mark.asyncio

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)


@pytest_asyncio.fixture
async def admin_engine():
    """The OWNER role, the only one that can build the pre-0090 row.

    It is needed for the «real class unconfirmed» case: since #232 the server
    REFUSES to store that (422), so it cannot be created through the API — which
    is the frontier working. The row exists in production all the same, because
    the ones 0090 found did not come in through any route, and the manual has to
    know how to read it. It is built the way it was built there: writing the
    column by hand.
    """
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def tenant():
    admin = build_engine(ADMIN_URL)
    try:
        async with admin.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await admin.dispose()
        pytest.skip(f"owner role not reachable: {exc}")

    tid = f"manual-{uuid.uuid4().hex[:8]}"
    async with admin.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
        )
        await conn.execute(
            text(
                "INSERT INTO tenant_settings(tenant_id,plan,op_legal_name,op_registration_number,"
                "pil_first_name,pil_first_surname) "
                "VALUES (:t,'PRO','LOWLEVEL STUDIO SL','ESP.OP.12345678','Lucía','Ortega')"
            ),
            {"t": tid},
        )
    yield tid
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await admin.dispose()
    # The half the cascade cannot reach: the composed PDF is on disk.
    forget_the_store(tid)


@pytest_asyncio.fixture
async def client(tenant):
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")

    factory = build_session_factory(engine)
    principal = Principal("u-235", "u@example.test", tenant, MemberRole.OWNER)

    async def _session():
        async with factory() as session:
            await set_tenant_context(session, tenant)
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def _principal():
        return principal

    app.dependency_overrides[deps.get_session] = _session
    app.dependency_overrides[current_principal] = _principal
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test/v1") as http:
        yield http
    app.dependency_overrides.clear()
    await engine.dispose()


async def _shoot(client, admin_engine, *, eas_class: str, confirmed: bool) -> str:
    """A shoot with project, location and ONE aircraft, through the real API.

    The title carries a unique suffix because the project's slug is unique per
    tenant: two shoots in the same test —which is exactly what is needed to
    compare the confirmed label against the unconfirmed one— would clash with a
    409.
    """
    tag = uuid.uuid4().hex[:6]
    project = await client.post("/projects", json={"title": f"Santander desde el aire {tag}"})
    assert project.status_code == 201, project.text
    location = await client.post(
        "/locations",
        json={
            "name": f"La Magdalena {tag}",
            "environment": "RURAL",
            "lat": 43.4696,
            "lon": -3.7657,
        },
    )
    assert location.status_code == 201, location.text
    gear = await client.post(
        "/equipment",
        json={
            "category": "DRONE_STAB",
            "brand": "DJI",
            "model": f"Mini 4 Pro {tag}",
            "weight_g": 249,
            "eas_class": eas_class,
            # ALWAYS confirmed on creation: the server accepts nothing else with
            # a real class (#232), and that refusal is the frontier to preserve.
            # The unconfirmed row is built below.
            "class_label_confirmed": True,
        },
    )
    assert gear.status_code == 201, gear.text
    if not confirmed:
        async with admin_engine.begin() as conn:
            await conn.execute(
                text("UPDATE equipment SET class_label_confirmed_at = NULL WHERE id = :i"),
                {"i": uuid.UUID(gear.json()["id"])},
            )

    shoot = await client.post(
        "/shoots",
        json={
            "project_id": project.json()["id"],
            "location_id": location.json()["id"],
            "scheduled_date": "2026-09-15",
        },
    )
    assert shoot.status_code == 201, shoot.text
    shoot_id = shoot.json()["id"]
    assigned = await client.put(f"/shoots/{shoot_id}/equipment", json=[gear.json()["id"]])
    assert assigned.status_code in (200, 204), assigned.text
    return shoot_id


def _text(pdf: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf))
    return re.sub(r"\s+", " ", "".join(page.extract_text() for page in reader.pages))


async def test_the_route_answers_a_pdf_named_after_the_flight_manual(client, admin_engine) -> None:
    """The rename on the only surface that lives in an HTTP header.

    The ROUTE is still `/dossier` on purpose —internal identifier, #222— and what
    changes is the file name, which is what whoever receives it sees.
    """
    shoot_id = await _shoot(client, admin_engine, eas_class="C0", confirmed=True)
    r = await client.get(f"/shoots/{shoot_id}/dossier")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "manual-de-vuelo-2026-09-15" in r.headers["content-disposition"]
    assert "dossier" not in r.headers["content-disposition"]


async def test_a_shoot_with_a_crew_downloads_its_manual(client, admin_engine) -> None:
    """The manual of a shoot WITH people on it (#114), through the route.

    Found by #338's sweep of every shoot page: the route built `CrewOnShoot` with
    a keyword the dataclass does not have, so every shoot with a crew answered
    500 and the flight manual — linked from the header, the summary and the day
    screen — could not be downloaded. No test here assigned anybody.
    """
    shoot_id = await _shoot(client, admin_engine, eas_class="C0", confirmed=True)
    person = await client.post(
        "/crew",
        json={
            "first_name": "Laura",
            "first_surname": "García",
            "competency_cert": "ESP-RP-0001",
        },
    )
    assert person.status_code == 201, person.text
    added = await client.post(
        f"/shoots/{shoot_id}/crew",
        json={"crew_member_id": person.json()["id"], "role": "PILOT", "signs": True},
    )
    assert added.status_code in (200, 201), added.text
    r = await client.get(f"/shoots/{shoot_id}/dossier")
    assert r.status_code == 200, r.text
    text_of = _text(r.content)
    assert "Laura" in text_of
    assert "ESP-RP-0001" in text_of


async def test_the_regime_comes_from_the_aircraft_and_moves_with_its_confirmation(
    client, admin_engine
) -> None:
    """#232 reaching the paper THROUGH THE ROUTE, which is what a hand-made
    context cannot demonstrate: here the confirmation comes from a column.

    The same aircraft is compared in both postures. If one day the two sheets
    come out identical, the wiring will have stopped reading
    `class_label_confirmed_at` and no test that looks at just one would see it.
    """
    confirmed = await client.get(
        f"/shoots/{await _shoot(client, admin_engine, eas_class='C0', confirmed=True)}/dossier"
    )
    unconfirmed = await client.get(
        f"/shoots/{await _shoot(client, admin_engine, eas_class='C0', confirmed=False)}/dossier"
    )
    assert confirmed.status_code == 200 and unconfirmed.status_code == 200

    with_label = _text(confirmed.content)
    without_label = _text(unconfirmed.content)
    assert "Marcado C0 · etiqueta física confirmada" in with_label
    assert "Marcado C0 · etiqueta sin confirmar" in without_label
    # Article 20 is the regime of the NON-conforming aircraft: only in the one
    # that cannot state its class.
    assert "ARTÍCULO 20" in without_label.upper()
    assert "ARTÍCULO 20" not in with_label.upper()


async def test_what_is_on_record_comes_from_the_permit_request_row(client, admin_engine) -> None:
    """The date and the reference come from `permit_requests`, typed by a person
    — which is exactly what the manual says they are."""
    shoot_id = await _shoot(client, admin_engine, eas_class="C0", confirmed=True)
    evaluated = await client.post(f"/shoots/{shoot_id}/evaluate")
    assert evaluated.status_code == 200, evaluated.text

    requests = evaluated.json()["permit_requests"]
    assert requests, "the engine computed no procedure at all: the case proves nothing"
    marked = await client.patch(
        f"/shoots/{shoot_id}/permits/{requests[0]['id']}",
        json={"status": "SUBMITTED", "reference": "EXP-2026-004512-MIR"},
    )
    assert marked.status_code == 200, marked.text

    pdf = await client.get(f"/shoots/{shoot_id}/dossier")
    everything = _text(pdf.content)
    assert "LO QUE CONSTA PRESENTADO" in everything.upper()
    assert "consta marcada como presentada el" in everything
    assert "referencia: EXP-2026-004512-MIR" in everything
    # And the operator registration, which comes from `tenant_settings` and not
    # from the procedure.
    assert "ESP.OP.12345678" in everything


async def _aircraft(client, *, model: str) -> str:
    """A C2 of 900 g: in the countryside that is A2 or A3, so the engine asks
    for the RC insurance (RD 517/2024 art. 8.2, migration 0131)."""
    gear = await client.post(
        "/equipment",
        json={
            "category": "DRONE_STAB",
            "brand": "DJI",
            "model": model,
            "weight_g": 900,
            "eas_class": "C2",
            "class_label_confirmed": True,
        },
    )
    assert gear.status_code == 201, gear.text
    return gear.json()["id"]


async def _policy(admin_engine, tenant: str, title: str) -> str:
    """An INSURANCE row written by the owner, like the flight-papers fixture:
    the upload route needs a real file and what is under test is the link."""
    doc_id = str(uuid.uuid4())
    async with admin_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await conn.execute(
            text(
                "INSERT INTO documents(id, tenant_id, category, kind, title, storage_key, "
                "filename, expires_on, confirmed) VALUES "
                "(:id, :t, 'PILOT', 'INSURANCE', :title, :key, 'poliza.pdf', '2027-06-30', true)"
            ),
            {"id": doc_id, "t": tenant, "title": title, "key": f"{tenant}/documents/{doc_id}.pdf"},
        )
    return doc_id


async def test_the_manual_reads_the_aircraft_a_policy_NAMES(client, admin_engine, tenant) -> None:
    """Issue #302 through the route: the link comes from `document_equipment`,
    written by the real `PUT /documents/{id}/equipment`, and decides what goes
    behind the cover.

    One shoot flies aircraft A. The policy naming A goes in; the one naming only
    B (in the inventory, not on this shoot) is left out and SAID; the one naming
    nothing is the operator's and goes in as it always did.
    """
    tag = uuid.uuid4().hex[:6]
    flies = await _aircraft(client, model=f"Air 3 {tag}")
    stays = await _aircraft(client, model=f"Inspire 2 {tag}")
    project = await client.post("/projects", json={"title": f"Pólizas {tag}"})
    location = await client.post(
        "/locations",
        json={"name": f"Campo {tag}", "environment": "RURAL", "lat": 43.30, "lon": -4.00},
    )
    shoot = await client.post(
        "/shoots",
        json={
            "project_id": project.json()["id"],
            "location_id": location.json()["id"],
            "scheduled_date": "2026-09-15",
        },
    )
    assert shoot.status_code == 201, shoot.text
    shoot_id = shoot.json()["id"]
    assert (await client.put(f"/shoots/{shoot_id}/equipment", json=[flies])).status_code in (
        200,
        204,
    )

    for_a = await _policy(admin_engine, tenant, f"Póliza RC Air {tag}")
    for_b = await _policy(admin_engine, tenant, f"Póliza casco Inspire {tag}")
    await _policy(admin_engine, tenant, f"Póliza RC flota {tag}")  # names nothing
    for doc, kit in ((for_a, [flies]), (for_b, [stays])):
        named = await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": kit})
        assert named.status_code == 200, named.text

    pdf = await client.get(f"/shoots/{shoot_id}/dossier")
    assert pdf.status_code == 200, pdf.text
    everything = _text(pdf.content)
    requirements, _, tail = everything.partition("PÓLIZAS A NOMBRE DE OTRAS AERONAVES")
    assert tail, "the section that explains the left-out policy is missing"
    assert f"Póliza RC Air {tag}" in requirements
    assert f"Póliza RC flota {tag}" in requirements
    assert f"Póliza casco Inspire {tag}" not in requirements
    assert f"Póliza casco Inspire {tag} — vigente hasta el 2027-06-30 OTRA AERONAVE" in tail

    # And the other way round: assign B too and the policy naming it goes in, and
    # the section disappears — the link is read on every download, nothing cached.
    assert (await client.put(f"/shoots/{shoot_id}/equipment", json=[flies, stays])).status_code in (
        200,
        204,
    )
    again = _text((await client.get(f"/shoots/{shoot_id}/dossier")).content)
    assert "OTRAS AERONAVES" not in again
    assert f"Póliza casco Inspire {tag}" in again
