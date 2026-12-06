# SPDX-License-Identifier: AGPL-3.0-or-later
"""A stored permissive verdict has to prove itself, against the real database.

Issue **#221**. The domain rule and the two textual signals live in
`packages/shared-domain/tests/test_proven_verdict.py`; what is here is everything
that only PostgreSQL can answer, and four things make it measure what it says:

  1. **The `aerset_app` role and the real ASGI stack.** Half of this issue is a
     `CHECK` and a `SECURITY DEFINER` function, and a fake session executes
     neither. The owner role is no good either: in local it is a superuser and
     skips RLS entirely.
  2. **Two people, and the one who presses the button is NOT the author.** That
     is the whole point of `app_reclassify_spot`: `spots_edicion` says
     `created_by = app_current_user()`, so a plain `UPDATE` by anybody else
     matches zero rows, raises nothing and answers 200 — the trap this repository
     has written down nine times.
  3. **The hollow row is created by DROPPING the constraint on purpose.** After
     0086 that row cannot exist, which is the point of the migration — so the
     only honest way to prove the serving side still degrades is to reproduce the
     state the constraint forbids and put it back afterwards.
  4. **The third-party call is the real one** in the test that measures the
     charge, because what is being asserted is that a row lands in
     `usage_events`. Where the providers cannot be reached it SKIPS saying so,
     never passes in silence.

Without a database it skips. It never passes in silence.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: The detail a real classification always leaves for a point checked end to end.
PROVEN = {
    "covered": True,
    "zones_available": True,
    "protected_available": True,
    "reasons": [
        "En nuestras fuentes (ENAIRE, MITECO) no consta ninguna zona UAS "
        "ni espacio protegido sobre el punto. Verifica el espacio aéreo "
        "antes de volar."
    ],
    "complete": True,
}

#: «Faro del Caballo», verbatim as it sat in the local database on 2026-08-14.
HOLLOW = {"reasons": [], "complete": True}

CONSTRAINT = "ck_spots_permissive_verdict_proven"

#: Santoña: inside five overlapping protected areas, and the point that opened
#: the issue. Used by the live test so a real re-check has something to find.
SANTONA = (43.4622, -3.4489)


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def community(owner):
    """One studio, two people, one spot belonging to the FIRST of them.

    Bruno is not the author of anything on purpose: he is who proves that
    re-checking is not the author's private act.
    """
    sfx = uuid.uuid4().hex[:10]
    d: dict[str, str] = {
        "tenant": f"proof-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "token_ana": f"tk-ana-{sfx}",
        "token_bruno": f"tk-bruno-{sfx}",
        "slug": f"mirador-{sfx}",
    }
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        await c.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
            {"t": d["tenant"]},
        )
        for who, role, token in (
            (d["ana"], "owner", d["token_ana"]),
            (d["bruno"], "member", d["token_bruno"]),
        ):
            await c.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {"u": who, "n": who.split("-")[0].capitalize(), "e": f"{who}@ejemplo.test"},
            )
            await c.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role) '
                    "VALUES (:id,:org,:u,:r)"
                ),
                {"id": f"m-{who}", "org": d["tenant"], "u": who, "r": role},
            )
            await c.execute(
                text(
                    'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :tk, :u, :org)"
                ),
                {"id": f"s-{who}", "tk": token, "u": who, "org": d["tenant"]},
            )
        spot = (
            await c.execute(
                text(
                    """
                    INSERT INTO spots
                        (slug, name, lat, lon, created_by, status, difficulty,
                         classified_at, classification)
                    VALUES (:slug, 'Mirador de prueba', :lat, :lon, :u, 'published',
                            'libre', now(), CAST(:c AS jsonb))
                    RETURNING id::text
                    """
                ),
                {
                    "slug": d["slug"],
                    "lat": SANTONA[0],
                    "lon": SANTONA[1],
                    "u": d["ana"],
                    "c": json.dumps(PROVEN),
                },
            )
        ).scalar_one()
        d["spot"] = spot

    yield d

    async with owner.begin() as c:
        await c.execute(text("DELETE FROM spots WHERE id = :id"), {"id": d["spot"]})
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [d["ana"], d["bruno"]]}
        )


@pytest.fixture
def client():
    """The real ASGI stack, without the development shortcut.

    `DEV_AUTH_BYPASS` would mint a principal for ONE person, and two are needed
    here: the identity has to come out of the `session` table.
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


