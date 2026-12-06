# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two people of one studio read the SAME NOTAM list in two languages.

Issue **#226**. `aerset_domain.notam` used to hand back finished Spanish
sentences; it now answers with facts and the key of each reason, and
`notam_notes.py` composes the words. This is the half that proves the CABLE
reaches them — that `principal.locale` gets from `user."preferredLanguage"`
(migration 0096) all the way to a footnote under a NOTAM on Operaciones.

## Why it is not a fabricated principal

`packages/shared-domain/tests/test_notam_notes.py` already pins the seven
sentences against a baseline transcribed from the previous state, in both
languages, and it does it without a database. What that file cannot prove is
that anything ever passes a locale in. A hand-made `Principal` here would prove
the sentence a second time and the cable not at all — the reason
`test_equipment_warnings.py` and `test_principal_locale.py` are shaped the way
they are.

So: two real rows in `"user"`, two real rows in `"session"`, the real ASGI stack,
the real `_resolve_from_db`, and only ONE thing replaced — the outgoing HTTP
client, because ENAIRE and Open-Meteo are not this test's business and a network
call is not a fact about our translation.

## What must NOT differ with the language, and it is most of the answer

The list, its ORDER, and every fact in it. `notam_id`, `daily_schedule`,
`lower_text` and the verdicts are ENAIRE's own characters and our own engine's
enum — a payload that changed shape with the reader would mean the words had
leaked into the decision, which is exactly what the refactor took apart. Only
`notes` moves.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
Skipped — never silently passed — when unreachable.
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

# Santander, where the real V25702/26 below is published.
LAT, LON = 43.4795, -3.7744

#: 23:30-00:30 local Madrid on 14 August is **21:30-22:30 UTC**, which is the
#: two-hour trap the domain module is written around and, here, what puts the
#: shoot outside a NOTAM active `0800-2100`. Chosen so one NOTAM of the three is
#: ruled out on its SCHEDULE — the reason whose sentence quotes item D verbatim.
QUERY = f"lat={LAT}&lon={LON}&height_m=120&date=2026-08-14&start=23:30&end=00:30"


def _notam(**attributes: object) -> dict:
    """One ENAIRE feature. The keys are servAIS NOTAM_UAS_APP_V3's own."""
    return {"attributes": attributes}


#: Three NOTAMs, one per family of reason, so the assertion below is about the
#: whole list and not about one sentence.
#:
#:   - `V25702/26` is the real Santander one (04/06 08:00 -> 31/08 21:00, D)
#:     0800-2100, F) GND, G) 00120M AGL). The shoot's hours fall outside item D.
#:   - `V35409/26` is the real Candasnos one, whose item D is anchored to sunrise
#:     and sunset: a shape this product declines to read, so the NOTAM is KEPT
#:     and says why.
#:   - `V90001/26` has a floor above the shoot's ceiling. Invented, because the
#:     Santander sample publishes `GND` and every UAS NOTAM observed does.
NOTAM_FEATURES = [
    _notam(
        notamId="V25702/26",
        itemA="LEXJ",
        itemBstr="04/06/2026 08:00:00",
        itemCstr="31/08/2026 21:00:00",
        itemD="0800-2100",
        itemE="ZONA SEGREGADA PARA OPERACION DE UAS",
        itemF="GND",
        itemG="00120M AGL",
        LOWER_VAL=0,
        UPPER_VAL=400,
    ),
    _notam(
        notamId="V35409/26",
        itemA="LEZG",
        itemBstr="19/07/2026 04:37:00",
        itemCstr="31/08/2026 19:01:00",
        itemD="SR-SS",
        itemE="ZONA SEGREGADA PARA OPERACION DE UAS",
        itemF="SFC",
        itemG="00120M AGL",
    ),
    _notam(
        notamId="V90001/26",
        itemA="LEXJ",
        itemBstr="01/08/2026 00:00:00",
        itemCstr="31/08/2026 23:59:00",
        itemD=None,
        itemE="ZONA SEGREGADA PARA OPERACION DE UAS",
        itemF="00150M AGL",
        itemG="00300M AGL",
    ),
]


