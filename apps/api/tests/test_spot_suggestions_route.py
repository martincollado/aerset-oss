# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Sitios donde ya vuelas», served live and silenced by the bell (issue #249).

Four things make this file measure what it says, and without any of the four it
would measure something else:

  1. **Through the real ASGI stack and with the `aerset_app` role.** Half of
     this feature is a PostgreSQL policy — `spots_lectura` (0029) and
     `user_notifications_propios` (0099) — and a fake session executes neither.
     The owner role does not either: locally it is a superuser and skips the whole
     of RLS.
  2. **Two people of the SAME studio.** Ana and Bruno share `tenant_id`, so the
     take-off points are the same rows for both of them; what is NOT shared is the
     bell, because a notice belongs to a person. A cross-tenant test would pass
     without noticing anything.
  3. **The literal route is DRIVEN and not read.** FastAPI matches in definition
     order, so `/spots/suggestions` declared after `/spots/{slug}` is a 404 for a
     route that exists, with nothing going red — `/spots/{slug}` is a perfectly
     good match. There is no guard for that in the tree; this is it.
  4. **The notice rows are written the way the sweep writes them**, through
     `app_platform_notify_user()`, because the application role has no `INSERT` on
     that table at all (0099) — which is exactly why `dismiss` can only mark one
     read and can never create one.

With no database in front it skips. It never passes in silence.
"""

from __future__ import annotations

import datetime
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine
from aerset_domain.spot_suggestions import NOTICE_KIND, site_key

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: A field far from every spot and every Location the development database seeds.
FIELD_LAT, FIELD_LON = 41.88000, -2.47000


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            await conn.execute(text("SELECT home_lat FROM flights LIMIT 0"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos o migración 0109 no disponibles: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(owner):
    """One studio, two members with real sessions, and a field flown three times.

    The take-offs are 40 m apart and on three different days: one field, over the
    thresholds, and far enough from anything the seed carries that the answer is
    about these rows and nothing else.
    """
    sfx = uuid.uuid4().hex[:10]
    d: dict[str, str] = {
        "tenant": f"sug-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "token_ana": f"tk-ana-{sfx}",
        "token_bruno": f"tk-bruno-{sfx}",
    }
    today = datetime.date.today()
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
            short = who.split("-")[0]
            await c.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {"u": who, "n": short.capitalize(), "e": f"{who}@ejemplo.test"},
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
                {"id": f"s-{who}", "tk": d[f"token_{short}"], "u": who, "org": d["tenant"]},
            )
        equipment_id = (
            await c.execute(
                text(
                    "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                    "VALUES (gen_random_uuid(), :t,'DRONE_STAB','DJI','Mini 3 Pro',"
                    "'OPERATIONAL') RETURNING id"
                ),
                {"t": d["tenant"]},
            )
        ).scalar_one()
        for offset, days_ago, height in ((0.0, 3, 95), (0.0002, 20, 118), (-0.0002, 40, None)):
            await c.execute(
                text(
                    "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                    "  home_lat, home_lon, max_altitude_m) "
                    "VALUES (gen_random_uuid(), :t, :e, :d, 12, :lat, :lon, :h)"
                ),
                {
                    "t": d["tenant"],
                    "e": equipment_id,
                    "d": today - datetime.timedelta(days=days_ago),
                    "lat": FIELD_LAT + offset,
                    "lon": FIELD_LON,
                    "h": height,
                },
            )
    yield d
    async with owner.begin() as c:
        await c.execute(
            text("DELETE FROM user_notifications WHERE user_id = ANY(:ids)"),
            {"ids": [d["ana"], d["bruno"]]},
        )
        await c.execute(
            text("DELETE FROM spots WHERE created_by = ANY(:ids)"),
            {"ids": [d["ana"], d["bruno"]]},
        )
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [d["ana"], d["bruno"]]}
        )


@pytest.fixture
def client():
    """The real ASGI stack, without the development shortcut.

    `DEV_AUTH_BYPASS` mints a principal for ONE person, and two are needed here:
    the identity has to come out of the `session` table so the bell has an owner.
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


async def _announce(owner, user_id: str, key: str) -> None:
    """A notice written the way the weekly sweep writes it, and only that way.

    Through `app_platform_notify_user()`: the application role has neither
    `INSERT` nor `DELETE` on `user_notifications` (0099), so a plain insert as the
    app role would be refused — which is the whole reason `dismiss` marks a row
    read instead of creating one.
    """
    async with owner.begin() as c:
        await c.execute(
            text(
                "SELECT app_platform_notify_user(:u, :k, 'INFO', 'Un sitio', 'Cuerpo', "
                "'/studio/spots/nuevo', :key)"
            ),
            {"u": user_id, "k": NOTICE_KIND, "key": key},
        )


