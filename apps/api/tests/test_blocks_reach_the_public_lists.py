# SPDX-License-Identifier: AGPL-3.0-or-later
"""A block reaches the PUBLIC lists when somebody is looking (App Review 1.2).

0121 put the effect of a block in six RESTRICTIVE policies keyed on
`app.user_id`, and `test_blocking_hides_an_author.py` measures them on the
routes that carry a session. What it could not see is that the phone reads its
«near me» list and a spot's panel through `/v1/public/spots*`, which bound
NOBODY — so no block applied there, the list kept the author the person had
just blocked, and opening that pin said «No encontrado». Recorded against
production with the demo studio on 2026-09-30.

The public reads now take an OPTIONAL principal. What this file pins, route by
route, through the real ASGI stack with the `aerset_app` role:

  1. With Ana's bearer, Bruno's spot is not in the list (near and box), the
     map, the «¿dónde vuelo?» search; his author page is a 404; his photo and
     track drop out of the panel of Ana's own spot; his spot's panel is a 404.
  2. With NO bearer every one of those still shows Bruno: the public map is
     what it was — and so it is for Carla, who blocked nobody.
  3. The cache headers: a personalised answer is `private, no-store`; every
     answer, anonymous included, carries `Vary: Authorization`, because Cloud
     CDN serves a stored `public` copy to a request that carries a bearer.
  4. An invalid bearer is a 401 (the phone renews on it) and never «anonymous».
     A non-Bearer `Authorization` is not a claim about who looks.
  5. A viewer bound also widens `spots_lectura` to their own HIDDEN spots; the
     public statements say `status = 'published'`, so a list does not grow them.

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

#: Where the three spots live. Far from anything `seed.py` plants, and every
#: assertion reads OUR slugs, so a spot somebody else left nearby changes nothing.
LAT, LON = 42.918, -2.411
NEAR = f"{LAT},{LON}"
BOX = {"north": LAT + 0.05, "south": LAT - 0.05, "east": LON + 0.05, "west": LON - 0.05}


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
    """Ana and Bruno in one studio, Carla on her own — the three actors of
    `test_blocking_hides_an_author.py`, for the same reason: a third person who
    blocked nobody is what tells «hidden from the blocker» apart from «hidden».

    Bruno also leaves a photo and a track on ANA's spot (their author is not the
    place's), and Ana has a HIDDEN spot of her own.
    """
    sfx = uuid.uuid4().hex[:10]
    d: dict[str, str] = {
        "tenant": f"pubblk-{sfx}",
        "tenant_carla": f"pubblkc-{sfx}",
        "ana": f"pana-{sfx}",
        "bruno": f"pbruno-{sfx}",
        "carla": f"pcarla-{sfx}",
        "token_ana": f"tk-pana-{sfx}",
        "token_bruno": f"tk-pbruno-{sfx}",
        "token_carla": f"tk-pcarla-{sfx}",
        "slug_ana": f"pub-ana-{sfx}",
        "slug_bruno": f"pub-bruno-{sfx}",
        "slug_hidden": f"pub-oculto-{sfx}",
        "handle_bruno": f"pbruno{sfx}",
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

        spots = (
            ("spot_ana", d["slug_ana"], d["ana"], "published", 0.0),
            ("spot_bruno", d["slug_bruno"], d["bruno"], "published", 0.002),
            ("spot_hidden", d["slug_hidden"], d["ana"], "hidden", 0.004),
        )
        for key, slug, author, status, offset in spots:
            spot = (
                await c.execute(
                    text(
                        """
                        INSERT INTO spots
                            (slug, name, description, lat, lon, created_by, status,
                             difficulty, classified_at, drone_types, classification)
                        VALUES (:slug, :slug, 'Lo de siempre', :lat, :lon, :u, :status,
                                'libre', now(), '{estabilizado}',
                                '{"covered": true, "zones_available": true,
                                  "protected_available": true,
                                  "reasons": [], "complete": true}'::jsonb)
                        RETURNING id
                        """
                    ),
                    {
                        "slug": slug,
                        "lat": LAT + offset,
                        "lon": LON + offset,
                        "u": author,
                        "status": status,
                    },
                )
            ).scalar_one()
            d[key] = str(spot)

        photo = (
            await c.execute(
                text(
                    "INSERT INTO spot_photos (spot_id, storage_key, display_key, content_type, "
                    "size_bytes, created_by) VALUES (:s, :k, :dk, 'image/jpeg', 15, :u) "
                    "RETURNING id"
                ),
                {
                    "s": d["spot_ana"],
                    "k": f"community/photos/{sfx}/bruno.jpg",
                    "dk": f"community/photos/{sfx}/bruno-display.webp",
                    "u": d["bruno"],
                },
            )
        ).scalar_one()
        d["photo_bruno"] = str(photo)
        track = (
            await c.execute(
                text(
                    "INSERT INTO spot_tracks (spot_id, name, storage_key, size_bytes, "
                    "created_by) VALUES (:s, 'Subida', :k, 15, :u) RETURNING id"
                ),
                {"s": d["spot_ana"], "k": f"community/tracks/{sfx}/bruno.gpx", "u": d["bruno"]},
            )
        ).scalar_one()
        d["track_bruno"] = str(track)

    yield d

    async with owner.begin() as c:
        await c.execute(
            text("DELETE FROM spots WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": [d["spot_ana"], d["spot_bruno"], d["spot_hidden"]]},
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
    """The real ASGI stack, without the development shortcut: three identities
    have to come out of the `session` table."""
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


@pytest.fixture
def blocked(client, community):
    """Ana blocks Bruno, through the route the phone uses."""
    answer = client.post(
        "/v1/spots/blocks",
        json={"spot": community["slug_bruno"]},
        headers=_as(community["token_ana"]),
    )
    assert answer.status_code == 201, answer.text
    return community


# ---------------------------------------------------------------------------
# What each route answers, read the same way for every one of them
# ---------------------------------------------------------------------------


def _slugs_near(client, headers):
    r = client.get("/v1/public/spots", params={"near": NEAR, "radius_km": 5}, headers=headers)
    return r, {pin["slug"] for pin in r.json()} if r.status_code == 200 else set()


def _slugs_box(client, headers):
    r = client.get("/v1/public/spots", params=BOX, headers=headers)
    return r, {pin["slug"] for pin in r.json()} if r.status_code == 200 else set()


def _slugs_map(client, headers):
    r = client.get("/v1/public/spots/map", params=BOX, headers=headers)
    if r.status_code != 200:
        return r, set()
    body = r.json()
    at = body["columns"].index("slug")
    return r, {row[at] for row in body["rows"]}


def _slugs_search(client, headers):
    r = client.get(
        "/v1/public/spots/search",
        params={"lat": LAT, "lon": LON, "radius_km": 5, "limit": 50},
        headers=headers,
    )
    return r, {s["slug"] for s in r.json()} if r.status_code == 200 else set()


LISTS = {
    "near": _slugs_near,
    "box": _slugs_box,
    "map": _slugs_map,
    "search": _slugs_search,
}


# ---------------------------------------------------------------------------
# 1 · The blocker does not see the blocked author, on ANY list
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("route", sorted(LISTS))
async def test_the_blocker_does_not_see_the_blocked_authors_spot(client, blocked, route):
    d = blocked
    answer, slugs = LISTS[route](client, _as(d["token_ana"]))
    assert answer.status_code == 200, answer.text
    assert d["slug_ana"] in slugs, f"{route}: Ana's own spot vanished — the query broke"
    assert d["slug_bruno"] not in slugs, (
        f"{route}: Bruno's spot is still in Ana's list after she blocked him — the "
        "public route is not binding the viewer, so the restrictive policy never applies"
    )
    assert answer.headers.get("cache-control") == "private, no-store", (
        f"{route}: a list filtered by one person's blocks went out cacheable: "
        f"{answer.headers.get('cache-control')!r}"
    )
    assert "Authorization" in answer.headers.get("vary", ""), route


@pytest.mark.parametrize("route", sorted(LISTS))
async def test_with_no_bearer_the_public_list_is_what_it_was(client, blocked, route):
    d = blocked
    answer, slugs = LISTS[route](client, {})
    assert answer.status_code == 200, answer.text
    assert {d["slug_ana"], d["slug_bruno"]} <= slugs, (
        f"{route}: a block reached the ANONYMOUS list — the public map must see everything"
    )
    assert "private" not in answer.headers.get("cache-control", ""), route
    assert "Authorization" in answer.headers.get("vary", ""), (
        f"{route}: the anonymous answer does not say it varies by Authorization, so a "
        "shared cache may serve it to the blocker"
    )


@pytest.mark.parametrize("route", sorted(LISTS))
async def test_a_third_party_goes_on_seeing_everything(client, blocked, route):
    d = blocked
    answer, slugs = LISTS[route](client, _as(d["token_carla"]))
    assert answer.status_code == 200, answer.text
    assert {d["slug_ana"], d["slug_bruno"]} <= slugs, (
        f"{route}: Carla lost Bruno's spot because ANA blocked him"
    )


async def test_the_anonymous_map_keeps_its_shared_cache(client, blocked):
    answer, _ = _slugs_map(client, {})
    assert answer.headers.get("cache-control") == "public, max-age=30"


async def test_the_blocked_person_still_sees_the_blocker(client, blocked):
    """One direction and no oracle (0121): Bruno's map does not change."""
    d = blocked
    for route, read in LISTS.items():
        answer, slugs = read(client, _as(d["token_bruno"]))
        assert answer.status_code == 200, (route, answer.text)
        assert d["slug_ana"] in slugs, f"{route}: the blocked person lost the blocker's spot"