def _as(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _hollow_out(owner, spot_id: str) -> None:
    """Reproduce the forbidden state: `libre` with nothing behind it.

    The constraint is dropped and put back, which is the only way to build a row
    the database now refuses — and building it is the point: this is the state
    every seed, import and older code version left behind, and what has to be
    proven is that SERVING it is safe even so.
    """
    async with owner.begin() as c:
        await c.execute(text(f"ALTER TABLE spots DROP CONSTRAINT {CONSTRAINT}"))
        await c.execute(
            text(
                "UPDATE spots SET difficulty = 'libre', classification = CAST(:c AS jsonb) "
                "WHERE id = :id"
            ),
            {"id": spot_id, "c": json.dumps(HOLLOW)},
        )


async def _restore(owner, spot_id: str) -> None:
    async with owner.begin() as c:
        await c.execute(
            text(
                "UPDATE spots SET difficulty = 'desconocido' WHERE id = :id "
                "AND difficulty IN ('libre','sencillo')"
            ),
            {"id": spot_id},
        )
        exists = (
            await c.execute(
                text("SELECT 1 FROM pg_constraint WHERE conname = :n"), {"n": CONSTRAINT}
            )
        ).first()
        if not exists:
            await c.execute(
                text(
                    f"ALTER TABLE spots ADD CONSTRAINT {CONSTRAINT} CHECK ("
                    "difficulty NOT IN ('libre','sencillo') OR ("
                    "coalesce(classification -> 'covered' = 'true'::jsonb, false) AND "
                    "coalesce(classification -> 'zones_available' = 'true'::jsonb, false) AND "
                    "coalesce(classification -> 'protected_available' = 'true'::jsonb, false)))"
                )
            )


# ─────────────────────────────────────── the database refuses the write ──


async def test_the_database_refuses_a_permissive_verdict_with_no_proof(owner, community):
    """The row that opened the issue cannot be written again, by anybody.

    It arrived through a hand-written `INSERT` and not through any route of this
    product, which is why `check_storable` in the domain is the courtesy and this
    constraint is the frontier. Run as the OWNER, which is the strongest form:
    the superuser skips RLS and still cannot skip a `CHECK`.
    """
    with pytest.raises(Exception) as failure:
        async with owner.begin() as c:
            await c.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, created_by, status, "
                    "difficulty, classification) VALUES "
                    "(:s, 'Faro del Caballo', 43.4622, -3.4489, :u, 'published', "
                    "'libre', CAST(:c AS jsonb))"
                ),
                {
                    "s": f"faro-{uuid.uuid4().hex[:8]}",
                    "u": community["ana"],
                    "c": json.dumps(HOLLOW),
                },
            )
    assert CONSTRAINT in str(failure.value)


@pytest.mark.parametrize("verdict", ["urbano", "restringido", "sin_cobertura", "desconocido"])
async def test_the_database_still_accepts_a_restrictive_verdict_with_a_thin_detail(
    owner, community, verdict: str
):
    """The constraint has to be narrow, or it would stop the product working.

    `sin_cobertura` NEVER carries `zones_available` — the classifier returns
    before asking anybody — so a `CHECK` over all six verdicts would refuse every
    spot outside Spain.
    """
    async with owner.begin() as c:
        await c.execute(
            text(
                "INSERT INTO spots (slug, name, lat, lon, created_by, status, difficulty) "
                "VALUES (:s, 'Otro sitio', 43.4, -3.4, :u, 'published', :d)"
            ),
            {"s": f"otro-{uuid.uuid4().hex[:8]}", "u": community["ana"], "d": verdict},
        )
        await c.execute(
            text("DELETE FROM spots WHERE created_by = :u AND name = 'Otro sitio'"),
            {"u": community["ana"]},
        )


# ────────────────────────────────────────── serving degrades the hollow ──


async def test_a_hollow_row_is_SERVED_as_desconocido(owner, community, client):
    """The belt, and it is not redundant with the `CHECK`.

    The constraint is frozen at TWO permissive verdicts, in a migration nobody
    can edit. `displayable_verdict` follows the enum, so a third permissive
    verdict added tomorrow is protected on read the same day and NOT protected on
    write until somebody writes another migration. This is the half that keeps
    working when the other one has gone stale.
    """
    await _hollow_out(owner, community["spot"])
    try:
        sheet = client.get(f"/v1/spots/{community['slug']}", headers=_as(community["token_ana"]))
        assert sheet.status_code == 200
        assert sheet.json()["difficulty"] == "desconocido"

        pins = client.get(
            "/v1/public/spots",
            params={"north": 43.6, "south": 43.3, "east": -3.3, "west": -3.6},
        )
        assert pins.status_code == 200
        mine = [p for p in pins.json() if p["slug"] == community["slug"]]
        assert mine and mine[0]["difficulty"] == "desconocido", (
            "The map pin is still painted with the stored verdict. This is the "
            "screen the issue was opened about."
        )

        search = client.get(
            "/v1/public/spots/search",
            params={"lat": SANTONA[0], "lon": SANTONA[1], "radius_km": 20},
        )
        assert search.status_code == 200
        found = [s for s in search.json() if s["slug"] == community["slug"]]
        assert found and found[0]["difficulty"] == "desconocido", (
            "The `/studio/volar` card is still painted with the stored verdict."
        )
        assert found[0]["score"] > 0, (
            "The suggestion is still SCORED as `libre` (weight 0.0) while it is "
            "labelled «Sin comprobar»: the label would say one thing and the "
            "order the opposite, and the order is what people read first."
        )
    finally:
        await _restore(owner, community["spot"])


