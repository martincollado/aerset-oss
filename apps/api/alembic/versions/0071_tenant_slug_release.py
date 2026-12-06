# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cambiar de slug sin regalarle la dirección vieja a nadie.

Issue #101. Hasta hoy el slug salía del nombre de la cuenta de Google y no se
podía tocar: quien trabaja bajo nombre comercial enseñaba su nombre personal en
`<slug>.lowlevel.studio`, que desde la #157 es **la** dirección que se entrega.
Ver ADR-035, y la enmienda de la ADR-011.

## Esto no es un campo editable: es soltar un hostname público

`CLAUDE.md` lo dice desde el principio —«un slug es un hostname público»— y de
ahí salen las tres decisiones que están escritas en SQL aquí abajo. Ninguna es
sobre el formulario; las tres son sobre qué pasa con el nombre que se suelta.

**1. El nombre que se suelta NO vuelve al montón, nunca.** Si `viejo` quedara
libre, el siguiente que se registre puede cogerlo y quedarse con el tráfico de
una propuesta, un correo o una tarjeta que ya circulan — con nuestro dominio
delante dándole credibilidad. Eso tiene nombre y es lo contrario de lo que
`reserved-slugs.ts` existe para impedir. Así que cada nombre soltado deja una
fila aquí **para siempre**, con el `slug` de clave primaria.

Y una trampa que se llevó la primera versión de esta migración, dicha aquí
porque el SQL no la enseña: **esa clave primaria NO impide coger un nombre
soltado.** La fila que se escribe al renombrar lleva el nombre que se suelta, no
el que se pide, así que el índice nunca ve `p_nuevo`. Hace falta preguntarlo, y
preguntarlo dos veces por la carrera — está comentado en la función. Salió
ejecutándola: leída, la primera versión parecía correcta.

**2. Y como no se reutiliza, redirigir sale gratis.** `app_tenant_by_released_slug`
lo resuelve al TENANT, no al nombre nuevo, así que la respuesta es siempre la
dirección de HOY: **no hay cadenas de redirección** por muchas veces que alguien
cambie. Un enlace impreso hace tres años sigue llegando a la primera.

**3. La única que se puede reclamar es la tuya.** `app_rename_tenant_slug` borra
la fila si el nombre que se pide lo soltó ese mismo tenant, así que volver atrás
tras una equivocación es un clic y no un trámite con soporte — y no gasta saldo,
por lo que dice el apartado del freno. Para cualquier otro, esa misma fila es lo
que lo para.

## Por qué el veredicto no dice de QUIÉN es

`ocupado` cubre las dos formas de estar cogido —lo tiene un tenant vivo, o lo
soltó otro— y no distingue, exactamente como el 409 del dominio propio de la
#156: que `agl` sea de alguien es información de un tercero, y una respuesta que
lo cuente convierte el formulario en un oráculo con el que enumerar quién está
dentro de la plataforma. Se contesta «ese nombre no está disponible» y se manda
a Soporte, que es donde hay una persona.

Y por lo mismo **no hay ninguna función CONCEDIDA a `aerset_app` que conteste
«¿está libre?»**. El intento ya lo contesta, y una consulta previa no es atómica
—dos pestañas la atraviesan, la lección de la #156—, así que hay que traducir el
choque de todas formas; adelantarla desde la API solo añadiría el oráculo.
`app_tenant_by_released_slug()` sí lo contesta y por eso es la única concedida:
la necesita la página pública para redirigir, y lo que devuelve —a qué tenant
llevaba ese nombre— es información que esa página va a enseñar de todas formas.

## El freno vive DENTRO de la sentencia que escribe

Sin tope esto es un generador de subdominios: coger `dji`, cambiarse, coger
`parrot`, cambiarse — cada vuelta quema un nombre del espacio de la plataforma de
forma irreversible, que es un coste que no paga quien lo provoca.

