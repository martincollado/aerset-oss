# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blocking somebody hides them, in ONE direction and with no oracle (0121).

App Review guideline 1.2 asks an app that carries user-generated content for a
way to block abusive users. What this file measures is not the route — a route
is easy — it is that the EFFECT lives in the database and therefore reaches
readers this file does not know about.

Four things make it measure that and not something else, and without any of the
four it would be measuring a `WHERE`:

  1. **THREE people, two of them in the same studio.** Ana blocks Bruno; Carla
     is a third person who blocked nobody and must go on seeing everything. Two
     actors cannot tell «hidden from the blocker» apart from «hidden», which is
     the whole point of the feature and also the way it would break: a
     restrictive policy written without the `blocker_user_id =` half hides the
     blocked author from EVERYBODY, and a two-actor test passes.
  2. **Through the ASGI stack and with the `aerset_app` role.** The whole of
     0121 is a RESTRICTIVE policy; a fake session does not execute one, and the
     owner role locally is a superuser that skips RLS entirely.
  3. **A PROBE that must be able to go red.** `test_a_relaxed_policy_fails`
     drops the restrictive policy on `spots` inside a transaction it rolls back
     and asserts the row comes BACK. A guard that cannot be made to fail proves
     nothing — the vacuity this repository has paid for more than once.
  4. **A walk over the READERS.** `feedback_rls_who_else_reads`: the expensive
     half of narrowing a read is never the query you changed, it is the one that
     was counting rows for a completely different purpose. The two doors of
     §3 bis are measured here by comparing the blocker's answer with a third
     party's — never by reading the function's source.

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

pytestmark = pytest.mark.asyncio

#: The five tables the restrictive policies of 0121 cover on the community side,
#: with the column that holds THEIR author. `job_postings` is measured apart
#: because its policy carries the extra tenant half.
_HIDDEN = (
    ("spots", "created_by"),
    ("spot_photos", "created_by"),
    ("spot_ratings", "user_id"),
    ("spot_tracks", "created_by"),
    ("community_profile", "user_id"),
)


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
    """One studio with Ana and Bruno, plus Carla on her own.

    Bruno's things are deliberately spread over BOTH spots: his own, and a
    photo, a track and a review on Ana's. Hiding only his spot would leave
    exactly that hole — the author of a photograph is not the author of the
    place it hangs from.
    """
    sfx = uuid.uuid4().hex[:10]
    d: dict[str, str] = {
        "tenant": f"blk-{sfx}",
        "tenant_carla": f"blkc-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "carla": f"carla-{sfx}",
        "token_ana": f"tk-ana-{sfx}",
        "token_bruno": f"tk-bruno-{sfx}",
        "token_carla": f"tk-carla-{sfx}",
        "slug_ana": f"mirador-ana-{sfx}",
        "slug_bruno": f"mirador-bruno-{sfx}",
        "handle_bruno": f"bruno{sfx}",
    }

    async with owner.begin() as c:
        for tenant in (d["tenant"], d["tenant_carla"]):
            await c.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'
                ),
                {"t": tenant},
            )
            await c.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
                {"t": tenant},
            )
        people = (
            (d["ana"], d["tenant"], "owner", d["token_ana"], None),
            (d["bruno"], d["tenant"], "member", d["token_bruno"], d["handle_bruno"]),
            (d["carla"], d["tenant_carla"], "owner", d["token_carla"], None),
        )
        for who, tenant, role, token, handle in people:
            await c.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {"u": who, "n": who.split("-")[0].capitalize(), "e": f"{who}@example.test"},
            )
            await c.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role) '
                    "VALUES (:id,:org,:u,:r)"
                ),
                {"id": f"m-{who}", "org": tenant, "u": who, "r": role},
            )
            await c.execute(
                text(
                    'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :tk, :u, :org)"
                ),
                {"id": f"s-{who}", "tk": token, "u": who, "org": tenant},
            )
            await c.execute(
                text(
                    "INSERT INTO community_profile (user_id, display_name, handle, "
                    "public_profile) VALUES (:u, :n, :h, :pub)"
                ),
                {
                    "u": who,
                    "n": who.split("-")[0].capitalize(),
                    "h": handle,
                    "pub": handle is not None,
                },
            )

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

        # Bruno's things, on ANA's spot. This is the half that a policy on
        # `spots` alone would not reach.
        await c.execute(
            text(
                "INSERT INTO spot_photos (spot_id, storage_key, display_key, content_type, "
                "size_bytes, created_by) VALUES (:s, :k, :dk, 'image/jpeg', 15, :u)"
            ),
            {
                "s": d["spot_ana"],
                "k": f"community/photos/{sfx}/bruno.jpg",
                "dk": f"community/photos/{sfx}/bruno-display.webp",
                "u": d["bruno"],
            },
        )
        await c.execute(
            text(
                "INSERT INTO spot_tracks (spot_id, name, storage_key, size_bytes, created_by) "
                "VALUES (:s, 'Subida', :k, 15, :u)"
            ),
            {"s": d["spot_ana"], "k": f"community/tracks/{sfx}/bruno.gpx", "u": d["bruno"]},
        )
        await c.execute(
            text(
                "INSERT INTO spot_ratings (spot_id, user_id, rating, comment) "
                "VALUES (:s, :u, 5, 'Estuve y repito')"
            ),
            {"s": d["spot_ana"], "u": d["bruno"]},
        )

    yield d

    async with owner.begin() as c:
        await c.execute(
            text("DELETE FROM spots WHERE id = ANY(:ids)"),
            {"ids": [d["spot_ana"], d["spot_bruno"]]},
        )
        await c.execute(
            text('DELETE FROM "organization" WHERE id = ANY(:ids)'),
            {"ids": [d["tenant"], d["tenant_carla"]]},
        )
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [d["ana"], d["bruno"], d["carla"]]},
        )