class _Outgoing:
    """The only thing replaced. Everything else is the product.

    It answers by URL rather than by call order: `airspace` fires five requests
    in one `gather` plus a second round trip for the obstacles, and pinning an
    order would make this file fail on a change that has nothing to do with it.
    """

    def client(self):
        class _Response:
            def __init__(self, body: dict) -> None:
                self._body = body

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return self._body

        class _Client:
            def __init__(self, *a, **k) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None):
                target = str(url)
                if "elevation" in target:
                    return _Response({"elevation": [30.0]})
                if "NOTAM" in target:
                    return _Response({"features": NOTAM_FEATURES})
                # Zones, CTR/ATZ frequencies and obstacles. Empty is a normal
                # answer for all three and none of them is what is being tested.
                return _Response({"features": []})

        return _Client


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
async def studio(owner):
    """One studio and two people: one who chose English, one who chose nothing.

    `bruno` has chosen NOTHING, which is the state of every account the day
    migration 0096 landed and therefore the case that must not change a byte.
    """
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-notam-{s}"}
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
            {"t": d["org"]},
        )
        for who, language in (("ada", "en"), ("bruno", None)):
            d[who] = f"u-{who}-{s}"
            d[f"{who}_token"] = f"tok-{who}-{s}"
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email, "preferredLanguage") '
                    "VALUES (:id, :id, :email, :lang)"
                ),
                {"id": d[who], "email": f"{d[who]}@ejemplo.test", "lang": language},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role) '
                    "VALUES (:id, :org, :user, 'owner')"
                ),
                {"id": f"m-{who}-{s}", "org": d["org"], "user": d[who]},
            )
            await conn.execute(
                text(
                    'INSERT INTO "session" (id, "expiresAt", token, "userId", '
                    '"activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
                ),
                {"id": f"s-{d[who]}", "token": d[f"{who}_token"], "user": d[who], "org": d["org"]},
            )
    yield d
    async with owner.begin() as conn:
        await conn.execute(text("DELETE FROM usage_events WHERE tenant_id = :o"), {"o": d["org"]})
        # The airspace route brakes as well as counts (issue #88), so every run
        # leaves a bucket behind, and NOBODY sweeps `rate_limit` in a laptop's
        # database. Same cleanup `test_meteo_usage.py` writes, for the same
        # reason: an afternoon of `pytest` otherwise leaves hundreds of rows.
        await conn.execute(
            text("DELETE FROM rate_limit WHERE bucket LIKE '%' || :o"), {"o": d["org"]}
        )
        await conn.execute(
            text("DELETE FROM tenant_settings WHERE tenant_id = :o"), {"o": d["org"]}
        )
        await conn.execute(
            text('DELETE FROM "session" WHERE "activeOrganizationId" = :o'), {"o": d["org"]}
        )
        await conn.execute(
            text('DELETE FROM "member" WHERE "organizationId" = :o'), {"o": d["org"]}
        )
        await conn.execute(
            text('DELETE FROM "user" WHERE id IN (:a, :b)'), {"a": d["ada"], "b": d["bruno"]}
        )
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})


def _airspace_for(token: str) -> dict:
    """The real ASGI stack, with the principal cache emptied.

    Same reason `test_principal_locale.py` gives: that cache holds the resolved
    language for `session_cache_ttl`, and this file drives two people through one
    process. Without clearing it the test would be measuring the cache.
    """
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app
    from aerset_api.routes import geo

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"

    previous = geo.httpx2.AsyncClient
    geo.httpx2.AsyncClient = _Outgoing().client()
    try:
        with TestClient(app) as client:
            response = client.get(
                f"/v1/geo/airspace?{QUERY}", headers={"Authorization": f"Bearer {token}"}
            )
    finally:
        geo.httpx2.AsyncClient = previous
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True, body
    return body


def _by_id(body: dict) -> dict[str, dict]:
    return {n["notam_id"]: n for n in body["notams"]}