async def test_a_PROVEN_row_is_served_verbatim(community, client):
    """The other half: with its three marks the verdict is shown as computed.

    Without this the fix would be a blackout rather than a repair.
    """
    sheet = client.get(f"/v1/spots/{community['slug']}", headers=_as(community["token_ana"]))
    assert sheet.status_code == 200
    assert sheet.json()["difficulty"] == "libre"


# ─────────────────────────────────────────────── «Volver a comprobar» ──


async def test_the_button_is_NOT_the_authors_private_act(owner, community, client, monkeypatch):
    """Bruno re-checks Ana's spot, and the row really changes.

    This is what `app_reclassify_spot` exists for. With a plain `UPDATE`,
    `spots_edicion` would match zero rows for Bruno, raise nothing, and the route
    would answer 200 over a row that never moved — a green 200 on top of the same
    hollow verdict.

    `classify_point` is doubled here on purpose: what is under test is the write
    path, the policy and the definer function, and a real third-party call would
    make the result depend on ENAIRE's mood. The live call has its own test below.
    """
    from aerset_api.community import classification as module
    from aerset_api.routes import spots as route
    from aerset_domain.spots import Difficulty, Verdict

    async def fake(session, lat, lon, *, tenant_id, environment=None):
        assert tenant_id == community["tenant"], (
            "The provider call is charged to the tenant of whoever asked — that is "
            "what makes this button compatible with #195's decision."
        )
        return module.Classification(
            verdict=Verdict(Difficulty.SENCILLO, ["Espacio protegido «Marismas»"], complete=True),
            detail={**PROVEN, "reasons": ["Espacio protegido «Marismas»"]},
            classified_at=datetime.now(UTC),
        )

    monkeypatch.setattr(route, "classify_point", fake)

    await _hollow_out(owner, community["spot"])
    try:
        answer = client.post(
            f"/v1/spots/{community['spot']}/reclassify", headers=_as(community["token_bruno"])
        )
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert body["difficulty"] == "sencillo"
        assert body["previous"] == "libre", (
            "The answer does not say what it was. «Still `desconocido`» and «went "
            "from `desconocido` to `sencillo`» are two different pieces of news."
        )

        async with owner.begin() as c:
            stored = (
                await c.execute(
                    text("SELECT difficulty FROM spots WHERE id = :id"), {"id": community["spot"]}
                )
            ).scalar_one()
        assert stored == "sencillo", (
            "The row did not move. Somebody who is not the author wrote through a "
            "path RLS silently swallows."
        )
    finally:
        await _restore(owner, community["spot"])


async def test_the_button_refuses_a_spot_that_cannot_be_read(community, client):
    """The door is the READ: a 404 before spending a single third-party call."""
    answer = client.post(
        f"/v1/spots/{uuid.uuid4()}/reclassify", headers=_as(community["token_bruno"])
    )
    assert answer.status_code == 404


async def test_the_button_needs_a_session(community, client):
    """No principal, no tenant to charge — which is exactly #195's objection."""
    answer = client.post(f"/v1/spots/{community['spot']}/reclassify")
    assert answer.status_code in (401, 403)


async def test_the_button_charges_the_call_to_the_callers_tenant(owner, community, client):
    """The live one: a real re-check writes a row in `usage_events`.

    This is the half that answers #195's accounting objection with a measurement
    rather than an argument. It calls the real providers, so where they cannot be
    reached it SKIPS with the reason instead of asserting nothing.
    """
    async with owner.begin() as c:
        before = (
            await c.execute(
                text("SELECT count(*) FROM usage_events WHERE tenant_id = :t"),
                {"t": community["tenant"]},
            )
        ).scalar_one()

    answer = client.post(
        f"/v1/spots/{community['spot']}/reclassify", headers=_as(community["token_ana"])
    )
    assert answer.status_code == 200, answer.text
    verdict = answer.json()["difficulty"]

    if verdict == "sin_cobertura":
        pytest.skip(
            "The classifier answered `sin_cobertura` for a point in Santoña, which "
            "means the country lookup could not run — no GOOGLE_GEOCODING_API_KEY "
            "or no network. The charge cannot be measured without the real call."
        )

    async with owner.begin() as c:
        after = (
            await c.execute(
                text("SELECT count(*) FROM usage_events WHERE tenant_id = :t"),
                {"t": community["tenant"]},
            )
        ).scalar_one()
    assert after > before, (
        "The re-check called the provider and nothing was counted. `usage_events` "
        "is what makes this button compatible with #195: there is a tenant to "
        "charge because there is a person asking."
    )
