# SPDX-License-Identifier: AGPL-3.0-or-later
"""The photos and videos of the CARD, matched to a flight (migration 0155).

Through the real ASGI stack, as the `aerset_app` role with the tenant's RLS
context really set (`black_box.as_`), against two studios alive at once. What is
pinned:

1. **What is kept is small**: a moment, maybe a place, and a thumbnail the API
   READS before storing — WebP or JPEG, ≤ 480 px, ≤ 64 KiB. An original is
   refused, whatever the client claims.
2. **The record's clock is the authority**: a file outside the flight's window is
   «otro vuelo», a flight with no black box has nothing to match against.
3. **It is the studio's and nobody else's**: another studio sees nothing, by the
   list, the replay, the thumbnail or a shared link minted without the photos.
4. **It goes away with what it hangs from**: «quitar», «quitar todas», the black
   box, the flight and the account — rows first, then the object.
5. **The sweep sees it**: `app_platform_stored_objects()` names the thumbnail.

It skips — never silently passes — without the database or migration 0155.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text
from test_flight_export_routes import make_a_flight

from aerset_api.config import get_settings
from aerset_api.routes.flight_media import (
    MAX_PER_FLIGHT,
    THUMB_MAX_BYTES,
    THUMB_MAX_PX,
    WINDOW_GRACE_MS,
    image_size,
)
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.storage import ObjetoAusente, get_storage


def _store():
    """The store the API under test writes to, read from the SAME settings."""
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


def webp(width: int = 320, height: int = 180, pad: int = 64) -> bytes:
    """A WebP the API's reader accepts: RIFF/WEBP with a VP8X canvas. Synthetic."""
    body = b"VP8X" + (10).to_bytes(4, "little") + b"\0\0\0\0"
    body += (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    body += b"\0" * pad
    return b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WEBP" + body


def jpeg(width: int, height: int) -> bytes:
    """SOI + a SOF0 with the size + EOI. Enough for a header reader."""
    sof = b"\xff\xc0" + (17).to_bytes(2, "big") + b"\x08"
    sof += height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x03" + b"\0" * 9
    return b"\xff\xd8" + sof + b"\xff\xd9"


@pytest_asyncio.fixture
async def media_schema(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'flight_media'"
                )
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0155 is not applied (flight_media): run `alembic upgrade head`")
    yield black_box_admin_engine


async def add(
    client, flight: str, *, name="DJI_0001.JPG", kind="photo", t_ms=300, thumb=None, **extra
):
    data = {
        "kind": kind,
        "filename": name,
        "t_ms": str(t_ms),
        **{k: str(v) for k, v in extra.items()},
    }
    files = {"thumb": ("thumb.webp", thumb, "image/webp")} if thumb is not None else None
    return await client.post(f"/flights/{flight}/media", data=data, files=files)


async def thumb_key(engine, media_id: str) -> str | None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', false)"))
        return (
            await conn.execute(
                text("SELECT thumb_key FROM flight_media WHERE id = :m"), {"m": media_id}
            )
        ).scalar_one_or_none()


async def exists(key: str) -> bool:
    try:
        await _store().get(key)
        return True
    except ObjetoAusente:
        return False


# ---------------------------------------------------------------------------
# 1 · What is kept
# ---------------------------------------------------------------------------


def test_the_header_reader_knows_the_two_formats_and_nothing_else() -> None:
    assert image_size(webp(320, 180)) == ("image/webp", 320, 180)
    assert image_size(jpeg(240, 135)) == ("image/jpeg", 240, 135)
    assert image_size(b"\x89PNG\r\n\x1a\n" + b"\0" * 40) is None
    assert image_size(b"") is None


async def test_a_photo_is_matched_with_its_thumbnail_and_rides_in_the_replay(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="card")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await add(
            client,
            flight,
            name="C:\\fakepath\\DJI_0001.JPG",
            thumb=webp(),
            lat="43.46",
            lon="-3.81",
            position_source="camera",
            captured_local="2026-05-14T10:00:12.345",
            clock_offset_ms="1234",
        )
        assert r.status_code == 201, r.text
        row = r.json()
        # The path a browser may send is never kept: only the bare name.
        assert row["filename"] == "DJI_0001.JPG"
        assert row["thumb_url"] == f"/v1/flights/{flight}/media/{row['id']}/thumb"
        assert row["captured_local"] == "2026-05-14T10:00:12.345000"

        listed = (await client.get(f"/flights/{flight}/media")).json()
        assert [m["id"] for m in listed] == [row["id"]]
        replay = (await client.get(f"/flights/{flight}/telemetry")).json()
        assert replay["media"][0]["id"] == row["id"]

        image = await client.get(row["thumb_url"].removeprefix("/v1"))
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/webp"
        assert image.headers["cache-control"] == "no-store"
        assert image.content == webp()


async def test_a_video_keeps_its_length_and_a_file_without_a_thumbnail_still_marks_its_moment(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="clip")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await add(
            client, flight, name="DJI_0002.MP4", kind="video", t_ms=100, duration_ms=60_000
        )
        assert r.status_code == 201, r.text
        assert r.json()["duration_ms"] == 60_000
        assert r.json()["thumb_url"] is None
        # A length on a photo is nonsense, said with its key.
        bad = await add(client, flight, name="DJI_0003.JPG", duration_ms=5_000)
        assert bad.status_code == 422
        assert bad.json()["code"] == "flight_media.bad_moment"


@pytest.mark.parametrize(
    ("thumb", "code"),
    [
        (b"\0" * (THUMB_MAX_BYTES + 1), "flight_media.thumbnail_too_big"),
        (webp(THUMB_MAX_PX + 1, 200), "flight_media.thumbnail_not_an_image"),
        (jpeg(4000, 3000), "flight_media.thumbnail_not_an_image"),
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 100, "flight_media.thumbnail_not_an_image"),
    ],
    ids=["too-heavy", "too-wide-webp", "an-original", "png"],
)
async def test_an_original_or_anything_that_is_not_a_small_image_is_refused(
    media_schema, black_box_engine, black_box_studios, thumb, code
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="big")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await add(client, flight, thumb=thumb)
        assert r.status_code == 422, r.text
        assert r.json()["code"] == code
        assert (await client.get(f"/flights/{flight}/media")).json() == []