# ---------------------------------------------------------------------------
# 1 · The literal route exists, which is not obvious
# ---------------------------------------------------------------------------


async def test_the_literal_route_is_reachable(client, studio):
    """`/spots/suggestions` is not swallowed by `/spots/{slug}`.

    Declared after the parameterised one it would answer 404 for a slug called
    «suggestions», with nothing going red. What tells the two apart is the SHAPE
    of the answer: a list, not a `SpotDetail` and not a 404.
    """
    answer = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"]))
    assert answer.status_code == 200, answer.text
    assert isinstance(answer.json(), list)


# ---------------------------------------------------------------------------
# 2 · What it serves
# ---------------------------------------------------------------------------


async def test_a_field_flown_three_times_on_three_days_is_served(client, studio):
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    ours = [s for s in found if abs(s["lat"] - FIELD_LAT) < 0.01]
    assert len(ours) == 1
    site = ours[0]
    assert site["flights"] == 3
    assert site["days"] == 3
    assert site["max_altitude_m"] == 118
    # Not announced yet: the weekly sweep has not run over these rows, and the
    # screen offers no «no sugerir» on it because there is no row to write it on.
    assert site["announced"] is False


async def test_it_says_NOTHING_about_the_place(client, studio):
    """The whole rule of the feature, checked on the wire and not on the copy.

    A verdict, a difficulty or a zone here would be the product granting
    permission over a point nothing has classified. The classifier runs when the
    spot is created and not before.
    """
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    forbidden = {"difficulty", "verification", "classification", "reasons", "zones", "score"}
    assert not forbidden & set(found[0])


async def test_creating_a_spot_on_it_removes_the_suggestion(client, studio):
    """The loop closing, and with no column anywhere saying so.

    This is the opt-in: somebody presses «Publicar» on the prefilled form, and the
    suggestion is gone on the next load because the field is now covered.
    """
    before = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    assert any(abs(s["lat"] - FIELD_LAT) < 0.01 for s in before)

    created = client.post(
        "/v1/spots",
        headers=_as(studio["token_ana"]),
        json={
            "name": "El campo de siempre",
            "lat": FIELD_LAT,
            "lon": FIELD_LON,
            "description": None,
            "notes": None,
            "takeoff_notes": None,
            "access_modes": [],
            "access_minutes": None,
            "access_difficulty": None,
            "access_notes": None,
            "environment": [],
            "drone_types": [],
            "obstacles": [],
            "cautions": [],
            "best_time": [],
            "takeoff_flags": [],
        },
    )
    assert created.status_code == 201, created.text

    after = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    assert not any(abs(s["lat"] - FIELD_LAT) < 0.01 for s in after)


# ---------------------------------------------------------------------------
# 3 · «No sugerir», which writes on the state that already exists
# ---------------------------------------------------------------------------


async def test_dismissing_an_announced_field_hides_it_for_good(client, studio, owner):
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    site = next(s for s in found if abs(s["lat"] - FIELD_LAT) < 0.01)
    await _announce(owner, studio["ana"], site["key"])

    announced = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    assert next(s for s in announced if s["key"] == site["key"])["announced"] is True

    answer = client.post(
        f"/v1/spots/suggestions/{site['key']}/dismiss", headers=_as(studio["token_ana"])
    )
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"dismissed": True, "announced": True}

    after = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    assert not any(s["key"] == site["key"] for s in after)


async def test_dismissing_twice_reports_honestly_and_does_not_move_the_timestamp(
    client, studio, owner
):
    """A second press is not an error: whoever pressed it did nothing wrong.

    **Since migration 0117 it answers `dismissed: true` both times**, and that is
    the change: the silence is a row of `spot_suggestion_dismissals` written with
    `ON CONFLICT DO NOTHING`, so what the caller asked for is true and was true
    already. What has NOT changed is the half this test was written for — the
    `read_at` of the bell does not move on the second press, because a timestamp
    that records when a warning was actually seen must not be rewritten by a
    double submit.
    """
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    key = next(s for s in found if abs(s["lat"] - FIELD_LAT) < 0.01)["key"]
    await _announce(owner, studio["ana"], key)

    client.post(f"/v1/spots/suggestions/{key}/dismiss", headers=_as(studio["token_ana"]))
    async with owner.begin() as c:
        first = (
            await c.execute(
                text("SELECT read_at FROM user_notifications WHERE dedupe_key = :k"), {"k": key}
            )
        ).scalar_one()

    again = client.post(f"/v1/spots/suggestions/{key}/dismiss", headers=_as(studio["token_ana"]))
    assert again.json() == {"dismissed": True, "announced": True}
    async with owner.begin() as c:
        second = (
            await c.execute(
                text("SELECT read_at FROM user_notifications WHERE dedupe_key = :k"), {"k": key}
            )
        ).scalar_one()
    assert first == second