# ---------------------------------------------------------------------------
# 2 · The author page and the panel
# ---------------------------------------------------------------------------


async def test_the_blocked_authors_page_is_a_404_for_the_blocker(client, blocked):
    d = blocked
    url = f"/v1/public/spots/authors/{d['handle_bruno']}"
    assert client.get(url).status_code == 200, "the public page must still exist for nobody"
    assert client.get(url, headers=_as(d["token_carla"])).status_code == 200
    mine = client.get(url, headers=_as(d["token_ana"]))
    assert mine.status_code == 404, "Ana still reaches the page of the person she blocked"


async def test_the_panel_drops_the_blocked_persons_photo_and_track(client, blocked):
    d = blocked
    url = f"/v1/public/spots/{d['slug_ana']}/panel"

    anonymous = client.get(url)
    assert anonymous.status_code == 200
    assert [p["id"] for p in anonymous.json()["photos"]] == [d["photo_bruno"]]
    assert [t["id"] for t in anonymous.json()["tracks"]] == [d["track_bruno"]]

    mine = client.get(url, headers=_as(d["token_ana"]))
    assert mine.status_code == 200
    assert mine.json()["photos"] == [], "Bruno's photo is still on Ana's panel"
    assert mine.json()["tracks"] == [], "Bruno's track is still on Ana's panel"
    assert mine.headers.get("cache-control") == "private, no-store"
    assert "Authorization" in mine.headers.get("vary", "")


