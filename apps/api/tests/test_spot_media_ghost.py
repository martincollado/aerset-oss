# SPDX-License-Identifier: AGPL-3.0-or-later
"""A community photo or track whose object is gone: 404 with its own line, never 500.

The debt `download_document` wrote down on 2026-08-14 and deliberately did not
pay: «the community photo and track downloads (`routes/spots.py`) still answer
500 for a ghost: same shape, different frontier, and they were left alone rather
than changed without measuring». This is the measurement and the change.

Reproduced against the compose stack before touching anything, by seeding a
`spot_photos` and a `spot_tracks` row pointing at keys nothing ever wrote:

    GET /v1/public/spots/photos/{ghost}      500  text/plain  'Internal Server Error'
    GET /v1/spots/tracks/{ghost}/download    500  text/plain  'Internal Server Error'

## Why these two go through the REAL stack, and what makes them different

The two routes do not ask for the same principal, and that is the whole reason
they are tested together rather than assumed to behave alike:

  `/v1/public/spots/photos/{id}`     **no session at all**. It is what a pin on
                                     the public map paints, so the ghost is seen
                                     by somebody who is not a customer.
  `/v1/spots/tracks/{id}/download`   a session. Community, so the frontier is the
                                     AUTHOR and not the tenant — `spot_tracks`
                                     reads `USING (true)` and the download is
                                     open to any member on purpose.

So the request is driven through the shipping ASGI stack with the application's
role (`DATABASE_URL` → `aerset_app`), never with a fabricated principal: what
decides here is a query under RLS plus a store, and neither behaves the same
with a double in front.

## The blackout stays a 500, and that is the assertion that can break

`ObjetoAusente` and never `except Exception`: answering «that file is not there»
to a bucket that is on fire hides the outage and invites the one fix that fixes
nothing — uploading the photo again. Verified by widening the `except` by hand:
the two blackout tests go red (500 → 404) and every other test in this file stays
green, which is what makes this file a probe rather than a description.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
It skips —never passes in silence— when the database is unreachable.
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

#: The account `DEV_BYPASS_TOKEN` maps to (`auth.DEV_USER_ID`), seeded by `seed.py`.
DEV_USER = "dev-user"

pytestmark = pytest.mark.asyncio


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
async def ghosts(owner):
    """A photo and a track of a real spot, both pointing at keys nothing wrote.

    Seeded with the OWNER role like the rest of this suite: what is under test is
    the route, not who may write a row. The keys carry fresh uuids so two runs
    cannot collide and so they can never name a real object by accident.

    The photo carries BOTH keys, because the route serves the derived one and
    falls back to the original — and the derived one is the interesting half:
    `stored_objects` does not union `display_key`, so the worker's sweep cannot
    see that ghost at all and this route is the only thing that ever says it.
    """
    suffix = uuid.uuid4().hex[:8]
    async with owner.begin() as conn:
        # A spot of THIS test, authored by the account the development shortcut
        # maps to. It used to borrow «any spot with an author», which a freshly
        # seeded database —the CI's— does not have, so all of this file skipped
        # there (#285); and a borrowed author only lets the route delete the rows
        # when it happens to be the caller, because the community frontier is the
        # AUTHOR. `hidden` so no map ever paints it while it lives.
        spot = (
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, description, lat, lon, status, "
                    "  verification, difficulty, classification, created_by) "
                    "VALUES (:slug, 'Spot de prueba', 'Sembrado por un test', 43.46, -3.80, "
                    "  'hidden', 'unverified', 'libre', "
                    # The three marks `ck_spots_permissive_verdict_proven` (0086)
                    # demands of a stored `libre`.
                    "  CAST(:c AS jsonb), :u) RETURNING id, created_by"
                ),
                {
                    "slug": f"_test-media-{suffix}",
                    "c": '{"covered": true, "zones_available": true, '
                    '"protected_available": true, "reasons": [], "complete": true}',
                    "u": DEV_USER,
                },
            )
        ).first()
        keys = {
            "photo": f"community/photos/{spot.id}/{suffix}-original.jpg",
            "display": f"community/photos/{spot.id}/{suffix}-display.webp",
            "track": f"community/tracks/{spot.id}/{suffix}.gpx",
        }
        photo_id = (
            await conn.execute(
                text(
                    "INSERT INTO spot_photos (spot_id, storage_key, content_type, size_bytes, "
                    "width, height, display_key, display_bytes, position, created_by) "
                    "VALUES (:s, :k, 'image/jpeg', 1, 10, 10, :d, 1, 99, :u) RETURNING id"
                ),
                {"s": spot.id, "k": keys["photo"], "d": keys["display"], "u": spot.created_by},
            )
        ).scalar_one()
        track_id = (
            await conn.execute(
                text(
                    "INSERT INTO spot_tracks (spot_id, name, storage_key, size_bytes, created_by) "
                    "VALUES (:s, 'Aproximación fantasma', :k, 1, :u) RETURNING id"
                ),
                {"s": spot.id, "k": keys["track"], "u": spot.created_by},
            )
        ).scalar_one()
    yield {"photo": photo_id, "track": track_id, "keys": keys}
    async with owner.begin() as conn:
        await conn.execute(text("DELETE FROM spot_photos WHERE id = :i"), {"i": photo_id})
        await conn.execute(text("DELETE FROM spot_tracks WHERE id = :i"), {"i": track_id})
        await conn.execute(text("DELETE FROM spots WHERE id = :i"), {"i": spot.id})


@pytest.fixture
def client(monkeypatch):
    """The shipping stack with the development shortcut on.

    `ENVIRONMENT` goes with the flag because `dev_auth_bypass_active` requires
    both, and both are set with `monkeypatch` so a leaked `DEV_AUTH_BYPASS=true`
    cannot turn red the file that checks the default is off (`test_crew_edit.py`
    wrote that trap down).

    `raise_server_exceptions=False` is what makes the blackout observable: with
    the default the client re-raises and there is no response to inspect, which
    is precisely the response these tests are about.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    with TestClient(app, raise_server_exceptions=False) as c:
        c.headers["Authorization"] = "Bearer dev-bypass-token"
        yield c
    monkeypatch.undo()
    get_settings.cache_clear()


