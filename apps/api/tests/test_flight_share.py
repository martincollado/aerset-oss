# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sharing ONE replay with somebody who has no account (issue #248).

The four properties the errand names, plus the two the errand implies, and every
one of them needs a database with TWO studios in front of it — with one studio
alive every answer looks correctly scoped.

**1. A studio's token does not open another studio's flight.** The public route
is the only address in this wave with no session at all, so the crossing it does
is the only crossing in the feature; it goes through 0109's definer and the
tenant it names becomes the RLS context. A token that resolved to the wrong
studio would look exactly like a token that worked.

**2. An expired link is a 404 and never a 410.** Driven on a row aged past its
window rather than on a clock we control, because what decides is `expires_at`
against `now()` in the database and a test that moved Python's clock would be
testing something else.

**3. `pilot` is absent by default.** The `includes_*` flags default to `False`
and the errand's words are «con la traza del piloto y las fotos fuera salvo
opt-in». Both halves are driven — off, and on — because a flag that is never
turned on is a flag nobody has proved does anything.

**4. No name and no serial, under ANY flag.** On the bytes of the decompressed
body, and with the pilot's name and the aircraft's serial written into the row
first, so the assertion is about absence from a body that COULD have carried
them.

It skips —never silently passes— when the database, migration 0105 or migration
**0109** is missing. 0109 is another agent's in this same wave, so this file's
skip names it: a suite that goes green because a table is not there is the
failure mode `CLAUDE.md` records for every test that talks to PostgreSQL.
"""

from __future__ import annotations

import json

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text
from test_flight_export_routes import MINE, THEIRS, make_a_flight

from aerset_api.routes.flight_share import MAX_LIVE_SHARES, MAX_SHARE_DAYS
from aerset_domain.djilog import encode_replay
from aerset_domain.enums import MemberRole
from aerset_domain.messages import refusal


@pytest_asyncio.fixture
async def share_schema(black_box_admin_engine):
    """0109's table and its definer, or a SKIP that names the migration.

    The definer is checked as well as the table because they are two halves of
    one door: `flight_shares` without `app_flight_share_by_token` is a public
    route that answers 404 to every live link — zero rows, no error, which is the
    trap this repository has written down seven times.
    """
    async with black_box_admin_engine.connect() as conn:
        table = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'flight_shares'"
                )
            )
        ).scalar_one()
        definer = (
            await conn.execute(
                text("SELECT count(*) FROM pg_proc WHERE proname = 'app_flight_share_by_token'")
            )
        ).scalar_one()
    if not table or not definer:
        pytest.skip(
            "migration 0109 is not applied (flight_shares / app_flight_share_by_token): "
            "run `alembic upgrade head`"
        )
    yield black_box_admin_engine


def unwrap(response) -> dict:
    """The body, with the compression asserted rather than assumed.

    `httpx2` decodes `Content-Encoding` itself, which is what makes this an
    assertion: a header saying `gzip` over a body that is not would raise here
    instead of in somebody's browser. `test_replay_routes.py::unwrap`'s argument.
    """
    assert response.headers["content-encoding"] == "gzip"
    return response.json()


async def make_a_share(client, flight_id: str, **body):
    return await client.post(f"/flights/{flight_id}/share", json=body)


# ---------------------------------------------------------------------------
# 1 · Creating one, and what comes back exactly once
# ---------------------------------------------------------------------------


async def test_the_token_comes_back_once_and_the_row_keeps_only_its_hash(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """A screen that could re-read a token would be a database that hands out
    working links."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="tok")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        created = await make_a_share(client, flight)
        assert created.status_code == 201, created.text
        token = created.json()["token"]
        assert token and len(token) >= 32
        assert created.json()["url"].endswith(token)

        listed = (await client.get(f"/flights/{flight}/shares")).json()
    assert [row["token"] for row in listed] == [None]
    assert [row["url"] for row in listed] == [None]

    async with share_schema.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT token_hash FROM flight_shares WHERE flight_id = CAST(:f AS uuid)"),
                {"f": flight},
            )
        ).scalar_one()
    assert token not in stored
    assert len(stored) == 64, "not a sha256 hex digest"


async def test_a_window_longer_than_a_month_is_refused(
    share_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="long")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        response = await make_a_share(client, flight, expires_in_days=MAX_SHARE_DAYS + 1)
    assert response.status_code == 422
    assert response.json()["detail"] == refusal(
        "flight_share.window_too_long", "es", max=MAX_SHARE_DAYS
    )