async def test_dismissing_something_NOBODY_announced_silences_it_anyway(client, studio):
    """**The debt of wave 64c, closed by migration 0117.**

    That wave wrote no migration, so the only durable «no me lo vuelvas a
    sugerir» was the `read_at` of the person's own notice — and a field the
    weekly sweep had not reached yet has no notice to mark. This same call used
    to answer `dismissed: false` on both counts, and the screen had to explain
    why in a sentence beside a button it could not offer.

    Now the silence has a row of its own, so `announced: false` is still a true
    and useful fact about the suggestion and it is no longer a condition for
    anything. It stays a 200 for the reason it always was: the suggestion the
    caller named does exist, and answering «no such thing» about a field the
    strip is painting is the kind of reply that sends somebody looking for a bug.
    """
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    key = next(s for s in found if abs(s["lat"] - FIELD_LAT) < 0.01)["key"]

    answer = client.post(f"/v1/spots/suggestions/{key}/dismiss", headers=_as(studio["token_ana"]))
    assert answer.status_code == 200
    assert answer.json() == {"dismissed": True, "announced": False}

    # And it is gone from the strip for good, with nothing ever announced.
    after = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    assert not any(s["key"] == key for s in after)


async def test_a_key_that_is_not_one_of_ours_is_refused_by_its_shape(client, studio):
    """And with a coded refusal, never a 500 out of a parse.

    What arrives is a path segment, i.e. something anybody can type.
    """
    answer = client.post(
        "/v1/spots/suggestions/currency:abc:2026-06/dismiss", headers=_as(studio["token_ana"])
    )
    assert answer.status_code == 422, answer.text


# ---------------------------------------------------------------------------
# 4 · The bell is a PERSON's, and the studio is shared
# ---------------------------------------------------------------------------


async def test_ana_silencing_it_does_not_silence_it_for_bruno(client, studio, owner):
    """The frontier this feature actually has, and no other test in the tree draws it.

    The take-off points are the STUDIO's, so both members see the same field. The
    dismissal is a row on ONE person's bell (`user_notifications_propios`, 0099),
    so Bruno keeps seeing what Ana silenced — which is correct: he never said no.
    """
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    key = next(s for s in found if abs(s["lat"] - FIELD_LAT) < 0.01)["key"]
    await _announce(owner, studio["ana"], key)
    client.post(f"/v1/spots/suggestions/{key}/dismiss", headers=_as(studio["token_ana"]))

    ana = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    bruno = client.get("/v1/spots/suggestions", headers=_as(studio["token_bruno"])).json()
    assert not any(s["key"] == key for s in ana)
    assert any(s["key"] == key for s in bruno)


async def test_anas_press_does_not_touch_BRUNOS_notice(client, studio, owner):
    """RLS and not a `WHERE`, on BOTH halves of what a press writes.

    Ana silences the field for herself — that is her own row of
    `spot_suggestion_dismissals`, and since 0117 it needs nothing announced — and
    `announced: false` says the true thing: **she has no notice about it**, the
    one that exists is Bruno's and the policy of 0099 does not show it to her.
    The half that matters is that Bruno's `read_at` is untouched and his strip
    still carries the field: a status code alone would not show either.
    """
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_bruno"])).json()
    key = next(s for s in found if abs(s["lat"] - FIELD_LAT) < 0.01)["key"]
    await _announce(owner, studio["bruno"], key)

    answer = client.post(f"/v1/spots/suggestions/{key}/dismiss", headers=_as(studio["token_ana"]))
    assert answer.json() == {"dismissed": True, "announced": False}

    async with owner.begin() as c:
        read_at = (
            await c.execute(
                text(
                    "SELECT read_at FROM user_notifications WHERE dedupe_key = :k AND user_id = :u"
                ),
                {"k": key, "u": studio["bruno"]},
            )
        ).scalar_one()
    assert read_at is None

    still = client.get("/v1/spots/suggestions", headers=_as(studio["token_bruno"])).json()
    assert any(s["key"] == key for s in still)


# ---------------------------------------------------------------------------
# 5 · The key is the one the sweep writes
# ---------------------------------------------------------------------------


async def test_the_served_key_is_the_dedupe_key_of_the_notice(client, studio):
    """The two ends match a live group against a week-old notice by this string.

    A hash would only match an identical centroid, which is the thing that does not
    survive one more flight; the key carries the point snapped to a ~50 m grid.
    """
    found = client.get("/v1/spots/suggestions", headers=_as(studio["token_ana"])).json()
    site = next(s for s in found if abs(s["lat"] - FIELD_LAT) < 0.01)
    assert site["key"] == site_key(site["lat"], site["lon"])