async def test_the_blocked_authors_panel_is_a_404_for_the_blocker(client, blocked):
    d = blocked
    url = f"/v1/public/spots/{d['slug_bruno']}/panel"
    assert client.get(url).status_code == 200
    assert client.get(url, headers=_as(d["token_ana"])).status_code == 404


# ---------------------------------------------------------------------------
# 3 · The credential, and what a viewer must NOT add
# ---------------------------------------------------------------------------


async def test_an_invalid_bearer_is_a_401_and_never_anonymous(client, blocked):
    """Answering the unfiltered list to an expired token would fail OPEN on the
    one thing this exists for; the phone renews on a 401 (`client.ts`)."""
    r = client.get(
        "/v1/public/spots",
        params={"near": NEAR, "radius_km": 5},
        headers=_as(f"tk-nobody-{uuid.uuid4().hex}"),
    )
    assert r.status_code == 401


async def test_a_non_bearer_authorization_is_not_a_viewer(client, blocked):
    d = blocked
    answer, slugs = _slugs_near(client, {"Authorization": "Basic dXNlcjpwYXNz"})
    assert answer.status_code == 200
    assert {d["slug_ana"], d["slug_bruno"]} <= slugs


async def test_a_viewer_does_not_get_their_own_hidden_spots_in_a_public_list(client, blocked):
    """With `app.user_id` bound, `spots_lectura` lets an author read their own
    hidden spot. The full sheet may; a public list may not."""
    d = blocked
    for route, read in LISTS.items():
        answer, slugs = read(client, _as(d["token_ana"]))
        assert answer.status_code == 200, (route, answer.text)
        assert d["slug_hidden"] not in slugs, f"{route}: a hidden spot leaked into a public list"


async def test_the_panel_serves_clean_zone_names_even_for_a_nameless_zone(client, community, owner):
    """ENAIRE's zone names are HTML (`<br><b>Datos NO AIP.</b>…`), RVF zones have none and one
    publishes `<Null>`. `zone_name` serves `None` for the last two, and the panel's
    `zone_names: list[str]` answered 500 because `.get(key, default)` ignores its default
    when the key exists. A spot classified BEFORE the names were cleaned keeps the markup in
    its stored detail and must be served clean too."""
    d = community
    detail = (
        '{"covered": true, "zones_available": true, "protected_available": true, "complete": true,'
        ' "zones": ['
        '{"name": "Hospital General de La Palma <br><b>Datos NO AIP.</b>Fuente de la información: AESA.",'
        ' "identifier": "90"},'
        '{"name": null, "identifier": "RVF-1"}, {"name": "", "identifier": null},'
        '{"name": "<Null>", "identifier": "CGLD003"}],'
        ' "reasons": ["Zona UAS «<Null>» sobre el punto (ENAIRE)."]}'
    )
    async with owner.begin() as c:
        await c.execute(
            text("UPDATE spots SET classification = CAST(:c AS jsonb) WHERE slug = :s"),
            {"c": detail, "s": d["slug_ana"]},
        )
    for url in (
        f"/v1/public/spots/{d['slug_ana']}/panel",
        f"/v1/public/spots/{d['slug_ana']}/panel?lang=en",
    ):
        answer = client.get(url)
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert body["zone_names"] == [
            "Hospital General de La Palma · datos no AIP (fuente: AESA)",
            "RVF-1",
            "Zona UAS",
            "CGLD003",
        ]
        assert "<" not in str(body["reasons"])
