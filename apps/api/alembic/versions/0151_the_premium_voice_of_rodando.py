# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando» speaks with a premium voice: minutes, a phrase cache and a preference (#341, wave D).

Revision ID: 0151
Revises: 0150

Wave D gives the live view a PREMIUM voice (ElevenLabs) on the paid plans, over the
system voice (`speechSynthesis`) every plan already has. Four pieces, one migration,
because none of them means anything without the others:

## 1. `usage_events.audio_ms` — the unit the voice quota is counted in

The quota is MINUTES a month (0 / 15 / 60 / 240, `entitlements.Limits
.premium_voice_minutes_per_month`), and `usage_events` counts events and prices
tokens: neither is a duration. A synthesis is billed per CHARACTER (that goes in
`input_tokens`, which is what the vendor's meter counts) but what the plan sells is
the SECONDS heard, so the row carries them. Nullable — no other kind has a duration,
and a `0` would assert one. `aerset_app` already INSERTs whole rows here (0016/0026),
and a new column of a table granted at TABLE level inherits it; read back below.

## 2. `model_choices` gains the two voice surfaces

The per-plan model registry (0075) closed its surfaces with a `CHECK`, on purpose: a
made-up surface must be a write error and not a row nobody reads. `voice_alerts` and
`voice_answers` join the vocabulary (`model_eligibility.SURFACES`, crossed by
`test_model_choice.py`). Dropped and re-added VALIDATED — the existing rows are the
three old surfaces, so validation cannot fail, and `VALIDATE` is DDL: it sees every
row whatever RLS says (this table has none).

## 3. `voice_clips` — the phrase cache, so the same sentence is never paid twice

Keyed by `(model, voice_id, text)` through a sha256 FINGERPRINT. **Only phrases the
announcer composes land here — alerts and periodic reports — never an assistant
answer**: an answer is a person's conversation (#197) and a platform table without
`tenant_id` is the wrong place for it; and it would never repeat anyway. What an
announcer phrase can carry is numbers, fixed words, a NOTAM identifier, ENAIRE's item
F and a clock time: public facts, nobody's data. That is why the table is PLATFORM
data with no `tenant_id` and no RLS — the fifth class of `model_choices`, not the
tenant's.

- `aerset_app` holds exactly `{SELECT, INSERT}` plus `UPDATE (served_at, served)`
  by COLUMN: it can remember a clip and stamp that it served it, and it can never
  rewrite the audio of a phrase another studio will hear. **No `DELETE`**: the
  eviction is the worker's (`voice_clip_sweep`, as the owner), the 0098 shape.
  Read back — a `REVOKE` that removes nothing is not an error.
- `audio` is `bytea` with `STORAGE EXTERNAL` (like `flight_telemetry.blob`, 0105):
  MP3 does not compress, so trying is CPU for nothing.
- A `CHECK` bounds the size (256 KB; a 300-character alert at 64 kbps is ~30 KB) so a
  bug cannot fill the table with minutes of audio.

## 4. `voice_preferences` — the pilot's style and report cadence

`natural` / `aeronautical` and a periodic report every 10 / 15 / 30 minutes or never
(`0`), the owner's options. A PERSON's choice (the third class: `user_id`,
`app_current_user()`, no `tenant_id`), because two pilots of one studio speak
differently. `ENABLE` + `FORCE`, and the panel reads it across people through ONE
definer (§6) behind the 0052 switch, with a policy scoped `TO` the owner — so a
forgotten switch reads zero rows, never more. Deleting the account cascades.

## 5. `app_platform_voice_usage()` — the panel's ONE door to the minutes

The back office connects as the owner and `usage_events` is `FORCE`d, so a direct
query answers zero rows with no error (the trap of 0052). This definer turns the
switch on, aggregates the voice kinds per tenant and restores it — seconds, calls and
known cost, never a phrase. Granted to nobody but its owner.

## 6. `app_platform_voice_preferences()` — the panel sees each person's choice

Style, cadence, whether they prefer the system voice and when they last changed it:
four facts about a setting, never anything said. The policy
`voice_preferences_platform_select` is `FOR SELECT TO <owner>` behind
`app_platform_read()` (the shape of 0061), so `aerset_app` cannot match it
whatever it sets, and the definer turns the switch on for its own read only.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import BYTEA, UUID

revision = "0151"
down_revision = "0150"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"

#: THE SAME VOCABULARY as `model_eligibility.SURFACES`, crossed by
#: `test_model_choice.py`. A migration imports from neither.
_SURFACES_BEFORE = ("asistente", "ocr", "storyboard")
_SURFACES = ("asistente", "ocr", "storyboard", "voice_alerts", "voice_answers")

#: THE SAME as `live_announcer.STYLES` and `voice.REPORT_EVERY_MIN`, crossed by
#: `test_live_voice_route.py`.
_STYLES = ("natural", "aeronautical")
_REPORT_EVERY = (0, 10, 15, 30)

#: The ceiling of one cached clip, in bytes. A 300-character alert at 64 kbps is
#: ~30 KB (measured: 34 characters → 28 KB), so 256 KB is eight times the worst.
_MAX_CLIP_BYTES = 262_144

_VOICE_USAGE = """
CREATE FUNCTION app_platform_voice_usage(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    tenant_id text,
    kind varchar,
    calls bigint,
    audio_ms bigint,
    calls_with_cost bigint,
    known_cost bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.tenant_id,
               u.kind,
               count(*)::bigint,
               coalesce(sum(u.audio_ms), 0)::bigint,
               -- 0074's denominator: `count(<column>)` counts the NON-NULLS.
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
          AND u.kind IN ('voice_tts', 'voice_tts_cached', 'voice_stt')
        GROUP BY u.tenant_id, u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_PREFS_POLICY = """
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY voice_preferences_platform_select ON public.voice_preferences '
        'FOR SELECT TO %I USING (public.app_platform_read())',
        current_user
    );
