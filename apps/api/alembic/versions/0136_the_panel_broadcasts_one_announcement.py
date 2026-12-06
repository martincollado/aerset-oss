# SPDX-License-Identifier: AGPL-3.0-or-later
"""El panel difunde UN anuncio y de él salen N campanas (panel de avisos maestros).

El back office no tenía forma de decirle nada a todo el mundo: un mantenimiento
programado, una función nueva, un aviso de cuenta. Lo que había eran once clases
de campana que escriben los trabajos y ninguna que escriba una PERSONA.

## Lo que esta migración NO construye, y es la mitad del diseño

**No hay entrega aquí.** El anuncio se escribe como campanas de
`user_notifications` (0099), y `notice_mail` y `notice_push` ya recorren TODA
clase que esté en `notices.MAILED_KINDS`: añadir `ANNOUNCEMENT` allí hace que
viaje por los dos canales sin tocar ni una línea de esos dos trabajos, y —lo que
de verdad compra— **las dos bajas (`notices_by_email`, `notices_by_push`) se
respetan por construcción**. Medido el 2026-09-22: la única cuenta de stg tiene
el correo APAGADO, así que ese caso no es hipotético ni donde se ensaya.

El precio está escrito en `aerset_domain.announcements`: el correo de esos
barridos es un PUNTERO, así que el texto del anuncio vive en la app.

## `announcements` es la QUINTA clase de dato, la de la 0133

Sin `tenant_id` y sin `user_id`: no es de un estudio ni de una persona, es de la
plataforma. El único lector es el panel, que conecta como el rol DUEÑO. De ahí
las dos cosas que la 0133 ya decidió y esto copia con su motivo:

· **SIN RLS a propósito.** `FORCE` ata al dueño, así que una política le
  contestaría cero filas y ningún error — el fallo más silencioso del repositorio
  aplicado a la tabla que responde «¿qué difundimos el martes?».
· **`aerset_app` no tiene NI UN privilegio**, revocado explícitamente porque la
  0026 concede los cuatro por defecto, y LEÍDO DE VUELTA porque un `REVOKE` que
  no quita nada no es un error en PostgreSQL.

Es el RECIBO, y por eso existe: N campanas idénticas no saben decir quién lo
firmó, a cuánta gente llegó ni qué público se eligió.

## El abanico es UNA sentencia, y ahí es donde se aparta de la 0099

`app_platform_notify_user` (0099) escribe UNA campana para un barrido DIARIO que
vuelve a correr, así que necesita idempotencia por fila y captura
`unique_violation`. Aquí el abanico es UN ACTO HUMANO: `INSERT … SELECT` es
atómico, o sea que **o se escriben las N campanas o ninguna**. No hay difusión a
medias que alguien tenga que reanudar, que es el único estado difícil de razonar.

**Y `ON CONFLICT` sigue prohibido, por el motivo MEDIDO de la 0099**: necesita
LEER el árbitro del conflicto, y el escritor de plataforma no puede leer
`user_notifications` (política del autor, sin `app.user_id` puesto). Tampoco hace
falta: la `dedupe_key` es `announcement:<uuid recién acuñado>`, que no tiene
nadie.

**La función LEE el anuncio en vez de recibir su texto**, así que el recibo y las
campanas no pueden discrepar: lo que se guardó es literalmente lo que se mandó.
Lo único que viaja como argumento es la CLASE, para que el literal
`ANNOUNCEMENT` viva en un solo sitio del sistema
(`aerset_domain.announcements.NOTICE_KIND`, que es además lo que barre
`test_notice_kinds_are_named.py`).

## Por qué no hay puerta de LECTURA de plataforma, y es a propósito

Ni para listar los anuncios —`announcements` no tiene RLS, el dueño la lee
directamente— ni para contar el público: `"user"` y `member` tampoco llevan RLS
(`relrowsecurity = f`, la 0126 lo dejó medido). Una definidora de más es una
superficie de más, y la 0099 ya escribió que no tener una puerta de lectura sobre
las campanas de una persona «es una fuga menos».
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0136"
down_revision = "0135"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"
_TABLE = "announcements"

#: Espejo del vocabulario de `aerset_domain.announcements.AUDIENCES`. Una
#: migración no importa del dominio (la regla de la 0108 con `TAG_PATTERN`), así
#: que los dos se cruzan en `test_announcements.py`: un público nuevo se escribe
#: en los dos sitios o no entra.
_AUDIENCES = ("SELF", "ALL")

#: Espejo de `mail_template.SEVERITIES`, por lo mismo.
_SEVERITIES = ("INFO", "WARN", "CRITICAL")

#: El abanico. Enciende el interruptor de la 0052 —que es lo que exige la
#: política `user_notifications_platform_insert` de la 0099—, escribe y lo deja
#: como estaba.
#:
#: **Un público desconocido LEVANTA en vez de escribir cero filas.** Con un `CASE`
#: sin rama final la condición valdría NULL y el abanico saldría en verde
#: habiendo escrito nada, que es exactamente el cero silencioso contra el que está
#: escrito el resto de este fichero. El `CHECK` de la tabla ya lo impide; esto es
#: el cinturón, y cuesta una comparación.
_ANNOUNCE = """
CREATE FUNCTION app_platform_announce(p_announcement_id uuid, p_kind text)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    a public.announcements%ROWTYPE;
    escritas integer;
