# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pilot chooses the GENDER of the voice, and a clip may be a 128 kbps report (#341).

Revision ID: 0154
Revises: 0153

The owner's decision of 2026-10-01: **the pilot chooses only the gender of the voice
and the language**; which voice, how each kind of message is said (the intents of
`voice_intents.py`) and the earcon are ours. Two changes, one migration:

## 1. `voice_preferences.voice_gender` — `m` or `f`, default `m`

A PERSON's choice like the rest of the row (0151 §4: author policy, `FORCE`). The
language is not stored: it comes from the request or the account. `aerset_app`
holds `SELECT, INSERT, UPDATE` at TABLE level on this table (0151), so the new
column inherits it — read back below, because a missing grant would turn every
saved preference into a 500.

`app_platform_voice_preferences()` (0151 §6) gains the column so the panel shows it.
A column of a `RETURNS TABLE` can only be added by `DROP` + `CREATE` (0097's
measurement), which resets the ACL to PostgreSQL's default — `EXECUTE` to PUBLIC on
a definer that reads every person's row — so the revoke is repeated and READ BACK.

## 2. `ck_voice_clips_size`: 256 KB → 1 MB

The voice moves from 64 to **128 kbps** (`elevenlabs.OUTPUT_FORMAT`): it is billed
per CHARACTER, never per byte, so the better audio costs nothing more. But a clip
doubles in size: a 3,4 s alert was ~28 KB and is ~55 KB, and a periodic report of
~250 characters (~19 s) is ~300 KB — over the old ceiling, which `remember_clip`
would quietly skip and the `CHECK` would reject. One megabyte is ~65 s of speech,
three times the longest phrase the announcer composes. Dropped and re-added
VALIDATED: every existing row is ≤256 KB, so validation cannot fail, and `VALIDATE`
is DDL (this table has no RLS anyway).
"""

import sqlalchemy as sa
from alembic import op

revision = "0154"
down_revision = "0153"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"

#: THE SAME as `live_voice.GENDERS`, crossed by `test_live_voice_route.py`. A
#: migration imports from neither.
_GENDERS = ("m", "f")
_MAX_CLIP_BYTES = 1_048_576
_OLD_MAX_CLIP_BYTES = 262_144

_VOICE_PREFERENCES = """
CREATE FUNCTION app_platform_voice_preferences()
RETURNS TABLE (
    user_id text,
    style text,
    report_every_min integer,
    premium boolean,
    voice_gender text,
    updated_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT p.user_id, p.style, p.report_every_min, p.premium, p.voice_gender,
               p.updated_at
        FROM public.voice_preferences p
        ORDER BY p.updated_at DESC, p.user_id;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_VOICE_PREFERENCES_BEFORE = """
CREATE FUNCTION app_platform_voice_preferences()
RETURNS TABLE (
    user_id text,
    style text,
    report_every_min integer,
    premium boolean,
    updated_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT p.user_id, p.style, p.report_every_min, p.premium, p.updated_at
        FROM public.voice_preferences p
        ORDER BY p.updated_at DESC, p.user_id;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def _revoke_and_check(conn: sa.Connection) -> None:
    op.execute("REVOKE ALL ON FUNCTION app_platform_voice_preferences() FROM PUBLIC")
    for role in ("public", _APP_ROLE):
        if conn.execute(
            sa.text(
                "SELECT has_function_privilege(:r, 'app_platform_voice_preferences()', 'EXECUTE')"
            ),
            {"r": role},
        ).scalar_one():
            raise RuntimeError(f"0154: app_platform_voice_preferences is executable by {role}.")


def upgrade() -> None:
    conn = op.get_bind()

    # --- 1. the gender of the voice ---------------------------------------------------
    genders = ", ".join(f"'{g}'" for g in _GENDERS)
    op.add_column(
        "voice_preferences",
        sa.Column("voice_gender", sa.Text(), server_default="m", nullable=False),
    )
    op.create_check_constraint(
        "ck_voice_preferences_gender", "voice_preferences", f"voice_gender IN ({genders})"
    )
    for privilege in ("SELECT", "INSERT", "UPDATE"):
        if not conn.execute(
            sa.text(
                "SELECT has_column_privilege(:r, 'public.voice_preferences', 'voice_gender', :p)"
            ),
            {"r": _APP_ROLE, "p": privilege},
        ).scalar_one():
            raise RuntimeError(
                f"0154: {_APP_ROLE} cannot {privilege} voice_preferences.voice_gender — "
                "every saved preference would 500. The table grant of 0151 was expected "
                "to cover a new column."
            )
    op.execute("DROP FUNCTION app_platform_voice_preferences()")
    op.execute(_VOICE_PREFERENCES)
    _revoke_and_check(conn)

    # --- 2. a 128 kbps report fits in the cache ------------------------------------------
    op.drop_constraint("ck_voice_clips_size", "voice_clips", type_="check")
    op.create_check_constraint(
        "ck_voice_clips_size",
        "voice_clips",
        f"octet_length(audio) BETWEEN 1 AND {_MAX_CLIP_BYTES}",
    )

    print(
        "0154: voice_preferences.voice_gender ('m' | 'f', default 'm'); "
        "app_platform_voice_preferences carries it (owner only, read back); "
        f"voice_clips up to {_MAX_CLIP_BYTES} bytes."
    )


def downgrade() -> None:
    conn = op.get_bind()
    # A clip over the old ceiling cannot stay under the old CHECK: it is a cache, so it
    # goes (the next request synthesises it again at the old bitrate).
    op.execute(f"DELETE FROM voice_clips WHERE octet_length(audio) > {_OLD_MAX_CLIP_BYTES}")
    op.drop_constraint("ck_voice_clips_size", "voice_clips", type_="check")
    op.create_check_constraint(
        "ck_voice_clips_size",
        "voice_clips",
        f"octet_length(audio) BETWEEN 1 AND {_OLD_MAX_CLIP_BYTES}",
    )
    op.execute("DROP FUNCTION app_platform_voice_preferences()")
    op.execute(_VOICE_PREFERENCES_BEFORE)
    _revoke_and_check(conn)
    op.drop_constraint("ck_voice_preferences_gender", "voice_preferences", type_="check")
    op.drop_column("voice_preferences", "voice_gender")