END
$do$
"""

_VOICE_PREFERENCES = """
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

_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{table}", "priv": privilege},
        ).scalar_one()
    }


def _column_update(conn: sa.Connection, role: str, table: str, column: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT has_column_privilege(:role, :tbl, :col, 'UPDATE')"),
            {"role": role, "tbl": f"public.{table}", "col": column},
        ).scalar_one()
    )


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def upgrade() -> None:
    conn = op.get_bind()

    # --- 1. the unit of the voice quota ------------------------------------------------
    op.add_column("usage_events", sa.Column("audio_ms", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_usage_events_audio_ms", "usage_events", "audio_ms IS NULL OR audio_ms >= 0"
    )
    if not conn.execute(
        sa.text("SELECT has_column_privilege(:r, 'public.usage_events', 'audio_ms', 'INSERT')"),
        {"r": _APP_ROLE},
    ).scalar_one():
        raise RuntimeError(
            f"0151: {_APP_ROLE} cannot INSERT usage_events.audio_ms — every voice row "
            "would 500. The table grant (0016/0026) was expected to cover a new column."
        )

    # --- 2. the two voice surfaces of the model registry --------------------------------
    op.drop_constraint("ck_model_choices_surface", "model_choices", type_="check")
    values = ", ".join(f"'{s}'" for s in _SURFACES)
    op.create_check_constraint(
        "ck_model_choices_surface", "model_choices", f"surface IN ({values})"
    )

    # --- 3. the phrase cache -------------------------------------------------------------
    op.create_table(
        "voice_clips",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # sha256 of `model \\x1f voice_id \\x1f text`, hex: the cache key.
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("voice_id", sa.Text(), nullable=False),
        sa.Column("locale", sa.Text(), nullable=False),
        # The phrase itself, for whoever audits what the cache says. Announcer phrases
        # only — see the header.
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("mime", sa.Text(), nullable=False),
        sa.Column("audio", BYTEA(), nullable=False),
        sa.Column("audio_ms", sa.Integer(), nullable=False),
        # What the vendor billed for it (`character-cost`), frozen with the clip.
        sa.Column("characters", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "served_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("served", sa.Integer(), server_default="0", nullable=False),
        sa.UniqueConstraint("fingerprint", name="uq_voice_clips_fingerprint"),
        sa.CheckConstraint("length(fingerprint) = 64", name="ck_voice_clips_fingerprint"),
        sa.CheckConstraint(
            f"octet_length(audio) BETWEEN 1 AND {_MAX_CLIP_BYTES}", name="ck_voice_clips_size"
        ),
        sa.CheckConstraint(
            "audio_ms > 0 AND characters >= 0 AND served >= 0", name="ck_voice_clips_counts"
        ),
        sa.CheckConstraint("length(text) BETWEEN 1 AND 1000", name="ck_voice_clips_text"),
    )
    op.execute("ALTER TABLE voice_clips ALTER COLUMN audio SET STORAGE EXTERNAL")
    op.create_index("ix_voice_clips_served_at", "voice_clips", ["served_at"])
    op.execute(f"REVOKE ALL ON voice_clips FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON voice_clips TO {_APP_ROLE}")
    op.execute(f"GRANT UPDATE (served_at, served) ON voice_clips TO {_APP_ROLE}")
    held = _held(conn, _APP_ROLE, "voice_clips")
    if held != {"SELECT", "INSERT"}:
        raise RuntimeError(
            f"0151: {_APP_ROLE} holds {sorted(held)} on voice_clips at table level, "
            "expected SELECT and INSERT: a table-level UPDATE would let one request "
            "rewrite the audio another studio hears."
        )
    if not _column_update(conn, _APP_ROLE, "voice_clips", "served_at") or _column_update(
        conn, _APP_ROLE, "voice_clips", "audio"
    ):
        raise RuntimeError("0151: the UPDATE grant on voice_clips is not (served_at, served).")

    # --- 4. the pilot's preference ---------------------------------------------------------
    styles = ", ".join(f"'{s}'" for s in _STYLES)
    every = ", ".join(str(n) for n in _REPORT_EVERY)
    op.create_table(
        "voice_preferences",
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("style", sa.Text(), server_default="natural", nullable=False),
        sa.Column("report_every_min", sa.Integer(), server_default="15", nullable=False),
        # `false` = this person prefers the system voice even with minutes left.
        sa.Column("premium", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(f"style IN ({styles})", name="ck_voice_preferences_style"),
        sa.CheckConstraint(
            f"report_every_min IN ({every})", name="ck_voice_preferences_report_every"
        ),
    )
    op.execute("ALTER TABLE voice_preferences ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE voice_preferences FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY voice_preferences_own ON voice_preferences "
        "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
    )
    op.execute(f"REVOKE ALL ON voice_preferences FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON voice_preferences TO {_APP_ROLE}")
    held = _held(conn, _APP_ROLE, "voice_preferences")
    if held != {"SELECT", "INSERT", "UPDATE"}:
        raise RuntimeError(f"0151: {_APP_ROLE} holds {sorted(held)} on voice_preferences.")

    agent_held: set[str] = set()
    if _role_exists(conn, _AGENT_ROLE):
        for table in ("voice_clips", "voice_preferences"):
            op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
            agent_held |= _held(conn, _AGENT_ROLE, table)
        if agent_held:
            raise RuntimeError(
                f"0151: {_AGENT_ROLE} can {sorted(agent_held)} on the voice tables; the "
                "agent's tables are a written list (0129) and these are not on it."
            )

    # --- 5. the panel's door ------------------------------------------------------------------
    op.execute(_VOICE_USAGE)
    op.execute(
        "REVOKE ALL ON FUNCTION app_platform_voice_usage(timestamptz, timestamptz) FROM PUBLIC"
    )
    public = conn.execute(
        sa.text(
            "SELECT has_function_privilege('public', "
            "'app_platform_voice_usage(timestamptz, timestamptz)', 'EXECUTE')"
        )
    ).scalar_one()
    app = conn.execute(
        sa.text(
            "SELECT has_function_privilege(:r, "
            "'app_platform_voice_usage(timestamptz, timestamptz)', 'EXECUTE')"
        ),
        {"r": _APP_ROLE},
    ).scalar_one()
    if public or app:
        raise RuntimeError("0151: app_platform_voice_usage is executable beyond its owner.")

    # --- 6. each person's choice, for the panel ------------------------------------------------
    op.execute(_PREFS_POLICY)
    op.execute(_VOICE_PREFERENCES)
    op.execute("REVOKE ALL ON FUNCTION app_platform_voice_preferences() FROM PUBLIC")
    for role in ("public", _APP_ROLE):
        if conn.execute(
            sa.text(
                "SELECT has_function_privilege(:r, 'app_platform_voice_preferences()', 'EXECUTE')"
            ),
            {"r": role},
        ).scalar_one():
            raise RuntimeError(f"0151: app_platform_voice_preferences is executable by {role}.")

    print(
        "0151: usage_events.audio_ms; model_choices +voice_alerts/voice_answers; "
        "voice_clips (app: SELECT, INSERT, UPDATE(served_at, served)); voice_preferences "
        "(FORCE, author policy + the owner's platform read); app_platform_voice_usage and "
        "app_platform_voice_preferences (owner only)."
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_platform_voice_preferences()")
    op.execute("DROP FUNCTION IF EXISTS app_platform_voice_usage(timestamptz, timestamptz)")
    op.drop_table("voice_preferences")
    op.drop_table("voice_clips")
    # A choice made for a voice surface has no meaning without it: those rows go with
    # the vocabulary, or the old CHECK could not be re-added.
    op.execute("DELETE FROM model_choices WHERE surface IN ('voice_alerts', 'voice_answers')")
    op.drop_constraint("ck_model_choices_surface", "model_choices", type_="check")
    values = ", ".join(f"'{s}'" for s in _SURFACES_BEFORE)
    op.create_check_constraint(
        "ck_model_choices_surface", "model_choices", f"surface IN ({values})"
    )
    op.drop_constraint("ck_usage_events_audio_ms", "usage_events", type_="check")
    op.drop_column("usage_events", "audio_ms")
