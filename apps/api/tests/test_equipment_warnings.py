# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kit warning of #113, in two languages — and the Spanish did not move.

Issue **#226**, the studio's first SERVER-composed sentence to get a second
language. `ShootDetailOut.equipment_warnings` was picked before anything else on
that screen for a frontier reason and not a size one:

  - it says a fact about THIS studio's inventory —an open repair, a status its
    owner typed— so it is interface and not something the product affirms about
    the regulation;
  - nothing downstream joins on its words: `rodajes/[id].astro` prints the list
    and `equipment_warnings` is the wire key, which does not move. Its two
    neighbours on that screen fail exactly that test — a checklist line with a
    rule behind it is an AFFIRMATION, and `flight_conditions`' factor names are a
    JOIN KEY the browser looks a glyph up by.

## What is asserted, and in which of the two ways

1. **The Spanish did not move a byte**, against a BASELINE transcribed from the
   code as it stood before the catalogue — never against the catalogue itself,
   which would pass whatever it said. That is the shape `test_quota_messages.py`
   set for the eight 402s.
2. **Two people of the same studio read the same shoot in two languages**,
   against a real PostgreSQL and through the real ASGI stack, which is the shape
   of `test_principal_locale.py`. It is deliberately not asserted with a
   fabricated principal: what is being proved is that the cable reaches this
   sentence, and a hand-made `Principal` proves the sentence and not the cable.
3. **The list does not change ORDER or LENGTH with the language.** The sort key
   is the item's own name — brand and model as its owner typed them, i.e. a
   datum — so two people of one studio have to be reading the same list in the
   same order, with only the words differing.

Needs the local stack for the second half: `docker compose up -d postgres` and
`alembic upgrade head`. Skipped — never silently passed — when unreachable.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.shoots import _equipment_warnings
from aerset_domain.enums import EquipmentStatus
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)


# ---------------------------------------------------------------------------
# 1 · The baseline: what the code said before there was a catalogue
# ---------------------------------------------------------------------------

#: Transcribed by hand from `routes/shoots.py` as of 2026-08-21, BEFORE the copy
#: moved: `f"{name} {' y '.join(reasons)}."` over «tiene una reparación
#: abierta» / «tiene N reparaciones abiertas» / `_STATUS_THAT_WARNS`.
#:
#: Written out rendered, with concrete values, because a template compared with
#: a template hides exactly the mistake this is here for — a lost space, a lost
#: full stop, a joiner that grew one.
SPANISH_BASELINE = {
    "one_repair": "DJI Mavic 3 tiene una reparación abierta.",
    "two_repairs": "DJI Mavic 3 tiene 2 reparaciones abiertas.",
    "maintenance": "DJI Mavic 3 está marcado como en mantenimiento.",
    "retired": "DJI Mavic 3 está marcado como retirado.",
    "both": ("DJI Mavic 3 tiene una reparación abierta y está marcado como en mantenimiento."),
    "no_brand": "Mavic 3 tiene una reparación abierta.",
}

#: The same six, in English. They are here for the same reason the Spanish are:
#: so that the day somebody edits `en.py` the diff of this file says what moved.
ENGLISH_BASELINE = {
    "one_repair": "DJI Mavic 3 has an open repair.",
    "two_repairs": "DJI Mavic 3 has 2 open repairs.",
    "maintenance": "DJI Mavic 3 is marked as under maintenance.",
    "retired": "DJI Mavic 3 is marked as retired.",
    "both": "DJI Mavic 3 has an open repair and is marked as under maintenance.",
    "no_brand": "Mavic 3 has an open repair.",
}


@dataclass
class _Item:
    """The four attributes `_equipment_warnings` reads, and nothing else."""

    model: str = "Mavic 3"
    brand: str | None = "DJI"
    open_repairs: int = 0
    status: str = EquipmentStatus.OPERATIONAL


@dataclass
class _Shoot:
    equipment: list[_Item] = field(default_factory=list)


CASES = {
    "one_repair": _Item(open_repairs=1),
    "two_repairs": _Item(open_repairs=2),
    "maintenance": _Item(status=EquipmentStatus.MAINTENANCE),
    "retired": _Item(status=EquipmentStatus.RETIRED),
    "both": _Item(open_repairs=1, status=EquipmentStatus.MAINTENANCE),
    "no_brand": _Item(brand=None, open_repairs=1),
}


