# SPDX-License-Identifier: AGPL-3.0-or-later
"""Correcting a crew record (issue #211).

`test_crew.py` defends the FRONTIER and the BRAKES of 0068 against the database,
with SQL. This defends the correction, and that is why it goes through the **real
ASGI stack with the `aerset_app` role**: what has to be assertable is not that
an `UPDATE` works —that is what 0068's policy says— but that the whole route
behaves, and here the route is the only thing standing between a typo and a name
sealed for ever.

Four properties, in order of weight:

  1. **Another studio's record answers 404 and not 403**, and is not touched. Same
     criterion as the other studio's invitation of #60 and as the 409 of the
     custom domain of #156: telling «no existe» from «no es tuya» turns the route
     into an oracle with which to enumerate somebody else's records — which here
     are people's names and identity documents. The 404 is only half of it: the
     other half is that the other studio's row is still the same AFTERWARDS,
     because a correct response on top of a write that did happen is worse than a
     403.
  2. **Correcting does not unlink the account.** `user_id` is not in the body of
     the correction, so the form —which never sends it— cannot wipe it by
     omission. It was a real bug and of the worst kind: `model_dump()` would have
     brought it in as `None` and **saving the province would have unlinked the
     account silently**, with not a single error.
  3. **The document warns and NEVER prevents saving** (`identity.py`). A `pattern`
     or a Pydantic validator here would prevent correcting the name because of the
     very field one came to correct, i.e. the dead end all over again.
  4. **The duplicate is refused by the INDEX**, translated into a 409 with a
     sentence that says what to do, when correcting too. A prior query is not
     atomic.

It needs the local stack: `docker compose up -d postgres` and `alembic upgrade
head`. It skips (never passes silently) when unreachable.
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

#: The tenant the development shortcut maps to, and the one `seed.py` seeds.
DEV_TENANT = "dev-tenant"

#: A DNI with the letter changed: 12345678 asks for `Z`. It is what `identity.py`
#: warns about and what this file requires to be stored UNCHANGED.
DNI_WITH_A_BAD_LETTER = "12345678A"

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
async def scenario(owner):
    """Three records: one linked to an account, a loose one with a document, and
    one belonging to ANOTHER studio.

    It is seeded with the OWNER role because it has to write into somebody else's
    tenant, which is exactly what the application's role cannot do — and because
    `user` and `organization` belong to Better Auth.
    """
    suffix = uuid.uuid4().hex[:10]
    data: dict[str, object] = {
        "ajena": f"org-ajena-{suffix}",
        "cuenta": f"u-{suffix}",
        "otra_cuenta": f"u2-{suffix}",
        # A document unique per run: 0068's index is per tenant, and `dev-tenant`
        # may have records seeded by `seed.py`.
        "doc_ocupado": f"X{suffix[:7].upper()}",
    }
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": data["ajena"]},
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id, plan) VALUES (:t, 'FREE')"),
            {"t": data["ajena"]},
        )
        for uid in (data["cuenta"], data["otra_cuenta"]):
            await conn.execute(
                text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :email)'),
                {"id": uid, "email": f"{uid}@ejemplo.test"},
            )
        data["vinculada"] = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname, phone, "
                    "user_id) VALUES (:t, 'Ana', 'Ruíz', '600 000 000', :u) RETURNING id"
                ),
                {"t": DEV_TENANT, "u": data["cuenta"]},
            )
        ).scalar_one()
        data["con_documento"] = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, doc_type, doc_number) "
                    "VALUES (:t, 'Carla', 'DNI', :d) RETURNING id"
                ),
                {"t": DEV_TENANT, "d": data["doc_ocupado"]},
            )
        ).scalar_one()
        data["de_otro"] = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname) "
                    "VALUES (:t, 'Bruno', 'Sáez') RETURNING id"
                ),
                {"t": data["ajena"]},
            )
        ).scalar_one()
    yield data
    async with owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM crew_members WHERE id = ANY(:ids)"),
            {"ids": [data["vinculada"], data["con_documento"]]},
        )
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": data["ajena"]})
        await conn.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [data["cuenta"], data["otra_cuenta"]]},
        )


@pytest.fixture
def client(monkeypatch):
    """The real ASGI stack with the development shortcut switched on.

    Two things that are not a matter of taste:

      - `dev_auth_bypass_active` ALSO requires `environment == "local"`, so both
        are set. Reading only the flag is exactly what `test_dev_auth_bypass.py`
        forbids, and here it would serve to make this pass in an environment where
        the route does not behave the same.
      - **They are set with `monkeypatch` and not by writing `os.environ`**,
        because `Settings` reads the process environment and pytest walks the
        files in alphabetical order: `test_crew_edit` falls BEFORE
        `test_dev_auth_bypass`, so a `DEV_AUTH_BYPASS=true` that is not undone
        turns red the test that checks that **the default value is off** — in a
        file that has nothing to do with this. Verified by letting it escape.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    # The cache is dropped AFTER `monkeypatch` undoes the environment, so that
    # whoever reads the settings next does not find the ones from here.
    monkeypatch.undo()
    get_settings.cache_clear()


