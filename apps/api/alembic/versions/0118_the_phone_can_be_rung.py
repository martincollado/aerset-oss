# SPDX-License-Identifier: AGPL-3.0-or-later
"""The phone can be rung: push notifications for the app of issue #263.

Revision ID: 0118
Revises: 0117

Wave 68's only migration, and it carries one feature plus the two columns that
feature cannot work without. The bell already exists in three places — the panel
(`notifications`, 0013), the person's own (`user_notifications`, 0099) and, since
0117, an inbox. This adds the fourth: the lock screen of the phone that is in the
field, which is the only one of the four that reaches somebody who is not looking
at a screen.

## 1 · `device_push_tokens`, and why the row is bound to a CREDENTIAL

WHO READS THIS TABLE, in full, because a table under `FORCE` that a path forgets
to set the context for reads as empty and never as an error:

- `POST /v1/devices/push-token` (`routes/devices.py`) — through the definer
  below, never with a bare `INSERT`. See «the upsert cannot be the app's».
- `DELETE /v1/devices/push-token/{token}` and `GET /v1/devices/push-token`, as
  the PERSON: the ordinary grant plus the two person policies.
- `apps/worker/.../jobs/notice_push.py`, through the two platform definers only.
  It sweeps every person's phones in one query, which is the one thing that
  cannot be done by setting `app.tenant_id` — the shape 0110 wrote down for the
  export queue, and the reason the platform policies below exist.
- `app_delete_account()` through the FK cascade. It needs no line of its own:
  both `tenant_id` and `user_id` cascade, so the row goes with whichever of the
  two disappears first, and there is no object in a bucket to hand back.

**`extension_token_id` is `NOT NULL` and it is the point of the table.** A push
token is not a property of a person, it is a property of an INSTALL that holds a
credential: the same handset re-linked to a colleague's account must not go on
receiving the first person's bells. Hanging the row off the credential is what
makes that structural instead of remembered — deleting the credential row takes
the phone's registration with it, and `notice_push` refuses to send to a token
whose credential is `revoked_at`, because revoking is deliberately NOT a delete
(«the row is the audit trail», `routes/extension.py`).

**`push_token` is globally UNIQUE and that is the constraint that forced the
definer.** Expo hands one token per install, so two rows for one token would be
two studios both believing they own the same lock screen.

### The upsert cannot be the app's, and the reason is measured RLS

`INSERT … ON CONFLICT (push_token) DO UPDATE` needs to SEE the conflicting row.
Under `FORCE` with a person policy, a handset that was linked to somebody else
yesterday holds a row this person cannot see: PostgreSQL then refuses the
statement rather than reassigning it, and the phone would be permanently unable
to register with a 500 nobody can explain from the outside. So registration goes
through **`app_register_push_token`**, `SECURITY DEFINER`, behind 0052's switch,
and it takes the CREDENTIAL's id rather than a tenant and a person: it reads who
they are off `extension_tokens`, so the door cannot be used to plant a
registration in somebody else's name even by whoever can call it.

The application role therefore gets `SELECT` and `DELETE` — a phone reads and
forgets its own — and **no `INSERT` at all**. That is a narrowing of what wave
68's brief asked for, and it is the direction `test_grants_have_a_policy`
prefers: a privilege that no path uses is a privilege that cannot be governed by
a policy anybody will maintain.

## 2 · `pushed_at`, on BOTH bells, and why not a queue

Exactly the bookkeeping `mailed_at` (0117) is, for exactly the reason written
there: NULL means «this bell has not left as a push», the unique
`(user_id, dedupe_key)` of 0099 already stops a second ROW per subject, and this
stops a second MESSAGE per row. A queue table would be a third place where the
same fact lives — the bell is already the record of what happened — and a queue
of things to say about rows that already exist is how a bell and its echo come
to disagree.

**The grants are narrowed exactly as 0117 narrowed the mail's, and the narrowing
is FREE here**: after 0117 the application role holds `UPDATE (read_at)` on
`user_notifications` and `UPDATE (read_at, updated_at)` on `notifications`, and a
column-level grant does not extend to a column added later. So `pushed_at`
arrives readable and unwritable by the API without a single `GRANT`, and the
probe below asserts that rather than trusting it — the mirror of what 0117 did,
where the `REVOKE` was the change and the column-scoped one was the no-op.

## 3 · `"user".notices_by_push`, and the one writer that is NOT Node

`notices_by_email` (0117) is written only by Node, and the rule behind that is
real: `"user"` is Better Auth's table and two writers of one column is how they
come to disagree. This column keeps the invariant and breaks the letter, because
there is no Node surface that could write it: the only screen that can decide
whether a handset rings is the handset, and it speaks to the API and to nothing
else. So the single writer is `PATCH /v1/devices/preferences`, and the day
`/studio/cuenta` grows the switch too, one of the two has to give it up.

`NOT NULL DEFAULT true`, the same defensible default as the mail's and for the
same argument: the bell already exists and the push is a copy of it. The grants
are measured and not written — the privileges on `"user"` are TABLE privileges
(0026), so a new column arrives holding `SELECT` and `UPDATE`, which is exactly
what the route needs.

## 4 · `app_use_extension_token` now says WHICH credential answered

The function of 0060 returned `(user_id, tenant_id)`, so `Principal` could say
who is calling and not with what. The phone's registration has to name its own
credential, so the returned table gains `id`. It is **additive on the wire of
that function** — an older API selecting `t.user_id, t.tenant_id` keeps working —
but a `RETURNS TABLE` cannot be widened with `CREATE OR REPLACE`, so it is
dropped and recreated with the same signature, and its `REVOKE`/`GRANT` pair is
written again because dropping the function drops those too.
"""