class TestTheSpanishDidNotMove:
    @pytest.mark.parametrize("case", sorted(CASES))
    def test_each_sentence_is_the_one_that_was_there(self, case: str) -> None:
        got = _equipment_warnings(_Shoot([CASES[case]]), "es")
        assert got == [SPANISH_BASELINE[case]]

    @pytest.mark.parametrize("case", sorted(CASES))
    def test_the_english_is_the_one_that_was_signed_off(self, case: str) -> None:
        got = _equipment_warnings(_Shoot([CASES[case]]), "en")
        assert got == [ENGLISH_BASELINE[case]]

    def test_an_operational_item_with_no_fault_says_nothing(self) -> None:
        """The absence is the product: a warning about everything is no warning."""
        for locale in ("es", "en"):
            assert _equipment_warnings(_Shoot([_Item()]), locale) == []

    def test_the_baseline_is_not_comparing_the_catalogue_with_itself(self) -> None:
        """The probe: the two languages have to actually differ.

        Without this, a catalogue that answered Spanish for every locale would
        pass the English half above only if somebody had also written the Spanish
        into `ENGLISH_BASELINE` — which is a mistake a tired reviewer makes.
        """
        for case in CASES:
            assert SPANISH_BASELINE[case] != ENGLISH_BASELINE[case], case


class TestTheListItselfDoesNotMoveWithTheLanguage:
    def test_order_and_length_are_the_same_in_both_languages(self) -> None:
        shoot = _Shoot(
            [
                _Item(brand="Zenmuse", model="H20", open_repairs=1),
                _Item(brand="DJI", model="Mavic 3", status=EquipmentStatus.RETIRED),
                _Item(brand=None, model="Anafi", open_repairs=3),
            ]
        )
        spanish = _equipment_warnings(shoot, "es")
        english = _equipment_warnings(shoot, "en")
        assert len(spanish) == len(english) == 3
        # The sort key is the item's own name, which is a datum and is not
        # translated — so the two lists name the same kit in the same order.
        assert [line.split(" ")[0] for line in spanish] == ["Anafi", "DJI", "Zenmuse"]
        assert [line.split(" ")[0] for line in english] == ["Anafi", "DJI", "Zenmuse"]

    def test_the_item_name_is_never_translated(self) -> None:
        """It is what its owner typed into the inventory. A datum, not copy."""
        shoot = _Shoot([_Item(brand="Cámara vieja", model="Réflex", open_repairs=1)])
        assert _equipment_warnings(shoot, "en") == ["Cámara vieja Réflex has an open repair."]


