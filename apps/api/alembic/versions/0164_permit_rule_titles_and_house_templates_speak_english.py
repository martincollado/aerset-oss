# SPDX-License-Identifier: AGPL-3.0-or-later
"""Permit-rule TITLES and the three house checklist templates get an English wording.

Revision ID: 0164
Revises: 0163
Create Date: 2026-11-01

The i18n audit of 2026-10-31 (issue #521) and the owner's decision 2 of that day: the
title of a permit rule is interface and is translated; the rule's text
(`description_md`), `checklist_label`, notes, authority and citations are the regulation
and stay Spanish (`test_i18n_frontier.py`). The three global checklist templates
(`name`/`description` — `title`/`description` in the table) are house prose and are
translated the same way.

## Shape: the language INSIDE the row, as 0119 did for the items

`permit_rules.title_i18n`, `checklist_templates.title_i18n` and `.description_i18n` are
`jsonb NOT NULL DEFAULT '{}'` holding `{"en": "…"}` and a `CHECK` that they are objects.
The Spanish columns do not move: the engine, the flight manual, the PDFs and the
authority mails read them, and a rule row a tenant creates carries `{}` and is shown as
typed. No column on `permit_requests`: that table holds a frozen COPY of the Spanish
title, and the API resolves it at serialisation against the global rule (see
`aerset_api/rule_titles.py`).

## RLS

`permit_rules` and `checklist_templates` are `ENABLE`d and deliberately NOT `FORCE`d (the
owner maintains the global rows: 0163 and 0119 assert and rely on it). The UPDATEs below
reach them as an ordinary owner; the belt is a READ-BACK of the table, not the rowcount,
because a repair that repaired nothing is the failure this file family has paid for.
A database with no global rows yet (CI before the seed) has nothing to translate and
says so.

## Old rows

The tenant tables (`permit_requests`, `checklist_items`) are not touched: they are under
`FORCE` and keep their frozen Spanish, which is exactly what the Spanish documents print.

Down: drops the columns (the Spanish never moved).
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0164"
down_revision = "0163"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Field for field what `seed.py::GLOBAL_RULES[*]["title_i18n"]["en"]` carries (a
#: migration cannot import the seed: it imports the ORM). Crossed by
#: `packages/shared-domain/tests/test_rule_titles_i18n.py`.
RULE_TITLES_EN = {
    "AESA_OPERATOR": "Operator registration and pilot accreditation",
    "INSURANCE_RC": "Third-party liability insurance (A2, specific or certified)",
    "URBAN_INTERIOR": "Prior communication of a flight in an urban environment",
    "DRI_REMOTE_ID": "Direct remote identification (DRI) active",
    "SPECIFIC_CATEGORY_DECL": "Determine the category: open (A2) or STS declaration",
    "URBAN_CLASS_MARKING": "Drone without a class marking: not allowed to fly in a city",
    "CTR_COORDINATION": "Coordination in controlled airspace (CTR)",
    "AERODROME_PROXIMITY": "Operation near an aerodrome or heliport",
    "PROTECTED_AREA_AUTH": "Consultation with the manager of the protected natural area",
    "NIGHT_OPS": "Night operation",
}

#: `kind -> (title, description)` in English for the three global templates. Crossed
#: with `aerset_domain.checklists.HOUSE_TEMPLATES` by `test_rule_titles_i18n.py`.
TEMPLATES_EN = {
    "PRESHOOT": ("The day before", "What is prepared at home, on the eve of the shoot."),
    "PREFLIGHT": ("Before take-off", "The check at the location, with the drone in front of you."),
    "POSTFLIGHT": ("After flying", "Closing the flight: in the field and back home."),
}


def _not_forced(conn, table: str) -> None:
    forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"),
        {"t": f"public.{table}"},
    ).scalar_one()
    if forced:
        raise RuntimeError(
            f"0164: {table} is FORCE ROW LEVEL SECURITY now; the UPDATE below would "
            "silently match nothing. Turn the platform switch on first."
        )


def upgrade() -> None:
    conn = op.get_bind()
    _not_forced(conn, "permit_rules")
    _not_forced(conn, "checklist_templates")

    op.execute("ALTER TABLE permit_rules ADD COLUMN title_i18n jsonb NOT NULL DEFAULT '{}'::jsonb")
    op.execute(
        "ALTER TABLE permit_rules ADD CONSTRAINT ck_permit_rules_title_i18n_object "
        "CHECK (jsonb_typeof(title_i18n) = 'object')"
    )
    op.execute(
        "ALTER TABLE checklist_templates "
        "ADD COLUMN title_i18n jsonb NOT NULL DEFAULT '{}'::jsonb, "
        "ADD COLUMN description_i18n jsonb NOT NULL DEFAULT '{}'::jsonb"
    )
    op.execute(
        "ALTER TABLE checklist_templates ADD CONSTRAINT ck_checklist_templates_i18n_objects "
        "CHECK (jsonb_typeof(title_i18n) = 'object' AND jsonb_typeof(description_i18n) = 'object')"
    )

    for code, english in RULE_TITLES_EN.items():
        conn.execute(
            sa.text(
                "UPDATE permit_rules SET title_i18n = CAST(:i18n AS jsonb) "
                "WHERE tenant_id IS NULL AND code = :code"
            ),
            {"i18n": json.dumps({"en": english}, ensure_ascii=False), "code": code},
        )
    for kind, (title, description) in TEMPLATES_EN.items():
        conn.execute(
            sa.text(
                "UPDATE checklist_templates SET title_i18n = CAST(:t AS jsonb), "
                "description_i18n = CAST(:d AS jsonb) "
                "WHERE tenant_id IS NULL AND kind = :kind"
            ),
            {
                "t": json.dumps({"en": title}, ensure_ascii=False),
                "d": json.dumps({"en": description}, ensure_ascii=False),
                "kind": kind,
            },
        )

    # The belt: read the tables back. A global row without its English is a title that
    # would keep speaking Spanish inside an English studio, silently.
    # **The templates must all have it (three, ours, and 0119 raised on the same
    # condition); a global RULE we did not list is only reported.** Raising on an
    # unexpected global rule would stop a deployment — the migration Job is a PreSync
    # hook — over a row whose title simply keeps its Spanish until someone adds it to
    # the seed, which is the safe direction.
    left_templates = [
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT kind FROM checklist_templates WHERE tenant_id IS NULL "
                "AND ((title_i18n ->> 'en') IS NULL OR (description_i18n ->> 'en') IS NULL)"
            )
        )
    ]
    if left_templates:
        raise RuntimeError(
            f"0164: global templates left without an English title: {sorted(left_templates)}. "
            "Add them to TEMPLATES_EN and to checklists.HOUSE_TEMPLATES "
            "(test_rule_titles_i18n.py crosses them)."
        )
    rules = conn.execute(
        sa.text("SELECT count(*) FROM permit_rules WHERE tenant_id IS NULL")
    ).scalar_one()
    if rules == 0:
        print("0164: no global rules yet (fresh database); the seed writes their titles.")
        return
    left = [
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT code FROM permit_rules WHERE tenant_id IS NULL "
                "AND (title_i18n ->> 'en') IS NULL"
            )
        )
    ]
    if left:
        print(f"0164: global rules with no English title yet (they keep their Spanish): {left}")
    print(
        f"0164: {rules} global rules and {len(TEMPLATES_EN)} templates now carry an English title."
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE checklist_templates DROP CONSTRAINT ck_checklist_templates_i18n_objects"
    )
    op.execute(
        "ALTER TABLE checklist_templates DROP COLUMN description_i18n, DROP COLUMN title_i18n"
    )
    op.execute("ALTER TABLE permit_rules DROP CONSTRAINT ck_permit_rules_title_i18n_object")
    op.execute("ALTER TABLE permit_rules DROP COLUMN title_i18n")