# ---------------------------------------------------------------------------
# 2 · The record's clock decides
# ---------------------------------------------------------------------------


async def test_a_file_outside_the_record_is_another_flights(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="window")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        # The fixture's record ends at 700 ms; the grace reaches a minute past it.
        late = await add(client, flight, t_ms=700 + WINDOW_GRACE_MS + 1)
        assert late.status_code == 422
        assert late.json()["code"] == "flight_media.outside_the_flight"
        # Inside the grace it is kept, clamped to the record's last sample.
        edge = await add(client, flight, name="DJI_0009.JPG", t_ms=700 + WINDOW_GRACE_MS)
        assert edge.status_code == 201
        assert edge.json()["t_ms"] == 700


async def test_not_a_card_file_a_flight_without_a_black_box_and_the_same_file_twice(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="rules")
    async with media_schema.begin() as conn:
        typed = uuid.uuid4()
        equipment = (
            await conn.execute(
                text("SELECT equipment_id FROM flights WHERE id = :f"), {"f": flight}
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', 5)"
            ),
            {"id": typed, "t": tenant, "e": equipment},
        )
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        wrong = await add(client, flight, name="notes.txt")
        assert wrong.json()["code"] == "flight_media.not_a_card_file"
        mismatch = await add(client, flight, name="DJI_0001.MP4", kind="photo")
        assert mismatch.json()["code"] == "flight_media.not_a_card_file"
        typed_by_hand = await add(client, str(typed))
        assert typed_by_hand.json()["code"] == "flight_media.no_telemetry"
        assert (await add(client, flight)).status_code == 201
        twice = await add(client, flight)
        assert twice.status_code == 409
        assert twice.json()["code"] == "flight_media.already_matched"


async def test_the_ceiling_per_flight(media_schema, black_box_engine, black_box_studios) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="ceiling")
    async with media_schema.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO flight_media (flight_id, tenant_id, kind, filename, t_ms) "
                "SELECT :f, :t, 'photo', 'DJI_' || g || '.JPG', 0 FROM generate_series(1, :n) g"
            ),
            {"f": flight, "t": tenant, "n": MAX_PER_FLIGHT},
        )
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await add(client, flight, name="DJI_X.JPG")
        assert r.status_code == 422
        assert r.json()["code"] == "flight_media.too_many"


# ---------------------------------------------------------------------------
# 3 · The studio's and nobody else's
# ---------------------------------------------------------------------------


async def test_another_studio_sees_nothing_by_any_door(
    media_schema, black_box_engine, black_box_studios
) -> None:
    mine, theirs = black_box_studios["tenants"]
    flight = await make_a_flight(media_schema, mine, tag="iso")
    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        row = (await add(client, flight, thumb=webp())).json()
    async with as_(black_box_engine, theirs, black_box_studios["users"][2]) as client:
        assert (await client.get(f"/flights/{flight}/media")).status_code == 404
        assert (await client.get(f"/flights/{flight}/media/{row['id']}/thumb")).status_code == 404
        assert (await client.delete(f"/flights/{flight}/media/{row['id']}")).status_code == 404
        assert (await add(client, flight, name="DJI_7.JPG")).status_code == 404
    # And the row is still there, as its owner sees it.
    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        assert len((await client.get(f"/flights/{flight}/media")).json()) == 1


async def test_any_member_may_add_and_remove(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="member")
    async with as_(
        black_box_engine, tenant, black_box_studios["users"][1], role=MemberRole.MEMBER
    ) as client:
        row = (await add(client, flight)).json()
        assert (await client.delete(f"/flights/{flight}/media/{row['id']}")).status_code == 204