# ---------------------------------------------------------------------------
# 2 · Two people, two languages, one shoot — against the real database
# ---------------------------------------------------------------------------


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
    """One studio, two people —English and nothing chosen— and one shoot.

    The shoot carries two pieces of kit that warn for the two different reasons,
    which is what makes the assertion below about the whole list and not about
    one sentence. `bruno` has chosen NOTHING, which is the state of every account
    the day migration 0096 landed and therefore the case that must not change.
    """
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-eqw-{s}"}
    ids = {k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "drone", "camera")}
    d |= ids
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
                {
                    "id": f"s-{d[who]}",
                    "token": d[f"{who}_token"],
                    "user": d[who],
                    "org": d["org"],
                },
            )
        await conn.execute(
            text(
                "INSERT INTO projects (id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Rodaje de prueba', :slug, 'ACTIVE')"
            ),
            {"id": d["project"], "t": d["org"], "slug": f"p-{s}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, environment) "
                "VALUES (:id, :t, 'Playa', 'RURAL')"
            ),
            {"id": d["location"], "t": d["org"]},
        )
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mavic 3', 'OPERATIONAL')"
            ),
            {"id": d["drone"], "t": d["org"]},
        )
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                "VALUES (:id, :t, 'CAMERA', 'Zenmuse', 'H20', 'MAINTENANCE')"
            ),
            {"id": d["camera"], "t": d["org"]},
        )
        # The drone warns because of an OPEN fault, the camera because of the
        # status its owner declared. Neither is derived from the other, which is
        # the whole reason `_equipment_warnings` looks at two things.
        await conn.execute(
            text(
                "INSERT INTO repairs (tenant_id, equipment_id, reported_on, failure, "
                "repaired_by) VALUES (:t, :e, :on, 'Motor trasero', 'OPERATOR')"
            ),
            {"t": d["org"], "e": d["drone"], "on": date.today() - timedelta(days=3)},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots (id, tenant_id, project_id, location_id, "
                "scheduled_date, status) VALUES (:id, :t, :p, :l, :when, 'PLANNED')"
            ),
            {
                "id": d["shoot"],
                "t": d["org"],
                "p": d["project"],
                "l": d["location"],
                "when": date.today() + timedelta(days=7),
            },
        )
        for kit in ("drone", "camera"):
            await conn.execute(
                text("INSERT INTO shoot_equipment (shoot_id, equipment_id) VALUES (:s, :e)"),
                {"s": d["shoot"], "e": d[kit]},
            )
    yield d
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        for table in (
            "shoot_equipment",
            "repairs",
            "shoots",
            "equipment",
            "locations",
            "projects",
        ):
            where = "shoot_id = :s" if table == "shoot_equipment" else "tenant_id = :o"
            await conn.execute(
                text(f"DELETE FROM {table} WHERE {where}"),
                {"o": d["org"], "s": d["shoot"]},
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


def _client():
    """The real ASGI stack, with the principal cache emptied.

    Same reason `test_principal_locale.py` gives: that cache holds the resolved
    language for `session_cache_ttl`, and this file drives two people through one
    process. Without clearing it the test would be measuring the cache.
    """
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    return TestClient(app)


def _warnings_for(token: str, shoot_id: str) -> list[str]:
    with _client() as c:
        response = c.get(f"/v1/shoots/{shoot_id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()["equipment_warnings"]


class TestTwoPeopleOfOneStudioReadOneShoot:
    def test_the_one_who_chose_english_is_answered_in_english(self, studio) -> None:
        assert _warnings_for(studio["ada_token"], studio["shoot"]) == [
            "DJI Mavic 3 has an open repair.",
            "Zenmuse H20 is marked as under maintenance.",
        ]

    def test_the_one_who_chose_nothing_reads_what_they_always_read(self, studio) -> None:
        """The account that has never been asked. Its sentence is the baseline's."""
        assert _warnings_for(studio["bruno_token"], studio["shoot"]) == [
            "DJI Mavic 3 tiene una reparación abierta.",
            "Zenmuse H20 está marcado como en mantenimiento.",
        ]

    def test_the_two_answers_differ_only_in_their_words(self, studio) -> None:
        """The assertion that would have been vacuous the day before this change.

        Before the catalogue these two lists were byte for byte identical, and
        that identity is what this whole wave is about. What must NOT differ is
        their length or their order — the kit is the same kit.
        """
        english = _warnings_for(studio["ada_token"], studio["shoot"])
        spanish = _warnings_for(studio["bruno_token"], studio["shoot"])
        assert english != spanish
        assert len(english) == len(spanish) == 2
        assert [line.split(" ")[0] for line in english] == ["DJI", "Zenmuse"]
        assert [line.split(" ")[0] for line in spanish] == ["DJI", "Zenmuse"]

    def test_no_spanish_mark_survives_in_the_english_list(self, studio) -> None:
        """The detector, with its probe fired at the Spanish list right after.

        Same criterion as `test_i18n_skeleton.py` and the mail sweep: an accent
        or a Spanish function word. The item's own name can carry either —it is a
        datum— which is why the probe matters: a detector that stopped seeing the
        Spanish would leave this test green over an untranslated sentence.
        """
        marks = ("á", "é", "í", "ó", "ú", "ñ", " está ", " tiene ", " y ")
        english = " ".join(_warnings_for(studio["ada_token"], studio["shoot"]))
        spanish = " ".join(_warnings_for(studio["bruno_token"], studio["shoot"]))
        assert not [m for m in marks if m in english], english
        assert [m for m in marks if m in spanish], "the detector stopped seeing Spanish"