class TestTwoPeopleOfOneStudioReadOneAirspaceLookup:
    def test_the_one_who_chose_english_is_answered_in_english(self, studio) -> None:
        notams = _by_id(_airspace_for(studio["ada_token"]))
        assert notams["V25702/26"]["notes"] == [
            "Active only 0800-2100 UTC; the shoot's hours fall outside it."
        ]
        assert notams["V35409/26"]["notes"] == [
            "Daily schedule «SR-SS»: we could not bound the hours, so it is kept."
        ]
        assert notams["V90001/26"]["notes"] == [
            "Its floor is at 150 m AGL, above the shoot's 120 m."
        ]

    def test_the_one_who_chose_nothing_reads_what_they_always_read(self, studio) -> None:
        """The account that has never been asked. Its sentences are the baseline's."""
        notams = _by_id(_airspace_for(studio["bruno_token"]))
        assert notams["V25702/26"]["notes"] == [
            "Activo solo 0800-2100 UTC; las horas del rodaje quedan fuera."
        ]
        assert notams["V35409/26"]["notes"] == [
            "Horario diario «SR-SS»: no se pudo acotar el horario, se mantiene."
        ]
        assert notams["V90001/26"]["notes"] == [
            "Su suelo está en 150 m AGL, por encima de los 120 m del rodaje."
        ]

    def test_only_the_words_differ(self, studio) -> None:
        """The assertion that would have been vacuous the day before this change.

        Before the refactor these two answers were byte for byte identical, and
        that identity is what the whole wave is about. What must NOT differ is
        the list, its order, the verdicts or any fact in it: those are ENAIRE's
        characters and our engine's enum, and a payload that changed shape with
        the reader would mean the words had leaked into the decision.
        """
        english = _airspace_for(studio["ada_token"])
        spanish = _airspace_for(studio["bruno_token"])

        assert [n["notam_id"] for n in english["notams"]] == [
            n["notam_id"] for n in spanish["notams"]
        ]
        for en, es in zip(english["notams"], spanish["notams"], strict=True):
            assert en["notes"] != es["notes"], en["notam_id"]
            for fact in (
                "notam_id",
                "aerodrome",
                "valid_from",
                "valid_to",
                "daily_schedule",
                "text",
                "lower_text",
                "upper_text",
                "applies",
                "period",
                "schedule",
                "height",
            ):
                assert en[fact] == es[fact], (en["notam_id"], fact)

    def test_the_one_that_reaches_the_flight_is_first_and_annotated_in_both(self, studio) -> None:
        """Everything that could be ruled out sinks; the sort key is not the words.

        `V35409/26` is the only one that still reaches the shoot —its schedule is
        a shape we decline to read, so it is KEPT— and it has to lead the list in
        both languages, with its reason on it.
        """
        for token in (studio["ada_token"], studio["bruno_token"]):
            body = _airspace_for(token)
            assert [n["applies"] for n in body["notams"]] == [True, False, False]
            assert body["notams"][0]["notam_id"] == "V35409/26"
            assert len(body["notams"][0]["notes"]) == 1

    def test_no_spanish_mark_survives_in_the_english_notes(self, studio) -> None:
        """The detector, with its probe fired at the Spanish answer right after.

        Same criterion as `test_equipment_warnings.py`: an accent or a Spanish
        function word. It has to be fired at the other language too, because a
        detector that stopped seeing Spanish would leave this green over an
        untranslated sentence.
        """
        marks = ("á", "é", "í", "ó", "ú", "ñ", " del ", " las ", " se ")
        english = " ".join(
            note for n in _airspace_for(studio["ada_token"])["notams"] for note in n["notes"]
        )
        spanish = " ".join(
            note for n in _airspace_for(studio["bruno_token"])["notams"] for note in n["notes"]
        )
        assert not [m for m in marks if m in english], english
        assert [m for m in marks if m in spanish], "the detector stopped seeing Spanish"

    def test_item_d_is_not_translated(self, studio) -> None:
        """`0800-2100` and `SR-SS` are ENAIRE's characters, in both languages."""
        for token in (studio["ada_token"], studio["bruno_token"]):
            notams = _by_id(_airspace_for(token))
            assert "0800-2100" in notams["V25702/26"]["notes"][0]
            assert "SR-SS" in notams["V35409/26"]["notes"][0]
