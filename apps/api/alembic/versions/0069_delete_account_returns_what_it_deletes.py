# SPDX-License-Identifier: AGPL-3.0-or-later
"""`app_delete_account()` devuelve lo que borra, y la ruta cobra de ahí.

Issue #158, y la **séptima** cara de la misma trampa. Las seis anteriores están
en `CLAUDE.md`; esta es la primera que **cobra dinero**.

## El mecanismo

`routes/account.py::delete_account` recogía las suscripciones de Stripe a
cancelar así:

    SELECT ts.tenant_id, ts.stripe_subscription_id
      FROM tenant_settings ts
     WHERE ts.tenant_id IN (SELECT … member/organization … solo un miembro)

La subconsulta es correcta: `member` y `organization` son de Better Auth y no
llevan RLS, así que encuentra **todas** las organizaciones en solitario. Pero la
tabla externa es `tenant_settings`, que lleva `FORCE ROW LEVEL SECURITY` con la
política `tenant_id = app_current_tenant()`, y esto corre en la sesión de la
petición con el contexto puesto en la organización **activa**. Así que la
consulta entera está capada a una fila.

Y justo después, `app_delete_account()` es `SECURITY DEFINER`, corre como el
dueño y **las borra todas**.

**Reproducido en local el 2026-08-12** con dos organizaciones en solitario de un
mismo usuario (`repro-158-a` y `repro-158-b`), el contexto puesto en la primera:

| Consulta | Filas |
|---|---|
| la subconsulta `member`/`organization` sola | **2** (`a` y `b`) |
| la consulta entera, entrando por `tenant_settings` | **1** (`sub_A`) |
| las claves de fichero que se recogen a partir de ella | **1** (`repro-158-a/doc`) |
| `app_delete_account()` a continuación | **2 organizaciones borradas** |

Lo que queda: una suscripción cobrándole a una organización cuyas filas ya no
existen —y sin cuenta con la que entrar a cancelarla—, más sus ficheros
huérfanos en el bucket con datos personales de alguien que pidió que no quedara
nada. La petición devuelve 200.

## La salida elegida: que lo diga la función que borra

Las dos que había sobre la mesa:

- **Que `app_delete_account()` devuelva lo que va a borrar.** *Elegida.* Hay una
  sola fuente de qué se borra, y es la que borra.
- **Una función `app_platform_*` que enumere las organizaciones en solitario**,
  y seguir cancelando antes. Descartada por dos razones, y la segunda no es de
  gusto:
  1. Son **dos fuentes** que hay que mantener de acuerdo, y la de arriba no
     borra nada, así que nada la obliga a estar de acuerdo con la que sí.
  2. **Pueden discrepar de verdad, y hacia el daño simétrico.** Entre la
     enumeración y el borrado, alguien puede aceptar una invitación a una de
     esas organizaciones (lo escribe Better Auth, desde la web, sin pasar por
     aquí). Entonces esa organización deja de estar en solitario y
     `app_delete_account()` **no la borra** — pero su suscripción ya está
     cancelada. Una organización viva con la suscripción muerta es el mismo
     fallo por el otro lado. Con la función devolviendo lo que borra, los dos
     conjuntos son el mismo por construcción: salen de la misma transacción,
     que además ya tiene las filas bloqueadas.

  Y el nombre: no es `app_platform_*` porque esa familia es la puerta del panel
  y del worker para leer ENTRE tenants (0052). Esto lo llama el rol de la
  aplicación sobre su propia cuenta, así que va con `app_use_extension_token()`
  y con la propia `app_delete_account()`, que es la familia de «una entrada, una
  respuesta acotada, `EXECUTE` revocado de `PUBLIC`».

## El orden, que es parte de la decisión y no un detalle

Hoy se cancela en Stripe ANTES de borrar, y la cabecera de `account.py` explica
por qué: al revés, un fallo al cancelar dejaría una suscripción cobrándole a
alguien que ya no existe en el producto. Eso sigue siendo cierto, así que la
inversión ingenua —borrar, leer lo devuelto, cancelar— está descartada: es
exactamente el daño de esta issue provocado a mano.

Lo que se hace es **una sola transacción y el `COMMIT` al final**:

  1. `SELECT * FROM app_delete_account(:u)` — borra y devuelve qué se lleva.
     **Sin confirmar.**
  2. Cancelar en Stripe cada suscripción devuelta.
  3. `COMMIT`.
  4. Borrar los ficheros del bucket.

Con eso, **un fallo en Stripe hace `ROLLBACK` y no se ha borrado nada**, que es
la propiedad que el orden anterior compraba, y encima se gana una que no tenía:
el freno de `sole_owner_with_members` ahora salta ANTES de la primera llamada a
Stripe, así que ya no puede cancelarse la suscripción de una organización que
después no se borra.

Lo que queda abierto, escrito porque es un desenlace real: **si el `COMMIT`
falla después de haber cancelado**, la cuenta sigue viva y sin suscripción. Es
el lado recuperable —la persona vuelve a intentarlo y ya no hay nada que
cancelar, o se resuscribe— y se registra como `delete_account_commit_failed`,
que es su propio suceso justamente porque no se parece a ningún otro.

El precio: la transacción se queda abierta mientras dura la llamada a Stripe. Se
acota con un tiempo máximo en el cliente (ver `account.py`), y las filas
bloqueadas son las de organizaciones de UN miembro que se están borrando, o sea
que no hay nadie más que las pueda estar tocando.

## Y la vista previa mentía por lo mismo

`GET /v1/account/deletion-preview` es lo que se le enseña a alguien ANTES de
preguntarle si está seguro, y contaba los documentos y la suscripción con el
mismo `FROM tenant_settings` capado: con dos organizaciones podía decir «no hay
suscripción» delante de una que se estaba cobrando. Se va a
`app_account_deletion_plan()`, que además arregla un tercer conteo que nadie
había mirado: `spots_conservados` salía de `spots` bajo `spots_lectura`
(`published OR created_by = app_current_user()`), y en esa ruta no se fija
`app.user_id` — así que un spot propio sin publicar no se contaba aunque
sobreviva igual.

Esa función se lleva además el `blocked_by` que la ruta tenía escrito por su
cuenta: la regla del freno estaba en dos SQL distintos, y ahora los dos están en
esta migración, uno al lado del otro.

## Lo que NO cambia

El interruptor se enciende lo justo, como en la 0063: rodea las lecturas que lo
necesitan y los dos `UPDATE spots`, y nada más. El freno, la lectura de
`spot_ratings` y los dos `DELETE` se quedan fuera.
"""

