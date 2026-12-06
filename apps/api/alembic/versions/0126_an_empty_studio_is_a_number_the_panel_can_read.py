# SPDX-License-Identifier: AGPL-3.0-or-later
"""An EMPTY studio becomes a number the panel can read, and a purge with a guard.

Revision ID: 0126
Revises: 0125

Wave **80c**, the six-month question from the product side. Two `SECURITY DEFINER`
doors and not one row of schema: `app_platform_empty_studios()`, which counts and
lists the studios nobody is inside, and `app_platform_purge_empty_studio(text)`,
which removes ONE of them and hands back the bucket keys — and which the panel does
not call yet, on purpose (see «No button» below).

## 1 · Why this is a number at all

The deletion dossier closed on it (`docs/decisiones/borrado-dossier.md` §7): on
2026-09-12 the local database held **8.535 organizations, 7.658 of them with no
member at all**, and **nothing in the product counted that**. `metrics.py` publishes
`growth.tenants = SELECT count(*) FROM organization`, so an empty studio is counted
as a TENANT; `tenants.py` joins `app_platform_tenant_settings()` with `organization`,
so an empty studio with a settings row is counted as a CUSTOMER with zero revenue and
zero cost. Neither screen has ever been able to say how many of its rows nobody can
open.

**A studio with no member cannot be entered, cannot pay and cannot be deleted from
inside.** The three product doors are all shut and each one is shut deliberately:
`requireRemainingAdministration` refuses to remove the last owner-or-admin,
`requireYouCanLeave` refuses to let the only member leave, and `app_delete_account`
(0039/0069) takes the organization WITH the person when she is alone in it. So the
row that is left is a row no screen of this product can produce and no screen of this
product can remove — which is exactly why it has to be a platform number rather than
a product one.

## 2 · The FORCE trap, and why this is a definer and not a query

`organization`, `member` and `invitation` are Better Auth's and carry no RLS
(`relrowsecurity = f`, read back below), so «which studios have no member» is an
honest plain query. **What a plain query cannot answer is the second half —
does it hold any DATA** — because `flights`, `documents`, `projects`, `shoots` and
`equipment` are all `FORCE ROW LEVEL SECURITY` with a tenant policy and no platform
policy the caller can satisfy by itself: with no `app.tenant_id` set they return
**zero rows and no error**, which on this screen would read as «every empty studio is
safe to delete». That is the trap this repository has documented eleven times, and it
is the one that makes an automatic purge dangerous rather than merely rude.

So the counts come through the door that already exists and already decides what
«data» means: **`app_platform_inventory()` (0052)**, reused rather than restated. One
definition of a studio's contents, and a table added to it arrives here on its own.
The bucket side comes through **`app_platform_stored_objects()` over the view 0125
finally completed** — the same reuse, and the reason the dossier's §7 item 3 said a
complete inventory was «the condition for deleting an orphan to be able to become a
button».

**There is no `spots` column, and the absence is measured rather than forgotten.**
`spots` is the third class of data in this product: community, **with no `tenant_id`
at all** (checked against `information_schema.columns`: 33 columns, the only owner one
is `created_by`, an account). A community spot therefore belongs to a PERSON and never
to a studio, and an empty studio has no persons — so a `spots` count on this row could
only ever be zero. A column that can only say zero is worse than no column: it reads
as a check that was made.

## 3 · The purge refuses two things, and the refusals are inside the function

`app_platform_purge_empty_studio(p_tenant_id)`:

1. **It refuses a studio that has a member** (`studio_is_not_empty`). This is the
   whole guard and it lives HERE and not in the caller, because a guard in the caller
   is a guard the second caller does not have. `member` has no RLS, so the count is
   real for any role that can execute this.
2. **It refuses a studio with a Stripe subscription id** (`studio_still_has_a_subscription`).
   An empty studio that is being charged is an ALARM and not a purge candidate:
   cancelling money is `app_delete_account`'s job, done through the keys it returns,
   and doing it silently from a maintenance screen is how a customer stops being
   charged without anybody deciding it. Measured in local on 2026-09-12: 0 of the 8
   empty studios has one.

Then it does what every deletion in this product does, in the order §4.4 of the
dossier fixes: **rows → `COMMIT` → bucket.** The object keys are collected BEFORE the
delete (afterwards there is nothing left to recognise them by) and **returned** rather
than deleted, exactly like `app_delete_account`: this function has no store client and
an orphan in a bucket costs cents and is denounced, while a row promising an object
that is not there is the broken record of #129.

**No button, and saying so is the deliverable.** The retention rule — how old, and
with what data — is the owner's to write, and it is offered as two numbers in §7 bis.3
of the dossier. Until it is written the panel SHOWS the list and calls nothing: a purge
button in front of an undecided rule is a rule decided by whoever clicks first.

## Probes

As a TENANT with `set_config` and never as the migration role, because in the cluster
that role is `NOSUPERUSER NOBYPASSRLS` and here it is a superuser (the same shape as
0125's probe 4, which says what it MEASURED instead of pretending to one answer):

1. the two functions exist, are `SECURITY DEFINER`, and are **not executable by
   PUBLIC** — the hole 0063 found in `app_tenant_by_domain` and 0095 wrote the belt
   for: the default ACL of a new function is `EXECUTE` to PUBLIC, and on a door that
   lists every studio on the platform that is the customer list served to anybody;
2. `member`, `organization` and `invitation` still carry no RLS, which is the premise
   of the `NOT EXISTS` above — the day one of them gains `FORCE`, this count silently
   becomes «every studio is empty»;
3. the count the door gives equals the plain count over `organization`/`member`, so
   the definer is not hiding rows;
4. a seeded empty studio with one document comes back with `documents = 1` and
   `objects = 1`, i.e. the FORCE half really is answered — a zero there is the failure
   this migration is written against;
5. the purge REFUSES a studio that has a member, and the refusal is raised and not
   returned;
6. the purge removes the seeded empty studio and hands back its one key.
"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0126"
down_revision = "0125"
branch_labels = None
depends_on = None


#: The listing. **`LANGUAGE plpgsql` and it turns its OWN switch on**, which is the
#: shape every platform door of 0052 has — `app_platform_inventory()`'s body, copied
#: line for line. The first version was `LANGUAGE sql` and argued that the doors it
#: composes turn `app.platform` on by themselves, which is TRUE and was still wrong for
#: two reasons, and `test_definer_under_force.py` put the second one on the screen:
#:
#: 1. **A reader cannot tell the difference.** That guard walks the catalogue looking
#:    for a `SECURITY DEFINER` whose body names a `FORCE` table and turns nothing on —
#:    the shape of the three holes of #154 — and it accused this one, because
#:    `coalesce(v.documents, 0)` names `documents` even though the column belongs to
#:    the inventory's output. Its exemption list is EMPTY and may only shrink, so the
#:    answer was never an entry there: a door that depends on its callees for the
#:    switch is exactly what the guard exists to be suspicious of.
#: 2. **It makes the composition load-bearing in a way nothing says.** The day somebody
#:    replaces one of those calls with a direct read of `flights`, this function starts
#:    answering zero rows and no error — the failure this whole migration is written
#:    against. Turning the switch on here is redundant today and is what keeps that
#:    edit honest.
#:
#: `LEFT JOIN` on both halves and `coalesce` on every count, because the ordinary
#: empty studio has NO row in either door — `app_platform_inventory()` groups and
#: `app_platform_stored_objects()` filters, so a studio with nothing in it is absent
#: from both. An inner join here would list only the empty studios that hold data,
#: which is the opposite of the question.
_EMPTY_STUDIOS = r"""
CREATE OR REPLACE FUNCTION app_platform_empty_studios()
RETURNS TABLE(
    tenant_id text,
    slug text,
    name text,
    created_at timestamptz,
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
    has_subscription boolean
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
    SELECT o.id,
           o.slug,
           o.name,
           o."createdAt",
           (SELECT count(*) FROM public.invitation i
             WHERE i."organizationId" = o.id)::bigint,
           coalesce(v.projects, 0),
           coalesce(v.shoots, 0),
           coalesce(v.equipment, 0),
           coalesce(v.flights, 0),
           coalesce(v.documents, 0),
           coalesce(b.objects, 0),
           v.last_touch,
           s.plan::text,
           s.subscription_status::text,
           s.stripe_subscription_id IS NOT NULL
      FROM public.organization o
      LEFT JOIN public.app_platform_inventory() v ON v.tenant_id = o.id
      LEFT JOIN (
            SELECT so.tenant_id AS tenant_id, count(*)::bigint AS objects
              FROM public.app_platform_stored_objects() so
             WHERE so.tenant_id IS NOT NULL
             GROUP BY so.tenant_id
      ) b ON b.tenant_id = o.id
      LEFT JOIN public.app_platform_tenant_settings() s ON s.tenant_id = o.id
     WHERE NOT EXISTS (
            SELECT 1 FROM public.member m WHERE m."organizationId" = o.id
     )
     ORDER BY o."createdAt";
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


#: The purge. plpgsql and not sql, because the two refusals are the point of it and a
#: `RAISE` needs a body.
#:
#: `claves_de_fichero`'s English twin: `object_keys`. `app_delete_account` (0039) spells
#: that column in Castilian and it stays as it is — moving an output column costs a
#: `DROP`/`CREATE` of a definer and an ACL to put back (0095) — but a new function does
#: not inherit a legacy spelling.
_PURGE = r"""
CREATE OR REPLACE FUNCTION app_platform_purge_empty_studio(p_tenant_id text)
RETURNS TABLE(object_keys text[], rows_deleted bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO ''
AS $$
DECLARE
    v_members bigint;
    v_subscription text;
    v_keys text[];
    v_deleted bigint;
    prev text;
BEGIN
    -- THE GUARD, and it is the reason this function exists rather than a DELETE in
    -- the panel. `member` carries no RLS, so this count is the real one for every
    -- role that can execute this.
    SELECT count(*) INTO v_members
      FROM public.member m WHERE m."organizationId" = p_tenant_id;

    IF v_members > 0 THEN
        RAISE EXCEPTION 'studio_is_not_empty'
            USING DETAIL = p_tenant_id,
                  HINT = 'a studio with members is deleted by its own people, not from here';
    END IF;

    -- THE SECOND REFUSAL. `tenant_settings` is FORCE with no platform policy the
    -- caller can satisfy, so without the switch this reads NULL and no error — i.e.
    -- «no subscription» for every studio on the platform, which is the silent zero
    -- this repository keeps paying for.
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT ts.stripe_subscription_id::text INTO v_subscription
      FROM public.tenant_settings ts
     WHERE ts.tenant_id = p_tenant_id
       AND ts.stripe_subscription_id IS NOT NULL;

    IF v_subscription IS NOT NULL THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RAISE EXCEPTION 'studio_still_has_a_subscription'
            USING DETAIL = p_tenant_id,
                  HINT = 'an empty studio that is being charged is an alarm, not debris';
    END IF;

    -- The keys, BEFORE the delete and through the one inventory that is complete
    -- since 0125. Ephemeral keys are deliberately absent: `flight_import_jobs` and
    -- `history_export_jobs` are swept on their own clock by prefix, and handing them
    -- back would have the caller delete what the sweep is the writer of.
    SELECT coalesce(array_agg(so.storage_key::text), '{}') INTO v_keys
      FROM public.app_platform_stored_objects() so
     WHERE so.tenant_id = p_tenant_id;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    -- ONE statement, because 98 of the 146 foreign keys hang off `organization` by
    -- CASCADE and a cascade ignores RLS (measured in 0039). The same sentence
    -- `app_delete_account` uses, for the same reason.
    DELETE FROM public.organization WHERE id = p_tenant_id;
    GET DIAGNOSTICS v_deleted = ROW_COUNT;

    object_keys := v_keys;
    rows_deleted := v_deleted;
    RETURN NEXT;
END
$$
"""

#: One statement per `op.execute`: asyncpg prepares every statement it is handed, and
#: a prepared statement cannot carry two commands («cannot insert multiple commands
#: into a prepared statement»).
_ACL = (
    "REVOKE ALL ON FUNCTION {fn} FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION {fn} TO {owner}",
)


def _rls(conn, table: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT relrowsecurity FROM pg_class WHERE relname = :t"), {"t": table}
        ).scalar()
    )