import sqlalchemy as sa
from alembic import op

revision = "0118"
down_revision = "0117"
branch_labels = None
depends_on = None

_TABLE = "device_push_tokens"
_APP_ROLE = "aerset_app"
_PLATFORMS = ("ios", "android")

#: What the application role may write on a bell, unchanged from 0117. Repeated
#: here because the probe below reads it, not because anything re-grants it.
_APP_WRITES = "read_at"

_CREATE = f"""
CREATE TABLE {_TABLE} (
    id                 uuid PRIMARY KEY DEFAULT uuidv7(),
    tenant_id          text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
    user_id            text NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
    extension_token_id uuid NOT NULL REFERENCES extension_tokens(id) ON DELETE CASCADE,
    push_token         text NOT NULL UNIQUE,
    platform           varchar(8) NOT NULL,
    app_version        varchar(40),
    created_at         timestamptz NOT NULL DEFAULT now(),
    last_seen_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_{_TABLE}_platform
        CHECK (platform IN ({", ".join(repr(p) for p in _PLATFORMS)}))
)
"""

#: `(user_id)` and not `(tenant_id)` first: every read of this table asks «which
#: handsets does this PERSON hold», because a bell belongs to a person even when
#: it was rung by a studio. The tenant index is there for the cascade and for the
#: person policy's second half.
_INDEXES = (
    f"CREATE INDEX ix_{_TABLE}_user ON {_TABLE} (user_id)",
    f"CREATE INDEX ix_{_TABLE}_tenant ON {_TABLE} (tenant_id)",
    f"CREATE INDEX ix_{_TABLE}_credential ON {_TABLE} (extension_token_id)",
)

#: The PERSON frontier, `spot_suggestion_dismissals` (0117) transcribed: the
#: person half is what makes this the third class of data, the tenant half is the
#: ordinary one every table carrying `tenant_id` has. Both are required, so a
#: credential of another studio cannot read a handset of this one even when the
#: same person holds both.
_PERSON_POLICIES = (
    f"CREATE POLICY {_TABLE}_mine ON {_TABLE} FOR SELECT\n"
    "    USING (user_id = app_current_user() AND tenant_id = app_current_tenant())",
    f"CREATE POLICY {_TABLE}_forget ON {_TABLE} FOR DELETE\n"
    "    USING (user_id = app_current_user() AND tenant_id = app_current_tenant())",
)