from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


# --- 1. Lo que se va a borrar, para poder contarlo antes ---------------------
#
# La llama el rol de la aplicación con SU propio `user_id`. No enumera nada: hay
# que traer un identificador de usuario concreto y lo que sale son cuatro
# números y un identificador de organización. Misma forma que
# `app_delete_account(text)`, que lleva el mismo argumento desde la 0039.

_PLAN_NEW = """
CREATE FUNCTION app_account_deletion_plan(p_user_id text)
RETURNS TABLE (
    organizaciones int,
    documentos int,
    spots_conservados int,
    con_suscripcion boolean,
    bloqueada_por text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_orgs text[];
    prev text;
BEGIN
    -- Las organizaciones que se irían con la persona: aquellas en las que está
    -- sola. `member` y `organization` son de Better Auth y no llevan RLS.
    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    -- El mismo freno que aplica `app_delete_account()`, escrito aquí para poder
    -- explicarlo con palabras en vez de traducir una excepción. Que las dos
    -- copias vivan en el mismo fichero es lo que impide que se separen.
    SELECT o.id INTO bloqueada_por
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM public.member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    -- A partir de aquí se leen tablas `FORCE`, y esta función corre como el
    -- dueño: sin el interruptor devuelven cero en producción y ningún error.
    -- `spots` entra también, porque `spots_lectura` solo enseña los publicados
    -- y los propios de quien tenga puesto `app.user_id`, que en esta ruta no lo
    -- está.
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT count(*) INTO documentos
      FROM public.documents d WHERE d.tenant_id = ANY(v_orgs);

    SELECT count(*) INTO spots_conservados
      FROM public.spots s WHERE s.created_by = p_user_id;

    SELECT EXISTS (
        SELECT 1 FROM public.tenant_settings ts
         WHERE ts.tenant_id = ANY(v_orgs)
           AND ts.stripe_subscription_id IS NOT NULL
    ) INTO con_suscripcion;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    organizaciones := coalesce(array_length(v_orgs, 1), 0);
    RETURN NEXT;
END
$$
"""

