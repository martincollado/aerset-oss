# SPDX-License-Identifier: AGPL-3.0-or-later
"""The language of whoever writes to us from the public forms: `waitlist_signup.locale`, `contact_message.locale`.

Revision ID: 0165
Revises: 0164
Create Date: 2026-11-01

The i18n audit of 2026-10-31 (issue #521): the back office sends four mails and none of
them passed `locale` to a builder that already speaks English. Three of the four
recipients have an account whose language choice (0096) says what to write in (the studio
invitation to an existing account, the support reply to the ticket's author). The other
two — **the waiting list and the contact form** — are people with NO account: the only
evidence of their language is the page they used, so the row has to remember it.

## What this adds

`waitlist_signup.locale` and `contact_message.locale`: `text NOT NULL DEFAULT 'es'`, with a
`CHECK` against the languages the product serves (0096's shape: a `CHECK` cannot un-write a
row, so retiring a language later is a migration, not a surprise). **Rows that already exist
stay Spanish** — the default says so, and that is the truth: until today every confirmation
mail and every reply went out in Spanish.

The value is the language of the page that was SERVED (`served_consent(locale)`), the same
call that freezes the consent sentence, so the language of the mail, of the consent and of
the row cannot disagree.

## The two writers are DEFINER functions, and the old signatures STAY

`app_waitlist_join` and `app_contact_submit` are the only writers of those tables
(`FORCE` RLS, the application role has no INSERT). They gain a last parameter `p_locale`.
**A new parameter is a new function in PostgreSQL**, so this creates the 8- and 9-argument
overloads and leaves the old ones in place: the migration Job runs PreSync, before the new
pods are rolling, and the old pods call the old signatures until they are replaced —
dropping them would make every sign-up in that window a 500. The old overloads write the
default (Spanish), which is what the old pods were doing anyway. **A later migration drops
them once an API release carrying the new calls has gone out everywhere.** This is why the
PR says «API first» and why the order is not negotiable.

The new bodies are the old ones, field for field, plus the one column (`pg_get_functiondef`
of the live functions on 2026-11-01). `search_path` is empty and the platform switch is
turned on and restored inside, as in the originals; `EXECUTE` is revoked from `PUBLIC` and
granted to the application role only, which is exactly the ACL of the originals
(`{aerset=X/aerset,aerset_app=X/aerset}`) — read back below, because a function created
without it is callable by anyone.

## The panel's readers

`app_platform_waitlist()` and `app_platform_contact_messages()` return `SETOF` the table, so
the new column appears with no change to them; the panel projects it by name.

Down: drops the two overloads and the columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0165"
down_revision = "0164"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WAITLIST_JOIN = r"""
CREATE OR REPLACE FUNCTION public.app_waitlist_join(p_email text, p_token_hash text, p_unsubscribe_hash text, p_ttl_hours integer, p_resend_minutes integer, p_source text, p_consent_text text, p_locale text)
 RETURNS text
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
DECLARE
    prev text := current_setting('app.platform', true);
    signup public.waitlist_signup%ROWTYPE;
    verdict text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO signup FROM public.waitlist_signup WHERE email = p_email;

    IF NOT FOUND THEN
        INSERT INTO public.waitlist_signup (
            email, source, consent_text,
            token_hash, token_expires_at, unsubscribe_token_hash,
            confirmation_sent_at, confirmations_sent, locale
        ) VALUES (
            p_email, nullif(p_source, ''), p_consent_text,
            p_token_hash, now() + make_interval(hours => p_ttl_hours), p_unsubscribe_hash,
            now(), 1, p_locale
        );
        verdict := 'nueva';

    -- Unsubscribing outranks everything else and NOTHING is written: no new
    -- token, no date. Signing up again does not resurrect a suppressed address.
    ELSIF signup.unsubscribed_at IS NOT NULL THEN
        verdict := 'suprimida';

    -- Already in. Another mail is not needed and sending it would be noise.
    ELSIF signup.confirmed_at IS NOT NULL THEN
        verdict := 'ya_confirmada';

    -- Pending and just told: the amplifier brake. See
    -- `waitlist.REENVIO_MINUTOS`. The window travels as a PARAMETER so that
    -- changing it in the domain really changes who gets mail — baked in here,
    -- the Python constant would silently stop deciding the day this migration
    -- was applied.
    ELSIF signup.confirmation_sent_at > now() - make_interval(mins => p_resend_minutes) THEN
        verdict := 'en_espera';

    ELSE
        UPDATE public.waitlist_signup
           SET token_hash = p_token_hash,
               token_expires_at = now() + make_interval(hours => p_ttl_hours),
               -- The unsubscribe one is NOT rotated: the previous mail is still
               -- in somebody's inbox and its link has to keep working.
               unsubscribe_token_hash = coalesce(unsubscribe_token_hash, p_unsubscribe_hash),
               confirmation_sent_at = now(),
               confirmations_sent = confirmations_sent + 1,
               source = coalesce(nullif(p_source, ''), source),
               -- They have just ticked the box again, so what they consented to
               -- is TODAY's text.
               consent_text = p_consent_text,
               -- The language of the page they used THIS time: the confirmation
               -- they are about to receive is written in it.
               locale = p_locale
         WHERE id = signup.id;
        verdict := 'reenviada';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN verdict;
