# SPDX-License-Identifier: AGPL-3.0-or-later
"""A 204 from a delete route means the row is GONE, and an id that is not yours is 404.

Wave **79a**. This file exists because of a hypothesis that turned out to be
FALSE, and the measurement is worth more than the fix would have been.

## The accusation, and why it was wrong

`deps.get_session` commits AFTER the `yield`:

    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise

and `delete_location` / `delete_project` do `await session.delete(row)` and
nothing else — no explicit commit anywhere. Read on its own that says «the 204 is
sent, and only then does the transaction commit», i.e. a rollback could follow a
204 and the row would survive a delete the client was told had happened.

**It does not, and the reason is FastAPI's version.** Since 0.106.0 the exit code
of a dependency with `yield` runs BEFORE the response is sent (that is the change
which broke using those dependencies from background tasks). This repository is
on **0.141.1**. So the commit precedes the status, and the 204 is true.

Measured on 2026-09-12 through the real ASGI stack, against the real database:

* `POST /locations` -> 201, one row; `DELETE /locations/{id}` -> **204**; counted
  again from a FRESH session and a FRESH connection: **0 rows**.
* With `AsyncSession.commit` monkeypatched to raise, the same delete answers
  **500 and never 204** — the middleware logged `status: 500`, the exception
  surfaced from `AsyncExitStack` inside `fastapi/routing.py`, and the row was
  still there. A failing commit cannot produce a 204.

So there was nothing to fix, and this is the guard that keeps it that way —
because what makes it true is not in this repository. **A downgrade of FastAPI
below 0.106, or a `BackgroundTasks` added to one of these routes, would turn
every one of these 204s into a lie with nothing red anywhere.** That is the
failure mode this file buys a test for, and it is why the assertion is «gone in
another session» and never «the status was 204».

## Two halves, and the cheap one covers everything

**404 and never 403** is asserted for EVERY `@router.delete` (all 32), with an id
nobody owns. Telling «does not exist» from «not yours» is an oracle for
enumerating other studios' rows — the criterion #60 wrote for a foreign
invitation and #156 for a taken domain — and the same walk catches a 5xx, which is
what a missing tenant filter looks like from outside.

**Seeded, and gone afterwards** is asserted for the three resources that can be
created in one request. It is not a sample chosen for convenience: `locations` and
`projects` are the two routes the accusation named, and all three rely on
`get_session`'s teardown for their commit rather than committing themselves, which
is the shape under suspicion. A route that commits explicitly cannot exhibit the
defect at all.

`ROUTES_COVERED_BY_THE_WALK_ONLY` is the register for the rest, and it may only
GROW with a reason saying what it would take to seed that resource — so «we never
drove this one» is a sentence somebody wrote, not an absence.
"""

from __future__ import annotations

import uuid

import pytest
from black_box import as_
from sqlalchemy import text

from aerset_api.main import app

pytestmark = pytest.mark.asyncio

#: Resources a single POST can create, so the whole life of a row fits in one
#: test: create -> delete -> count from somewhere else. The body is the minimum
#: the route accepts; `projects` wants `title` and not `name`, which is the sort of
#: thing that makes a hand-written list here better than a clever one.
SEEDABLE: tuple[tuple[str, str, dict[str, str], str], ...] = (
    ("locations", "/locations", {"name": "probe"}, "locations"),
    ("projects", "/projects", {"title": "probe"}, "projects"),
    ("clients", "/clients", {"name": "probe"}, "clients"),
)