async def test_a_flight_with_no_black_box_cannot_be_shared(
    share_schema, black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    """A 422 with a key and not a 404: the flight IS there and the person is
    looking at it."""
    import uuid

    tenant = black_box_studios["tenants"][0]
    equipment_id, flight_id = uuid.uuid4(), uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini', 'SN-NOBB', 249, 'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', 6)"
            ),
            {"id": flight_id, "t": tenant, "e": equipment_id},
        )
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        response = await make_a_share(client, str(flight_id))
    assert response.status_code == 422
    assert response.json()["detail"] == refusal("flight_share.no_telemetry", "es")


async def test_a_flight_cannot_carry_more_live_links_than_a_person_can_remember(
    share_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="many")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        for _ in range(MAX_LIVE_SHARES):
            assert (await make_a_share(client, flight)).status_code == 201
        refused = await make_a_share(client, flight)
        assert refused.status_code == 422
        assert refused.json()["detail"] == refusal(
            "flight_share.too_many", "es", max=MAX_LIVE_SHARES
        )
        # Revoking one makes room: what is bounded is what is OPEN, not what has
        # ever existed.
        listed = (await client.get(f"/flights/{flight}/shares")).json()
        assert (
            await client.delete(f"/flights/{flight}/share/{listed[0]['id']}")
        ).status_code == 204
        assert (await make_a_share(client, flight)).status_code == 201


