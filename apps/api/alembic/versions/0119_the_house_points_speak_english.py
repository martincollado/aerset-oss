# SPDX-License-Identifier: AGPL-3.0-or-later
"""The three house checklists gain an ENGLISH label per point, beside the Spanish.

Issue #248. The owner saw the studio in English with the checklist points in
Spanish, and the fix is not one thing: a checklist mixes three classes of text and
this migration touches exactly one of them.

## The three classes, and only the first one is ours to translate

1. **The house points** — `origin = OPERATIONAL`, keys `preshoot.` / `preflight.`
   / `postflight.`, `backing = OPERATIONAL`. Our operating criterion, stored as
   data (migration 0094). **These are what this file translates**, curated by us.
2. **The engine-derived points** — `origin = ENGINE`, whose text is
   `permit_rules.checklist_label`. **Not touched, and never will be.** That is the
   normative frontier of issue #226: German regulation is ANOTHER regulation and
   not a translation of this one, so a catalogue served in English is the fastest
   way for somebody to fly in Bavaria on AESA's deadlines.
   `packages/shared-domain/tests/test_i18n_frontier.py` holds the line.
3. **The tenant's own points** — `own.*`. Shown as typed, in whatever language
   their author wrote them. Translating somebody's own checklist is editing it.
   `WHERE tenant_id IS NULL` below is that decision in one clause.

## The storage: `label_i18n` INSIDE each item, and the CHECK was measured first

`checklist_templates.items` is a JSONB array of
`{key, section, label, sort, backing}`. Each element of the three GLOBAL rows
gains `label_i18n = {"en": "…"}` — the locale inside the item, and never a second
array of items per language, which would make every reader learn a second
indirection to print one word (the shape of `VOCABULARY_BY_LOCALE` beside
`VOCABULARIES`, for the same measured reason).

**The jsonpath `CHECK` of 0094 was run against this database before a line of
this file was written**, because a constraint that rejected the new key is the
kind of failure that aborts a deploy in the PreSync hook rather than in review.
Measured on PostgreSQL 18, 2026-09-10: all three predicates
(`ck_checklist_template_items_backed`) match a BAD element and name only `key`,
`backing`, `source_url` and `reviewed_at`, so an extra key is invisible to them —
an item carrying `label_i18n` passes all three, and the probe that the constraint
still BITES on an item with no key was fired in the same statement. **So 0094's
CHECK is not modified**: widening a constraint that already accepts what we are
about to write would be a change nobody could justify from the diff.

## RLS: this is the `permit_rules` shape and the owner reaches these rows

`checklist_templates` is `ENABLE ROW LEVEL SECURITY` and deliberately **NOT
`FORCE`** (0011, and 0094's header says so out loud), precisely because the owner
role maintains the global rows. So the `UPDATE` below reaches them as an ordinary
owner and this file needs none of the `NO FORCE` dance that `checklist_items`
needs. It is written down because this repository's default assumption is now the
opposite one.

**And the belt is a COUNT that is read back, not the `UPDATE`'s rowcount.** A
repair that repaired nothing is the failure mode this file family has paid for
nine times: the three numbers are printed where they run and a remainder — a
house key with no translation, or an item left without its `label_i18n` — raises
and stops the migration. It does NOT fail on an empty database: an environment
with no global rows yet has nothing to translate and says so.

Revision ID: 0119
Revises: 0118
Create Date: 2026-09-10
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0119"
down_revision = "0118"
branch_labels = None
depends_on = None


# ---------------------------------------------------------------------------
# The translations.
#
# A migration may not import from the domain (the rule this repository already
# applies in 0084 and again in 0094), so this is a SECOND copy of the English
# half of `aerset_domain/checklists.py::HOUSE_TEMPLATES` —
# `packages/shared-domain/tests/test_house_checklists.py` reads THIS module with
# `ast` and crosses the two in both directions, key by key and word by word, so
# the copies cannot drift.
#
# Keyed by the item's stable `key` and not by position, which is the whole point
# of 0094: the catalogue can be re-ordered or re-worded without this table
# pointing at the wrong line.
#
# What was NOT done to the Spanish, and it is the same discipline 0094 wrote:
# the owner's own figures stay his. «8 satélites como mínimo, 14 o más lo
# deseable» is a criterion somebody chose because it works, so the English says
# 8 and 14 and does not round them into «plenty of satellites». The two
# generalisations of 0094 survive the crossing too: no «modo N» and no
# «Airdata» reappear in the English.
# ---------------------------------------------------------------------------

LABELS_EN = {
    # ── El día antes ─────────────────────────────────────────────────────────
    "preshoot.aircraft": (
        "Check the drone, power it on and set the flight parameters: "
        "FPS, format, quality and sensors"
    ),
    "preshoot.batteries": "Check and fully charge the batteries and the controller",
    "preshoot.cards": "Cards formatted, inserted, and spares on you",
    "preshoot.accessories": (
        "Check the accessories: propellers, cables, filters, landing pad and chargers"
    ),
    "preshoot.device": (
        "Prepare the device with the apps the day calls for, charged to 100%, "
        "and take a backup one where possible"
    ),
    "preshoot.copies": (
        "If the shoot is a long one, take a laptop and external storage to copy the footage"
    ),
    "preshoot.paperwork": ("Take the paperwork: permits, licence, insurance and operations manual"),
    "preshoot.spare": "Have a spare drone with its batteries charged",
    # ── Antes de despegar ────────────────────────────────────────────────────
    "preflight.weather.on-site": (
        "Check that the weather on site suits the flight: wind, possible storms and visibility"
    ),
    "preflight.setup.pad": "Set up the landing pad or the take-off area",
    "preflight.setup.gimbal": "Remove the gimbal guard and unfold the drone",
    "preflight.setup.props": "Check the condition and the fitting of the propellers",
    "preflight.setup.airframe": "Check the general condition of the drone",
    "preflight.setup.controller": (
        "Set up the controller: fit the sticks, the antennas and the monitoring device"
    ),
    "preflight.setup.controller-on": "Power on the controller",
    "preflight.setup.aircraft-on": "Power on the drone",
    "preflight.safety.alerts": "Read the app's notices or alerts and resolve them",
    "preflight.safety.battery": ("Check the charge of the drone's battery and of the controller's"),
    "preflight.safety.satellites": (
        "Check the satellite signal: 8 as a minimum, 14 or more is what to aim for"
    ),
    "preflight.safety.link": "Check the quality of the transmission signal",
    "preflight.safety.limits": "Set the maximum flight distances and heights",
    "preflight.safety.rth": "Set the RTH action and height to suit the surroundings",
    "preflight.safety.flight-mode": (
        "Check that the controller is in the manufacturer's normal flight mode"
    ),
    "preflight.safety.sensors": (
        "Check that the obstacle sensors are switched on, where the aircraft has them"
    ),
    "preflight.camera.gimbal": "Check that the gimbal moves freely and works properly",
    "preflight.camera.recording": (
        "Check the recording mode the shoot calls for: resolution, FPS and modes"
    ),
    "preflight.camera.storage": "Check that there is storage space left",
    "preflight.around.ground": (
        "Make sure the surroundings of the take-off and landing area are clear "
        "of people and animals"
    ),
    "preflight.around.air": "Watch for birds or other hazards in the air",
    "preflight.around.hazards": (
        "Look for and locate the hazards on the ground: cables, pylons, obstacles and branches"
    ),
    # ── Después de volar ─────────────────────────────────────────────────────
    "postflight.field.power-down": (
        "Power off the drone and then the controller; remove the battery and let it cool "
        "before charging it"
    ),
    "postflight.field.inspection": (
        "General inspection of the drone: cleanliness and tightness, with an eye on "
        "propellers, gimbal and camera"
    ),
    "postflight.field.motors": (
        "Check the temperature of the motors and turn them by hand; blow them out if they rub"
    ),
    "postflight.field.stow": "Fit the locks and the gimbal guard and stow the whole kit",
    "postflight.home.batteries": "Store the batteries at half charge and in a cool place",
    "postflight.home.card": "Remove the memory card, make a copy and format it",
    "postflight.home.log": "If anything was off, extract the flight LOG and analyse it",
    "postflight.home.logbook": (
        "If this is a professional operation, record the data in the logbook"
    ),
}

#: The JSON key. One constant so the `upgrade` and the `downgrade` cannot name
#: two different things, which is exactly how a rollback leaves a residue.
LABEL_I18N_KEY = "label_i18n"


def _global_templates(conn):
    """The three rows we maintain, and only those. `tenant_id IS NULL` is the
    third class of text staying out of this migration's reach."""
    return conn.execute(
        sa.text(
            "SELECT id, kind, items FROM checklist_templates WHERE tenant_id IS NULL ORDER BY sort"
        )
    ).all()