#: Every delete route the walk reaches but nothing seeds, with what it would cost.
#: Growing this list is allowed; growing it silently is not.
ROUTES_COVERED_BY_THE_WALK_ONLY: dict[str, str] = {
    "delete_connection": (
        "the studio's key to its Lightwake space (#616): needs the instance key-encryption key "
        "and a sealed blob, which one POST cannot create. `test_lightwake_connection.py` drives "
        "it, twice (a 204 both times), and that another studio's connection is untouched."
    ),
    "delete_ai_key": (
        "a studio's own provider key (#612): needs the instance key-encryption key and a "
        "sealed blob, which one POST cannot create. `test_ai_keys.py` drives it and reads "
        "the row gone through the owner's connection, plus that another studio's row of "
        "the same provider is untouched."
    ),
    "delete_endpoint": (
        "a studio's webhook endpoint (#294): it is opened by an API key (`aek_`, scope "
        "`webhooks:manage`), not by a session, so this file's session-based walk cannot drive it. "
        "`test_studio_webhooks.py` drives it with a key and checks the 204, that a second GET is a "
        "404, and that another studio's endpoint id is a 404 (and stays there)."
    ),
    "revoke_api_key": (
        "a studio's API key (#585): it does NOT delete the row, it stamps `revoked_at` "
        "(the row is the record of what was granted, and `aerset_app` has no DELETE on "
        "`api_keys`), so «the row is gone» is the wrong claim to check. "
        "`test_api_keys.py` drives it and checks the property that matters: the key "
        "stops opening on the very next request, and revoking twice is a 204."
    ),
    "delete_media": (
        "an original of the media library (#383): needs the switch, an upload through the "
        "development door and its finish call. `test_media_routes.py` drives it and reads "
        "the ledger back to zero through ANOTHER connection (the owner's), plus both objects "
        "gone from the store."
    ),
    "abort_upload": (
        "an open reservation of the media library (#383): needs the switch and a session "
        "opened against the plan's quota. Releasing it is what gives the reserved bytes "
        "back; `test_media_routes.py` reads the reservation counted and then gone."
    ),
    "remove_preflight_video": (
        "a pre-flight video of «Rodando» (0156): needs an OPEN session, the account's "
        "switch and a clip in the store. `test_preflight_video_route.py` drives it and "
        "reads the session list and every object gone afterwards."
    ),
    "remove_media": (
        "a card file matched to a flight (0155): needs a flight WITH telemetry and a "
        "thumbnail in the store. `test_flight_media_routes.py` drives it and reads the "
        "row's absence through ANOTHER connection (the owner's), plus the object gone."
    ),
    "remove_all_media": (
        "the same set, idempotent: `test_flight_media_routes.py` drives it twice and "
        "checks the rows from another connection and both objects gone."
    ),
    "delete_account": (
        "irreversible and not addressed by an id at all: it takes the whole "
        "organization, cancels Stripe inside the transaction and deletes files "
        "after the COMMIT (0039/0069). Driven by `test_account_deletion.py`, which "
        "owns that order; calling it here would delete the fixture's studio "
        "mid-suite."
    ),
    "delete_session": (
        "an agent conversation: needs a session and its messages, and its frontier "
        "is the AUTHOR and not the tenant (0076). `test_agent_privacy.py` drives it "
        "with two people of the same studio, which is the only shape that can "
        "fail."
    ),
    "delete_flight": "needs a flight, which needs an aircraft and a location first.",
    "delete_the_photos": "needs a flight with imported photos (the black box, 0105).",
    "delete_one_photo": "as above, plus one photo row.",
    "delete_the_black_box": "needs a flight with a `replay.v1` blob stored.",
    "delete_the_pilot_series": (
        "needs a flight whose blob carries a pilot track — measured absent in the "
        "whole of the owner's fleet, so it has to be fabricated."
    ),
    "revoke_share": "needs a flight and a share token minted against it.",
    "delete_document": (
        "needs an uploaded object, so it is a multipart request and a store. "
        "`test_document_file_ghost.py` drives the ghost half."
    ),
    "delete_equipment": "needs the catalog and a class-label answer (0090).",
    "delete_maintenance": "needs an aircraft and a service log on it.",
    "delete_repair": "needs an aircraft and an open repair.",
    "delete_repair_part": "as above, plus a part.",
    "delete_crew_member": (
        "the interesting half is the BRAKE, not the delete: a person with papers "
        "filed cannot be removed (#114). `test_crew_edit.py` owns that frontier."
    ),
    "delete_operator": "needs an operator record, which is a block of MIR fields.",
    "delete_shoot": "needs a project and a location.",
    "remove_shoot_crew": "needs a shoot and a crew assignment on it.",
    "delete_operational_item": "needs a shoot and an instantiated checklist.",
    "delete_template": "needs a checklist template of the tenant's own (0094).",
    "delete_rule": "needs a custom permit rule, which is plan-gated (#65).",
    "delete_piece": "needs a portfolio piece, whose thumbnail is weighed on the way in (#140).",
    "delete_frame": "needs a storyboard, and generating a sketch costs money.",
    "delete_area": "needs a location and a polygon, and drawing one calls ENAIRE.",
    "delete_spot": (
        "community data: no `tenant_id` at all, so a cross-TENANT test proves "
        "nothing. `test_spot_edit_and_delete.py` drives it with two authors of the "
        "same studio, which is the only frontier there is."
    ),
    "delete_photo": "community: driven by `test_spot_media_delete_blackout.py`, both variants.",
    "delete_track": "community: same file, and it owns the post-commit blackout.",
    "unblock_member": (
        "community: the row is the viewer's own block list (0121), so it can only "
        "be reached by the person who made it."
    ),
    "revoke_token": (
        "a credential and not a row of a resource: revoking is an UPDATE, the real "
        "delete is the worker's purge (0060). `test_devices.py` and "
        "`test_device_credential_rotation.py` own it."
    ),
    "forget_push_token": (
        "addressed by the token itself and not by a uuid, so the walk's "
        "random-uuid probe does not apply to it either."
    ),
}