**Y lo que cuenta son las filas VIVAS de este tenant dentro de la ventana, o sea
nombres quemados y no escrituras.** De ahí sale una propiedad que no está escrita
en ningún `if`: reclamar una dirección propia retira su fila y añade la de la que
se suelta, así que el saldo no se mueve — ir y volver entre dos nombres que ya
son suyos es gratis, y debe serlo, porque no reserva nada nuevo. Lo que se acota
es exactamente lo que cuesta a los demás. El número
(`CHANGES_PER_WINDOW` en `apps/web/src/lib/slug.ts`) viaja como PARÁMETRO por lo
mismo que el enfriamiento de la 0067: cocido aquí dejaría de mandar la constante
del código el día que se aplicara la migración, en silencio.

El `SELECT … FOR UPDATE` de la organización es lo que hace exacta la cuenta: dos
pestañas del mismo estudio se ponen en fila en vez de pasar las dos con la misma
foto. Es el mismo motivo por el que el enfriamiento de la lista de espera está
dentro del `UPDATE` y no en un `if` de Python.

## Quién lee esta tabla, enumerado aquí porque es la regla

| Camino | Cómo entra |
|---|---|
| Página pública: `<viejo>.lowlevel.studio` y `/p/<viejo>` | `app_tenant_by_released_slug()` |
| Estudio: cambiar de dirección | rol dueño, `app_rename_tenant_slug()` |
| Estudio: «tus direcciones anteriores» | rol dueño, `app_tenant_slug_releases()` |

Ninguno más, y **el rol de la aplicación no tiene ni `SELECT`** — igual que en la
0067 y por el mismo motivo: una lectura sin `WHERE` sobre esta tabla es la lista
de los nombres que están libres-pero-no, o sea justo lo que querría quien busca
uno que otro haya soltado. Las tres funciones entran por un valor que quien llama
ya tiene que conocer y ninguna enumera.

Las tres encienden `app.platform`: son `SECURITY DEFINER`, corren como el dueño,
y `FORCE` ata al dueño. Sin esa línea devolverían cero filas y ningún error, que
es la mordedura que `CLAUDE.md` lleva contada seis veces (issue #154, migración
0063).

## Lo que se va con la cuenta, y por qué está bien

`ON DELETE CASCADE`. Al borrar la cuenta desaparece la organización, así que su
slug ACTUAL vuelve al montón de todas formas; dejar las direcciones viejas
reservadas para siempre protegería enlaces que ya no llevan a ninguna parte —el
portafolio contesta 404 desde el mismo segundo— y le quitaría nombres a gente
que sí los va a usar. La reserva existe para que un enlace publicado siga
funcionando, y aquí ya no hay nada al otro lado.

## Lo que esta migración NO hace: rellenar los slugs vivos

La tabla guarda **solo lo soltado**. Que dos organizaciones vivas no compartan
nombre ya lo impide `organization_slug_key` desde la 0001, y duplicar esa
frontera aquí obligaría a que TODO camino que escribe `organization.slug`
—`seed.py`, los `fixtures` de los tests, Better Auth— insertara además una fila,
o quedaría a medias. Con las dos mitades separadas, cada reclamación choca contra
el índice que le corresponde y las dos se traducen al mismo veredicto.

La otra mitad de esa frontera vive en `apps/web/src/lib/auth.ts`: `uniqueSlug()`
consulta esta tabla al dar de alta, y los ganchos `beforeCreateOrganization` /
`beforeUpdateOrganization` cierran las rutas del propio plugin de Better Auth
—`/api/auth/organization/create` y `/update`—, que hasta hoy escribían un slug
**sin pasar por `RESERVED_SLUGS`**: con una sesión cualquiera se podía pedir
`admin`, que es el hostname del panel de plataforma.
"""

import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def _policy(cmd: str) -> str:
    """La política del rol DUEÑO, tras el interruptor de la 0052.

    Copiada de la 0067 en vez de importada, por lo mismo que allí: una migración
    no importa de otra — la anterior puede reescribirse o retirarse y esta
    seguiría teniendo que aplicarse igual sobre una base que ya la ejecutó.

    **No hay política de `UPDATE`, y es la decisión.** Una fila de esta tabla es
    un hecho —«este nombre se soltó este día»—, no un estado: se escribe al
    soltar y solo desaparece cuando su dueño lo reclama o cuando se borra la
    cuenta. Sin política, un `UPDATE` no encuentra ninguna fila que tocar.
    """
    suffix = cmd.lower()
    check = "WITH CHECK" if cmd == "INSERT" else "USING"
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY tenant_slug_release_platform_{suffix} ON public.tenant_slug_release '
        'FOR {cmd} TO %I {check} (public.app_platform_read())',
        current_user
    );
END
$do$
"""