END
$function$
"""

CONTACT_SUBMIT = r"""
CREATE OR REPLACE FUNCTION public.app_contact_submit(p_name text, p_email text, p_message text, p_token_hash text, p_ttl_horas integer, p_reenvio_minutos integer, p_source text, p_consentimiento text, p_locale text)
 RETURNS text
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
DECLARE
    prev text := current_setting('app.platform', true);
    escritas integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    -- UNA sentencia decide y escribe. El `WHERE NOT EXISTS` es el enfriamiento
    -- por dirección: con un correo de validación mandado hace menos de
    -- `p_reenvio_minutos` no se inserta nada y no sale nada.
    --
    -- El plazo viaja como PARÁMETRO —igual que en la 0067 y que la ventana de
    -- los tokens de la extensión— para que cambiarlo en
    -- `aerset_domain/contacto.py` cambie de verdad quién recibe correo. Cocido
    -- aquí dentro, la constante de Python dejaría de mandar en silencio el día
    -- que esta migración estuviera aplicada.
    INSERT INTO public.contact_message (
        name, email, message, source, consent_text,
        token_hash, token_expires_at, validation_sent_at, validations_sent, locale
    )
    SELECT p_name, p_email, p_message, nullif(p_source, ''), p_consentimiento,
           p_token_hash, now() + make_interval(hours => p_ttl_horas), now(), 1, p_locale
     WHERE NOT EXISTS (
        SELECT 1 FROM public.contact_message c
         WHERE c.email = p_email
           AND c.validation_sent_at > now() - make_interval(mins => p_reenvio_minutos)
     );
    GET DIAGNOSTICS escritas = ROW_COUNT;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    -- Los dos veredictos se registran en el log de quien llama y NO viajan a la
    -- respuesta: la página contesta lo mismo en los dos casos. Cualquier otra
    -- cosa convierte el formulario en un oráculo de direcciones.
    RETURN CASE WHEN escritas > 0 THEN 'nueva' ELSE 'en_espera' END;
END
$function$
"""

NEW_SIGNATURES = (
    "public.app_waitlist_join(text, text, text, integer, integer, text, text, text)",
    "public.app_contact_submit(text, text, text, text, integer, integer, text, text, text)",
)


def upgrade() -> None:
    conn = op.get_bind()
    for table in ("waitlist_signup", "contact_message"):
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN locale text NOT NULL DEFAULT 'es', "
            f"ADD CONSTRAINT ck_{table}_locale CHECK (locale IN ('es', 'en'))"
        )
    # `exec_driver_sql`: the bodies contain `:`-prefixed text that `sa.text` would try to bind.
    conn.exec_driver_sql(WAITLIST_JOIN)
    conn.exec_driver_sql(CONTACT_SUBMIT)
    for signature in NEW_SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO aerset_app")

    # Read back, by the PRIVILEGE and not by the grantor's name (a migration role that is
    # not literally `aerset` must not stop a deployment over a string): the application
    # role can execute all four writers, and PUBLIC (grantee 0) can execute none.
    rows = conn.execute(
        sa.text(
            "SELECT p.oid::regprocedure::text, "
            "       has_function_privilege('aerset_app', p.oid, 'EXECUTE'), "
            "       EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a "
            "                WHERE a.grantee = 0 AND a.privilege_type = 'EXECUTE') "
            "FROM pg_proc p WHERE p.proname IN ('app_waitlist_join', 'app_contact_submit')"
        )
    ).all()
    if len(rows) != 4:
        raise RuntimeError(
            f"0165: expected the old and the new overloads of both writers, got {rows}"
        )
    for signature, app_can, public_can in rows:
        if not app_can or public_can:
            raise RuntimeError(
                f"0165: wrong privileges on {signature}: aerset_app={app_can}, PUBLIC={public_can}"
            )
    print("0165: waitlist_signup.locale and contact_message.locale in place; both overloads kept")


def downgrade() -> None:
    for signature in NEW_SIGNATURES:
        op.execute(f"DROP FUNCTION {signature}")
    for table in ("contact_message", "waitlist_signup"):
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_locale, DROP COLUMN locale")