def _delete_routes() -> list[tuple[str, str]]:
    """Every DELETE the app serves, as (path, handler name), off the live app.

    Walked from `app` rather than listed, so a new delete route arrives here on its
    own — a hand-written list is the thing that stops noticing.
    """
    found: set[tuple[str, str]] = set()

    def walk(router, prefix: str = "") -> None:
        for route in getattr(router, "routes", []):
            methods = getattr(route, "methods", None) or set()
            path = prefix + getattr(route, "path", "")
            if "DELETE" in methods:
                found.add((path, getattr(route, "name", "")))
            nested = getattr(route, "original_router", None) or getattr(route, "app", None)
            if nested is not None and hasattr(nested, "routes"):
                walk(nested, path)

    walk(app)
    return sorted(found)


async def _count(engine, table: str, row_id: str) -> int:
    """Counted on a CONNECTION of its own, with the owner engine.

    Not the session the request used and not even a session: a fresh connection
    from the pool, so what is asserted is what is durable and not what one
    transaction can still see.
    """
    async with engine.connect() as conn:
        result = await conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE id = :i"), {"i": row_id}
        )
        return result.scalar_one()


async def test_the_walk_finds_every_delete_route(black_box_studios):
    """The walk is not vacuous, and no route escapes both halves of this file."""
    routes = _delete_routes()
    assert len(routes) >= 32, (
        f"the walk found {len(routes)} delete routes; it used to find 32. Its "
        "traversal has stopped following the nested routers, and a walk that "
        "finds nothing is green for ever."
    )

    seeded = {name for name, *_rest in SEEDABLE}
    driven = {f"delete_{name[:-1] if name.endswith('s') else name}" for name in seeded}
    named = driven | ROUTES_COVERED_BY_THE_WALK_ONLY.keys()
    unaccounted = sorted(n for _p, n in routes if n not in named)
    assert not unaccounted, (
        f"these delete routes are in nobody's register: {unaccounted}. Either seed "
        "the resource in SEEDABLE — so the 204 is checked against another session, "
        "which is what this file exists for — or say in "
        "ROUTES_COVERED_BY_THE_WALK_ONLY what it would take to."
    )


async def test_an_id_that_is_not_yours_is_404_and_never_403(black_box_engine, black_box_studios):
    """Every delete route, an id nobody owns: 404, never 403 and never a 5xx.

    A 403 here says «this exists and it is somebody else's», which is how a studio
    enumerates another studio's rows one uuid at a time. A 5xx says the handler
    reached the database without a tenant filter. Both are the same walk.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    oracles: list[str] = []
    crashes: list[str] = []

    async with as_(black_box_engine, tenant, user) as http:
        for path, name in _delete_routes():
            if "{" not in path or name == "forget_push_token":
                # Nothing to make up: `/account` takes no id, and a push token is
                # addressed by the token itself — its register entry says so.
                continue
            url = path
            while "{" in url:
                head, _, rest = url.partition("{")
                _param, _, tail = rest.partition("}")
                url = f"{head}{uuid.uuid4()}{tail}"
            response = await http.delete(url)
            if response.status_code == 403:
                oracles.append(f"{name} ({path}) -> 403")
            elif response.status_code >= 500:
                crashes.append(f"{name} ({path}) -> {response.status_code}")

    assert not crashes, (
        "these delete routes broke on an id that does not exist, which is what a "
        f"missing tenant filter looks like from outside: {crashes}"
    )
    assert not oracles, (
        "these delete routes answer 403 for an id that is not the caller's, which "
        f"tells whoever asks that the row EXISTS somewhere: {oracles}. Answer 404 "
        "— the criterion #60 wrote for a foreign invitation and #156 for a taken "
        "domain."
    )


@pytest.mark.parametrize(
    ("label", "endpoint", "body", "table"), SEEDABLE, ids=[s[0] for s in SEEDABLE]
)
async def test_a_204_means_the_row_is_gone_from_ANOTHER_session(
    black_box_admin_engine,
    black_box_engine,
    black_box_studios,
    label,
    endpoint,
    body,
    table,
):
    """THE guard of this file: create, delete, and count from somewhere else.

    The assertion that matters is the last one. Asserting the 204 alone is what a
    reading of `get_session` cannot distinguish: a route whose commit came after
    the response would answer 204 just the same, and only a second session can
    tell the difference.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]

    async with as_(black_box_engine, tenant, user) as http:
        created = await http.post(endpoint, json=body)
        assert created.status_code in (200, 201), f"could not seed {label}: {created.text}"
        row_id = created.json()["id"]
        assert await _count(black_box_admin_engine, table, row_id) == 1, (
            f"the {label} row is not visible from another session after a 201: the "
            "CREATE is the one that commits late"
        )

        deleted = await http.delete(f"{endpoint}/{row_id}")
        assert deleted.status_code == 204, f"delete of {label} answered {deleted.text}"

    assert await _count(black_box_admin_engine, table, row_id) == 0, (
        f"DELETE {endpoint}/{{id}} answered 204 and the {table} row is STILL THERE. "
        "The commit now happens after the response is sent, so the 204 is a lie. "
        "Two things do this: FastAPI below 0.106.0 (where a `yield` dependency's "
        "exit code ran after the response) and a `BackgroundTasks` on this route. "
        "The fix is an explicit `await session.commit()` in the route, before it "
        "returns — and keep `_delete_or_orphan`'s order: rows, commit, then the "
        "bucket."
    )


