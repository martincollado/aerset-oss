# SPDX-License-Identifier: AGPL-3.0-or-later
"""The VERDICT on an empty studio is computed in one place and served.

Revision ID: 0127
Revises: 0126

Wave **81b**, and the owner's decision of 2026-09-12 — verbatim: «Me parece bien la
propuesta de purga, implementa» — which ratifies §7 bis.3 of
`docs/decisiones/borrado-dossier.md`: an empty studio may be purged only when it has
had **no member for 30 days** AND **no data at all** (`has_data = false` and zero
stored objects), always through a per-row button with its own confirmation and
**never a sweep**.

One `SECURITY DEFINER` and not one row of schema:
`app_platform_empty_studio_eligibility(p_min_age_days integer)`, which returns every
studio nobody is inside WITH the two facts the rule is made of and the verdict
itself.

## 1 · Why a sibling and not an extension of 0126's door

0126 is from today and deployed, so this was measured before it was written. Three
things decided it:

1. **The rule is a PARAMETER, and a parameter is not a replacement — it is a
   different function.** `app_platform_empty_studios(integer)` and
   `app_platform_empty_studios()` are two entries in `pg_proc`, so putting the
   number in the existing door means `DROP`ping the old one. And then
   `metrics.py`'s `SELECT count(*) FROM app_platform_empty_studios()` — a count of
   how many studios nobody is inside, which the retention rule cannot change —
   would have to pass a number that cannot alter its answer. **A count that takes
   an argument it ignores is a lie about what the argument does.**
2. **A `DROP` also drops the ACL, and 0126's own assertions address the door by
   signature.** `REVOKE ALL … FROM PUBLIC` would have to be rebuilt and `proacl`
   re-read (the belt 0095 wrote after the hole 0063 found), and
   `test_empty_studios_screen.py` reads
   `CAST('app_platform_empty_studios()' AS regprocedure)` — which would go red for
   a reason that has nothing to do with what it asserts. Cost with no purchase.
3. **Composition is what this family already does.** 0126 composes
   `app_platform_inventory()` (0052) and `app_platform_stored_objects()` (the view
   0125 completed) rather than restating them, and says why in its header. A verdict
   door over a listing door is that same move one level up: ONE definition of
   «which studios are empty and what they hold», ONE definition of «and may this
   one be purged».

**What it costs, said out loud:** two functions where one would read more simply,
and the listing door is evaluated inside this one. It is evaluated ONCE — the panel
asks this door and nothing else — so the inventory is not walked twice per screen.

## 2 · `empty_since` is `organization."createdAt"`, and that is the honest reading

The rule says «thirty days without a member». **That is not measurable in this
schema**, and the reason is a fact and not an omission: `member` carries five
columns (`id`, `organizationId`, `userId`, `role`, `createdAt`; read back below) and
a removal **deletes the row**. Nothing is tombstoned and no audit table in this
schema records a membership change. So the moment a studio became nobody's cannot be
recovered, and the only honest implementation is

    created ≥ p_min_age_days days ago, AND no member now

which is what `empty_since` and `days_empty` say. It is weaker than the sentence in
the SAFE direction — a studio that had somebody until yesterday and was created a
year ago passes an age test it should have failed — and two things make that
harmless: the three product doors cannot empty a studio that had somebody (0126 §1),
and the rule ALSO demands no data, which a studio somebody used yesterday has.

`empty_since` is a column of its own beside nothing else that means it, so the day a
`member_removed_at` exists there is exactly one line to change. `created_at` is not
returned twice under two names: the panel reads `empty_since` and computes no date
arithmetic of its own, because the number the screen quotes has to be the number the
verdict used.

## 3 · The order of the refusals IS the rule

`has_subscription` → `has_data` → `has_objects` → `too_young`, first match wins,
`NULL` when the studio is purgeable. It is not alphabetical and it is not accidental:

- **A subscription is an ALARM and not debris.** A studio nobody is inside that
  Stripe is charging is the most interesting row this list can produce, and it must
  not be reported as «come back in twelve days».
- **`too_young` is the only refusal that resolves itself**, so it goes last. A row
  that also holds data would otherwise read as a wait when it is a permanent no.
- **`has_members` is NOT in the CASE** and cannot come out of this door: the listing
  it reads lists only studios with no member. It exists as a reason key for the
  route, which asks about a studio BY ID and therefore can be asking about one that
  has people in it.

`has_data` is the ROW half (projects, shoots, equipment, flights, documents and
pending invitations) and `objects` is the BUCKET half, deliberately separate: they
are two different remedies. An invitation counts as data because it is a promise
made to a person, and retiring the studio silently breaks it.

**A NULL `p_min_age_days` is refused and never read as «no limit».** With NULL the
comparison yields NULL and every row would come back neither purgeable nor refused
— a screen with no buttons and no reasons, which is the quietest possible failure.

## 4 · Same switch, same reason as 0126

`LANGUAGE plpgsql` turning `app.platform` on itself, even though the door it reads
turns it on inside itself. Both halves of 0126's argument apply unchanged: a reader
cannot tell the difference, and `test_definer_under_force.py` walks the catalogue
for a `SECURITY DEFINER` whose body NAMES a `FORCE` table and switches nothing on —
`s.documents` names `documents` — with an exemption list that is empty and may only
shrink.

## Probes

1. the function exists, is `SECURITY DEFINER` and is **not** executable by PUBLIC;
2. `member` still carries five columns and no tombstone, which is the premise of
   §2 — the day a removal leaves a trace, `empty_since` is a lie by omission;
3. the verdict door lists exactly the same studios as 0126's door: a verdict that
   drops rows is a screen that hides them;
4. a seeded studio created 60 days ago with NOTHING in it comes back
   `purgeable = true, reason = NULL`;
5. the same studio with ONE document comes back `purgeable = false` with
   `reason = 'has_data'`, and a fresh one comes back `'too_young'` — i.e. the two
   halves of the rule really are answered and the FORCE half is not the silent zero;
6. a NULL `p_min_age_days` is refused.
"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0127"
down_revision = "0126"
branch_labels = None
depends_on = None


#: The verdict. It selects FROM 0126's door, so «which studios are empty and what
#: do they hold» has one definition and this function only adds «and may it go».
#:
#: `p_min_age_days` and not a literal: the number is
#: `aerset_domain.empty_studios.EMPTY_STUDIO_MIN_AGE_DAYS`, the rule of
#: `app_use_extension_token` — a period cooked into a definer stops being
#: changeable, and changing it would take a migration instead of an edit.
_ELIGIBILITY = r"""
CREATE OR REPLACE FUNCTION app_platform_empty_studio_eligibility(p_min_age_days integer)
RETURNS TABLE(
    tenant_id text,
    slug text,
    name text,
    empty_since timestamptz,
    days_empty integer,
    invitations bigint,
    projects bigint,
    shoots bigint,
    equipment bigint,
    flights bigint,
    documents bigint,
    objects bigint,
    last_touch timestamptz,
    plan text,
    subscription_status text,
    has_subscription boolean,
    has_data boolean,
    purgeable boolean,
    reason text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    -- Refused and never read as «no limit»: with NULL the comparison below yields
    -- NULL, so every row would come back neither purgeable nor refused — a screen
    -- with no buttons and no reasons at all.
    IF p_min_age_days IS NULL THEN
        RAISE EXCEPTION 'min_age_days_is_required'
            USING HINT = 'the retention rule is a parameter: pass EMPTY_STUDIO_MIN_AGE_DAYS';
    END IF;

    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
    WITH listed AS (
        SELECT s.*,
               -- `empty_since` IS `organization."createdAt"`, and the header says
               -- why it can be nothing else: `member` rows are deleted, not
               -- tombstoned, so the moment a studio became nobody's is not in this
               -- database. One column, so one line changes the day it is.
               s.created_at AS since,
               -- Whole days, floored, so «29 days and 16 hours» is 29 and not 30.
               -- The comparison is `>=`, so a studio is purgeable on the day it
               -- turns thirty and not the evening before.
               floor(extract(epoch FROM (now() - s.created_at)) / 86400)::integer AS age,
               (s.projects > 0 OR s.shoots > 0 OR s.equipment > 0 OR s.flights > 0
                OR s.documents > 0 OR s.invitations > 0) AS holds_data
          FROM public.app_platform_empty_studios() s
    )
    SELECT l.tenant_id,
           l.slug,
           l.name,
           l.since,
           l.age,
           l.invitations,
           l.projects,
           l.shoots,
           l.equipment,
           l.flights,
           l.documents,
           l.objects,
           l.last_touch,
           l.plan,
           l.subscription_status,
           l.has_subscription,
           l.holds_data,
           (NOT l.has_subscription AND NOT l.holds_data AND l.objects = 0
            AND l.age >= p_min_age_days),
           CASE
               WHEN l.has_subscription THEN 'has_subscription'
               WHEN l.holds_data THEN 'has_data'
               WHEN l.objects > 0 THEN 'has_objects'
               WHEN l.age < p_min_age_days THEN 'too_young'
               ELSE NULL
           END
      FROM listed l
     ORDER BY l.since;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

#: One statement per `op.execute`: asyncpg prepares every statement it is handed and
#: a prepared statement cannot carry two commands.
_ACL = (
    "REVOKE ALL ON FUNCTION {fn} FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION {fn} TO {owner}",
)

_SIGNATURE = "app_platform_empty_studio_eligibility(integer)"


def upgrade() -> None:
    conn = op.get_bind()
    owner = conn.execute(sa.text("SELECT current_user")).scalar_one()

    op.execute(_ELIGIBILITY)
    for statement in _ACL:
        op.execute(statement.format(fn=_SIGNATURE, owner=f'"{owner}"'))

    # --- Probe 1: definer, and NOT executable by PUBLIC. ---------------------
    secdef, acl = conn.execute(
        sa.text(
            "SELECT prosecdef, CAST(proacl AS text) FROM pg_proc "
            " WHERE oid = CAST(:sig AS regprocedure)"
        ),
        {"sig": _SIGNATURE},
    ).one()
    if not secdef:
        raise RuntimeError(
            "app_platform_empty_studio_eligibility is not SECURITY DEFINER: under "
            "FORCE it would answer the silent zero this whole family exists against."
        )
    if acl is None or "=X/" not in acl:
        raise RuntimeError(
            f"the eligibility door came out with proacl={acl!r}: a function with no "
            "ACL is EXECUTE to PUBLIC, and this one lists every studio on the platform."
        )
    if "PUBLIC=X" in acl or acl.startswith("{=X"):
        raise RuntimeError(f"the eligibility door is executable by PUBLIC (proacl={acl!r}).")

    # --- Probe 2: the premise of `empty_since`. ------------------------------
    # `member` is Better Auth's and a removal DELETES the row. The day it gains a
    # tombstone, «thirty days with no member» becomes measurable for real and
    # `empty_since` is the one line that has to change.
    columns = set(
        conn.execute(
            sa.text(
                "SELECT column_name FROM information_schema.columns "
                " WHERE table_schema = 'public' AND table_name = 'member'"
            )
        )
        .scalars()
        .all()
    )
    tombstones = {c for c in columns if c.lower() in {"deletedat", "deleted_at", "removed_at"}}
    if tombstones:
        raise RuntimeError(
            f"`member` now carries {sorted(tombstones)}: a removal leaves a trace, so "
            "`empty_since` can stop being the organization's createdAt and this "
            "function's §2 has to be rewritten instead of inherited."
        )

    # --- Probe 3: the verdict door hides no studio. --------------------------
    listed = conn.execute(sa.text("SELECT count(*) FROM app_platform_empty_studios()")).scalar_one()
    judged = conn.execute(
        sa.text("SELECT count(*) FROM app_platform_empty_studio_eligibility(30)")
    ).scalar_one()
    if listed != judged:
        raise RuntimeError(
            f"the listing door gives {listed} empty studios and the verdict door {judged}: "
            "a verdict that drops rows is a screen that hides them."
        )

    # --- Probes 4-5: the two halves of the rule really answer. ---------------
    # An OLD studio with nothing in it (purgeable), the same one with a document
    # (`has_data`), and a YOUNG one with nothing (`too_young`). The document is what
    # makes this worth seeding: `documents` is FORCE with no policy this caller
    # satisfies, so a zero there is the silent failure 0126 was written against.
    old = f"probe-0127-old-{uuid.uuid4().hex[:8]}"
    young = f"probe-0127-new-{uuid.uuid4().hex[:8]}"
    conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": old})
    conn.execute(sa.text("SELECT set_config('app.user_id', :u, true)"), {"u": f"{old}-user"})
    conn.execute(
        sa.text(
            'INSERT INTO "organization"(id, name, slug, "createdAt") '
            "VALUES (:t, :t, :t, now() - INTERVAL '60 days')"
        ),
        {"t": old},
    )
    conn.execute(
        sa.text(
            'INSERT INTO "organization"(id, name, slug, "createdAt") VALUES (:t, :t, :t, now())'
        ),
        {"t": young},
    )

    def _verdict(tenant: str) -> sa.RowMapping:
        return (
            conn.execute(
                sa.text(
                    "SELECT days_empty, has_data, objects, purgeable, reason, empty_since "
                    "  FROM app_platform_empty_studio_eligibility(30) WHERE tenant_id = :t"
                ),
                {"t": tenant},
            )
            .mappings()
            .one()
        )

    clean = _verdict(old)
    if not clean["purgeable"] or clean["reason"] is not None:
        raise RuntimeError(
            f"a 60-day-old studio with nothing in it came back purgeable="
            f"{clean['purgeable']} reason={clean['reason']!r}: the rule the owner "
            "decided lets exactly this row go."
        )
    if clean["days_empty"] != 60:
        raise RuntimeError(
            f"days_empty={clean['days_empty']} for a studio created 60 days ago: the "
            "number the screen quotes is not the number the verdict used."
        )

    fresh = _verdict(young)
    if fresh["purgeable"] or fresh["reason"] != "too_young":
        raise RuntimeError(
            f"a studio created today came back purgeable={fresh['purgeable']} "
            f"reason={fresh['reason']!r}: the age half of the rule is not applied."
        )

    conn.execute(
        sa.text(
            "INSERT INTO documents(id, tenant_id, category, kind, title, storage_key, "
            "  filename, size_bytes, created_at, updated_at) "
            "VALUES (gen_random_uuid(), :t, 'PILOT', 'OTHER', 'Sonda', :k, 'doc.pdf', "
            "  10, now(), now())"
        ),
        {"t": old, "k": f"{old}/documents/doc.pdf"},
    )
    with_data = _verdict(old)
    if with_data["purgeable"] or with_data["reason"] != "has_data":
        raise RuntimeError(
            f"the same studio with one document came back purgeable="
            f"{with_data['purgeable']} reason={with_data['reason']!r}: either the FORCE "
            "half is answering the silent zero or the data half of the rule is missing."
        )

    # --- Probe 6: a NULL rule is refused. -----------------------------------
    # Inside a SAVEPOINT: a `RAISE` aborts the transaction it is raised in, and here
    # that transaction is ALEMBIC's — rolling it back would undo this migration.
    refused = ""
    nested = conn.begin_nested()
    try:
        conn.execute(sa.text("SELECT count(*) FROM app_platform_empty_studio_eligibility(NULL)"))
        nested.commit()
    except Exception as exc:  # the refusal IS the assertion
        refused = str(exc)
        nested.rollback()
    if "min_age_days_is_required" not in refused:
        raise RuntimeError(
            "the eligibility door accepted a NULL retention rule (it answered "
            f"{refused or 'nothing at all'}): every row would come back neither "
            "purgeable nor refused."
        )

    # The probes leave through the door under test's neighbour, which is how 0126
    # cleaned up its own and the same argument `black_box.py::finish_the_job` makes.
    for tenant in (old, young):
        conn.execute(sa.text("SELECT app_platform_purge_empty_studio(:t)"), {"t": tenant})

    left = conn.execute(
        sa.text("SELECT count(*) FROM app_platform_empty_studio_eligibility(30)")
    ).scalar_one()
    if left != judged:
        raise RuntimeError(f"the probes left {left - judged} studios behind.")

    print(
        f"0127 · the verdict door judges {judged} empty studios with the owner's rule "
        "of 30 days; a 60-day-old studio with nothing in it is purgeable, the same one "
        "with a document is refused as has_data, a studio created today as too_young, "
        "and a NULL rule is refused rather than read as «no limit»."
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_platform_empty_studio_eligibility(integer)")