def _body(**changes) -> dict:
    """The body the screen sends: the WHOLE record, and with no `user_id`.

    It is written out in full on purpose, because the PRG form sends all of its
    fields on every submission — testing with half a body would test a request
    nobody makes.
    """
    base = {
        "first_name": "Ana",
        "first_surname": "Ruiz",
        "second_surname": None,
        "doc_type": None,
        "doc_number": None,
        "province": None,
        "phone": None,
        "email": None,
        "competency_cert": None,
        "training_accreditation": None,
        "insurance_policy": None,
        "insurer": None,
        "insurance_valid_until": None,
        "notes": None,
    }
    base.update(changes)
    return base


async def _row(owner, member_id) -> dict:
    async with owner.connect() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT first_name, first_surname, phone, doc_type, doc_number, user_id "
                        "FROM crew_members WHERE id = :id"
                    ),
                    {"id": member_id},
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row else {}


class TestTheFrontierIsStillTheSame:
    async def test_another_studios_record_does_not_exist(self, client, scenario):
        """404 and not 403. What sits on the other side are a person's name and
        identity document, so confirming that that record exists is already
        telling something."""
        r = client.patch(
            f"/v1/crew/{scenario['de_otro']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(first_name="Suplantado"),
        )
        assert r.status_code == 404, r.text

    async def test_and_the_other_studios_record_is_untouched(self, client, scenario, owner):
        """The other half, and the one that really matters: a 404 on top of a
        write that did happen would be worse than an honest 403."""
        before = await _row(owner, scenario["de_otro"])
        client.patch(
            f"/v1/crew/{scenario['de_otro']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(first_name="Suplantado"),
        )
        assert await _row(owner, scenario["de_otro"]) == before
        assert before["first_name"] == "Bruno"


