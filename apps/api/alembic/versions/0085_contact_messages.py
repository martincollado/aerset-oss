# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contacto público: escribir, validar en el buzón y contestar desde el panel.

Issue #216. Hasta hoy la única vía de contacto pública era el `mailto:info@` del
pie: sin validación, sin cola, sin traza de qué se contestó y con la dirección
anunciada a cualquier recolector.

## La frontera de esta tabla es EL QUE TIENE EL TOKEN (la CUARTA clase)

`CLAUDE.md` describe cuatro clases de dato: el TENANT, el AUTOR
(`app_current_user()`: spots, soporte, `user_survey`), los datos de REFERENCIA
que no son de nadie, y la que declaró la 0067 —**quien tiene el token que le
mandamos al buzón**—.

Un mensaje de contacto es de la cuarta y **no de la del soporte**, y la
diferencia es mecánica y no de parecido: `support_tickets` cuelga de `user.id`
porque quien abre un ticket tiene sesión; aquí quien escribe no tiene cuenta ni
organización, así que no hay `user_id` ni `tenant_id` del que colgar una
política. Es una persona ANTES de ser cliente.

Así que se aplica la 0067 al pie de la letra: `aerset_app` **sin ni un
privilegio** sobre esta tabla —ni `SELECT`—, y las dos operaciones públicas por
funciones `SECURITY DEFINER` que reciben el hash de un token y devuelven **una
cadena con el veredicto, nunca filas**. No hay consulta que enumerar, así que no
hay `WHERE` que olvidar, que es el único fallo que importa de verdad en una tabla
que es una lista de direcciones y de textos escritos por gente que no es cliente.

