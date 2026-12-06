# SPDX-License-Identifier: AGPL-3.0-or-later
"""A spot gets corrected and removed, and the border is the AUTHOR (issue #211).

Three things make this file measure what it says, and without any of the three
it would measure something else:

  1. **Two authors from the SAME studio.** Ana and Bruno are two members of a
     single organisation, with two real sessions in `session`. It is what
     separates this border from every other one in the repository: here
     `tenant_id` does not exist, and a cross-tenant test would pass without
     noticing anything. If one day somebody «fixes» `spots`' RLS by looking at
     the tenant, this goes red.
  2. **Through the ASGI stack and with the `aerset_app` role.** Half the issue
     lives in a PostgreSQL policy —0081— and a fake session does not execute it.
     The owner role does not do either: locally it is a superuser and skips the
     whole RLS.
  3. **The bucket objects are real objects**, written with the same `Storage`
     the route uses. Counting rows proves nothing about bytes that live outside
     the database, which is exactly the half a cascade cannot do.

With no database in front it skips. It never passes in silence.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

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


def _store():
    """The SAME store the route uses, resolved the same way it does."""
    from aerset_api.routes.spots import _storage

    return _storage()


@pytest_asyncio.fixture
async def community(owner):
    """A studio with two people, one spot each, and everything that hangs off them.

    Ana's spot deliberately carries things of BRUNO's —a photo, a track and a
    review—, because the expensive part of removing a spot is not one's own
    stuff: it is what others wrote and that the cascade takes away ignoring its
    own write policy.
    """
    sfx = uuid.uuid4().hex[:10]
    d: dict[str, str] = {
        "tenant": f"spot-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "token_ana": f"tk-ana-{sfx}",
        "token_bruno": f"tk-bruno-{sfx}",
        "slug_ana": f"mirador-ana-{sfx}",
        "slug_bruno": f"mirador-bruno-{sfx}",
    }
    keys = {
        "foto_ana": f"community/photos/{sfx}/ana.jpg",
        "foto_ana_display": f"community/photos/{sfx}/ana-display.webp",
        "foto_bruno": f"community/photos/{sfx}/bruno.jpg",
        "foto_bruno_display": f"community/photos/{sfx}/bruno-display.webp",
        "track_bruno": f"community/tracks/{sfx}/bruno.gpx",
    }
    d |= keys

    store = _store()
    for key in keys.values():
        await store.put(key, b"bytes de prueba", "application/octet-stream")

    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        await c.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
            {"t": d["tenant"]},
        )
        for who, role in ((d["ana"], "owner"), (d["bruno"], "member")):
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
                {
                    "id": f"s-{who}",
                    "tk": d[f"token_{who.split('-')[0]}"],
                    "u": who,
                    "org": d["tenant"],
                },
            )
            await c.execute(text("INSERT INTO community_profile (user_id) VALUES (:u)"), {"u": who})

        for key, author in (("spot_ana", d["ana"]), ("spot_bruno", d["bruno"])):
            spot = (
                await c.execute(
                    text(
                        """
                        INSERT INTO spots
                            (slug, name, description, lat, lon, created_by, status,
                             difficulty, classified_at, drone_types, classification)
                        VALUES (:slug, :name, 'Lo de siempre', 43.44, -3.97, :u, 'published',
                                'libre', now(), '{estabilizado}',
                                -- The three marks a real classification always
                                -- leaves. Without them the 0086 `CHECK` refuses
                                -- the row (issue #221): a stored `libre` with no
                                -- proof cannot exist any more.
                                '{"covered": true, "zones_available": true,
                                  "protected_available": true,
                                  "reasons": [], "complete": true}'::jsonb)
                        RETURNING id
                        """
                    ),
                    {
                        "slug": d[f"slug_{author.split('-')[0]}"],
                        "name": f"Mirador de {author.split('-')[0]}",
                        "u": author,
                    },
                )
            ).scalar_one()
            d[key] = str(spot)

        await c.execute(
            text(
                """
                INSERT INTO spot_photos
                    (spot_id, storage_key, display_key, content_type, size_bytes, created_by)
                VALUES (:s, :k1, :d1, 'image/jpeg', 15, :ana),
                       (:s, :k2, :d2, 'image/jpeg', 15, :bruno)
                """
            ),
            {
                "s": d["spot_ana"],
                "k1": keys["foto_ana"],
                "d1": keys["foto_ana_display"],
                "k2": keys["foto_bruno"],
                "d2": keys["foto_bruno_display"],
                "ana": d["ana"],
                "bruno": d["bruno"],
            },
        )
        await c.execute(
            text(
                "INSERT INTO spot_tracks (spot_id, name, storage_key, size_bytes, created_by) "
                "VALUES (:s, 'Subida', :k, 15, :u)"
            ),
            {"s": d["spot_ana"], "k": keys["track_bruno"], "u": d["bruno"]},
        )
        await c.execute(
            text(
                "INSERT INTO spot_ratings (spot_id, user_id, rating, comment) "
                "VALUES (:s, :u, 5, 'Estuve y repito')"
            ),
            {"s": d["spot_ana"], "u": d["bruno"]},
        )
        await c.execute(
            text("INSERT INTO spot_reports (spot_id, user_id, reason) VALUES (:s, :u, 'otro')"),
            {"s": d["spot_ana"], "u": d["bruno"]},
        )
        # The ledger entries: 25 to Ana for uploading it and 5 to Bruno for the
        # photo. They are the ones that CANNOT go away with the spot.
        await c.execute(
            text("SELECT app_award_points(:u,'spot_created',25,p_spot_id => :s)"),
            {"u": d["ana"], "s": d["spot_ana"]},
        )
        await c.execute(
            text("SELECT app_award_points(:u,'photo_added',5,p_spot_id => :s)"),
            {"u": d["bruno"], "s": d["spot_ana"]},
        )
        # And one that NEVER had a spot, so the two absences can be told apart.
        await c.execute(
            text("SELECT app_award_points(:u,'catalog_proposed',20)"),
            {"u": d["ana"]},
        )

    yield d

    async with owner.begin() as c:
        # The spots FIRST and by their id, which is the part that has to be
        # written by hand: `spots.created_by` is `ON DELETE SET NULL` (0029), so
        # deleting both people would leave their spots alive and with no author
        # in the development database, exactly the way account deletion leaves
        # them — and there it is deliberate. Here it is rubbish.
        await c.execute(
            text("DELETE FROM spots WHERE id = ANY(:ids)"),
            {"ids": [d["spot_ana"], d["spot_bruno"]]},
        )
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [d["ana"], d["bruno"]]}
        )
    for key in keys.values():
        await store.delete(key)


@pytest.fixture
def client():
    """The real ASGI stack, without the development shortcut.

    `DEV_AUTH_BYPASS` would mint a principal for ONE single person, and two are
    needed here: the identity has to come out of the `session` table.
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


def _body(**changes) -> dict:
    """A complete `SpotIn`. The PUT REPLACES, so a missing field is not kept: it
    is set to null. That is why the edit screen returns what it does not show,
    and why everything is sent here."""
    base = {
        "name": "Mirador de ana",
        "lat": 43.44,
        "lon": -3.97,
        "description": "Lo de siempre",
        "notes": None,
        "takeoff_lat": None,
        "takeoff_lon": None,
        "takeoff_flags": [],
        "takeoff_notes": None,
        "environment": [],
        "drone_types": ["estabilizado"],
        "obstacles": [],
        "cautions": [],
        "best_time": [],
        "access_modes": [],
        "access_minutes": None,
        "access_difficulty": None,
        "access_notes": None,
        "video": None,
    }
    return base | changes


async def _row(owner, spot_id: str) -> dict:
    async with owner.begin() as c:
        return dict(
            (await c.execute(text("SELECT * FROM spots WHERE id = :id"), {"id": spot_id}))
            .mappings()
            .one()
        )


# --- Correcting -------------------------------------------------------------


async def test_the_author_fixes_the_typo_they_published(client, community, owner):
    """The route existed from day one and nobody called it: this is that calling
    it works end to end with a real session."""
    r = client.put(
        f"/v1/spots/{community['spot_ana']}",
        json=_body(name="Mirador de Ana", description="Con la tilde puesta"),
        headers=_as(community["token_ana"]),
    )
    assert r.status_code == 200, r.text
    row = await _row(owner, community["spot_ana"])
    assert row["name"] == "Mirador de Ana"
    assert row["description"] == "Con la tilde puesta"
    # The slug is NOT recomputed: a published address does not break on its own.
    assert row["slug"] == community["slug_ana"]


async def test_a_colleague_from_the_SAME_studio_cannot_correct_it(client, community, owner):
    """The whole case for the third class of data.

    Bruno is a `member` of the same tenant as Ana: any border based on
    `tenant_id` would let him through. The one there is is `spots_edicion`,
    which looks at the author — so the UPDATE matches no row and the route
    answers 404 instead of lying with a 200.
    """
    r = client.put(
        f"/v1/spots/{community['spot_ana']}",
        json=_body(name="Me lo quedo yo"),
        headers=_as(community["token_bruno"]),
    )
    assert r.status_code == 404, r.text
    assert (await _row(owner, community["spot_ana"]))["name"] == "Mirador de ana"


async def test_moving_the_pin_reclassifies_and_fixing_the_name_does_not(
    client, community, owner, monkeypatch
):
    """The only path that recomputes the airspace, and its reverse.

    `classify_point` is substituted because what is being tested is the route's
    RULE —when it asks— and not ENAIRE's answer; with the real service behind
    it, this test would measure the network. The other half matters just as
    much: reclassifying while fixing an accent would be rude to a free service,
    and it is already written in the route itself.
    """
    from datetime import UTC, datetime

    from aerset_api.community.classification import Classification
    from aerset_domain.spots import Difficulty, Verdict

    calls: list[tuple[float, float]] = []

    async def fake(session, lat, lon, *, tenant_id, environment=None):
        calls.append((lat, lon))
        return Classification(
            verdict=Verdict(
                difficulty=Difficulty.RESTRINGIDO, reasons=["Reclasificado"], complete=True
            ),
            detail={"reasons": ["Reclasificado"]},
            classified_at=datetime.now(UTC),
        )

    monkeypatch.setattr("aerset_api.routes.spots.classify_point", fake)

    before = await _row(owner, community["spot_ana"])
    r = client.put(
        f"/v1/spots/{community['spot_ana']}",
        json=_body(name="Solo el nombre"),
        headers=_as(community["token_ana"]),
    )
    assert r.status_code == 200, r.text
    assert calls == [], "corregir el nombre ha vuelto a preguntar a ENAIRE"
    same = await _row(owner, community["spot_ana"])
    assert same["difficulty"] == before["difficulty"]
    assert same["classified_at"] == before["classified_at"]

    r = client.put(
        f"/v1/spots/{community['spot_ana']}",
        json=_body(lat=43.46, lon=-3.99),
        headers=_as(community["token_ana"]),
    )
    assert r.status_code == 200, r.text
    assert calls == [(43.46, -3.99)]
    after = await _row(owner, community["spot_ana"])
    # The new verdict REPLACES the old one, with its date: both at once.
    assert after["difficulty"] == "restringido"
    assert after["classified_at"] > before["classified_at"]


# --- Removing ---------------------------------------------------------------


async def test_removing_your_own_spot_takes_away_what_hung_from_it(client, community, owner):
    """Rows and BYTES, which are two different things.

    The rows are deleted by the cascade, which does not go through the RLS and
    which is why it also takes away Bruno's photo, track and review. The bucket
    objects are deleted by nobody: the route has to collect them beforehand and
    delete them after the commit, and that is the half a row count does not
    prove.
    """
    store = _store()
    r = client.delete(f"/v1/spots/{community['spot_ana']}", headers=_as(community["token_ana"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["slug"] == community["slug_ana"]
    assert (body["photos"], body["tracks"], body["ratings"]) == (2, 1, 1)
    assert body["orphan_blobs"] == 0

    async with owner.begin() as c:
        leftovers = (
            (
                await c.execute(
                    text(
                        """
                    SELECT (SELECT count(*) FROM spots WHERE id = :s) AS spot,
                           (SELECT count(*) FROM spot_photos WHERE spot_id = :s) AS fotos,
                           (SELECT count(*) FROM spot_tracks WHERE spot_id = :s) AS tracks,
                           (SELECT count(*) FROM spot_ratings WHERE spot_id = :s) AS resenas,
                           (SELECT count(*) FROM spot_reports WHERE spot_id = :s) AS denuncias
                    """
                    ),
                    {"s": community["spot_ana"]},
                )
            )
            .mappings()
            .one()
        )
    assert dict(leftovers) == {"spot": 0, "fotos": 0, "tracks": 0, "resenas": 0, "denuncias": 0}

    # The five objects, each photo's servable version included: forgetting the
    # derived one leaves rubbish nobody is going to look at again and that
    # `stored_objects` does not even record, so the sweep would not denounce it
    # either.
    #
    # The listing is asked for instead of a `get` that blows up: each backend
    # raises its own thing when the key is not there (`FileNotFoundError`
    # locally, `ObjetoAusente` on GCS), and expecting a specific exception would
    # tie the test to one of the two.
    remaining = await store.list_keys()
    for name in (
        "foto_ana",
        "foto_ana_display",
        "foto_bruno",
        "foto_bruno_display",
        "track_bruno",
    ):
        assert community[name] not in remaining, f"{name} is still in the bucket"


async def test_points_already_paid_are_not_withdrawn_and_the_ledger_says_so(client, community):
    """0029's promise: a balance is explained by adding up.

    Deleting the entry would break it precisely on the day it matters most, so
    `point_events.spot_id` falls to NULL and the points stay. What cannot stay
    is the ambiguity: the row of a removed spot and that of a catalogue
    proposal —which never had one— looked identical.
    """
    before = client.get("/v1/spots/me/points", headers=_as(community["token_ana"])).json()
    assert sum(e["points"] for e in before) == 45  # 25 from the spot + 20 from the proposal

    assert (
        client.delete(
            f"/v1/spots/{community['spot_ana']}", headers=_as(community["token_ana"])
        ).status_code
        == 200
    )

    after = client.get("/v1/spots/me/points", headers=_as(community["token_ana"])).json()
    assert sum(e["points"] for e in after) == 45, "the delete took points down with it"

    by_milestone = {e["kind"]: e for e in after}
    assert by_milestone["spot_created"]["spot_slug"] is None
    assert by_milestone["spot_created"]["spot_removed"] is True
    # The one that never had a spot has not learnt to say it lost one.
    assert by_milestone["catalog_proposed"]["spot_removed"] is False

    # And the profile's balance does not move: the level does not drop for
    # removing a place.
    profile = client.get("/v1/spots/me/profile", headers=_as(community["token_ana"])).json()
    assert profile["points_total"] == 45


async def test_a_colleague_from_the_SAME_studio_cannot_remove_it(client, community, owner):
    r = client.delete(f"/v1/spots/{community['spot_ana']}", headers=_as(community["token_bruno"]))
    assert r.status_code == 404, r.text
    assert (await _row(owner, community["spot_ana"]))["slug"] == community["slug_ana"]


async def test_the_deletion_border_is_in_the_DATABASE_and_not_in_a_where(community):
    """What proves 0081 is what decides, and not the route's code.

    With the application role and `app.user_id` set to Bruno, the `DELETE` over
    Ana's spot takes ZERO rows —with no error, which is the way this fails— and
    with Ana's it takes one. It is the same measurement that said the migration
    was needed: before it, both gave zero.
    """
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, false)"), {"u": community["bruno"]}
            )
            foreign = (
                await conn.execute(
                    text("DELETE FROM spots WHERE id = :s"), {"s": community["spot_ana"]}
                )
            ).rowcount
            await conn.rollback()

        async with engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, false)"), {"u": community["ana"]}
            )
            own_one = (
                await conn.execute(
                    text("DELETE FROM spots WHERE id = :s"), {"s": community["spot_ana"]}
                )
            ).rowcount
            await conn.rollback()
    finally:
        await engine.dispose()

    assert foreign == 0
    assert own_one == 1, "the `spots_borrado` policy from migration 0081 is missing"


async def test_removing_twice_is_not_a_500(client, community):
    """The double click and the back link. The second time it no longer exists,
    and that is a 404 with words, never a server error."""
    url = f"/v1/spots/{community['spot_ana']}"
    assert client.delete(url, headers=_as(community["token_ana"])).status_code == 200
    assert client.delete(url, headers=_as(community["token_ana"])).status_code == 404