def upgrade() -> None:
    conn = op.get_bind()
    owner = conn.execute(sa.text("SELECT current_user")).scalar_one()

    op.execute(_EMPTY_STUDIOS)
    op.execute(_PURGE)
    for fn in ("app_platform_empty_studios()", "app_platform_purge_empty_studio(text)"):
        for statement in _ACL:
            op.execute(statement.format(fn=fn, owner=f'"{owner}"'))

    # --- Probe 1: definer, and NOT executable by PUBLIC. ---------------------
    for name, args in (
        ("app_platform_empty_studios", ""),
        ("app_platform_purge_empty_studio", "text"),
    ):
        secdef, acl = conn.execute(
            sa.text(
                "SELECT prosecdef, CAST(proacl AS text) FROM pg_proc "
                " WHERE oid = CAST(:sig AS regprocedure)"
            ),
            {"sig": f"{name}({args})"},
        ).one()
        if not secdef:
            raise RuntimeError(f"{name} is not SECURITY DEFINER: it would read as the caller.")
        if acl is None or "=X/" not in acl:
            raise RuntimeError(
                f"{name} came out with proacl={acl!r}: a function with no ACL is "
                "EXECUTE to PUBLIC, and this one lists every studio on the platform."
            )
        if "PUBLIC=X" in acl or acl.startswith("{=X"):
            raise RuntimeError(f"{name} is executable by PUBLIC (proacl={acl!r}).")

    # --- Probe 2: the premise of the NOT EXISTS. -----------------------------
    # `member` is Better Auth's and has no RLS. The day it gains FORCE, the count
    # above becomes «every studio is empty» with no error at all.
    protected = [t for t in ("organization", "member", "invitation") if _rls(conn, t)]
    if protected:
        raise RuntimeError(
            f"{', '.join(protected)} now carries row-level security: "
            "app_platform_empty_studios() would report every studio as empty. "
            "It needs the platform switch, like every other door in 0052."
        )

    # --- Probe 3: the door hides nothing. ------------------------------------
    plain = conn.execute(
        sa.text(
            'SELECT count(*) FROM "organization" o WHERE NOT EXISTS '
            '(SELECT 1 FROM member m WHERE m."organizationId" = o.id)'
        )
    ).scalar_one()
    through = conn.execute(
        sa.text("SELECT count(*) FROM app_platform_empty_studios()")
    ).scalar_one()
    if plain != through:
        raise RuntimeError(
            f"the door lists {through} empty studios and the plain count is {plain}: "
            "one of the two joins is dropping rows."
        )

    # --- Probe 4: the FORCE half really answers. -----------------------------
    # A seeded empty studio with one document. The zero this catches is the one the
    # header is about: with no platform switch the counts come back at zero and the
    # screen reads «nothing to lose».
    probe = f"probe-0126-{uuid.uuid4().hex[:8]}"
    conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": probe})
    conn.execute(sa.text("SELECT set_config('app.user_id', :u, true)"), {"u": f"{probe}-user"})
    conn.execute(
        sa.text(
            'INSERT INTO "organization"(id, name, slug, "createdAt") VALUES (:t, :t, :t, now())'
        ),
        {"t": probe},
    )
    conn.execute(
        sa.text("INSERT INTO tenant_settings(tenant_id, plan) VALUES (:t, 'FREE')"), {"t": probe}
    )
    conn.execute(
        sa.text(
            "INSERT INTO documents(id, tenant_id, category, kind, title, storage_key, "
            "  filename, size_bytes, created_at, updated_at) "
            "VALUES (gen_random_uuid(), :t, 'PILOT', 'OTHER', 'Sonda', :k, 'doc.pdf', "
            "  10, now(), now())"
        ),
        {"t": probe, "k": f"{probe}/documents/doc.pdf"},
    )
    seeded = (
        conn.execute(
            sa.text(
                "SELECT documents, objects, flights FROM app_platform_empty_studios() "
                " WHERE tenant_id = :t"
            ),
            {"t": probe},
        )
        .mappings()
        .one_or_none()
    )
    if seeded is None:
        raise RuntimeError(f"the seeded empty studio {probe} is not in the listing at all.")
    if seeded["documents"] != 1 or seeded["objects"] != 1:
        raise RuntimeError(
            f"the seeded studio comes back with documents={seeded['documents']} and "
            f"objects={seeded['objects']}, not 1 and 1: the FORCE half of this door is "
            "answering the silent zero."
        )

    # --- Probe 5: the purge REFUSES a studio with a member. ------------------
    member_probe = f"{probe}-kept"
    conn.execute(
        sa.text(
            'INSERT INTO "organization"(id, name, slug, "createdAt") VALUES (:t, :t, :t, now())'
        ),
        {"t": member_probe},
    )
    conn.execute(
        sa.text(
            'INSERT INTO "user"(id, name, email, "emailVerified", "createdAt", "updatedAt") '
            "VALUES (:u, 'Sonda', :mail, true, now(), now())"
        ),
        {"u": f"{probe}-member", "mail": f"{probe}-member@example.test"},
    )
    conn.execute(
        sa.text(
            'INSERT INTO member(id, "organizationId", "userId", role, "createdAt") '
            "VALUES (gen_random_uuid()::text, :t, :u, 'owner', now())"
        ),
        {"t": member_probe, "u": f"{probe}-member"},
    )
    # **Inside a SAVEPOINT and that is not a detail**: a `RAISE` aborts the
    # transaction it is raised in, and the transaction here is ALEMBIC's — rolling it
    # back would undo the two `CREATE FUNCTION`s this migration is. `begin_nested`
    # makes the rollback go to the savepoint instead.
    refused = ""
    nested = conn.begin_nested()
    try:
        conn.execute(sa.text("SELECT app_platform_purge_empty_studio(:t)"), {"t": member_probe})
        nested.commit()
    except Exception as exc:  # the refusal IS the assertion
        refused = str(exc)
        nested.rollback()
    if "studio_is_not_empty" not in refused:
        raise RuntimeError(
            "app_platform_purge_empty_studio accepted a studio that has a member "
            f"(it answered {refused or 'nothing at all'}): the only guard this "
            "function has is not working."
        )

    # --- Probe 6: the purge removes the empty one and hands back its key. ----
    # This is also how probe 4's rows leave: a migration that seeds is a migration
    # that has to clean up, and doing it through the function under test is the same
    # argument `black_box.py`'s `finish_the_job` makes — the fixture uses the real door.
    purged = (
        conn.execute(
            sa.text("SELECT object_keys, rows_deleted FROM app_platform_purge_empty_studio(:t)"),
            {"t": probe},
        )
        .mappings()
        .one()
    )
    if purged["rows_deleted"] != 1 or list(purged["object_keys"]) != [f"{probe}/documents/doc.pdf"]:
        raise RuntimeError(
            f"the purge answered rows_deleted={purged['rows_deleted']} and "
            f"object_keys={purged['object_keys']!r}: it has to delete exactly one row "
            "and hand back exactly the one object that studio had in the bucket."
        )
    conn.execute(sa.text('DELETE FROM "organization" WHERE id = :t'), {"t": member_probe})
    conn.execute(sa.text('DELETE FROM "user" WHERE id = :u'), {"u": f"{probe}-member"})

    left = conn.execute(sa.text("SELECT count(*) FROM app_platform_empty_studios()")).scalar_one()
    if left != through:
        raise RuntimeError(
            f"the probes left {left - through} studios behind (from {through} to {left})."
        )

    print(
        f"0126 · empty studios through the door: {through} (plain count {plain}); "
        f"probe {probe}: documents=1, objects=1 through the FORCE half; the purge "
        "refuses a studio with a member and returns the one bucket key of an empty "
        "one. No panel button: the retention rule is the owner's (dossier §7 bis.3)."
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_platform_purge_empty_studio(text)")
    op.execute("DROP FUNCTION IF EXISTS app_platform_empty_studios()")