Y **todas las funciones de aquí —las públicas también— encienden `app.platform`**:
son `SECURITY DEFINER`, o sea que corren como el dueño, y con `FORCE` el dueño
queda dentro de la política. Es la trampa que `CLAUDE.md` lleva ocho veces
documentada (issue #154, migración 0063).

**Y aquí se midió que esa trampa no siempre es silenciosa: depende de la
OPERACIÓN.** Con un dueño ordinario y el interruptor apagado (sonda de
`test_contact.py`, ejecutada de verdad):

- El `INSERT` de `app_contact_submit` **falla a gritos**: `new row violates
  row-level security policy for table "contact_message"`. Un `WITH CHECK` que no
  casa es un ERROR, no una fila menos.
- El `SELECT` de `app_contact_validate` **contesta `invalido` en silencio**, con
  la fila delante. Ése es el caro: cada persona que pulsa su botón lee «este
  enlace no nos suena», nadie llega al panel y no hay un solo error en el log.

Las ocho mordeduras documentadas describen la mitad LECTORA del problema. Lo que
hay que comprobar sigue siendo lo mismo; lo que cambia es el síntoma que se busca
al depurar.

## Quién lee esta tabla, enumerado aquí porque es la regla

| Camino | Cómo entra |
|---|---|
| Web pública: escribir | `app_contact_submit()` |
| Web pública: validar | `app_contact_validate()` |
| Panel: la bandeja y la ficha | rol dueño, `app_platform_contact_messages()` |
| Panel: contestar | rol dueño, `app_platform_contact_reply()` |
| Panel: borrar a petición | rol dueño, `app_platform_contact_forget()` |
| Worker: barrido de conservación | rol dueño, `app_platform_contact_purge()` |

Ninguno más. Un camino nuevo necesita su función aquí, que es justo lo que se
quiere que cueste.

## UN token y no dos, al revés que la lista de espera

La 0067 tiene dos —confirmar, que caduca, y baja, que no caduca nunca— porque
allí lo que se guarda es una dirección para escribirle MÁS TARDE, así que hay que
poder retirar ese permiso para siempre. Aquí no hay nada de lo que darse de baja:
el único correo que sale después del de validación es la respuesta a lo que esa
persona escribió, y ofrecer una baja de eso sería ofrecer darse de baja de la
respuesta que se acaba de pedir. Un solo token, y caduca.

Corolario que hay que saber al leer las funciones: **aquí no hay lista de
supresión**, así que —al revés que en la 0067— el barrido puede llevarse
cualquier fila. Lo que sostiene la promesa no es una fila conservada, es que sin
validar no se lee y sin mensaje no se escribe.

## El enfriamiento va DENTRO de la sentencia que escribe, y aquí es un INSERT

En la 0067 el freno lo daba el `UNIQUE (email)`: una dirección, una fila. Aquí
una persona puede escribirnos legítimamente dos veces, así que no hay unicidad
que aprovechar y el enfriamiento se escribe como lo que es: un
`INSERT ... SELECT ... WHERE NOT EXISTS` sobre la propia tabla. Una sola
sentencia decide y escribe.

**Lo que eso NO garantiza, dicho porque es real**: bajo `READ COMMITTED` dos
transacciones simultáneas no ven la fila no confirmada de la otra, así que dos
peticiones a la vez pueden pasar las dos. Lo que este freno acota es el caso que
importa —mil clics seguidos sobre la dirección de un tercero— y lo deja en un
correo cada quince minutos por dirección. Lo concurrente lo acota el tope global
diario, que corta.

## Lo que NO se guarda: la IP

Igual que en la 0067, y por lo mismo: **la prueba de que la dirección es suya es
la validación**, es decir un acto en ESE buzón, que es más fuerte que una IP que
cualquier proxy reescribe. Guardarla sería meter un identificador de red de
alguien que no es cliente en una tabla que existe para contestarle un correo.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def _policy(cmd: str) -> str:
    """La política del PANEL: atada al rol dueño y tras el interruptor de 0052.

    Copiada de la 0067 en vez de importada, por lo mismo que allí: una migración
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
        'CREATE POLICY contact_message_platform_{suffix} ON public.contact_message '
        'FOR {cmd} TO %I {check}',
        current_user
    );
END
$do$
"""


# --- Las funciones PÚBLICAS: la única puerta de la web -----------------------
#
# Las dos encienden `app.platform` y lo dejan como estaba, igual que las del
# panel. No es simetría: son `SECURITY DEFINER`, corren como el dueño, y con
# `FORCE` el dueño está dentro de la política — sin esa línea el alta revienta y
# la validación miente en silencio. Ver la cabecera, que trae la medida.
#
# Ninguna de las dos puede enumerar. Cada una entra por un valor que quien llama
# ya tiene que conocer —el hash de un token, o una dirección concreta— y devuelve
# una CADENA con el veredicto, nunca filas.
_PUBLICAS = [
    (
        "app_contact_submit(text, text, text, text, integer, integer, text, text)",
        """
CREATE FUNCTION app_contact_submit(
    p_name text,
    p_email text,
    p_message text,
    p_token_hash text,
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
        token_hash, token_expires_at, validation_sent_at, validations_sent
    )
    SELECT p_name, p_email, p_message, nullif(p_source, ''), p_consentimiento,
           p_token_hash, now() + make_interval(hours => p_ttl_horas), now(), 1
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
$$
""",
    ),
    (
        "app_contact_validate(text)",
        """
CREATE FUNCTION app_contact_validate(p_token_hash text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    fila public.contact_message%ROWTYPE;
    veredicto text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO fila FROM public.contact_message WHERE token_hash = p_token_hash;

    IF NOT FOUND THEN
        veredicto := 'invalido';
    -- **Antes que la caducidad, a propósito**, igual que en la 0067. Quien pulsa
    -- dos veces tiene que leer «ya estaba», no «tu enlace no vale»; y eso tiene
    -- que seguir siendo cierto cuando el enlace ya caducó, que es justo cuando
    -- más probable es el segundo clic.
    ELSIF fila.validated_at IS NOT NULL THEN
        veredicto := 'ya_estaba';
    ELSIF fila.token_expires_at < now() THEN
        veredicto := 'caducado';
    ELSE
        UPDATE public.contact_message SET validated_at = now() WHERE id = fila.id;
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
        "app_platform_contact_messages()",
        """
CREATE FUNCTION app_platform_contact_messages()
RETURNS SETOF public.contact_message
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.contact_message;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
    # Contestar. Escribe la respuesta y marca la fila en la MISMA sentencia, y
    # devuelve la dirección a la que hay que escribir — como
    # `app_platform_waitlist_invite` devuelve el correo del invitado. `NULL`
    # significa «esa fila no está en condiciones», y las condiciones están en el
    # `WHERE`: validada y sin contestar.
    #
    # **Una sola respuesta por mensaje, y el `replied_at IS NULL` es lo que lo
    # impone.** Esto no es un hilo: quien escribió no tiene cuenta, así que no
    # hay pantalla donde poner una segunda respuesta en su contexto — llegaría a
    # su buzón como otro correo diciendo «te hemos contestado» sin nada que lo
    # sitúe. La conversación que siga va por correo, y por eso la respuesta lleva
    # `Reply-To`. Un ticket de soporte sí es un hilo y por eso allí se puede
    # contestar varias veces (0054).
    (
        "app_platform_contact_reply(uuid, text, text)",
        """
CREATE FUNCTION app_platform_contact_reply(p_id uuid, p_body text, p_by text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    destino text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    UPDATE public.contact_message
       SET replied_at = now(), replied_by = nullif(p_by, ''), reply_body = p_body
     WHERE id = p_id
       AND validated_at IS NOT NULL
       AND replied_at IS NULL
    RETURNING email INTO destino;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN destino;
END
$$
""",
    ),
    # Borrado a petición. Existe por lo mismo que `app_platform_waitlist_forget`:
    # el barrido aplica plazos, y «quiero que no quede nada de lo que os escribí»
    # es un acto de una persona que no espera a ningún plazo.
    (
        "app_platform_contact_forget(uuid)",
        """
CREATE FUNCTION app_platform_contact_forget(p_id uuid)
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
    DELETE FROM public.contact_message WHERE id = p_id;
    GET DIAGNOSTICS borradas = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN borradas;
END
$$
""",
    ),
    # El barrido de conservación, del worker. Los tres plazos viajan como
    # PARÁMETROS por lo mismo que en la 0067: cocidos aquí dentro, cambiarlos en
    # `aerset_domain/contacto.py` dejaría de cambiar nada y nadie se enteraría.
    #
    # **Aquí sí entran TODAS las filas**, al revés que en la lista de espera: no
    # hay lista de supresión que sostener porque no hay baja que cumplir. Las
    # tres ramas cubren los tres estados y no queda ninguno fuera — un estado sin
    # rama sería una fila inmortal, que es lo contrario de una política.
    (
        "app_platform_contact_purge(integer, integer, integer)",
        """
CREATE FUNCTION app_platform_contact_purge(
    p_sin_validar integer,
    p_sin_contestar integer,
    p_contestados integer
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

    DELETE FROM public.contact_message
     WHERE (validated_at IS NULL
                AND created_at < now() - make_interval(days => p_sin_validar))
        OR (validated_at IS NOT NULL AND replied_at IS NULL
                AND validated_at < now() - make_interval(days => p_sin_contestar))
        OR (replied_at IS NOT NULL
                AND replied_at < now() - make_interval(days => p_contestados));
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
        "contact_message",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # Cómo quiere que le llamemos. No es una identidad comprobada y no se
        # cruza con nada: lo único que hace es que la respuesta no empiece con
        # «Hola,» a secas.
        sa.Column("name", sa.Text(), nullable=False),
        # Normalizada en minúsculas por `aerset_domain.contacto.normalizar`
        # ANTES de llegar aquí — que es la misma función de la lista de espera,
        # para que las dos puertas públicas entiendan lo mismo por «dirección».
        #
        # **Sin `unique`, y no es un olvido**: una persona puede escribirnos dos
        # veces por dos cosas distintas, y la unicidad de la 0067 solo tiene
        # sentido donde la fila ES la dirección. El enfriamiento lo pone la
        # sentencia de `app_contact_submit`.
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        # De qué pantalla salió. Contesta la única pregunta de producto que esta
        # tabla puede contestar: por dónde llega la gente que nos escribe.
        sa.Column("source", sa.Text()),
        # **El texto, no una versión.** Ver la cabecera de
        # `aerset_domain/contacto.py`: una referencia a una constante se rompe
        # el día que la constante cambia, y lo que hay que poder demostrar es a
        # qué dijo que sí esa persona ese día.
        sa.Column("consent_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # --- Validación (caduca) ------------------------------------------------
        sa.Column("token_hash", sa.Text()),
        sa.Column("token_expires_at", sa.DateTime(timezone=True)),
        # Cuándo salió el correo de validación. Es lo que compara el enfriamiento,
        # así que se escribe al insertar y no cuando SES contesta: un fallo de
        # envío no puede abrir la puerta a mil reintentos.
        sa.Column("validation_sent_at", sa.DateTime(timezone=True)),
        # Cuántos han salido para esta fila. Hoy siempre 1 —no hay reenvío, se
        # vuelve a escribir— y se guarda igual porque es la columna que enseñaría
        # desde el panel que alguien está machacando una dirección.
        sa.Column("validations_sent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("validated_at", sa.DateTime(timezone=True)),
        # --- La respuesta -------------------------------------------------------
        sa.Column("replied_at", sa.DateTime(timezone=True)),
        sa.Column("replied_by", sa.Text()),
        # El texto que se le mandó, guardado con la fila. Es la mitad que hace
        # que esto sea una traza y no una bandeja: sin él, dentro de tres meses
        # se sabe QUE se contestó y no QUÉ se contestó.
        sa.Column("reply_body", sa.Text()),
    )
    # El token se busca por hash y por nada más. UNIQUE porque un hash repetido
    # significaría que dos filas responden al mismo enlace, y PARCIAL porque
    # `NULL` es un estado normal de esta columna en cuanto se limpie a mano.
    op.execute(
        "CREATE UNIQUE INDEX ux_contact_message_token ON contact_message (token_hash) "
        "WHERE token_hash IS NOT NULL"
    )
    # Lo que pregunta el enfriamiento en cada envío: «¿cuándo salió el último
    # correo a esta dirección?». Sin este índice esa comprobación recorre la
    # tabla entera en la ruta más caliente del formulario.
    op.create_index(
        "ix_contact_message_direccion", "contact_message", ["email", "validation_sent_at"]
    )
    # Lo que pide el panel: lo validado y sin contestar primero, y dentro de eso
    # lo más antiguo, que es el orden en el que se contesta.
    op.create_index(
        "ix_contact_message_bandeja",
        "contact_message",
        ["validated_at", "replied_at", "created_at"],
    )

    # ------------------------------------------------------------------- RLS ---
    #
    # `ENABLE` + `FORCE`, y sin ninguna política para el rol de la aplicación:
    # con `FORCE` el dueño también queda dentro, y la única política que existe
    # está dirigida `TO` el dueño y tras el interruptor. Resultado: nadie lee
    # esta tabla con una consulta, ni siquiera equivocándose.
    op.execute("ALTER TABLE contact_message ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE contact_message FORCE ROW LEVEL SECURITY")
    for cmd in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        op.execute(_policy(cmd))

    # --------------------------------------------------- permisos del rol app --
    #
    # HACE FALTA EL REVOKE EXPLÍCITO: la 0026 dejó puesto un
    # `ALTER DEFAULT PRIVILEGES … GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES`,
    # así que esta tabla nace con los cuatro concedidos. Sin esta línea, toda la
    # cabecera de arriba sería prosa describiendo algo que no pasa.
    #
    # Se le quita TODO, incluido el SELECT, como a `waitlist_signup` (0067) y a
    # `waitlist_survey` (0073): aquí una lectura sin `WHERE` es la lista entera
    # de quién nos ha escrito y qué nos ha dicho.
    op.execute("REVOKE ALL ON contact_message FROM aerset_app")

    # --------------------------------------------------------- las dos puertas -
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
        # tabla sería la bandeja servida a quien la pida.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")


def downgrade() -> None:
    for signature, _ in reversed(_PLATAFORMA + _PUBLICAS):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    # Las políticas y los índices se van con la tabla.
    op.drop_table("contact_message")