async def test_a_shared_link_carries_them_only_when_minted_with_the_photos(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="shared")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        row = (await add(client, flight, thumb=webp())).json()
        with_photos = (
            await client.post(f"/flights/{flight}/share", json={"includes_photos": True})
        ).json()["token"]
        without = (await client.post(f"/flights/{flight}/share", json={})).json()["token"]

        opened = (await client.get(f"/public/replay/{with_photos}")).json()
        assert [m["id"] for m in opened["media"]] == [row["id"]]
        # The file's NAME stays home: it is the person's, not the flight's.
        assert opened["media"][0]["filename"] == ""
        door = opened["media"][0]["thumb_url"]
        assert door == f"/v1/public/replay/{with_photos}/media/{row['id']}/thumb"
        image = await client.get(door.removeprefix("/v1"))
        assert image.status_code == 200
        assert image.content == webp()

        closed = (await client.get(f"/public/replay/{without}")).json()
        assert closed["media"] == []
        refused = await client.get(f"/public/replay/{without}/media/{row['id']}/thumb")
        assert refused.status_code == 404


# ---------------------------------------------------------------------------
# 4 · It goes away with what it hangs from
# ---------------------------------------------------------------------------


async def test_remove_one_and_remove_all_take_the_rows_and_then_the_objects(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="remove")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        first = (await add(client, flight, name="DJI_1.JPG", thumb=webp())).json()
        second = (await add(client, flight, name="DJI_2.JPG", thumb=webp())).json()
        keys = [await thumb_key(media_schema, m["id"]) for m in (first, second)]
        assert all(keys) and all([await exists(k) for k in keys])

        assert (await client.delete(f"/flights/{flight}/media/{first['id']}")).status_code == 204
        assert not await exists(keys[0])
        assert await exists(keys[1])
        # An address that names nothing is wrong, and says so.
        assert (await client.delete(f"/flights/{flight}/media/{first['id']}")).status_code == 404

        assert (await client.delete(f"/flights/{flight}/media")).status_code == 204
        assert not await exists(keys[1])
        assert (await client.get(f"/flights/{flight}/media")).json() == []
        # A set that is already empty is a legitimate end state.
        assert (await client.delete(f"/flights/{flight}/media")).status_code == 204


async def test_the_black_box_and_the_flight_take_them_with_them(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    box = await make_a_flight(media_schema, tenant, tag="box")
    whole = await make_a_flight(media_schema, tenant, tag="whole")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        in_box = (await add(client, box, thumb=webp())).json()
        in_flight = (await add(client, whole, thumb=webp())).json()
        box_key = await thumb_key(media_schema, in_box["id"])
        flight_key = await thumb_key(media_schema, in_flight["id"])

        assert (await client.delete(f"/flights/{box}/telemetry")).status_code == 204
        assert (await client.delete(f"/flights/{whole}")).status_code == 204

    assert box_key and flight_key
    assert await thumb_key(media_schema, in_box["id"]) is None
    assert await thumb_key(media_schema, in_flight["id"]) is None
    assert not await exists(box_key)
    assert not await exists(flight_key)


async def test_the_account_deletion_hands_the_thumbnails_back(
    media_schema, black_box_engine, black_box_studios
) -> None:
    """`app_delete_account()` names the keys, read inside its switch (0155)."""
    tenant = black_box_studios["tenants"][1]
    user = black_box_studios["users"][2]
    flight = await make_a_flight(media_schema, tenant, tag="account")
    async with as_(black_box_engine, tenant, user) as client:
        row = (await add(client, flight, thumb=webp())).json()
    key = await thumb_key(media_schema, row["id"])
    async with media_schema.connect() as conn:
        undone = await conn.begin()
        await conn.execute(
            text(
                'INSERT INTO member (id, "organizationId", "userId", role, "createdAt") '
                "VALUES (:id, :o, :u, 'owner', now())"
            ),
            {"id": f"m-{uuid.uuid4().hex[:8]}", "o": tenant, "u": user},
        )
        handed = (
            await conn.execute(
                text("SELECT claves_de_fichero FROM app_delete_account(:u)"), {"u": user}
            )
        ).scalar_one()
        # Undone: the fixture owns these rows and deletes them itself.
        await undone.rollback()
    assert key in handed


# ---------------------------------------------------------------------------
# 5 · The sweep sees it
# ---------------------------------------------------------------------------


async def test_the_orphan_sweep_sees_the_thumbnail(
    media_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(media_schema, tenant, tag="sweep")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        row = (await add(client, flight, thumb=webp())).json()
    key = await thumb_key(media_schema, row["id"])
    async with media_schema.connect() as conn:
        seen = (
            await conn.execute(
                text(
                    "SELECT kind, tenant_id FROM app_platform_stored_objects() "
                    "WHERE storage_key = :k"
                ),
                {"k": key},
            )
        ).all()
    assert [(k, t) for k, t in seen] == [("flight_media", tenant)]
