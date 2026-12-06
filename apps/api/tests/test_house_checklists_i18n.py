# SPDX-License-Identifier: AGPL-3.0-or-later
"""The house points speak the account's language; the engine's points do not.

Issue **#248**, migration **0119**. The owner saw the studio in English with the
checklist points in Spanish. A checklist mixes three classes of text and they are
not treated the same, so this file drives all three through the REAL ASGI stack,
with the `aerset_app` role and against a real PostgreSQL — the shape of
`test_principal_locale.py`, which is the only place the language cable is proved
continuous rather than asserted about.

Two people of the SAME studio, on the SAME shoot:

- **Ada** chose English (`user."preferredLanguage" = 'en'`).
- **Bruno** chose nothing, which is the state of every account the day 0096
  landed and therefore the case that must not change.

What is measured here, and each one is a different rule:

1. **A house point** (`item_key = 'preflight.…'`) reads English for Ada and
   Spanish for Bruno, off the SAME row. The row is not rewritten and is not
   copied twice: the resolution is by KEY, which is what lets a shoot
   instantiated months ago read in English.
2. **A tenant's own point** (`own.*`, and a line typed straight into the shoot)
   reads as typed for both. It is theirs; translating it would be editing it.
3. **An engine point** (`origin = ENGINE`) reads the catalogue's own text for
   both. **That is the normative frontier of issue #226 and not an oversight** —
   see the docstring of the test itself.
4. **The templates listing** of `/studio/normativa` does the same, resolved off
   the row rather than by key, because there the row is what is being served.
5. **A house key with no translation falls back to the Spanish**, probed with a
   fabricated global template row written as the OWNER.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade
head`. Skipped — never silently passed — when unreachable.
"""

from __future__ import annotations

import json
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: One house point, and it is the one whose figures the owner wrote. Picked on
#: purpose: if a translation ever rounds «8 como mínimo, 14 o más» into something
#: that sounds official, this file goes red beside the catalogue guard.
HOUSE_KEY = "preflight.safety.satellites"
HOUSE_ES = "Comprobar la señal de satélites: 8 como mínimo, 14 o más es lo deseable"
HOUSE_EN = "Check the satellite signal: 8 as a minimum, 14 or more is what to aim for"

#: The tenant's own line, typed by its author in ITS language. It is deliberately
#: NOT Spanish: a tenant that writes its checklist in English must not have it
#: «translated» back for a Spanish reader.
OWN_LABEL = "Check the tripod plate before leaving"

