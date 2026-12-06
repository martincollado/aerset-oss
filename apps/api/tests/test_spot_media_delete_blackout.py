# SPDX-License-Identifier: AGPL-3.0-or-later
"""A store that falls over AFTER the commit: 204 anyway, orphan on the record.

The debt wave 36 wrote down in `Storage.delete` and did not pay: `delete_track`
and `delete_photo` were the last two delete paths in the tree with **no `except`
around the store**, and they touch it AFTER the row is gone. So a real bucket
outage turned a 204 into a 500 *with the deletion already done* — the product
telling somebody it broke about work it had finished.

Measured against the compose stack on 2026-08-17, before touching anything, with
a store that answers nothing:

    DELETE /v1/spots/tracks/{id}   500  text/plain  'Internal Server Error'   rows left: 0
    DELETE /v1/spots/photos/{id}   500  text/plain  'Internal Server Error'   rows left: 0

And the photo lost more than the track: the two `delete` calls were chained, so
the failure on the ORIGINAL never let the DERIVED one be attempted. Two orphans
for the price of one, and the second in a key `stored_objects` does not union —
i.e. one no sweep can ever report.

## What is asserted, and what is deliberately not

- **The 204 is the TRUE answer**, not a swallowed error: every test that asserts
  it also asserts the row is gone. A 204 over a row still sitting there would be
  the opposite bug and this file would pass just the same.
- **The orphan carries the SWEEP's words** (`store` + `kind` + `key`), because
  `kind` is the column of `stored_objects` the worker crosses: one search has to
  find the orphan this line names and the one `storage_orphans_found` names at
  night.
- **The ordinary path still deletes.** Without that assertion the fix reads the
  same as «never touch the store again».
- Nothing here asserts anything about GCS. `Storage.delete` is idempotent in
  both backends since 2026-08-16, so what reaches this `except` is an outage —
  a 403, a bucket down, a cut network — and that is what the double reproduces.

Driven through the shipping ASGI stack with the application's role
(`DATABASE_URL` → `aerset_app`), never with a fabricated principal: what
decides here is a `DELETE` under RLS plus a store, and neither behaves the same
with a double in front of it.

**Probe**: removing the handling (calling `store.delete` bare again) turns the
four blackout tests red — 500 instead of 204 — and leaves the ordinary-path ones
green. Verified.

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

TRACK = "/v1/spots/tracks/{}"
PHOTO = "/v1/spots/photos/{}"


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
async def media(owner):
    """A photo and a track of a spot this test writes, seeded with the OWNER role.

    Spot, photo and track are all authored by the caller (`dev-user`) so the RLS
    policy of the community —the AUTHOR, never a tenant— lets the route delete
    them. The
    keys carry fresh uuids so two runs cannot collide and so they can never name
    a real object by accident.

    The photo carries BOTH keys on purpose: the derived one is the half that
    matters, because `stored_objects` does not union `display_key` and the log
    line is therefore the only thing in the whole system that can name that
    orphan.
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
                    "VALUES (:s, :k, 'image/jpeg', 1, 10, 10, :d, 1, 97, :u) RETURNING id"
                ),
                {"s": spot.id, "k": keys["photo"], "d": keys["display"], "u": spot.created_by},
            )
        ).scalar_one()
        track_id = (
            await conn.execute(
                text(
                    "INSERT INTO spot_tracks (spot_id, name, storage_key, size_bytes, created_by) "
                    "VALUES (:s, 'Aproximación con apagón', :k, 1, :u) RETURNING id"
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

    `raise_server_exceptions=False` is what makes the regression observable: with
    the default the client re-raises and there is no 500 to inspect, which is
    precisely the response this file exists to have removed.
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


class Blackout:
    """A store whose `delete` never works, and that counts what it was asked.

    A plain `RuntimeError`, which is what a bucket refusing to answer looks like
    from here — never `ObjetoAusente`, which `delete` does not raise in either
    backend. The counter is what proves the two calls of `delete_photo` are
    independent: chained, the second one never happens.
    """

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def delete(self, key: str) -> None:
        self.asked.append(key)
        raise RuntimeError("el almacén no contesta")


def log_lines(caplog) -> list[dict]:
    """The structured lines of this request, as dictionaries.

    Through `caplog` and not stdout: `setup_logging` binds its handler to
    whatever `sys.stdout` was at import time, which under pytest is already the
    capture object, so neither `capsys` nor `capfd` sees a line. The key is
    `event` and not `_msg` — the rename to what the aggregator searches happens
    one step later, in the formatter.
    """
    return [r.msg for r in caplog.records if isinstance(r.msg, dict)]


async def rows(owner, table: str, row_id) -> int:
    async with owner.connect() as conn:
        return (
            await conn.execute(text(f"SELECT count(*) FROM {table} WHERE id = :i"), {"i": row_id})
        ).scalar_one()


@pytest.fixture
def blackout(monkeypatch):
    from aerset_api.routes import spots

    store = Blackout()
    monkeypatch.setattr(spots, "_storage", lambda: store)
    return store


async def test_a_dead_store_does_not_turn_the_track_deletion_into_a_500(media, client, blackout):
    """The measurement this file was opened with, inverted."""
    response = client.delete(TRACK.format(media["track"]))

    assert response.status_code == 204, response.text


async def test_the_track_row_is_REALLY_gone_behind_that_204(media, client, blackout, owner):
    """The half that stops the 204 from being a swallowed error.

    A 204 over a row still sitting there is the opposite bug and would read
    exactly the same from outside. What makes the answer true is the deletion,
    not the status code.
    """
    client.delete(TRACK.format(media["track"]))

    assert await rows(owner, "spot_tracks", media["track"]) == 0


async def test_the_track_orphan_is_logged_with_the_word_the_sweep_uses(
    media, client, blackout, caplog
):
    """An object left in the bucket is money paid every month for nothing.

    So it goes at ERROR, with the reason attached (`log.exception`), and with the
    sweep's own vocabulary: `store` names the bucket and `kind` is the column of
    `stored_objects` the worker crosses, so one search finds this orphan and the
    ones `storage_orphans_found` reports at night.
    """
    client.delete(TRACK.format(media["track"]))

    lines = [line for line in log_lines(caplog) if line.get("event") == "spot_track_orphan_blob"]
    assert len(lines) == 1, lines
    (line,) = lines
    assert line["level"] == "error"
    assert line["store"] == "documents"
    assert line["kind"] == "spot_tracks"
    assert line["key"] == media["keys"]["track"]
    assert line["track"] == str(media["track"])
    # The reason, which is the whole point of `exception` over `error`: a 403 and
    # a bucket on fire are cleaned up differently. Read as `exc_info` and not as
    # the rendered `exception`, because what `caplog` holds is the event dict
    # BEFORE the renderer — the traceback is formatted one step later, on its way
    # to stdout.
    assert line["exc_info"] is True


async def test_a_dead_store_does_not_turn_the_photo_deletion_into_a_500(media, client, blackout):
    response = client.delete(PHOTO.format(media["photo"]))

    assert response.status_code == 204, response.text


async def test_the_photo_row_is_REALLY_gone_behind_that_204(media, client, blackout, owner):
    client.delete(PHOTO.format(media["photo"]))

    assert await rows(owner, "spot_photos", media["photo"]) == 0


async def test_the_DERIVED_object_is_still_attempted_after_the_original_fails(
    media, client, blackout
):
    """The independent `except` per object, which is invisible in the diff.

    Chained, a failure on the original short-circuits the derived one: two
    orphans for the price of one. And the derived is the expensive half, because
    `stored_objects` does not union `display_key`, so no sweep can ever report
    it.
    """
    client.delete(PHOTO.format(media["photo"]))

    assert blackout.asked == [media["keys"]["photo"], media["keys"]["display"]]


async def test_both_photo_orphans_are_logged_and_they_say_which_is_which(
    media, client, blackout, caplog
):
    """Two lines, same event, told apart by `variant`.

    Same word as `_bytes_or_ghost` uses on the download side, so the two halves
    of a photo read the same whether the object was found missing or could not be
    removed.
    """
    client.delete(PHOTO.format(media["photo"]))

    lines = [line for line in log_lines(caplog) if line.get("event") == "spot_photo_orphan_blob"]
    assert len(lines) == 2, lines
    for line in lines:
        assert line["level"] == "error"
        assert line["store"] == "documents"
        assert line["kind"] == "spot_photos"
        assert line["photo"] == str(media["photo"])
    by_variant = {line["variant"]: line["key"] for line in lines}
    assert by_variant == {
        "original": media["keys"]["photo"],
        "display": media["keys"]["display"],
    }


async def test_a_track_that_does_not_exist_is_STILL_a_404(media, client, blackout):
    """What stops the fix from being «answer 204 to everything».

    The `except` covers the store and only the store: a wrong id is a wrong
    address and it has to stay one, blackout or no blackout.
    """
    response = client.delete(TRACK.format(uuid.uuid4()))

    assert response.status_code == 404, response.text


async def test_a_photo_that_does_not_exist_is_STILL_a_404(media, client, blackout):
    response = client.delete(PHOTO.format(uuid.uuid4()))

    assert response.status_code == 404, response.text


async def test_a_healthy_store_still_LOSES_the_objects_and_logs_nothing(media, client, caplog):
    """The ordinary path, with the real store and its real objects.

    Without this the whole change reads the same as «stop touching the store».
    The three objects are written first, so what is asserted is that they are
    gone afterwards and that not one orphan line was written.
    """
    from aerset_api.routes.spots import _storage

    store = _storage()
    await store.put(media["keys"]["track"], b"<gpx/>", "application/gpx+xml")
    await store.put(media["keys"]["photo"], b"jpeg", "image/jpeg")
    await store.put(media["keys"]["display"], b"webp", "image/webp")

    assert client.delete(TRACK.format(media["track"])).status_code == 204
    assert client.delete(PHOTO.format(media["photo"])).status_code == 204

    for key in media["keys"].values():
        with pytest.raises(Exception):  # noqa: B017 - `ObjetoAusente`, i.e. it is not there
            await store.get(key)

    orphans = [
        line for line in log_lines(caplog) if str(line.get("event", "")).endswith("_orphan_blob")
    ]
    assert orphans == []