def log_lines(caplog) -> list[dict]:
    """The structured lines of this request, as dictionaries.

    Through `caplog` and not stdout: `setup_logging` binds its handler to
    whatever `sys.stdout` was at import time, which under pytest is already the
    capture object, so neither `capsys` nor `capfd` sees a line. The key is
    `event` and not `_msg` — the rename to what the aggregator searches happens
    one step later, in the formatter.
    """
    return [r.msg for r in caplog.records if isinstance(r.msg, dict)]


class Blackout:
    """A store that is reachable for nothing.

    It raises a plain `RuntimeError`, which is what a bucket refusing to answer
    looks like from here — NOT `ObjetoAusente`. The whole point of that type is
    that this case keeps coming out as a 500.
    """

    async def get(self, key: str) -> bytes:
        raise RuntimeError("el almacén no contesta")


PHOTO = "/v1/public/spots/photos/{}"
TRACK = "/v1/spots/tracks/{}/download"


async def test_a_ghost_photo_answers_404_without_a_session(ghosts, client):
    """The public route, which is where a ghost is seen by a stranger.

    No `Authorization` header at all: the point of this endpoint is the pin on
    the map, and a 500 there is the product saying it is broken to somebody who
    has not even signed up.
    """
    response = client.get(PHOTO.format(ghosts["photo"]), headers={"Authorization": ""})

    assert response.status_code == 404, response.text
    assert "almacén" in response.json()["detail"]


async def test_a_ghost_track_answers_404(ghosts, client):
    response = client.get(TRACK.format(ghosts["track"]))

    assert response.status_code == 404, response.text
    assert "almacén" in response.json()["detail"]