async def test_a_member_who_cannot_see_the_pilot_series_cannot_share_it(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """The rule is decided against the CREATOR and frozen on the row: a flag
    cannot widen what its author was allowed to hand over."""
    tenant = black_box_studios["tenants"][0]
    colleague = black_box_studios["users"][1]
    flight = await make_a_flight(share_schema, tenant, tag="nopilot", pilot=True)
    async with as_(black_box_engine, tenant, colleague, role=MemberRole.MEMBER) as client:
        refused = await make_a_share(client, flight, includes_pilot=True)
        assert refused.status_code == 404
        # And the same person may share the flight WITHOUT it.
        assert (await make_a_share(client, flight)).status_code == 201


# ---------------------------------------------------------------------------
# 2 · The public route
# ---------------------------------------------------------------------------


async def test_a_live_token_paints_the_flight_and_nothing_else(
    share_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="open", pilot=True)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        token = (await make_a_share(client, flight)).json()["token"]
        response = await client.get(f"/public/replay/{token}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = unwrap(response)
    assert body["contract"] == "replay.v1"
    assert len(body["lat"]) == body["point_count"] == 8
    assert body["series"]["height"]
    assert body["events"][0]["code"] == "rth-open"
    assert body["flight"]["aircraft_name"] == "Mini 3 Pro"
    assert body["share"]["includes_pilot"] is False


async def test_the_pilot_series_and_the_photos_are_out_by_DEFAULT(
    share_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="default", pilot=True)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        token = (await make_a_share(client, flight)).json()["token"]
        body = unwrap(await client.get(f"/public/replay/{token}"))
    assert body["pilot"] is None
    assert body["photos"] == []


async def test_the_two_opt_ins_really_do_something(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """A flag that is never turned on is a flag nobody has proved does anything."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="optin", pilot=True)
    async with as_(
        black_box_engine, tenant, black_box_studios["users"][0], role=MemberRole.OWNER
    ) as client:
        token = (
            await make_a_share(client, flight, includes_pilot=True, includes_photos=True)
        ).json()["token"]
        body = unwrap(await client.get(f"/public/replay/{token}"))
    assert body["pilot"]["lat"] and body["pilot"]["lon"]
    assert len(body["photos"]) == 1
    # THE BYTES HAVE A DOOR SINCE #246, and it is under this same token.
    #
    # Until that issue this line asserted the opposite — `"url" not in …` — with
    # the reason written beside it: «there is no session here, so a link would be
    # either a 404 or a second public surface nobody asked for». The first half
    # was true and the second is what got revisited: a marker with no image is a
    # pin the reader cannot open, on the one screen where the photo IS the thing
    # being shared. It is not a second surface — it is this one, same token, same
    # expiry, same revoke button, same four refusals.
    assert body["photos"][0]["url"] == f"/v1/public/replay/{token}/photos/{body['photos'][0]['id']}"


async def test_the_public_photo_ROUTE_serves_the_bytes_under_the_same_token(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """The link's own door onto the JPEG (#246), driven end to end.

    It follows the `url` the payload composed rather than building one here: what
    is being proved is that the address the page will follow is the address that
    answers, and a hand-written path would prove the path this test wrote.
    """
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="bytes", pilot=False)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        token = (await make_a_share(client, flight, includes_photos=True)).json()["token"]
        body = unwrap(await client.get(f"/public/replay/{token}"))
        response = await client.get(body["photos"][0]["url"].removeprefix("/v1"))
    # The object was never written, so this is the GHOST branch — which is the
    # one that proves the token and the flag were accepted and the row was found:
    # a refused token answers the share's own 404 and this one names the file.
    assert response.status_code == 404, response.text
    assert "no está en el almacén" in response.json()["detail"]


async def test_a_share_WITHOUT_the_photos_has_no_door_onto_them(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """The flag is read from the ROW on every call, never carried in the address.

    The id is taken from a share that DOES include the photos, so what is being
    driven is a real photo of that same flight through a link that did not ask
    for them — not a made-up id, which any route refuses.
    """
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="noflag", pilot=False)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with_photos = (await make_a_share(client, flight, includes_photos=True)).json()["token"]
        photo_id = unwrap(await client.get(f"/public/replay/{with_photos}"))["photos"][0]["id"]
        without = (await make_a_share(client, flight, includes_photos=False)).json()["token"]
        response = await client.get(f"/public/replay/{without}/photos/{photo_id}")
    assert response.status_code == 404, response.text
    # The SHARE's own refusal and not the photo's: «no encontramos ese enlace»,
    # which is word for word what an invented, expired or revoked token gets.
    # «This link is real and the photos are not in it» is a fact about a studio
    # that a stranger has not been given, and the two sentences are what keeps
    # the five ways of not being served indistinguishable.
    assert response.json()["detail"].startswith("No encontramos ese enlace")


async def test_an_invented_token_gets_no_photo_either(
    share_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="nobody", pilot=False)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        token = (await make_a_share(client, flight, includes_photos=True)).json()["token"]
        photo_id = unwrap(await client.get(f"/public/replay/{token}"))["photos"][0]["id"]
        response = await client.get(f"/public/replay/no-es-un-token/photos/{photo_id}")
    assert response.status_code == 404, response.text
    assert response.json()["detail"].startswith("No encontramos ese enlace")


@pytest.mark.parametrize("opt_in", (False, True))
async def test_no_name_of_a_person_and_no_serial_under_any_flag(
    share_schema, black_box_engine, black_box_studios, opt_in: bool
) -> None:
    """On the BYTES of the decompressed body, over a flight whose row really
    carries both — otherwise the absence proves nothing."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="quiet", pilot=True)
    async with as_(
        black_box_engine, tenant, black_box_studios["users"][0], role=MemberRole.OWNER
    ) as client:
        token = (
            await make_a_share(client, flight, includes_pilot=opt_in, includes_photos=opt_in)
        ).json()["token"]
        response = await client.get(f"/public/replay/{token}")
    # `response.text`, because httpx2 already undid the `Content-Encoding` — which
    # `unwrap` is what asserts. What is wanted here is the DECOMPRESSED bytes as a
    # string, so the absence is checked against what a reader really sees.
    raw = response.text
    assert "Piloto quiet" not in raw, "the pilot's name reached a public body"
    assert "SN-quiet" not in raw, "the aircraft's serial reached a public body"
    assert "Playa quiet" not in raw, "the place typed by the studio reached a public body"
    # And the shape really is the narrow one: no key of `replay.v1` beyond what
    # the allow-list names, plus what this route adds.
    assert set(json.loads(raw)) <= {
        "contract",
        "point_count",
        "sample_hz",
        "t_ms",
        "lat",
        "lon",
        "series",
        "flight",
        "events",
        "photos",
        "media",
        "pilot",
        "share",
    }


async def test_a_revoked_token_is_a_404_with_a_noun(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """Never a 410: «this used to be here» confirms the flight exists, which is
    the whole of what a share link protects."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="revoked")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        created = (await make_a_share(client, flight)).json()
        assert (await client.delete(f"/flights/{flight}/share/{created['id']}")).status_code == 204
        # Idempotent: a state you can reach twice is not an address that is wrong.
        assert (await client.delete(f"/flights/{flight}/share/{created['id']}")).status_code == 204
        response = await client.get(f"/public/replay/{created['token']}")
    assert response.status_code == 404
    assert "410" not in str(response.status_code)


async def test_an_expired_token_is_a_404(share_schema, black_box_engine, black_box_studios) -> None:
    """Aged in the DATABASE and not on Python's clock: what decides is
    `expires_at` against `now()`, and moving a clock here would test something
    else."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="expired")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        created = (await make_a_share(client, flight, expires_in_days=1)).json()
    async with share_schema.begin() as conn:
        await conn.execute(
            text(
                "UPDATE flight_shares SET expires_at = now() - INTERVAL '1 minute' "
                "WHERE id = CAST(:s AS uuid)"
            ),
            {"s": created["id"]},
        )
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        assert (await client.get(f"/public/replay/{created['token']}")).status_code == 404


async def test_an_invented_token_is_the_same_404(
    share_schema, black_box_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        response = await client.get("/public/replay/" + "z" * 43)
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 3 · The frontier
# ---------------------------------------------------------------------------


async def test_one_studios_token_does_not_open_the_other_studios_flight(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """The public route is the only address in this feature that crosses a studio,
    so this is the assertion the whole design is for. Both studios have a live
    link, and each one paints its own flight and nothing of the other's."""
    mine, theirs = black_box_studios["tenants"]
    ours = await make_a_flight(share_schema, mine, tag="mineshare", coords=MINE)
    hers = await make_a_flight(share_schema, theirs, tag="theirshare", coords=THEIRS)

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        my_token = (await make_a_share(client, ours)).json()["token"]
        # And a studio cannot even create a link over a flight that is not theirs.
        assert (await make_a_share(client, hers)).status_code == 404
    async with as_(black_box_engine, theirs, black_box_studios["users"][1]) as client:
        their_token = (await make_a_share(client, hers)).json()["token"]

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        mine_body = (await client.get(f"/public/replay/{my_token}")).text
        theirs_body = (await client.get(f"/public/replay/{their_token}")).text
    assert "43.4623" in mine_body and "37.3891" not in mine_body
    assert "37.3891" in theirs_body and "43.4623" not in theirs_body


async def test_a_studio_cannot_list_or_revoke_another_studios_links(
    share_schema, black_box_engine, black_box_studios
) -> None:
    mine, theirs = black_box_studios["tenants"]
    ours = await make_a_flight(share_schema, mine, tag="listmine")
    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        created = (await make_a_share(client, ours)).json()
    async with as_(black_box_engine, theirs, black_box_studios["users"][1]) as client:
        assert (await client.get(f"/flights/{ours}/shares")).status_code == 404
        assert (await client.delete(f"/flights/{ours}/share/{created['id']}")).status_code == 404


async def test_deleting_the_black_box_leaves_the_link_saying_nothing(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """A live link with nothing behind it answers the same 404 the token gets: a
    shared replay that said «this flight lost its telemetry» would be a shared
    replay that says the flight is there."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="gone")
    async with as_(
        black_box_engine, tenant, black_box_studios["users"][0], role=MemberRole.OWNER
    ) as client:
        token = (await make_a_share(client, flight)).json()["token"]
        assert (await client.delete(f"/flights/{flight}/telemetry")).status_code == 204
        assert (await client.get(f"/public/replay/{token}")).status_code == 404


async def test_the_flag_series_travel_as_booleans_here_TOO(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """`isPhoto` and `isVideo` are `u8` in the blob and `boolean` on the wire, and
    the SAME screen paints a member's replay and a shared one.

    Serving `1.0` here and `true` there would be the `warning`/`warn` seam of #243
    all over again — two halves that disagree about one column, with no error
    anywhere and the markers simply missing. So the public route runs the member
    route's own `_flags_are_booleans` rather than a second conversion.

    `isinstance` and not `==`, for `test_replay_routes.py`'s reason: in Python
    `0.0 == False`, so comparing the lists would pass over floats and prove
    nothing.
    """
    import uuid

    tenant = black_box_studios["tenants"][0]
    flight_id, equipment_id = uuid.uuid4(), uuid.uuid4()
    async with share_schema.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, model, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'Flags', 249, 'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', 6)"
            ),
            {"id": flight_id, "t": tenant, "e": equipment_id},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_telemetry "
                "(flight_id, tenant_id, sample_hz, point_count, blob) "
                "VALUES (:f, :t, 10.0, 4, :blob)"
            ),
            {
                "f": flight_id,
                "t": tenant,
                "blob": encode_replay(
                    t_ms=[0, 100, 200, 300],
                    lat=[MINE[0]] * 4,
                    lon=[MINE[1]] * 4,
                    series={"isPhoto": [0, 1, 0, 0], "isVideo": [0, 0, 1, 1]},
                    sample_hz=10.0,
                ),
            },
        )
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        token = (await make_a_share(client, str(flight_id))).json()["token"]
        body = unwrap(await client.get(f"/public/replay/{token}"))
    for name, expected in (
        ("isPhoto", [False, True, False, False]),
        ("isVideo", [False, False, True, True]),
    ):
        got = body["series"][name]
        assert all(isinstance(v, bool) for v in got), f"{name} travelled as {got}"
        assert got == expected


async def test_the_link_handed_out_is_the_page_on_the_public_host(
    share_schema, black_box_engine, black_box_studios
) -> None:
    """The URL the dialog copies opens the PAGE, not the API. Found by the blog
    pass of wave 67 (#234): `/v1/public/replay/{token}` was copied verbatim and
    a client got JSON. The host is `public_site_url`, like an invitation's link.
    """
    from aerset_api.config import get_settings

    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(share_schema, tenant, tag="page")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        created = await make_a_share(client, flight)
    assert created.status_code == 201, created.text
    body = created.json()
    site = get_settings().public_site_url.rstrip("/")
    assert body["url"] == f"{site}/p/vuelo/{body['token']}", body["url"]
    assert "/v1/" not in body["url"]