_PLAN_DROP = "DROP FUNCTION IF EXISTS app_account_deletion_plan(text)"


# --- 2. El borrado, diciendo qué se lleva ------------------------------------
#
# El cuerpo es el de la 0063 con dos cambios: se anotan las suscripciones y las
# claves de fichero ANTES de borrar (con el interruptor, porque `tenant_settings`
# y `documents` llevan `FORCE`), y se devuelven. Los comentarios de la 0039 y de
# la 0063 se conservan porque explican decisiones que siguen vigentes.
#
# Cambia el tipo de retorno, así que hay `DROP` + `CREATE` y no `CREATE OR
# REPLACE`. Y con el `DROP` se van los permisos, que por eso se vuelven a poner.

_DELETE_ACCOUNT_NEW = """
CREATE FUNCTION app_delete_account(p_user_id text)
RETURNS TABLE (
    orgs_borradas int,
    spots_recalculados int,
    suscripciones text[],
    claves_de_fichero text[]
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_bloqueada text;
    v_orgs text[];
    v_spots uuid[];
    v_subs text[];
    v_claves text[];
    prev text;
BEGIN
    -- El freno, antes de tocar nada. Organizaciones donde esta persona
    -- es propietaria, hay más miembros y no hay otro propietario.
    -- `member` y `organization` son de Better Auth y no llevan RLS.
    SELECT o.id INTO v_bloqueada
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM public.member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    IF v_bloqueada IS NOT NULL THEN
        RAISE EXCEPTION 'sole_owner_with_members'
            USING DETAIL = v_bloqueada;
    END IF;

    -- Las organizaciones que se van con la persona: aquellas en las que
    -- está sola. Donde hay más gente, solo se marcha ella (su fila de
    -- `member` cae por CASCADE al borrar el usuario).
    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    -- Qué spots ha votado. Se anota AHORA porque el borrado del usuario
    -- se lleva sus votos por CASCADE, y después ya no habría forma de
    -- saber a cuáles hay que recalcularles la media.
    --
    -- Esta lectura NO necesita el interruptor: `spot_ratings_lectura` es
    -- `USING (true)`. Si esa política se aprieta algún día, esto vuelve a salir
    -- vacío en silencio — y `spot_ratings` no tiene política de plataforma que
    -- encender, así que haría falta escribirla.
    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM public.spot_ratings WHERE user_id = p_user_id;

    -- Lo que hay que cancelar y lo que hay que borrar del bucket, anotado
    -- mientras las filas existen y por la MISMA función que las borra (#158).
    -- Las dos tablas llevan `FORCE`, así que sin el interruptor esto devuelve
    -- cero filas y ningún error donde el dueño es un rol ordinario. Cuando lo
    -- preguntaba la ruta —bajo la sesión de la petición, con el contexto puesto
    -- en una sola organización— devolvía la activa y ninguna más.
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT coalesce(array_agg(ts.stripe_subscription_id::text), '{}') INTO v_subs
    FROM public.tenant_settings ts
    WHERE ts.tenant_id = ANY(v_orgs)
      AND ts.stripe_subscription_id IS NOT NULL;

    SELECT coalesce(array_agg(d.storage_key::text), '{}') INTO v_claves
    FROM public.documents d
    WHERE d.tenant_id = ANY(v_orgs);

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    DELETE FROM public.organization WHERE id = ANY(v_orgs);
    DELETE FROM public."user" WHERE id = p_user_id;

    -- A partir de aquí se tocan spots DE OTRAS PERSONAS, que es el punto de esta
    -- función: `spots_edicion` pide `created_by = app_current_user()` y ninguno
    -- de estos lo cumple. `spots_platform_update` sí, con el interruptor puesto.
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    -- Y ahora sí: recalcular, no restar. Una media que se ajusta a mano
    -- deriva, y la deriva en un número por el que la gente elige a dónde
    -- conducir no la nota nadie hasta que está muy mal.
    UPDATE public.spots s SET
        rating_avg = sub.avg,
        rating_count = sub.count
    FROM (
        SELECT spot_id, AVG(rating)::numeric(3,2) AS avg, COUNT(*) AS count
        FROM public.spot_ratings WHERE spot_id = ANY(v_spots)
        GROUP BY spot_id
    ) sub
    WHERE s.id = sub.spot_id;

    -- Los que se quedaron sin ningún voto no aparecen en el GROUP BY de
    -- arriba, así que se ponen a cero aparte. Sin esto, un spot cuyo
    -- único voto era el de quien se va conservaría su media para
    -- siempre — el caso más probable de todos en una comunidad joven.
    UPDATE public.spots SET rating_avg = NULL, rating_count = 0
    WHERE id = ANY(v_spots)
      AND NOT EXISTS (SELECT 1 FROM public.spot_ratings r WHERE r.spot_id = spots.id);

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
    spots_recalculados := coalesce(array_length(v_spots, 1), 0);
    suscripciones := v_subs;
    claves_de_fichero := v_claves;
    RETURN NEXT;
END
$$
"""