#: La puerta PÚBLICA: la resuelve la API sin sesión y sin contexto de tenant.
#:
#: Misma forma que `app_tenant_by_domain()` (0001, corregida en la 0063) y por el
#: mismo motivo: la consulta que resuelve quién es el tenant corre ANTES de que
#: exista el contexto, así que no puede filtrar por él. Un dato entra, un
#: identificador sale.
_PUBLICA = (
    "app_tenant_by_released_slug(text)",
    """
CREATE FUNCTION app_tenant_by_released_slug(p_slug text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    v_tenant text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    SELECT tenant_id INTO v_tenant FROM public.tenant_slug_release WHERE slug = p_slug;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN v_tenant;
END
$$
""",
)

#: Las del ESTUDIO. Las llama el proceso de Node, que es el dueño del dato: el
#: slug es de Better Auth (`organization`), no de la API de Python. No se le
#: conceden a `aerset_app` — que la API pudiera renombrar organizaciones sería
#: exactamente la exención de `tenant_id` que este repositorio prohíbe.
_ESTUDIO = [
    (
        "app_rename_tenant_slug(text, text, integer, integer)",
        """
CREATE FUNCTION app_rename_tenant_slug(
    p_tenant text,
    p_nuevo text,
    p_max_cambios integer,
    p_ventana_dias integer
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    v_actual text;
    v_gastados integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    -- `FOR UPDATE` y no una lectura a secas: es lo que pone en fila a dos
    -- pestañas del mismo estudio. Sin él las dos leen el mismo recuento, las
    -- dos lo dan por bueno y el tope se salta solo — el fallo de las plazas de
    -- `membership.ts` un piso más abajo, donde sí se puede cerrar del todo.
    SELECT slug INTO v_actual FROM public.organization WHERE id = p_tenant FOR UPDATE;
    IF NOT FOUND THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN 'desconocido';
    END IF;

    -- Pedir el que ya se tiene no es un cambio: ni gasta cuota, ni suelta
    -- nada, ni deja una fila que redirigiría un nombre a sí mismo.
    IF v_actual = p_nuevo THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN 'sin_cambios';
    END IF;

    SELECT count(*) INTO v_gastados
      FROM public.tenant_slug_release
     WHERE tenant_id = p_tenant
       AND released_at > now() - make_interval(days => p_ventana_dias);

    IF v_gastados >= p_max_cambios THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN 'limite';
    END IF;

    -- Reclamar lo propio: si este nombre lo soltó ESTE tenant, la reserva era
    -- suya y se retira. Para cualquier otro esta línea no borra nada y la
    -- comprobación de debajo lo para.
    DELETE FROM public.tenant_slug_release WHERE slug = p_nuevo AND tenant_id = p_tenant;

    -- **Y ESTA es la mitad que no la pone ningún índice.** La fila que se
    -- inserta abajo lleva el nombre que se SUELTA, no el que se pide, así que
    -- la clave primaria de esta tabla no dice nada sobre `p_nuevo`: sin estas
    -- dos líneas, un nombre soltado por otro se podía coger con un `ok`
    -- perfectamente limpio. Encontrado ejecutándolo, no leyéndolo.
    IF EXISTS (SELECT 1 FROM public.tenant_slug_release WHERE slug = p_nuevo) THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN 'ocupado';
    END IF;

    INSERT INTO public.tenant_slug_release (slug, tenant_id) VALUES (v_actual, p_tenant);
    UPDATE public.organization SET slug = p_nuevo WHERE id = p_tenant;

    -- La MISMA pregunta otra vez, y no es paranoia: la de arriba es una
    -- comprobación previa, y una comprobación previa no es atómica (issue
    -- #156). El hueco es real y tiene una forma concreta — otro estudio
    -- soltando ESTE nombre ahora mismo: su fila todavía no existía arriba, y el
    -- `UPDATE` de la línea anterior se queda esperando en
    -- `organization_slug_key` justo hasta que ese otro confirma. Al ser una
    -- sentencia nueva se lee con una foto nueva, así que aquí su fila YA está.
    -- El `RAISE` deshace el INSERT y el UPDATE de este bloque, que es lo que
    -- hace que la salida sea un veredicto y no medio cambio.
    IF EXISTS (SELECT 1 FROM public.tenant_slug_release WHERE slug = p_nuevo) THEN
        RAISE EXCEPTION USING ERRCODE = 'unique_violation';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN 'ok';

EXCEPTION
    -- Las DOS mitades del espacio de nombres acaban aquí: `organization_slug_key`
    -- si lo tiene un estudio vivo, y la carrera de arriba si otro lo acaba de
    -- soltar. Se traducen al MISMO veredicto a propósito — ver la cabecera.
    WHEN unique_violation THEN
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN 'ocupado';
END
$$
""",
    ),
    (
        "app_tenant_slug_releases(text)",
        """
CREATE FUNCTION app_tenant_slug_releases(p_tenant text)
RETURNS TABLE (slug text, released_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT r.slug, r.released_at
          FROM public.tenant_slug_release r
         WHERE r.tenant_id = p_tenant
         ORDER BY r.released_at DESC;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
""",
    ),
]