#: An engine line. Its text is `permit_rules.checklist_label`, i.e. the permit
#: catalogue — the frontier. Written here as an ENGINE row directly rather than
#: through `evaluate_shoot`, because what is measured is how it is SERVED.
ENGINE_LABEL = "Comunicación previa a AESA — antes del 2026-10-01"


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
async def app_role():
    """An engine on `aerset_app`, the role the API actually runs as and the one
    that cannot bypass a policy. The owner fixture above is a superuser here."""
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(owner):
    """One studio, two people, one shoot with all three classes of line on it.

    **Every write that touches a FORCE-RLS table sets `app.tenant_id` first**, and
    this is not belt-and-braces: the local owner is a superuser and FORCE is
    stepped aside for it, so a probe written without the context passes on this
    laptop and dies in the PreSync hook of the cluster, where the migration role
    is `NOSUPERUSER NOBYPASSRLS` — «new row violates row-level security policy»,
    the policy rejecting the row before any `CHECK` sees it, ArgoCD retrying three
    times and the environment staying on the previous release with nothing said.
    It happened twice on 2026-09-09 (0107, 0108). `checklist_items` is one of
    those tables; so is `tenant_settings`.
    """
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-chk-{s}"}
    for who in ("ada", "bruno"):
        d[who] = f"u-{who}-{s}"
        d[f"{who}_token"] = f"tok-{who}-{s}"
    d["shoot"] = str(uuid.uuid4())
    d["project"] = str(uuid.uuid4())
    d["location"] = str(uuid.uuid4())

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
                "VALUES (:id, :t, 'Proyecto', :slug, 'ACTIVE')"
            ),
            {"id": d["project"], "t": d["org"], "slug": f"proyecto-{s}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, lat, lon, environment) "
                "VALUES (:id, :t, 'Localización', 43.46, -3.80, 'RURAL')"
            ),
            {"id": d["location"], "t": d["org"]},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots (id, tenant_id, project_id, location_id, "
                "scheduled_date, status) "
                "VALUES (:id, :t, :p, :l, current_date + 7, 'PLANNED')"
            ),
            {"id": d["shoot"], "t": d["org"], "p": d["project"], "l": d["location"]},
        )

        # The three classes of line, on one shoot.
        await conn.execute(
            text(
                "INSERT INTO checklist_items "
                "(id, tenant_id, shoot_id, label, section, state, sort, origin, backing, item_key) "
                "VALUES (uuidv7(), :t, :s, :label, 'Revisiones de seguridad', 'TODO', 1000, "
                "'OPERATIONAL', 'OPERATIONAL', :key)"
            ),
            {"t": d["org"], "s": d["shoot"], "label": HOUSE_ES, "key": HOUSE_KEY},
        )
        await conn.execute(
            text(
                "INSERT INTO checklist_items "
                "(id, tenant_id, shoot_id, label, section, state, sort, origin, backing, item_key) "
                "VALUES (uuidv7(), :t, :s, :label, 'Propios', 'TODO', 1001, "
                "'OPERATIONAL', 'OPERATIONAL', 'own.0')"
            ),
            {"t": d["org"], "s": d["shoot"], "label": OWN_LABEL},
        )
        await conn.execute(
            text(
                "INSERT INTO checklist_items "
                "(id, tenant_id, shoot_id, label, section, state, sort, origin) "
                "VALUES (uuidv7(), :t, :s, :label, 'PERMITS', 'TODO', 0, 'ENGINE')"
            ),
            {"t": d["org"], "s": d["shoot"], "label": ENGINE_LABEL},
        )

    yield d

    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("DELETE FROM checklist_items WHERE tenant_id = :o"), {"o": d["org"]}
        )
        await conn.execute(text("DELETE FROM shoots WHERE tenant_id = :o"), {"o": d["org"]})
        await conn.execute(text("DELETE FROM locations WHERE tenant_id = :o"), {"o": d["org"]})
        await conn.execute(text("DELETE FROM projects WHERE tenant_id = :o"), {"o": d["org"]})
        await conn.execute(
            text("DELETE FROM checklist_templates WHERE tenant_id = :o"), {"o": d["org"]}
        )
        await conn.execute(
            text("DELETE FROM tenant_checklist_item_overrides WHERE tenant_id = :o"),
            {"o": d["org"]},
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

    That cache holds a resolved principal — the LANGUAGE included, which is the
    accepted 300 s window written up in `auth.py` — and this file drives two
    people through the same process. Without clearing it the test would be
    measuring the cache and not the cable.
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


def _checklist(client, token: str, shoot_id: str) -> list[dict]:
    r = client.get(
        f"/v1/shoots/{shoot_id}/operational-checklist",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _by_key(rows: list[dict], key: str | None) -> dict:
    matches = [r for r in rows if r["item_key"] == key]
    assert len(matches) == 1, f"expected exactly one row with item_key={key!r}, got {len(matches)}"
    return matches[0]


class TestTheSameShootInTwoLanguages:
    """One shoot, one row per point, two readers."""

    async def test_a_house_point_reads_english_for_one_and_spanish_for_the_other(self, studio):
        """The row is NOT rewritten and there is no second copy of it.

        This is the whole design of migration 0094 cashed in: the resolution goes
        through `checklist_items.item_key`, which is stable, so a shoot that was
        instantiated before this feature existed reads in English without anything
        touching it — and a house point we re-word later reads current, because
        what the row pins is the key and not the wording.
        """
        client = _client()
        with client as c:
            english = _checklist(c, studio["ada_token"], studio["shoot"])
            spanish = _checklist(c, studio["bruno_token"], studio["shoot"])

        assert _by_key(english, HOUSE_KEY)["label"] == HOUSE_EN
        assert _by_key(spanish, HOUSE_KEY)["label"] == HOUSE_ES
        # Same row, seen twice — not two rows, and not a rewrite.
        assert _by_key(english, HOUSE_KEY)["id"] == _by_key(spanish, HOUSE_KEY)["id"]

    async def test_a_tenants_own_point_reads_AS_TYPED_for_both(self, studio):
        """The third class of text. It is theirs, in the language they wrote it,
        and there is no branch in the API that names it: `house_label` answers
        `None` for anything outside the catalogue and the stored text is served.

        The label here is English on purpose. A resolver that «helpfully» sent
        `own.*` through a translation table would have to make it Spanish for
        Bruno, and that is the failure — editing somebody's own checklist.
        """
        client = _client()
        with client as c:
            english = _checklist(c, studio["ada_token"], studio["shoot"])
            spanish = _checklist(c, studio["bruno_token"], studio["shoot"])

        assert _by_key(english, "own.0")["label"] == OWN_LABEL
        assert _by_key(spanish, "own.0")["label"] == OWN_LABEL

    async def test_the_ENGINE_point_reads_the_catalogue_for_both(self, studio):
        """**The normative frontier of issue #226, and it is a product decision
        rather than unfinished work.**

        An `origin = ENGINE` line is derived from `permit_rules`: its text is
        `checklist_label`, i.e. what the product AFFIRMS about the regulation.
        German regulation is ANOTHER regulation — another catalogue, other lead
        times, another authority — and not a translation of this one, so a
        catalogue served in English is the fastest way for somebody to fly in
        Bavaria on AESA's deadlines. The line is held mechanically by
        `packages/shared-domain/tests/test_i18n_frontier.py`, which forbids the
        permit engine and the seed from importing any message catalogue; this
        test is the same rule measured from the OUTSIDE, on the wire, where a
        future resolver applied one table too far would show up.

        The engine rows leave through `GET /v1/shoots/{id}` and never through the
        operational endpoints — which the first assertion here pins as well.
        """
        client = _client()
        with client as c:
            english = _checklist(c, studio["ada_token"], studio["shoot"])
            detail_en = c.get(
                f"/v1/shoots/{studio['shoot']}",
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            detail_es = c.get(
                f"/v1/shoots/{studio['shoot']}",
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )

        assert all(r["origin"] == "OPERATIONAL" for r in english)
        assert detail_en.status_code == 200, detail_en.text
        assert detail_es.status_code == 200, detail_es.text

        def engine_labels(payload) -> list[str]:
            return [i["label"] for i in payload.json()["checklist_items"] if i["label"]]

        assert ENGINE_LABEL in engine_labels(detail_en)
        assert ENGINE_LABEL in engine_labels(detail_es)
        assert engine_labels(detail_en) == engine_labels(detail_es)

    async def test_the_summary_sentence_comes_out_in_that_language_too(self, studio):
        """The one sentence this screen is served, and it is a #223 promise.

        Leaving it in Spanish under a list of English points would reproduce the
        bug of #248 in miniature. There is no LABEL in this response — it answers
        counts, the moments it saw, and the sentence — so the sentence is the
        whole of what there is to resolve here.
        """
        client = _client()
        with client as c:
            english = c.get(
                f"/v1/shoots/{studio['shoot']}/operational-checklist/summary",
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            spanish = c.get(
                f"/v1/shoots/{studio['shoot']}/operational-checklist/summary",
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
        assert english.status_code == 200, english.text
        assert spanish.status_code == 200, spanish.text
        assert "recorded as ticked by you" in english.json()["sentence"]
        assert "marcados por ti" in spanish.json()["sentence"]
        # The STRUCTURE does not move with the language — the counts are the same
        # facts about the same rows.
        assert english.json()["total"] == spanish.json()["total"] == 2


class TestTheTemplatesListing:
    """`/studio/normativa`, where the row being served carries its own
    translation (`items[*].label_i18n`, migration 0119)."""

    async def test_the_house_templates_read_in_the_accounts_language(self, studio):
        client = _client()
        with client as c:
            english = c.get(
                "/v1/checklist-templates",
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            spanish = c.get(
                "/v1/checklist-templates",
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
        assert english.status_code == 200, english.text
        assert spanish.status_code == 200, spanish.text

        def label_of(payload, key: str) -> str:
            for template in payload.json():
                for item in template["items"]:
                    if item["key"] == key:
                        return item["label"]
            raise AssertionError(f"{key} is not in the listing")

        assert label_of(english, HOUSE_KEY) == HOUSE_EN
        assert label_of(spanish, HOUSE_KEY) == HOUSE_ES

    async def test_a_tenants_own_template_reads_as_typed_for_both(self, studio):
        """Created through the real endpoint, so the keys are the ones the server
        mints (`own.N`) and not ones this test invented."""
        client = _client()
        with client as c:
            created = c.post(
                "/v1/checklist-templates",
                json={
                    "kind": "PREFLIGHT",
                    "title": "Nuestra propia",
                    "items": [{"section": "Propios", "label": OWN_LABEL, "sort": 0}],
                },
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
            assert created.status_code == 201, created.text
            assert created.json()["items"][0]["key"] == "own.0"

            for token in (studio["ada_token"], studio["bruno_token"]):
                listing = c.get(
                    "/v1/checklist-templates", headers={"Authorization": f"Bearer {token}"}
                )
                mine = [t for t in listing.json() if not t["is_global"]]
                assert [i["label"] for t in mine for i in t["items"]] == [OWN_LABEL]

    async def test_a_disabled_house_point_stays_disabled_in_BOTH_languages(self, studio):
        """The per-item switch of 0094 keys on the same stable `key` the
        translation does, so the two cannot come apart — and this is the assertion
        that says so instead of the comment that claims it.

        Both halves are measured: the flag on the listing, and the point not being
        copied into a shoot. A switch that switched nothing on one of the two
        languages would be a tenant's decision quietly undone by a translation.
        """
        client = _client()
        with client as c:
            off = c.put(
                f"/v1/checklist-templates/items/{HOUSE_KEY}/toggle",
                json={"disabled": True},
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
            assert off.status_code == 204, off.text

            for token, expected in (
                (studio["ada_token"], HOUSE_EN),
                (studio["bruno_token"], HOUSE_ES),
            ):
                listing = c.get(
                    "/v1/checklist-templates", headers={"Authorization": f"Bearer {token}"}
                )
                item = next(i for t in listing.json() for i in t["items"] if i["key"] == HOUSE_KEY)
                assert item["disabled_by_tenant"] is True
                assert item["label"] == expected

            # And it is not copied into a shoot, in either language.
            template_id = next(
                t["id"]
                for t in c.get(
                    "/v1/checklist-templates",
                    headers={"Authorization": f"Bearer {studio['ada_token']}"},
                ).json()
                if t["is_global"] and t["kind"] == "PREFLIGHT"
            )
            copied = c.post(
                f"/v1/shoots/{studio['shoot']}/operational-checklist",
                json={"template_id": template_id},
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            assert copied.status_code == 200, copied.text
            # The row seeded by the fixture carries this key; the toggle must not
            # have added a SECOND one.
            assert len([r for r in copied.json() if r["item_key"] == HOUSE_KEY]) == 1


class TestAHouseKeyWithNoTranslation:
    """The fallback, probed with a fabricated global template row.

    It cannot be probed with the real catalogue — 0119 fails loudly rather than
    leave a house point untranslated, and `test_house_checklists.py` refuses an
    empty `label_en` — so the case only exists for a key that is in a GLOBAL row
    and not in the code. That is a real state and it has a name: the window
    between a point added to the seeded catalogue and the deploy that teaches the
    server about it.
    """

    async def test_the_shape_of_the_RLS_refusal_this_files_writes_would_get(self, app_role, studio):
        """The trap of this repository's migration probes, captured rather than
        described — and it is the reason every write in the fixture above sets
        `app.tenant_id` first.

        `checklist_items` is `FORCE ROW LEVEL SECURITY`. **On this laptop the
        owner role is a superuser and FORCE steps aside for it**, so a probe
        written without the context passes here and dies in the cluster's PreSync
        hook, where the migration role is `NOSUPERUSER NOBYPASSRLS`: the policy
        rejects the row BEFORE any `CHECK` sees it, the probe fails for the wrong
        reason, ArgoCD retries three times, aborts the sync, and the environment
        stays on the previous release with nothing said. It happened twice in a
        row on 2026-09-09 (0107, `d339714`; 0108).

        So the shape is measured through the role that cannot bypass anything —
        `aerset_app` — with a tenant context that is not this row's tenant. What
        comes back is `ProgrammingError` carrying «row-level security policy», and
        that is what a future probe writer is looking for.

        `checklist_templates` is the OPPOSITE and the contrast is the point:
        `ENABLE` without `FORCE` (0011, the `permit_rules` shape), because the
        owner role maintains the global rows — which is why 0119 reaches them, and
        why the fallback probe below can append to one without any of this.
        """
        someone_else = f"t-not-{uuid.uuid4().hex[:8]}"
        with pytest.raises(ProgrammingError) as refused:
            async with app_role.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": someone_else}
                )
                await conn.execute(
                    text(
                        "INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, "
                        "state, sort, origin, backing, item_key) "
                        "VALUES (uuidv7(), :t, :s, 'x', 'y', 'TODO', 9000, "
                        "'OPERATIONAL', 'OPERATIONAL', :key)"
                    ),
                    {"t": studio["org"], "s": studio["shoot"], "key": HOUSE_KEY},
                )
        assert "row-level security policy" in str(refused.value)

    async def test_an_untranslated_house_key_falls_back_to_the_spanish(self, owner, studio):
        """The window this fallback exists for, reproduced.

        A point is APPENDED to the seeded global PRESHOOT row — the real one, not
        a second copy of it: `uq_checklist_templates_global_kind` refuses a second
        global row per kind, which is the catalogue being one thing and is worth
        knowing before writing a probe like this. So the state under test is the
        real one: a seeded catalogue that has a point the running server has never
        heard of, which is exactly the gap between a migration and the deploy that
        follows it.

        Both resolvers are driven, because they are two different rules:
        `label_from_item` off the row for the listing, and `house_label` by key
        for an instantiated line. Both answer the stored Spanish, and the house
        point beside them still reads English — the fallback is per line and not
        a switch that turns the feature off.
        """
        stray_key = "preshoot.a-point-this-server-has-never-heard-of"
        stray_es = "Un punto de la casa sin traducir"
        stray = {
            "key": stray_key,
            "section": "Preparación de la jornada",
            "label": stray_es,
            "sort": 900,
            "backing": "OPERATIONAL",
        }
        async with owner.begin() as conn:
            # `checklist_templates` is ENABLE without FORCE (0011, the
            # `permit_rules` shape) precisely so the owner role maintains the
            # global rows, so no tenant context is needed for THIS table — see
            # the test above for the table where it is, and why.
            await conn.execute(
                text(
                    "UPDATE checklist_templates SET items = items || CAST(:item AS jsonb) "
                    "WHERE tenant_id IS NULL AND kind = 'PRESHOOT'"
                ),
                {"item": json.dumps(stray, ensure_ascii=False)},
            )
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
            )
            await conn.execute(
                text(
                    "INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, "
                    "state, sort, origin, backing, item_key) "
                    "VALUES (uuidv7(), :t, :s, :label, 'Preparación de la jornada', 'TODO', "
                    "1500, 'OPERATIONAL', 'OPERATIONAL', :key)"
                ),
                {
                    "t": studio["org"],
                    "s": studio["shoot"],
                    "label": stray_es,
                    "key": stray_key,
                },
            )
        try:
            client = _client()
            with client as c:
                listing = c.get(
                    "/v1/checklist-templates",
                    headers={"Authorization": f"Bearer {studio['ada_token']}"},
                )
                assert listing.status_code == 200, listing.text
                served = next(
                    i for t in listing.json() for i in t["items"] if i["key"] == stray_key
                )
                assert served["label"] == stray_es

                rows = _checklist(c, studio["ada_token"], studio["shoot"])
            assert _by_key(rows, stray_key)["label"] == stray_es
            assert _by_key(rows, HOUSE_KEY)["label"] == HOUSE_EN
        finally:
            async with owner.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE checklist_templates SET items = ("
                        "  SELECT coalesce(jsonb_agg(e ORDER BY ord), '[]'::jsonb)"
                        "  FROM jsonb_array_elements(items) WITH ORDINALITY AS t(e, ord)"
                        "  WHERE e ->> 'key' <> :key"
                        ") WHERE tenant_id IS NULL AND kind = 'PRESHOOT'"
                    ),
                    {"key": stray_key},
                )