BEGIN
    SELECT * INTO a FROM public.announcements WHERE id = p_announcement_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'app_platform_announce: no existe el anuncio %', p_announcement_id;
    END IF;
    IF a.audience NOT IN ('SELF', 'ALL') THEN
        RAISE EXCEPTION 'app_platform_announce: publico desconocido %', a.audience;
    END IF;

    PERFORM set_config('app.platform', 'on', true);
    INSERT INTO public.user_notifications
        (user_id, kind, severity, title, body, href, dedupe_key)
    SELECT u.id, p_kind, a.severity, a.title, a.body, a.href,
           'announcement:' || a.id::text
      FROM public."user" u
     WHERE a.audience = 'ALL'
        OR (a.audience = 'SELF' AND u.email = a.sent_by);
    GET DIAGNOSTICS escritas = ROW_COUNT;

    -- El recibo se cierra DENTRO de la misma llamada: un `recipients` que
    -- escribiera el llamador es una segunda escritura que puede no ocurrir.
    UPDATE public.announcements SET recipients = escritas WHERE id = a.id;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN escritas;
END
$$
"""


def _in_list(column: str, values: tuple[str, ...]) -> str:
    """`col IN ('a', 'b')`. A mano y no con `str(tupla)`, que para una sola
    entrada produce `('a',)` — SQL invalido — el dia que el vocabulario encoja."""
    return column + " IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    conn = op.get_bind()

    op.create_table(
        _TABLE,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # Quién lo firmó. Es un correo NUESTRO —la allowlist del panel— y es la
        # traza de quién movió algo que alcanza a todo el producto: la misma
        # decisión que `studio_invite.by` y que el `by=admin.email` del log.
        sa.Column("sent_by", sa.Text(), nullable=False),
        sa.Column("audience", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False, server_default="INFO"),
        # Mismos anchos que `user_notifications` (0099): lo que no quepa aquí no
        # cabe en la campana, y descubrirlo al abanicar sería un 500 a mitad.
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("href", sa.String(300)),
        # Cuántas campanas escribió el abanico. Lo pone la definidora en la misma
        # llamada; un cero es un público que no casó con nadie, no un fallo.
        sa.Column("recipients", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint(_in_list("audience", _AUDIENCES), name="ck_announcements_audience"),
        sa.CheckConstraint(_in_list("severity", _SEVERITIES), name="ck_announcements_severity"),
    )

    # --- la negativa que no ocurre sola --------------------------------------
    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_APP_ROLE}")
    leftover = conn.execute(
        sa.text(
            "SELECT string_agg(DISTINCT privilege_type, ',' ORDER BY privilege_type) "
            "FROM information_schema.table_privileges "
            "WHERE grantee = :r AND table_name = :t"
        ),
        {"r": _APP_ROLE, "t": _TABLE},
    ).scalar()
    if leftover:
        raise RuntimeError(f"0136: {_APP_ROLE} conserva privilegios sobre {_TABLE}: {leftover}")

    # --- la puerta del panel -------------------------------------------------
    op.execute(_ANNOUNCE)
    # El defecto de PostgreSQL para una función recién creada es `EXECUTE` a
    # PUBLIC, y sobre una definidora que escribe en las campanas de TODA persona
    # eso es el rol de la aplicación pudiendo difundir. Es el agujero que la 0063
    # encontró en `app_tenant_by_domain` y el cinturón de la 0095/0097: se revoca
    # y se LEE `proacl` de vuelta, porque un `proacl` NULO también significa
    # «defectos», o sea PUBLIC dicho por omisión.
    op.execute("REVOKE ALL ON FUNCTION app_platform_announce(uuid, text) FROM PUBLIC")
    acl = conn.execute(
        sa.text(
            "SELECT coalesce(array_to_string(proacl, ','), '<defectos>') FROM pg_proc "
            "WHERE proname = 'app_platform_announce'"
        )
    ).scalar()
    if acl == "<defectos>" or "=X/" in (acl or "").replace("aerset=X/", ""):
        raise RuntimeError(f"0136: app_platform_announce ejecutable de mas: {acl}")

    print(f"0136: {_TABLE} creada (sin RLS, {_APP_ROLE} sin privilegios); puerta con proacl {acl}.")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_platform_announce(uuid, text)")
    op.execute(f"DROP TABLE IF EXISTS {_TABLE} CASCADE")