def upgrade() -> None:
    op.create_table(
        "tenant_slug_release",
        # El slug ES la clave. No hay `id` que sobre: lo que esta tabla afirma es
        # que este nombre está pillado, y una segunda fila con el mismo nombre no
        # significaría nada distinto.
        sa.Column("slug", sa.Text(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "released_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    # Las dos consultas por tenant que existen —el recuento del freno y la lista
    # del estudio— van por aquí. Sin él son un recorrido de la tabla entera para
    # contestar por una organización.
    op.create_index(
        "ix_tenant_slug_release_tenant",
        "tenant_slug_release",
        ["tenant_id", "released_at"],
    )

    # ------------------------------------------------------------------- RLS ---
    #
    # `tenant_id` en este repositorio significa frontera de RLS, sin excepciones
    # (`NO_RLS_WITH_REASON` lleva vacía desde la 0060). `FORCE` porque el dueño
    # es quien conecta desde el worker, el back office y el proceso de Node, y
    # ninguno de los tres tiene nada que leer aquí por su cuenta.
    op.execute("ALTER TABLE tenant_slug_release ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_slug_release FORCE ROW LEVEL SECURITY")
    for cmd in ("SELECT", "INSERT", "DELETE"):
        op.execute(_policy(cmd))

    # La 0026 dejó un `ALTER DEFAULT PRIVILEGES … GRANT SELECT, INSERT, UPDATE,
    # DELETE ON TABLES`, así que esta tabla nace con los cuatro concedidos al rol
    # de la aplicación. Sin esta línea, la cabecera sería prosa describiendo algo
    # que no pasa.
    op.execute("REVOKE ALL ON tenant_slug_release FROM aerset_app")

    signature, body = _PUBLICA
    op.execute(body)
    # PostgreSQL concede EXECUTE a PUBLIC por defecto (medido en la 0063: el
    # `proacl` de `app_tenant_by_domain` era NULL mientras la ADR-006 la citaba
    # como el modelo de «EXECUTE revocado»).
    op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO aerset_app")

    for signature, body in _ESTUDIO:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")


def downgrade() -> None:
    for signature, _ in reversed(_ESTUDIO):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute(f"DROP FUNCTION IF EXISTS {_PUBLICA[0]}")
    # Las políticas y el índice se van con la tabla.
    op.drop_table("tenant_slug_release")