def upgrade() -> None:
    conn = op.get_bind()

    rows = _global_templates(conn)
    if not rows:
        # An environment migrated from nothing has no catalogue yet — 0094 seeds
        # it, so this can only be a database that has not reached 0094, and there
        # is nothing to translate. Said out loud rather than passing silently.
        print("[0119] checklist_templates: 0 plantillas de la casa; nada que traducir")
        return

    missing: list[str] = []
    translated = 0
    for template_id, kind, items in rows:
        rebuilt = []
        for item in items or []:
            key = item.get("key")
            english = LABELS_EN.get(key)
            if english is None:
                missing.append(f"{kind}:{key}")
                rebuilt.append(item)
                continue
            rebuilt.append({**item, LABEL_I18N_KEY: {"en": english}})
            translated += 1
        conn.execute(
            sa.text(
                "UPDATE checklist_templates SET items = CAST(:items AS jsonb), updated_at = now() "
                "WHERE id = :id"
            ).bindparams(items=json.dumps(rebuilt, ensure_ascii=False), id=template_id),
        )

    print(
        f"[0119] checklist_templates: {len(rows)} plantillas de la casa, "
        f"{translated} puntos traducidos al inglés, {len(missing)} sin traducción"
    )

    # LOUDLY. A house key with no English is a point that would keep speaking
    # Spanish inside an English studio, which is issue #248 itself — and it would
    # do it silently, which is the failure this repository writes chapters about.
    if missing:
        raise RuntimeError(
            "[0119] estos puntos de la casa no tienen traducción inglesa y la "
            f"migración no puede continuar: {sorted(missing)}. Añádela en "
            "LABELS_EN de este fichero Y en aerset_domain/checklists.py: "
            "test_house_checklists.py cruza las dos copias"
        )

    # The belt is a READ-BACK and not the rowcount above: `UPDATE` reports what it
    # touched, and what has to hold is what the table now SAYS. It is also the
    # only thing that would notice a row whose `items` was not an array.
    left = conn.execute(
        sa.text(
            "SELECT count(*) FROM checklist_templates t, "
            "LATERAL jsonb_array_elements(t.items) AS e "
            f"WHERE t.tenant_id IS NULL AND NOT (e ? '{LABEL_I18N_KEY}')"
        )
    ).scalar()
    if left:
        raise RuntimeError(
            f"[0119] quedan {left} puntos de la casa sin label_i18n después de escribirlos"
        )
    print(f"[0119] verificado: 0 puntos de la casa sin label_i18n de {translated}")


def downgrade() -> None:
    """Strip the key from the three global rows, and from nothing else.

    Symmetric with the upgrade on purpose: `- 'label_i18n'` on a tenant's item
    would be a no-op, but naming `tenant_id IS NULL` here as well is what makes
    the two halves obviously the same set. The Spanish `label` is untouched in
    both directions — it never moved.
    """
    op.execute(
        f"""
        UPDATE checklist_templates SET items = (
            SELECT coalesce(
                jsonb_agg(e - '{LABEL_I18N_KEY}' ORDER BY ord),
                '[]'::jsonb
            )
            FROM jsonb_array_elements(items) WITH ORDINALITY AS t(e, ord)
        )
        WHERE tenant_id IS NULL
        """
    )