def _platform_policy(cmd: str) -> str:
    """0110's platform policy, word for word: TO the owner and behind the switch.

    Four commands and not one `FOR ALL`, because the four are reached by three
    different doors and naming them separately is what makes a catalogue dump
    readable: `SELECT` by the sweep, `DELETE` by the unregister, `INSERT` and
    `UPDATE` by the registration's upsert.
    """
    suffix = cmd.lower()
    if cmd in ("INSERT", "UPDATE"):
        check = (
            "WITH CHECK (public.app_platform_read())"
            if cmd == "INSERT"
            else "USING (public.app_platform_read()) WITH CHECK (public.app_platform_read())"
        )
    else:
        check = "USING (public.app_platform_read())"
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY {_TABLE}_platform_{suffix} ON public.{_TABLE} '
        'FOR {cmd} TO %I {check}',
        current_user
    );
END
$do$
"""


#: Registration. Takes the CREDENTIAL and never a person: it reads who they are
#: off `extension_tokens`, so this door cannot plant a handset in somebody else's
#: name. Returns the row's id, or NULL when the credential does not exist, has
#: been revoked, or is not this studio's — which the caller reads as «link
#: again», the same three-ways-one-answer the 401 of `auth.py` already gives.
_REGISTER = f"""
CREATE FUNCTION app_register_push_token(
    p_extension_token_id uuid,
    p_push_token text,
    p_platform text,
    p_app_version text
)
RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    v_tenant text;
    v_user text;
    v_id uuid;
BEGIN
    SELECT et.tenant_id, et.user_id INTO v_tenant, v_user
      FROM public.extension_tokens et
     WHERE et.id = p_extension_token_id
       AND et.revoked_at IS NULL;
    IF v_tenant IS NULL THEN
        RETURN NULL;
    END IF;

    PERFORM set_config('app.platform', 'on', true);
    INSERT INTO public.{_TABLE}
        (tenant_id, user_id, extension_token_id, push_token, platform, app_version)
    VALUES (v_tenant, v_user, p_extension_token_id, p_push_token, p_platform, p_app_version)
    ON CONFLICT (push_token) DO UPDATE
        SET tenant_id          = excluded.tenant_id,
            user_id            = excluded.user_id,
            extension_token_id = excluded.extension_token_id,
            platform           = excluded.platform,
            app_version        = excluded.app_version,
            last_seen_at       = now()
    RETURNING id INTO v_id;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN v_id;
