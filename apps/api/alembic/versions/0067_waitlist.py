# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lista de espera de la beta: deja tu correo y te avisamos al abrir plazas.

Issue #155. Hasta hoy el único camino era escribirnos a `info@` y que alguien
diera de alta la dirección a mano en Panel → Invitados, así que todo el interés
que llegaba a la web y no podía entrar se perdía sin dejar rastro.

## La frontera de esta tabla es EL QUE TIENE EL TOKEN, y hay que declararlo

`CLAUDE.md` describe tres clases de dato: el TENANT, el AUTOR
(`app_current_user()`: spots, perfil, propuestas, soporte) y los datos de
REFERENCIA que no son de nadie. Una dirección de la lista de espera **no es
ninguna de las tres**: quien la escribe no tiene organización ni cuenta, así que
no hay ni `tenant_id` ni `user_id` del que colgar una política. Es una persona
ANTES de ser cliente.

Así que la frontera es la única que queda —quien tiene el token que le mandamos a
su buzón— y se implementa como en la 0060: **el rol de la aplicación no puede
tocar esta tabla en absoluto**. Ni SELECT. Las tres operaciones públicas pasan
por funciones `SECURITY DEFINER` que reciben el hash de un token (o una dirección
concreta) y devuelven una fila o ninguna. **No hay consulta que enumerar**, así
que un `WHERE` olvidado no puede sacar la lista de correos — que es exactamente
el fallo que `extension_tokens` tuvo durante meses, y el único que importa de
verdad en una tabla que es una lista de direcciones de gente que todavía no es
cliente nuestro.

El panel entra por `app_platform_waitlist()` con el rol dueño, como todo desde la
0052. Y todas las funciones de aquí —las públicas TAMBIÉN— encienden el
interruptor `app.platform`: son `SECURITY DEFINER`, o sea que corren como el
dueño, y con `FORCE` el dueño queda dentro de la política. Sin esa línea
devolverían cero filas y ningún error, que es la quinta mordedura documentada en
`CLAUDE.md` (issue #154, migración 0063).

## Quién lee esta tabla, enumerado aquí porque es la regla

| Camino | Cómo entra |
|---|---|
| Web pública: apuntarse | `app_waitlist_join()` |
| Web pública: confirmar | `app_waitlist_confirm()` |
| Web pública: darse de baja | `app_waitlist_unsubscribe()` |
| Panel: la lista | rol dueño, `app_platform_waitlist()` |
| Panel: dar acceso | rol dueño, `app_platform_waitlist_invite()` |
| Panel: borrar a petición | rol dueño, `app_platform_waitlist_forget()` |
| Worker: barrido de conservación | rol dueño, `app_platform_waitlist_purge()` |

Ninguno más. Un camino nuevo necesita su función aquí, que es justo lo que se
quiere que cueste.

## DOS tokens y no uno, y la asimetría es la decisión

`token_hash` confirma y **caduca**; `baja_token_hash` da de baja y **no caduca
nunca**. Un enlace de confirmación eterno es una puerta que se queda abierta en
el buzón de alguien para siempre; un enlace de baja que caduca es una promesa
retirada. Los dos fallos van en direcciones opuestas y por eso los dos tokens son
dos columnas.

Y por eso **confirmar no borra su token**: mantenerlo hasta que caduque es lo que
hace que un segundo clic conteste «ya estaba confirmada» en vez de «este enlace
no vale», que es lo que lee cualquiera que pulse dos veces por si acaso.

## Una BAJA no se borra, y una dirección dada de baja no vuelve a recibir correo

`unsubscribed_at` convierte la fila en una entrada de una lista de supresión. Con
la fila borrada, cualquiera —incluida la propia persona— podría volver a
escribirla en el formulario y recibiría correo otra vez, que es literalmente lo
contrario de lo que pidió. Así que `app_waitlist_join()` contesta `suprimida` sin
escribir nada y sin mandar nada.

El borrado de verdad existe y es otra cosa: `app_platform_waitlist_forget()`, a
petición y desde el panel. Los plazos de conservación y sus motivos están en
`aerset_domain/waitlist.py`; el barrido que los aplica, en el worker.

## Lo que NO se guarda: la IP

Un alta lleva fecha, origen y el texto del consentimiento, y no lleva la IP de
quien la escribió. Es coherente con la sección de Logs (`observability.py` no
registra la IP del llamante) y sobre todo es que aquí no aporta: **la prueba del
consentimiento es la confirmación**, es decir un acto en ESE buzón, que es más
fuerte que una IP que cualquier proxy reescribe. Guardarla sería meter un
identificador de red de alguien que no es cliente en una tabla que existe para
mandarle un correo.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def _policy(cmd: str) -> str:
    """La política del PANEL: atada al rol dueño y tras el interruptor de 0052.

    Copiada de la 0054 en vez de importada, por lo mismo que allí: una migración
    no importa de otra — la anterior puede reescribirse o retirarse y esta
    seguiría teniendo que aplicarse igual sobre una base que ya la ejecutó.

    El nombre del rol se resuelve con `current_user` y no se escribe: Alembic
    corre con `ADMIN_DATABASE_URL`, así que es el dueño por construcción.
    """
    suffix = cmd.lower()
    if cmd == "INSERT":
        check = "WITH CHECK (public.app_platform_read())"
    elif cmd == "UPDATE":
        check = "USING (public.app_platform_read()) WITH CHECK (public.app_platform_read())"
    else:
        check = "USING (public.app_platform_read())"
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY waitlist_signup_platform_{suffix} ON public.waitlist_signup '
        'FOR {cmd} TO %I {check}',
        current_user
    );