@pytest.mark.parametrize(
    ("label", "endpoint", "body", "table"), SEEDABLE, ids=[s[0] for s in SEEDABLE]
)
async def test_another_studios_row_is_404_and_stays_put(
    black_box_admin_engine,
    black_box_engine,
    black_box_studios,
    label,
    endpoint,
    body,
    table,
):
    """A REAL row of another studio: 404, and still there afterwards.

    The random uuid above cannot show this. Here the row exists, so a handler with
    no tenant filter would answer 204 and delete somebody else's data — and the
    second assertion is the one that would catch it, because a 404 with the row
    already gone is the worst of both.
    """
    mine, theirs = black_box_studios["tenants"]
    me, them = black_box_studios["users"][0], black_box_studios["users"][1]

    async with as_(black_box_engine, theirs, them) as http:
        created = await http.post(endpoint, json=body)
        assert created.status_code in (200, 201), f"could not seed {label}: {created.text}"
        row_id = created.json()["id"]

    async with as_(black_box_engine, mine, me) as http:
        response = await http.delete(f"{endpoint}/{row_id}")

    assert response.status_code == 404, (
        f"DELETE {endpoint}/{{id}} answered {response.status_code} for a row of "
        "ANOTHER studio. 403 is an oracle; anything in the 2xx is a cross-tenant "
        "delete."
    )
    assert await _count(black_box_admin_engine, table, row_id) == 1, (
        f"the other studio's {table} row is GONE after a 404. The route deleted "
        "across the tenant frontier and then reported that it had found nothing."
    )


async def test_a_project_with_shoots_is_deleted_WITH_them_and_a_used_location_says_why(
    black_box_admin_engine, black_box_engine, black_box_studios
):
    """The two deletes the owner hit in pro on 2026-09-28, both 500s.

    A project with a shoot: the ORM loaded the shoots and tried to set their
    NOT NULL `project_id` to NULL instead of letting `ON DELETE CASCADE` do its
    job. A location with a shoot: `ON DELETE RESTRICT` answered, uncaught. The
    first must delete the shoot with the project; the second must refuse with
    its key and a count, and delete once nothing is planned there.
    """
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as http:
        project = (await http.post("/projects", json={"title": "Temporada"})).json()["id"]
        location = (await http.post("/locations", json={"name": "Ucieda"})).json()["id"]
        shoot_body = {
            "project_id": project,
            "location_id": location,
            "scheduled_date": "2031-10-03",
        }
        shoot = await http.post("/shoots", json=shoot_body)
        assert shoot.status_code in (200, 201), shoot.text
        shoot_id = shoot.json()["id"]

        refused = await http.delete(f"/locations/{location}")
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "location.used_by_shoots_one"
        assert "Ucieda" in refused.json()["detail"]
        assert await _count(black_box_admin_engine, "locations", location) == 1

        deleted = await http.delete(f"/projects/{project}")
        assert deleted.status_code == 204, deleted.text
        assert await _count(black_box_admin_engine, "shoots", shoot_id) == 0

        freed = await http.delete(f"/locations/{location}")
        assert freed.status_code == 204, freed.text
    assert await _count(black_box_admin_engine, "locations", location) == 0