END
$$
"""
_REGISTER_SIGNATURE = "app_register_push_token(uuid, text, text, text)"

#: Every handset that may be rung, across every studio. The `JOIN` is the half
#: that matters: revoking a credential does not delete its row, so without it the
#: sweep would go on pushing to a phone whose access was taken away this morning.
#: Granted to nobody — the worker connects as the owner.
_TARGETS = f"""
CREATE FUNCTION app_platform_push_tokens()
RETURNS TABLE (user_id text, tenant_id text, push_token text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT d.user_id, d.tenant_id, d.push_token
          FROM public.{_TABLE} d
          JOIN public.extension_tokens et ON et.id = d.extension_token_id
         WHERE et.revoked_at IS NULL
         ORDER BY d.user_id, d.created_at;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""
_TARGETS_SIGNATURE = "app_platform_push_tokens()"

#: What Expo answers `DeviceNotRegistered` for: the app was uninstalled, or the
#: token was rotated. Deleting is the honest act — the row said «this handset can
#: be rung» and the provider says it cannot — and there is no history worth
#: keeping about a registration that no longer exists. Granted to nobody.
_FORGET = f"""
CREATE FUNCTION app_platform_forget_push_token(p_push_token text)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    DELETE FROM public.{_TABLE} WHERE push_token = p_push_token;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""
_FORGET_SIGNATURE = "app_platform_forget_push_token(text)"

#: The 0060 body with `id` added to the returned table. See chapter 4 of the
#: header for why it is dropped and recreated rather than replaced.
_USE_TOKEN_0118 = """
CREATE FUNCTION app_use_extension_token(p_hash text, p_idle_days integer)
RETURNS TABLE (id uuid, user_id text, tenant_id text)
LANGUAGE sql
SECURITY DEFINER
SET search_path = ''
AS $$
    UPDATE public.extension_tokens et
       SET last_used_at = now()
     WHERE et.token_hash = p_hash
       AND et.revoked_at IS NULL
       AND coalesce(et.last_used_at, et.created_at) > now() - make_interval(days => p_idle_days)
    RETURNING et.id, et.user_id, et.tenant_id
$$
"""

#: 0060's, verbatim, for the downgrade.
_USE_TOKEN_0060 = """
CREATE FUNCTION app_use_extension_token(p_hash text, p_idle_days integer)
RETURNS TABLE (user_id text, tenant_id text)
LANGUAGE sql
SECURITY DEFINER
SET search_path = ''
AS $$
    UPDATE public.extension_tokens et
       SET last_used_at = now()
     WHERE et.token_hash = p_hash
       AND et.revoked_at IS NULL
       AND coalesce(et.last_used_at, et.created_at) > now() - make_interval(days => p_idle_days)
    RETURNING et.user_id, et.tenant_id
$$
"""
_USE_TOKEN_SIGNATURE = "app_use_extension_token(text, integer)"

_BELL_COLUMNS = (
    "ALTER TABLE user_notifications ADD COLUMN pushed_at timestamptz",
    "ALTER TABLE notifications ADD COLUMN pushed_at timestamptz",
    'ALTER TABLE "user" ADD COLUMN notices_by_push boolean NOT NULL DEFAULT true',
)


def _assert_the_bells_stay_read_only(conn: sa.engine.Connection) -> None:
    """`pushed_at` is readable by the API and writable by nobody but the owner.

    The point of the check is that it needed no `GRANT` and no `REVOKE`: 0117
    left the application role holding a COLUMN-level `UPDATE`, and a column added
    afterwards is not covered by it. That is a property of PostgreSQL and not of
    this file, so it is measured here rather than assumed — the day somebody
    re-grants `UPDATE` on the whole table to fix something else, this is what
    says the mark stopped being the worker's.
    """
    for table, writable in (
        ("user_notifications", (_APP_WRITES,)),
        ("notifications", (_APP_WRITES, "updated_at")),
    ):
        for column, privilege, expected in (
            ("pushed_at", "SELECT", True),
            ("pushed_at", "UPDATE", False),
            *((c, "UPDATE", True) for c in writable),
        ):
            has = conn.execute(
                sa.text(f"SELECT has_column_privilege('{_APP_ROLE}', :t, :c, :p)"),
                {"t": table, "c": column, "p": privilege},
            ).scalar()
            if has is not expected:
                raise RuntimeError(
                    f"{table}.{column} {privilege} for {_APP_ROLE} is {has}, expected {expected}: "
                    "either the push mark is writable by the API or «mark read» has just died."
                )


def _assert_the_phone_reads_and_forgets_only(conn: sa.engine.Connection) -> None:
    """The application role holds `SELECT` and `DELETE` on the table and nothing
    else. `INSERT` and `UPDATE` arrive by the default privileges of 0026 and both
    are revoked: registration is the definer's, because the upsert has to see a
    row this role cannot (see the header)."""
    for privilege, expected in (
        ("SELECT", True),
        ("DELETE", True),
        ("INSERT", False),
        ("UPDATE", False),
    ):
        # `has_any_column_privilege` and not `has_table_privilege` for the three
        # that have column granularity: this repository revokes by column
        # elsewhere and `has_table_privilege` answers false for a role that can
        # still write every other column — the trap `test_grants_have_a_policy`
        # carries in its own header.
        fn = "has_table_privilege" if privilege == "DELETE" else "has_any_column_privilege"
        has = conn.execute(
            sa.text(f"SELECT {fn}('{_APP_ROLE}', :t, :p)"), {"t": _TABLE, "p": privilege}
        ).scalar()
        if has is not expected:
            raise RuntimeError(
                f"{_TABLE} {privilege} for {_APP_ROLE} is {has}, expected {expected}: a grant "
                "with no policy is a silent zero and an INSERT here is a handset planted by hand."
            )


def _probe_the_new_table(conn: sa.engine.Connection) -> None:
    """The table refuses a handset that is nobody's, and a platform it cannot ring.

    The migration role is `NOSUPERUSER NOBYPASSRLS` in the cluster, so `FORCE`
    applies to it too and the context has to be set before anything is written.
    Each probe expects a REFUSAL and names the constraint it must come from: a
    row that goes in is the boundary not biting, and a row refused by the wrong
    thing is a probe measuring something else.
    """
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'probe-0118', true)"))
    conn.execute(sa.text("SELECT set_config('app.user_id', 'probe-0118-user', true)"))

    insert = (
        f"INSERT INTO {_TABLE} "
        "(tenant_id, user_id, extension_token_id, push_token, platform) "
        "VALUES ('probe-0118', :u, uuidv7(), :t, :p)"
    )

    # A handset registered for SOMEBODY ELSE. There is no such account and no
    # such credential, so the FKs may fire first — locally, where the owner is a
    # superuser and bypasses RLS. In the cluster the POLICY answers before them,
    # and that is the frontier this probe is for. Both are the refusal.
    try:
        with conn.begin_nested():
            conn.execute(
                sa.text(insert),
                {"u": "probe-0118-somebody-else", "t": "ExponentPushToken[probe-a]", "p": "ios"},
            )
    except sa.exc.IntegrityError:
        pass
    except sa.exc.ProgrammingError as exc:
        if "row-level security" not in str(exc):
            raise RuntimeError(
                f"the handset probe never reached a boundary: {str(exc)[:160]}"
            ) from exc
    else:
        raise RuntimeError(
            f"a handset was registered in somebody else's name: {_TABLE}_mine does not bite."
        )

    # A platform this product cannot ring. The FKs fire here too and both endings
    # name a constraint of this table, exactly as 0117's act probe does.
    try:
        with conn.begin_nested():
            conn.execute(
                sa.text(insert),
                {"u": "probe-0118-user", "t": "ExponentPushToken[probe-b]", "p": "web"},
            )
    except sa.exc.IntegrityError as exc:
        named = str(exc)
        expected = (
            f"ck_{_TABLE}_platform",
            f"{_TABLE}_user_id_fkey",
            f"{_TABLE}_tenant_id_fkey",
            f"{_TABLE}_extension_token_id_fkey",
        )
        if not any(name in named for name in expected):
            raise RuntimeError(
                f"the platform probe was refused by something else: {named[:200]}"
            ) from exc
    except sa.exc.ProgrammingError as exc:
        if "row-level security" not in str(exc):
            raise RuntimeError(
                f"the platform probe never reached a constraint: {str(exc)[:160]}"
            ) from exc
    else:
        raise RuntimeError(
            f"a third platform got into {_TABLE}: ck_{_TABLE}_platform does not bite."
        )


def _assert_the_credential_says_which_one(conn: sa.engine.Connection) -> None:
    """`app_use_extension_token` returns three columns and `id` is one of them.

    Without it `Principal.extension_token_id` is always `None` and every
    registration is refused with «link again» — a feature that fails closed and
    in silence, which is the shape this file's neighbours keep finding.
    """
    columns = (
        conn.execute(
            sa.text(
                "SELECT pg_get_function_result(p.oid) FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.proname = 'app_use_extension_token'"
            )
        )
        .scalar_one()
        .lower()
    )
    for name in ("id uuid", "user_id text", "tenant_id text"):
        if name not in columns:
            raise RuntimeError(
                f"app_use_extension_token does not return `{name}`: it answers {columns}. "
                "The phone cannot name its own credential and every push registration is a 403."
            )


def upgrade() -> None:
    conn = op.get_bind()

    for statement in _BELL_COLUMNS:
        op.execute(statement)
    _assert_the_bells_stay_read_only(conn)

    op.execute(_CREATE)
    for statement in _INDEXES:
        op.execute(statement)
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    for statement in _PERSON_POLICIES:
        op.execute(statement)
    for cmd in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        op.execute(_platform_policy(cmd))

    # The four arrive by the default privileges of 0026 and two of them would be
    # ungoverned (`test_grants_have_a_policy`). See the header.
    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT ON {_TABLE} TO {_APP_ROLE}")
    op.execute(f"GRANT DELETE ON {_TABLE} TO {_APP_ROLE}")
    _assert_the_phone_reads_and_forgets_only(conn)

    op.execute(_REGISTER)
    op.execute(f"REVOKE ALL ON FUNCTION {_REGISTER_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_REGISTER_SIGNATURE} TO {_APP_ROLE}")
    for body, signature in ((_TARGETS, _TARGETS_SIGNATURE), (_FORGET, _FORGET_SIGNATURE)):
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        # No GRANT EXECUTE: the worker is the owner, and the application role must
        # not be able to read or forget a registration that is not its own.

    op.execute(f"DROP FUNCTION IF EXISTS {_USE_TOKEN_SIGNATURE}")
    op.execute(_USE_TOKEN_0118)
    op.execute(f"REVOKE ALL ON FUNCTION {_USE_TOKEN_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_USE_TOKEN_SIGNATURE} TO {_APP_ROLE}")
    _assert_the_credential_says_which_one(conn)

    _probe_the_new_table(conn)

    # What this migration is walking into, said as a number rather than promised:
    # how many accounts may be rung, and how many fresh bells would go out on the
    # first pass if every one of them had a phone.
    reachable = conn.execute(
        sa.text('SELECT count(*) FROM "user" WHERE notices_by_push')
    ).scalar_one()
    waiting = conn.execute(
        sa.text(
            "SELECT (SELECT count(*) FROM user_notifications "
            "         WHERE read_at IS NULL AND pushed_at IS NULL) "
            "     + (SELECT count(*) FROM notifications "
            "         WHERE read_at IS NULL AND pushed_at IS NULL)"
        )
    ).scalar_one()
    print(
        f"0118 · accounts that may be rung on a phone unless they say otherwise: {reachable} · "
        f"bells unread and never pushed: {waiting} · "
        f"{_TABLE} under FORCE, registration through app_register_push_token."
    )


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_FORGET_SIGNATURE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_TARGETS_SIGNATURE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_REGISTER_SIGNATURE}")
    op.execute(f"DROP TABLE IF EXISTS {_TABLE}")
    # Back to 0060's body, which is a transcription and cannot be anything else.
    # The API loses the ability to say WHICH credential is calling, so every push
    # registration is refused — which is the state before this revision.
    op.execute(f"DROP FUNCTION IF EXISTS {_USE_TOKEN_SIGNATURE}")
    op.execute(_USE_TOKEN_0060)
    op.execute(f"REVOKE ALL ON FUNCTION {_USE_TOKEN_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_USE_TOKEN_SIGNATURE} TO {_APP_ROLE}")
    op.execute('ALTER TABLE "user" DROP COLUMN IF EXISTS notices_by_push')
    op.execute("ALTER TABLE notifications DROP COLUMN IF EXISTS pushed_at")
    op.execute("ALTER TABLE user_notifications DROP COLUMN IF EXISTS pushed_at")