END
$do$
"""


# --- Las funciones PÚBLICAS: la única puerta de la web -----------------------
#
# Las tres encienden `app.platform` y lo dejan como estaba, igual que las del
# panel. No es simetría: son `SECURITY DEFINER`, corren como el dueño, y con
# `FORCE` el dueño está dentro de la política — sin esa línea las tres verían
# cero filas sin dar un solo error (issue #154).
#
# Ninguna de las tres puede enumerar. Cada una entra por un valor que quien llama
# ya tiene que conocer —el hash de un token, o una dirección concreta— y devuelve
# una CADENA con el veredicto, nunca filas.
_PUBLICAS = [
    (
        "app_waitlist_join(text, text, text, integer, integer, text, text)",
        """
CREATE FUNCTION app_waitlist_join(
    p_email text,
    p_token_hash text,
    p_baja_hash text,
    p_ttl_horas integer,
    p_reenvio_minutos integer,
    p_source text,
    p_consentimiento text
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    fila public.waitlist_signup%ROWTYPE;
    veredicto text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO fila FROM public.waitlist_signup WHERE email = p_email;

    IF NOT FOUND THEN
        INSERT INTO public.waitlist_signup (
            email, source, consent_text,
            token_hash, token_expires_at, baja_token_hash,
            confirmation_sent_at, confirmations_sent
        ) VALUES (
            p_email, nullif(p_source, ''), p_consentimiento,
            p_token_hash, now() + make_interval(hours => p_ttl_horas), p_baja_hash,
            now(), 1
        );
        veredicto := 'nueva';

    -- La baja manda sobre todo lo demás y no se escribe NADA: ni un token nuevo,
    -- ni una fecha. Volver a apuntar una dirección dada de baja no la resucita.
    ELSIF fila.unsubscribed_at IS NOT NULL THEN
        veredicto := 'suprimida';

    -- Ya está dentro. No hace falta otro correo y mandarlo sería ruido.
    ELSIF fila.confirmed_at IS NOT NULL THEN
        veredicto := 'ya_confirmada';

    -- Pendiente y recién avisada: el freno del amplificador. Ver
    -- `waitlist.REENVIO_MINUTOS`. El plazo viaja como PARÁMETRO para que
    -- cambiarlo en el dominio cambie de verdad quién recibe correo — si
    -- estuviera cocido aquí, la constante de Python dejaría de mandar en
    -- silencio el día que se aplicara la migración.
    ELSIF fila.confirmation_sent_at > now() - make_interval(mins => p_reenvio_minutos) THEN
        veredicto := 'en_espera';

    ELSE
        UPDATE public.waitlist_signup
           SET token_hash = p_token_hash,
               token_expires_at = now() + make_interval(hours => p_ttl_horas),
               -- El de baja NO se rota: el correo anterior sigue en un buzón y
               -- su enlace de baja tiene que seguir funcionando.
               baja_token_hash = coalesce(baja_token_hash, p_baja_hash),
               confirmation_sent_at = now(),
               confirmations_sent = confirmations_sent + 1,
               source = coalesce(nullif(p_source, ''), source),
               -- Acaba de volver a marcar la casilla, así que lo que consintió
               -- es el texto de HOY.
               consent_text = p_consentimiento
         WHERE id = fila.id;
        veredicto := 'reenviada';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN veredicto;
END
$$
""",
    ),
    (
        "app_waitlist_confirm(text)",
        """
CREATE FUNCTION app_waitlist_confirm(p_token_hash text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    fila public.waitlist_signup%ROWTYPE;
    veredicto text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO fila FROM public.waitlist_signup WHERE token_hash = p_token_hash;

    IF NOT FOUND THEN
        veredicto := 'invalido';
    ELSIF fila.unsubscribed_at IS NOT NULL THEN
        veredicto := 'de_baja';
    -- **Antes que la caducidad, a propósito.** Quien pulsa dos veces tiene que
    -- leer «ya estaba», no «tu enlace no vale»; y eso tiene que seguir siendo
    -- cierto cuando el enlace ya caducó, que es cuando más probable es el
    -- segundo clic.
    ELSIF fila.confirmed_at IS NOT NULL THEN
        veredicto := 'ya_estaba';
    ELSIF fila.token_expires_at < now() THEN
        veredicto := 'caducado';
    ELSE
        UPDATE public.waitlist_signup SET confirmed_at = now() WHERE id = fila.id;
        veredicto := 'ok';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN veredicto;
END
$$
""",
    ),
    (
        "app_waitlist_unsubscribe(text)",
        """
CREATE FUNCTION app_waitlist_unsubscribe(p_baja_hash text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    fila public.waitlist_signup%ROWTYPE;
    veredicto text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO fila FROM public.waitlist_signup WHERE baja_token_hash = p_baja_hash;

    IF NOT FOUND THEN
        veredicto := 'invalido';
    ELSIF fila.unsubscribed_at IS NOT NULL THEN
        -- Idempotente: el token de baja NUNCA se borra, así que pulsar dos veces
        -- dice lo mismo dos veces en vez de acusar al enlace.
        veredicto := 'ya_estaba';
    ELSE
        -- **No se borra el token de confirmación**, y eso se decidió mirando la
        -- pantalla. Quien se da de baja y después pulsa el otro enlace del MISMO
        -- correo tiene que leer «pediste no recibir nada», no «este enlace no
        -- nos suena» — que es lo que sale de un token que ya no existe, y suena
        -- a fallo nuestro justo cuando alguien acaba de desconfiar.
        --
        -- La puerta no la cerraba ese borrado de todos modos: la cierra el
        -- `unsubscribed_at IS NOT NULL` de `app_waitlist_confirm`, que se
        -- comprueba ANTES que nada. Un dato borrado protegía menos y explicaba
        -- peor.
        UPDATE public.waitlist_signup SET unsubscribed_at = now() WHERE id = fila.id;
        veredicto := 'ok';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN veredicto;
END
$$
""",
    ),
]


# --- Las funciones del PANEL y del WORKER ------------------------------------
_PLATAFORMA = [
    (
        "app_platform_waitlist()",
        """
CREATE FUNCTION app_platform_waitlist()
RETURNS SETOF public.waitlist_signup
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.waitlist_signup;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # Dar acceso. Marca la fila y devuelve la dirección; NULL significa «esa fila
    # no está en condiciones de ser invitada», y las condiciones están en el
    # `WHERE`: confirmada, no dada de baja y no invitada ya.
    #
    # **No escribe `studio_invite`.** El único escritor de aquella tabla es
    # `aerset_backoffice.invites.add_invite`, y que siga siendo uno solo es la
    # mitad de la issue: dos sitios donde vive «quién puede entrar» se
    # desincronizan. El panel llama a los dos en una acción, en ese orden, y el
    # motivo está escrito en la ruta.
    (
        "app_platform_waitlist_invite(uuid, text)",
        """
CREATE FUNCTION app_platform_waitlist_invite(p_id uuid, p_by text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    direccion text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    UPDATE public.waitlist_signup
       SET invited_at = now(), invited_by = nullif(p_by, '')
     WHERE id = p_id
       AND confirmed_at IS NOT NULL
       AND unsubscribed_at IS NULL
       AND invited_at IS NULL
    RETURNING email INTO direccion;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN direccion;
END
$$
""",
    ),
    # Borrado a petición. Es la ÚNICA operación que borra una baja, y por eso
    # existe aparte: darse de baja y pedir que no quede nada son dos cosas
    # distintas, y la segunda tiene como consecuencia que esa dirección se puede
    # volver a apuntar. Quien la pide asume eso; nosotros no lo decidimos por él.
    (
        "app_platform_waitlist_forget(uuid)",
        """
CREATE FUNCTION app_platform_waitlist_forget(p_id uuid)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    borradas integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    DELETE FROM public.waitlist_signup WHERE id = p_id;
    GET DIAGNOSTICS borradas = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN borradas;
END
$$
""",
    ),
    # El barrido de conservación, del worker. Los tres plazos viajan como
    # PARÁMETROS por lo mismo que la ventana de los tokens de la extensión: si
    # estuvieran aquí dentro, cambiarlos en `aerset_domain/waitlist.py` dejaría
    # de cambiar nada y nadie se enteraría.
    #
    # **Las bajas no entran en ninguna de las tres ramas**, y eso es la lista de
    # supresión: una dirección que pidió no recibir correo tiene que seguir
    # guardada para que ese «no» se pueda cumplir.
    (
        "app_platform_waitlist_purge(integer, integer, integer)",
        """
CREATE FUNCTION app_platform_waitlist_purge(
    p_sin_confirmar integer,
    p_confirmados integer,
    p_tras_invitar integer
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    borradas integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    DELETE FROM public.waitlist_signup
     WHERE unsubscribed_at IS NULL
       AND (
            (confirmed_at IS NULL
                AND created_at < now() - make_interval(days => p_sin_confirmar))
         OR (confirmed_at IS NOT NULL AND invited_at IS NULL
                AND confirmed_at < now() - make_interval(days => p_confirmados))
         OR (invited_at IS NOT NULL
                AND invited_at < now() - make_interval(days => p_tras_invitar))
       );
    GET DIAGNOSTICS borradas = ROW_COUNT;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN borradas;
END
$$
""",
    ),
]


def upgrade() -> None:
    op.create_table(
        "waitlist_signup",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # Normalizada en minúsculas por `aerset_domain.waitlist.normalizar`
        # ANTES de llegar aquí, así que el UNIQUE a secas es suficiente y no hace
        # falta un índice funcional.
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        # De qué pantalla salió. Sirve para la única pregunta de producto que
        # esta tabla puede contestar: dónde funciona pedirlo.
        sa.Column("source", sa.Text()),
        # **El texto, no una versión.** Ver la cabecera de
        # `aerset_domain/waitlist.py`: una referencia a una constante se rompe
        # el día que la constante cambia, y lo que hay que poder demostrar es a
        # qué dijo que sí esa persona ese día.
        sa.Column("consent_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # --- Confirmación (caduca) ---------------------------------------------
        sa.Column("token_hash", sa.Text()),
        sa.Column("token_expires_at", sa.DateTime(timezone=True)),
        sa.Column("confirmation_sent_at", sa.DateTime(timezone=True)),
        # Cuántos correos de confirmación se le han mandado. No es analítica: es
        # lo que deja ver desde el panel si alguien está usando el formulario
        # para machacar una dirección.
        sa.Column("confirmations_sent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        # --- Baja (no caduca) ---------------------------------------------------
        sa.Column("baja_token_hash", sa.Text()),
        sa.Column("unsubscribed_at", sa.DateTime(timezone=True)),
        # --- Salida: se le dio acceso -------------------------------------------
        sa.Column("invited_at", sa.DateTime(timezone=True)),
        sa.Column("invited_by", sa.Text()),
    )
    # Los dos tokens se buscan por hash y por nada más. UNIQUE porque un hash
    # repetido significaría que dos filas responden al mismo enlace, y PARCIAL
    # porque `NULL` es el estado normal de `token_hash` en cuanto alguien se da
    # de baja.
    op.execute(
        "CREATE UNIQUE INDEX ux_waitlist_token ON waitlist_signup (token_hash) "
        "WHERE token_hash IS NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX ux_waitlist_baja ON waitlist_signup (baja_token_hash) "
        "WHERE baja_token_hash IS NOT NULL"
    )
    # Lo que pide el panel: los confirmados que esperan, los más antiguos
    # primero, que es el orden en el que se da acceso.
    op.create_index("ix_waitlist_espera", "waitlist_signup", ["confirmed_at", "created_at"])

    # ------------------------------------------------------------------- RLS ---
    #
    # `ENABLE` + `FORCE`, y sin ninguna política para el rol de la aplicación:
    # con `FORCE` el dueño también queda dentro, y la única política que existe
    # está dirigida `TO` el dueño y tras el interruptor. Resultado: nadie lee
    # esta tabla con una consulta, ni siquiera equivocándose.
    op.execute("ALTER TABLE waitlist_signup ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE waitlist_signup FORCE ROW LEVEL SECURITY")
    for cmd in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        op.execute(_policy(cmd))

    # --------------------------------------------------- permisos del rol app --
    #
    # HACE FALTA EL REVOKE EXPLÍCITO: la 0026 dejó puesto un
    # `ALTER DEFAULT PRIVILEGES … GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES`,
    # así que esta tabla nace con los cuatro concedidos. Sin esta línea, toda la
    # cabecera de arriba sería prosa describiendo algo que no pasa.
    #
    # Se le quita TODO, incluido el SELECT. Es la única tabla del repositorio en
    # la que el rol de la aplicación no tiene ni lectura, y el motivo es que aquí
    # una lectura sin `WHERE` es la lista de correos entera.
    op.execute("REVOKE ALL ON waitlist_signup FROM aerset_app")

    # --------------------------------------------------------- las tres puertas -
    for signature, body in _PUBLICAS:
        op.execute(body)
        # PostgreSQL concede EXECUTE a PUBLIC por defecto. Estas se abren
        # explícitamente y solo al rol de la aplicación.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO aerset_app")

    for signature, body in _PLATAFORMA:
        op.execute(body)
        # Estas NO se le conceden a nadie: solo las ejecuta el dueño, que es
        # quien las posee. Una `SECURITY DEFINER` abierta a PUBLIC sobre esta
        # tabla sería la lista de correos servida a quien la pida.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")


def downgrade() -> None:
    for signature, _ in reversed(_PLATAFORMA + _PUBLICAS):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    # Las políticas y los índices se van con la tabla.
    op.drop_table("waitlist_signup")