#: El cuerpo tal y como lo dejó la 0063, para el `downgrade`.
_DELETE_ACCOUNT_OLD = """
CREATE FUNCTION app_delete_account(p_user_id text)
RETURNS TABLE (orgs_borradas int, spots_recalculados int)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_bloqueada text;
    v_orgs text[];
    v_spots uuid[];
    prev text;
BEGIN
    SELECT o.id INTO v_bloqueada
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM public.member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    IF v_bloqueada IS NOT NULL THEN
        RAISE EXCEPTION 'sole_owner_with_members'
            USING DETAIL = v_bloqueada;
    END IF;

    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM public.spot_ratings WHERE user_id = p_user_id;

    DELETE FROM public.organization WHERE id = ANY(v_orgs);
    DELETE FROM public."user" WHERE id = p_user_id;

    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    UPDATE public.spots s SET
        rating_avg = sub.avg,
        rating_count = sub.count
    FROM (
        SELECT spot_id, AVG(rating)::numeric(3,2) AS avg, COUNT(*) AS count
        FROM public.spot_ratings WHERE spot_id = ANY(v_spots)
        GROUP BY spot_id
    ) sub
    WHERE s.id = sub.spot_id;

    UPDATE public.spots SET rating_avg = NULL, rating_count = 0
    WHERE id = ANY(v_spots)
      AND NOT EXISTS (SELECT 1 FROM public.spot_ratings r WHERE r.spot_id = spots.id);

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
    spots_recalculados := coalesce(array_length(v_spots, 1), 0);
    RETURN NEXT;
END
$$
"""

_DELETE_ACCOUNT_DROP = "DROP FUNCTION IF EXISTS app_delete_account(text)"


def _permisos(firma: str) -> tuple[str, str]:
    """`EXECUTE` fuera de `PUBLIC` y dentro para el rol de la aplicación.

    Un `DROP` se lleva la ACL por delante, así que esto no es ceremonia: sin
    volver a ponerlo, la función recreada vuelve al valor por defecto de
    PostgreSQL, que es `EXECUTE` concedido a `PUBLIC` — lo mismo que la 0063 le
    encontró a `app_tenant_by_domain`.
    """
    return (
        f"REVOKE ALL ON FUNCTION {firma} FROM PUBLIC",
        f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
        GRANT EXECUTE ON FUNCTION {firma} TO aerset_app;
    END IF;
END
$$
""",
    )


def upgrade() -> None:
    # asyncpg prepara cada sentencia y una preparada lleva un solo comando, así
    # que van de una en una y no como un script.
    op.execute(_PLAN_NEW)
    for sentencia in _permisos("app_account_deletion_plan(text)"):
        op.execute(sentencia)

    op.execute(_DELETE_ACCOUNT_DROP)
    op.execute(_DELETE_ACCOUNT_NEW)
    for sentencia in _permisos("app_delete_account(text)"):
        op.execute(sentencia)


def downgrade() -> None:
    op.execute(_DELETE_ACCOUNT_DROP)
    op.execute(_DELETE_ACCOUNT_OLD)
    for sentencia in _permisos("app_delete_account(text)"):
        op.execute(sentencia)
    op.execute(_PLAN_DROP)