class TestCorrectingTheTypo:
    async def test_the_name_and_the_phone_are_corrected(self, client, scenario, owner):
        """The whole dead end of #211: without this, the only way out was to
        delete, and deleting is blocked as soon as that person has an archived
        document."""
        r = client.patch(
            f"/v1/crew/{scenario['vinculada']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(first_name="Ana", first_surname="Ruiz", phone="600 111 222"),
        )
        assert r.status_code == 200, r.text
        assert r.json()["display_name"] == "Ana Ruiz"
        row = await _row(owner, scenario["vinculada"])
        # The extra accent was the typo; the right surname is «Ruiz».
        assert row["first_surname"] == "Ruiz"
        assert row["phone"] == "600 111 222"

    async def test_correcting_does_NOT_unlink_the_account(self, client, scenario, owner):
        """The silent failure this issue had armed.

        The form does not send `user_id`, so with the field inside the body
        `model_dump()` would have brought it in as `None` and correcting a phone
        number would have wiped the account off the record **with not a single
        error**. `user_id` is no longer in `CrewMemberIn`: linking and unlinking
        are a different act.
        """
        r = client.patch(
            f"/v1/crew/{scenario['vinculada']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(province="Cantabria"),
        )
        assert r.status_code == 200, r.text
        assert r.json()["user_id"] == scenario["cuenta"]
        assert (await _row(owner, scenario["vinculada"]))["user_id"] == scenario["cuenta"]

    async def test_a_user_id_in_the_body_does_not_move_the_account(self, client, scenario, owner):
        """And it is not enough that the screen does not send it: the route does
        not accept it either.

        It is tried with ANOTHER person's account, which is the expensive one:
        `user_id` decides whose somebody's documents are, and 0068's
        `ux_crew_members_tenant_user` index says «una cuenta, una ficha».
        """
        r = client.patch(
            f"/v1/crew/{scenario['vinculada']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(user_id=scenario["otra_cuenta"]),
        )
        assert r.status_code == 200, r.text
        assert (await _row(owner, scenario["vinculada"]))["user_id"] == scenario["cuenta"]

    async def test_a_document_that_does_not_add_up_WARNS_and_is_saved(
        self, client, scenario, owner
    ):
        """Nothing in `identity.py` prevents saving, and here less than anywhere
        else: refusing would leave the rest of the record uncorrected because of
        the very field one came to correct."""
        r = client.patch(
            f"/v1/crew/{scenario['vinculada']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(doc_type="DNI", doc_number=DNI_WITH_A_BAD_LETTER),
        )
        assert r.status_code == 200, r.text
        warnings = r.json()["warnings"]
        assert warnings and warnings[0]["campo"] == "doc_number"
        # It is stored EXACTLY AS the person holding the document typed it.
        assert (await _row(owner, scenario["vinculada"]))["doc_number"] == DNI_WITH_A_BAD_LETTER

    async def test_correcting_towards_an_already_taken_document_is_a_409(self, client, scenario):
        """The duplicate is refused by the index and translated, when correcting
        too: two records with the same document are the same person, and their
        certificates would end up split between the two."""
        r = client.patch(
            f"/v1/crew/{scenario['vinculada']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(doc_type="DNI", doc_number=scenario["doc_ocupado"]),
        )
        assert r.status_code == 409, r.text
        assert "documento" in r.json()["detail"]

    async def test_a_very_long_province_is_a_422_and_not_a_500(self, client, scenario):
        """`province` was the only field of the record with no `max_length`, so a
        200-character string travelled all the way to PostgreSQL and came back as
        `StringDataRightTruncationError` — i.e. a 500 on the screen that exists to
        fix a typo. It is the hole `test_portfolio_limits.py` closed back in the
        day for the portfolio pieces."""
        r = client.patch(
            f"/v1/crew/{scenario['vinculada']}",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(province="C" * 200),
        )
        assert r.status_code == 422, r.text


class TestCreatingAFicha:
    """Creation cannot set the account either (issue #211 audit, wave 51).

    The PATCH was blinded to `user_id` back in #211; the POST was not, and it
    validated nothing about the id it wrote — not that it was a real account and
    not that it belonged to a member of THIS tenant. Nothing in the product
    reads a ficha's `user_id` for a decision (it prints «con cuenta» and no
    more), so the direction is to retire the write rather than fake a validation
    for #44's not-yet-built linking act. Same shape as the withdrawn custom
    domain: the field is a write nobody reads.
    """

    async def test_a_user_id_in_the_create_body_is_ignored(self, client, scenario, owner):
        """POST /v1/crew with somebody else's account in the body creates a ficha
        linked to NOBODY. The other account is the expensive case: `user_id`
        decides whose documents are whose, and a simple FK would have let a
        member claim any account in the system.
        """
        r = client.post(
            "/v1/crew",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(first_name="Nueva", user_id=scenario["otra_cuenta"]),
        )
        assert r.status_code == 201, r.text
        assert r.json()["user_id"] is None
        member_id = r.json()["id"]
        try:
            assert (await _row(owner, member_id))["user_id"] is None
        finally:
            async with owner.begin() as conn:
                await conn.execute(
                    text("DELETE FROM crew_members WHERE id = :id"), {"id": member_id}
                )

    async def test_a_plain_create_still_works(self, client, owner):
        """The field being gone must not have broken the ordinary path."""
        r = client.post(
            "/v1/crew",
            headers={"Authorization": "Bearer dev-bypass-token"},
            json=_body(first_name="Diego", first_surname="Mora"),
        )
        assert r.status_code == 201, r.text
        assert r.json()["display_name"] == "Diego Mora"
        assert r.json()["user_id"] is None
        async with owner.begin() as conn:
            await conn.execute(
                text("DELETE FROM crew_members WHERE id = :id"), {"id": r.json()["id"]}
            )