async def test_the_photo_ghost_is_logged_with_the_word_the_sweep_uses(ghosts, client, caplog):
    """Same fact the worker reports in bulk, seen from the other side.

    `store="documents"` is not decoration: these keys live in the same bucket as
    a tenant's papers, `stored_objects` unions `spot_photos`, and the sweep
    reports them as `storage_ghosts_found` with that same word — so one search
    finds the ones the sweep found at night and the ones somebody found by
    tapping a pin. The `photo` is what makes it actionable; the key alone sends
    whoever reads it hunting in a bucket for an object that is not there.
    """
    client.get(PHOTO.format(ghosts["photo"]))

    lines = [line for line in log_lines(caplog) if line.get("event") == "spot_photo_ghost"]
    assert len(lines) == 1, lines
    (line,) = lines
    assert line["level"] == "error"
    assert line["store"] == "documents"
    assert line["photo"] == str(ghosts["photo"])
    # The DERIVED key, which is the one the route serves — and the one no sweep
    # can ever report, because the view does not union `display_key`.
    assert line["key"] == ghosts["keys"]["display"]
    assert line["variant"] == "display"


async def test_the_track_ghost_is_logged_with_the_word_the_sweep_uses(ghosts, client, caplog):
    client.get(TRACK.format(ghosts["track"]))

    lines = [line for line in log_lines(caplog) if line.get("event") == "spot_track_ghost"]
    assert len(lines) == 1, lines
    (line,) = lines
    assert line["level"] == "error"
    assert line["store"] == "documents"
    assert line["track"] == str(ghosts["track"])
    assert line["key"] == ghosts["keys"]["track"]


async def test_a_photo_that_does_not_exist_says_something_ELSE(ghosts, client):
    """Two problems, two sentences.

    A wrong id is a wrong address and a ghost is something we have to go and look
    at. One message covering both is how the incident ends up hidden behind the
    ordinary case — the bug #129 found in the back office.
    """
    missing = client.get(PHOTO.format(uuid.uuid4()))
    ghost = client.get(PHOTO.format(ghosts["photo"]))

    assert missing.status_code == 404
    assert ghost.status_code == 404
    assert missing.json()["detail"] != ghost.json()["detail"]


async def test_a_track_that_does_not_exist_says_something_ELSE(ghosts, client):
    missing = client.get(TRACK.format(uuid.uuid4()))
    ghost = client.get(TRACK.format(ghosts["track"]))

    assert missing.status_code == 404
    assert ghost.status_code == 404
    assert missing.json()["detail"] != ghost.json()["detail"]


async def test_a_blackout_on_the_photo_is_still_a_500(ghosts, client, monkeypatch):
    """The narrow `except` is the decision, and this is what pins it.

    Widening it to `Exception` turns a bucket on fire into a reassuring «no such
    photo». Checked by doing exactly that: this test goes red with a 404 while
    the rest of the file stays green.
    """
    from aerset_api.routes import spots

    monkeypatch.setattr(spots, "_storage", lambda: Blackout())
    response = client.get(PHOTO.format(ghosts["photo"]))

    assert response.status_code == 500, response.text
    assert response.text == "Internal Server Error"


async def test_a_blackout_on_the_track_is_still_a_500(ghosts, client, monkeypatch):
    from aerset_api.routes import spots

    monkeypatch.setattr(spots, "_storage", lambda: Blackout())
    response = client.get(TRACK.format(ghosts["track"]))

    assert response.status_code == 500, response.text
    assert response.text == "Internal Server Error"


async def test_a_download_that_works_is_untouched(ghosts, client):
    """What stops the fix from being «answer 404 to everything».

    The branches above only mean anything if the ordinary path never enters them,
    so the ghost track's object is WRITTEN and the same request is made again.
    The row is the one the fixture already seeded rather than whatever the seed
    happened to leave in the database — this suite has to assert the same thing
    on a laptop with no community tracks in it.
    """
    from aerset_api.routes.spots import _storage

    await _storage().put(ghosts["keys"]["track"], b"<gpx/>", "application/gpx+xml")
    try:
        response = client.get(TRACK.format(ghosts["track"]))
    finally:
        await _storage().delete(ghosts["keys"]["track"])

    assert response.status_code == 200, response.text
    assert response.content == b"<gpx/>"