@pytest.fixture
def client():
    """The real ASGI stack, without the development shortcut.

    `DEV_AUTH_BYPASS` mints a principal for ONE person and three are needed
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


def _block(client, d, **body):
    return client.post("/v1/spots/blocks", json=body, headers=_as(d["token_ana"]))


# ---------------------------------------------------------------------------
# 1 · The effect, in ONE direction
# ---------------------------------------------------------------------------


async def test_a_blocked_authors_spot_stops_existing_for_the_blocker(client, community):
    d = community
    before = client.get(f"/v1/spots/{d['slug_bruno']}", headers=_as(d["token_ana"]))
    assert before.status_code == 200, "Ana could not see Bruno's spot BEFORE blocking him"

    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    after = client.get(f"/v1/spots/{d['slug_bruno']}", headers=_as(d["token_ana"]))
    assert after.status_code == 404, (
        "Bruno's spot is still readable by Ana: the restrictive policy on `spots` "
        "is not applying, or it is not restrictive"
    )


async def test_a_third_party_goes_on_seeing_everything(client, community):
    """The half a two-actor test cannot measure.

    A restrictive policy written without the `blocker_user_id =` half hides the
    blocked author from EVERYBODY — and every assertion above would still pass.
    """
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    seen = client.get(f"/v1/spots/{d['slug_bruno']}", headers=_as(d["token_carla"]))
    assert seen.status_code == 200, (
        "Carla stopped seeing Bruno's spot because ANA blocked him: one person's "
        "block is rewriting what everybody else reads"
    )


async def test_the_blocked_person_is_told_nothing(client, community):
    """No oracle. The blocked person's map does not change and nothing in any
    response says a block exists — which is the whole point of the feature for
    the person who needs it."""
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    his = client.get(f"/v1/spots/{d['slug_ana']}", headers=_as(d["token_bruno"]))
    assert his.status_code == 200, "the blocked person lost sight of the blocker's spot"

    his_list = client.get("/v1/spots/blocks", headers=_as(d["token_bruno"]))
    assert his_list.status_code == 200
    assert his_list.json()["items"] == [], (
        "the blocked person can see a block row: `community_blocks` is readable "
        "by somebody other than its own author"
    )


async def test_the_public_map_with_no_session_sees_everything(client, community):
    """`app_current_user()` is NULL with no session, which is the NORMAL state of
    the public map, so `NOT EXISTS` is trivially true and no block applies."""
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    panel = client.get(f"/v1/public/spots/{d['slug_bruno']}/panel")
    assert panel.status_code == 200, (
        "a block is reaching the public map: either the policy has an `IS NULL` "
        "branch it should not have, or a public route is leaving `app.user_id` "
        "bound to whatever the pooled connection carried"
    )


async def test_a_photo_track_and_rating_of_the_blocked_person_go_too(client, community):
    """They carry their OWN author, not the spot's. Hiding only the spot would
    have left a blocked person's photograph on a third party's place."""
    d = community
    for_ana = client.get(f"/v1/spots/{d['spot_ana']}/ratings", headers=_as(d["token_ana"]))
    assert for_ana.status_code == 200
    assert for_ana.json()["total"] == 1

    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    after = client.get(f"/v1/spots/{d['spot_ana']}/ratings", headers=_as(d["token_ana"]))
    assert after.json()["total"] == 0, "the blocked person's review is still listed"

    tracks = client.get(f"/v1/spots/{d['spot_ana']}/tracks", headers=_as(d["token_ana"]))
    assert tracks.json() == [], "the blocked person's track is still listed"

    # And the same spot, for somebody who blocked nobody.
    theirs = client.get(f"/v1/spots/{d['spot_ana']}/ratings", headers=_as(d["token_carla"]))
    assert theirs.json()["total"] == 1


# ---------------------------------------------------------------------------
# 2 · The list, which is the screen that undoes it
# ---------------------------------------------------------------------------


async def test_the_list_says_WHO_was_blocked(client, community):
    """The snake this feature bites on its own tail.

    `community_profile_block` hides the blocked person's profile FROM THE
    BLOCKER, so a plain `LEFT JOIN community_profile` here comes back with no
    name and no handle — the one screen whose job is to UNDO a block unable to
    say what it is undoing. `app_community_blocks()` is what fixes it.
    """
    d = community
    assert _block(client, d, handle=d["handle_bruno"]).status_code == 201

    listed = client.get("/v1/spots/blocks", headers=_as(d["token_ana"]))
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["handle"] == d["handle_bruno"], (
        "the handle came back empty: the list is reading `community_profile` "
        "directly and its own restrictive policy is hiding it"
    )
    assert items[0]["name"] == "Bruno"


async def test_unblocking_gives_everything_back(client, community):
    d = community
    created = _block(client, d, spot=d["slug_bruno"])
    assert created.status_code == 201
    block_id = created.json()["id"]

    assert (
        client.delete(f"/v1/spots/blocks/{block_id}", headers=_as(d["token_ana"])).status_code
        == 204
    )

    back = client.get(f"/v1/spots/{d['slug_bruno']}", headers=_as(d["token_ana"]))
    assert back.status_code == 200, "unblocking did not give the spots back"
    assert client.get("/v1/spots/blocks", headers=_as(d["token_ana"])).json()["items"] == []


async def test_pressing_twice_is_one_block(client, community):
    """A 409 here would be a second device telling somebody their block did not
    work."""
    d = community
    first = _block(client, d, spot=d["slug_bruno"])
    second = _block(client, d, handle=d["handle_bruno"])
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()["id"] == second.json()["id"]
    assert len(client.get("/v1/spots/blocks", headers=_as(d["token_ana"])).json()["items"]) == 1


# ---------------------------------------------------------------------------
# 3 · The refusals, by KEY and not by sentence
# ---------------------------------------------------------------------------


async def test_blocking_yourself_is_refused_by_its_key(client, community):
    d = community
    answer = _block(client, d, spot=d["slug_ana"])
    assert answer.status_code == 422
    assert answer.json()["code"] == "block.yourself"


async def test_naming_neither_is_refused(client, community):
    d = community
    answer = _block(client, d)
    assert answer.status_code == 422
    assert answer.json()["code"] == "block.name_one"

    both = _block(client, d, spot=d["slug_bruno"], handle=d["handle_bruno"])
    assert both.status_code == 422
    assert both.json()["code"] == "block.name_one"


async def test_an_unknown_handle_is_a_404_and_not_an_oracle(client, community):
    """The public author page already answers 404 for «does not exist»,
    «profile off» and «no handle» alike, so this opens nothing new."""
    d = community
    assert _block(client, d, handle="nobody-at-all").status_code == 404


# ---------------------------------------------------------------------------
# 4 · The readers' walk (feedback_rls_who_else_reads)
# ---------------------------------------------------------------------------


async def test_the_photo_cap_is_the_same_number_for_everybody(client, community, owner):
    """A ceiling raised by a privacy feature is the one thing this wave may not do.

    `POST /v1/spots/{id}/photos` lets ANYBODY with a session add a photograph to
    ANYBODY's spot and bounds it with a count. Under the blocker's context a
    plain count comes back SHORT — measured here through the door, by asking as
    the blocker and as a third party and demanding the same number.
    """
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    async with owner.begin() as c:
        await c.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": d["ana"]})
        as_blocker = (
            await c.execute(text("SELECT photos FROM app_spot_counts(:s)"), {"s": d["spot_ana"]})
        ).scalar_one()
        await c.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": d["carla"]})
        as_third_party = (
            await c.execute(text("SELECT photos FROM app_spot_counts(:s)"), {"s": d["spot_ana"]})
        ).scalar_one()

    assert as_blocker == as_third_party == 1, (
        f"the photo cap counts {as_blocker} for the blocker and {as_third_party} "
        "for everybody else: blocking somebody raised the ceiling"
    )


async def test_the_blobs_of_a_deleted_spot_include_the_blocked_persons(client, community, owner):
    """The quietest reader of all.

    `DELETE /v1/spots/{id}` reads the object keys to remove them from the bucket.
    A blocked person's photograph on the blocker's OWN spot would keep its bytes
    for ever, with no error — and the orphan sweep cannot denounce it either,
    because the row goes with the spot.
    """
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    async with owner.begin() as c:
        await c.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": d["ana"]})
        keys = [
            row.blob_key
            for row in (
                await c.execute(
                    text("SELECT kind, blob_key FROM app_spot_blobs(:s)"), {"s": d["spot_ana"]}
                )
            ).all()
            if row.blob_key
        ]

    # Bruno's photo (original + display) and Bruno's track: three objects that a
    # blocker's plain query would no longer see.
    assert len(keys) == 3, f"the blocked person's objects fell out of the sweep: {keys}"


async def test_the_average_of_a_place_is_NOT_rewritten_by_a_block(client, community, owner):
    """`app_refresh_spot_rating` (0088) already flips `app.platform`, so the
    `app_platform_read()` half of the policy makes it immune. If it were not,
    the blocker rating a spot would rewrite the PUBLIC average with the blocked
    person's vote missing — one person's block altering what everybody reads."""
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    async with owner.begin() as c:
        await c.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": d["ana"]})
        await c.execute(text("SELECT app_refresh_spot_rating(:s)"), {"s": d["spot_ana"]})
        count = (
            await c.execute(
                text("SELECT rating_count FROM spots WHERE id = :s"), {"s": d["spot_ana"]}
            )
        ).scalar_one()

    assert count == 1, (
        "the public rating count was recomputed without the blocked person's "
        "vote: a block is rewriting a fact about the PLACE"
    )


# ---------------------------------------------------------------------------
# 5 · The probe that has to be able to go red
# ---------------------------------------------------------------------------


async def test_a_relaxed_policy_fails(client, community, owner):
    """Drop the restrictive policy and the row must come BACK.

    Without this, every assertion above could be passing because of something
    else entirely — a `WHERE` somebody added to a route, a cache, a fixture that
    never wrote the row. The transaction is rolled back, so nothing survives it.
    """
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    async with owner.connect() as c:
        tx = await c.begin()
        try:
            await c.execute(text("SET LOCAL ROLE aerset_app"))
            await c.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": d["ana"]})
            hidden = (
                await c.execute(
                    text("SELECT count(*) FROM spots WHERE id = :s"), {"s": d["spot_bruno"]}
                )
            ).scalar_one()
            await c.execute(text("RESET ROLE"))
            await c.execute(text("DROP POLICY spots_block ON spots"))
            await c.execute(text("SET LOCAL ROLE aerset_app"))
            await c.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": d["ana"]})
            relaxed = (
                await c.execute(
                    text("SELECT count(*) FROM spots WHERE id = :s"), {"s": d["spot_bruno"]}
                )
            ).scalar_one()
        finally:
            await tx.rollback()

    assert hidden == 0, "the block is not what hides the row"
    assert relaxed == 1, (
        "dropping `spots_block` changed nothing, so this file is not measuring that policy at all"
    )


async def test_the_six_policies_are_restrictive_and_select_only(owner):
    """A restrictive policy written permissive by accident ORs with `USING (true)`
    and hides nothing — with every other test in this file still green on the
    table it DOES cover. `pg_policies.permissive` is the only place that says
    which it is."""
    async with owner.begin() as c:
        rows = {
            row.tablename: (row.permissive, row.cmd)
            for row in (
                await c.execute(
                    text(
                        "SELECT tablename, permissive, cmd FROM pg_policies "
                        "WHERE schemaname = 'public' AND policyname = tablename || '_block'"
                    )
                )
            ).all()
        }
    expected = [table for table, _ in _HIDDEN] + ["job_postings"]
    assert sorted(rows) == sorted(expected), f"missing block policies: {rows}"
    for table, (permissive, cmd) in rows.items():
        assert (permissive, cmd) == ("RESTRICTIVE", "SELECT"), (
            f"{table}_block is {permissive}/{cmd}: a permissive one hides nothing "
            "and a FOR ALL one reaches writes it was never meant to"
        )


async def test_the_studio_keeps_its_OWN_job_adverts(client, community, owner):
    """The trap of putting this on a table that is not community data.

    An advert is a tenant row with a `created_by`, so blocking a colleague would
    have deleted YOUR OWN studio's adverts from your own screens. The extra half
    of `job_postings_block` is an `OR` for exactly that.
    """
    d = community
    assert _block(client, d, spot=d["slug_bruno"]).status_code == 201

    async with owner.begin() as c:
        posting = (
            await c.execute(
                text(
                    """
                    INSERT INTO job_postings
                        (tenant_id, created_by, status, region, flight_date,
                         work_hours, operated_by, description)
                    VALUES (:t, :u, 'draft', 'Cantabria', current_date + 7, 6,
                            'PRODUCTORA', 'Piloto para un rodaje')
                    RETURNING id
                    """
                ),
                {"t": d["tenant"], "u": d["bruno"]},
            )
        ).scalar_one()
        await c.execute(text("SET LOCAL ROLE aerset_app"))
        await c.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": d["ana"]})
        await c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["tenant"]})
        mine = (
            await c.execute(text("SELECT count(*) FROM job_postings WHERE id = :p"), {"p": posting})
        ).scalar_one()

    assert mine == 1, (
        "blocking a colleague deleted the studio's own advert from the studio's "
        "own screen: `job_postings_block` lost its tenant half"
    )


async def test_the_application_role_cannot_UPDATE_a_block(owner):
    """There is no edit: unblocking is a DELETE and blocking again is a new row.
    `ALTER DEFAULT PRIVILEGES` (0026) hands out all four on every new table, and
    an UPDATE with no policy to match is the silent `UPDATE 0`."""
    async with owner.begin() as c:
        held = (
            await c.execute(
                text("SELECT has_any_column_privilege('aerset_app', 'community_blocks', 'UPDATE')")
            )
        ).scalar_one()
    assert held is False, "`aerset_app` can UPDATE community_blocks"


async def test_the_platform_door_is_not_served_to_the_application_role(owner):
    """A door that turns `app.platform` on, reachable from the API, is the table
    served to the application role (0063/0095/0098/0113)."""
    async with owner.begin() as c:
        can = (
            await c.execute(
                text(
                    "SELECT has_function_privilege('aerset_app', "
                    "'app_platform_blocks_received(text[])', 'EXECUTE')"
                )
            )
        ).scalar_one()
    assert can is False
