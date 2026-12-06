# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tres funciones `SECURITY DEFINER` que leían una tabla `FORCE` sin encender nada.

La quinta vez que muerde la misma trampa (0021, 0048, 0049, 0051, 0052) y la
primera en la que se ha ido a BUSCAR en vez de tropezar: la 0052 arregló los
caminos del panel y del worker uno a uno, y nadie recorrió después las funciones
que ya existían. Estas tres son el resto.

## El mecanismo, otra vez

`SECURITY DEFINER` ejecuta como el DUEÑO de la función. `FORCE ROW LEVEL
SECURITY` ata **también al dueño**. Así que una función que lee una tabla `FORCE`
sin fijar contexto ni encender `app_platform_read()` devuelve **cero filas y
ningún error** allí donde el dueño es un rol ordinario, que es stg y pro.

**En local no se ve, y por eso llevaban meses así.** La imagen de Postgres crea
`aerset` como superusuario, y un superusuario ignora la RLS entera. Medido el
2026-08-11 sobre la base local, comparando cada función consigo misma: una copia
idéntica cuyo `OWNER` es un rol `NOSUPERUSER NOBYPASSRLS` —la forma de
producción— contesta lo contrario que la de verdad.

| Función | Tabla `FORCE` | Local (dueño superusuario) | Forma de producción |
|---|---|---|---|
| `app_tenant_by_domain()` | `tenant_settings` | el tenant | **NULO** |
| `app_attribution_for_customer()` | `tenant_settings` | 1 fila | **0 filas** |
| `app_delete_account()` | `spots` | media a NULL, 0 votos | **5,00 y 1 voto, con 0 votos vivos** |

## Qué se rompía, y las tres eran silenciosas

1. **`app_tenant_by_domain()` (0001) — el portafolio en dominio propio da 404.**
   `routes/portfolio.py::_resolve_tenant` resuelve por ahí, así que
   `WHERE o.id = app_tenant_by_domain(:domain)` no devuelve filas y la página del
   tenant no existe. Inerte hoy solo porque en producción hay **0 dominios
   propios** (medido: 2 tenants, ninguno con `custom_domain`); deja de serlo el
   día que alguien contrate la función, que es de pago. La validación de la #102
   —el dominio propio con `agl.studio`— habría fallado por esto, y se habría
   buscado en el DNS o en la HTTPRoute.

2. **`app_attribution_for_customer()` (0048) — no se devenga ni una comisión.**
   Esta es la más cruel: la 0048 existe EXACTAMENTE para evitar ese fallo. Su
   cabecera lo escribe («no se devenga ni una comisión, nunca, y nada lo dice»),
   y lo resolvió para `partner_attributions` —que lleva RLS sin `FORCE`, así que
   el dueño queda exento— dejándolo intacto un `JOIN` más allá: la consulta
   ENTRA por `tenant_settings`, que sí lleva `FORCE`. La función devuelve cero,
   el webhook contesta 200 y el colaborador reclama tres meses después.

3. **`app_delete_account()` (0039) — las medias siguen mintiendo.** El punto 2 de
   su propia cabecera: «Borrar una cuenta deja spots DE OTRAS PERSONAS enseñando
   una media calculada sobre votos que ya no existen». Los dos `UPDATE spots` que
   lo arreglan casan con cero filas bajo `spots_edicion`
   (`created_by = app_current_user()`), porque los spots que hay que recalcular
   son justo los que la persona NO creó. Y no falla callado del todo: **devuelve
   `spots_recalculados = 1` sin haber recalculado nada**, que es peor que un cero.

## La salida elegida: encender el interruptor, no abrir una política

Las dos que había sobre la mesa:

- **Encender `app_platform_read()` dentro de la función y restaurarlo**, como
  `app_apply_subscription()` (0021) hace con `app.tenant_id` y como hacen las
  quince funciones de la 0052. **Elegida.**
- **Una política `TO <dueño>` acotada a esta lectura.** Descartada, por tres
  razones en orden de peso:
  1. **«Acotada a esta lectura» no se puede escribir con una política.** La RLS
     es por FILA, no por columna: la única política posible para el dominio sería
     `USING (custom_domain IS NOT NULL AND public_enabled)`, y eso deja a la
     vista la fila ENTERA —`plan`, `stripe_customer_id`,
     `stripe_subscription_id`, `current_period_end`— de todo tenant con dominio
     publicado. La función sí acota: devuelve un `text`.
  2. **Un permiso de política es AMBIENTE y PERMANENTE; el interruptor está
     acotado a un cuerpo escrito en una migración.** La política vale para
     cualquier consulta del rol dueño, en cualquier momento, incluidas las que
     nadie ha escrito todavía. Rompería además la propiedad que la 0052 puso a
     propósito y que fija `test_the_direct_query_still_returns_zero`: una
     consulta nueva que se salte la puerta ve cero, y esa incomodidad es lo que
     obliga a enumerar el camino aquí.
  3. **Falla mejor cuando alguien se equivoca después.** Con el interruptor, la
     función nueva que se olvide de encenderlo devuelve cero: 404, cola vacía,
     fallo cerrado y del lado seguro. Con la política, la consulta nueva que
     nadie revisó empieza a ver filas de todos los tenants sin que nada lo diga
     — que es la forma exacta del fallo que este repositorio ya se comió una vez.

## Tres cosas más que van de paso, y ninguna es cosmética

- **`app_tenant_by_domain` tenía `EXECUTE` para `PUBLIC`.** Medido: su `proacl`
  era NULL, o sea el valor por defecto de PostgreSQL. El ADR-006 la cita como el
  modelo de «una función `SECURITY DEFINER`, un dato dentro, una fila fuera,
  `EXECUTE` revocado de `PUBLIC`» y esa última mitad nunca se cumplió. Se revoca
  y se concede a `aerset_app` explícitamente.
- **`search_path`.** `app_delete_account` no fijaba ninguno y
  `app_attribution_for_customer` fijaba `public`. Una `SECURITY DEFINER` sin
  `search_path` vacío se puede engañar poniéndole delante una tabla en `pg_temp`,
  que es la puerta que la 0021 cerró en su día. Las tres quedan con
  `SET search_path = ''` y todo cualificado.
- **El interruptor se enciende lo justo.** En `app_delete_account` solo envuelve
  los dos `UPDATE`, no la función entera: el freno y la lectura de
  `spot_ratings` no lo necesitan (`spot_ratings_lectura` es `USING (true)`), y
  encender de más en un borrado es exactamente lo que no se quiere revisar
  dentro de seis meses.

## Lo que NO cierra esta migración

`spot_ratings` es `FORCE` y su lectura aquí depende de que
`spot_ratings_lectura` siga siendo `USING (true)`. No tiene política de
plataforma, así que el interruptor no la cubriría: si algún día se aprieta esa
política, `v_spots` sale vacío y volvemos a medias rancias sin un solo error.
Queda escrito aquí y fijado en `test_definer_under_force.py`, que recorre el
catálogo entero y no esta lista de tres.
"""

from alembic import op

revision = "0063"
# La 0062 la escribe otro agente de esta misma oleada y puede que todavía no
# exista en el árbol; la cadena apunta ahí igualmente.
down_revision = "0062"
branch_labels = None
depends_on = None


# --- 1. El dominio propio ----------------------------------------------------

_DOMAIN_NEW = """
CREATE OR REPLACE FUNCTION app_tenant_by_domain(p_domain text) RETURNS text
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    found text;
BEGIN
    -- Local a la transacción, así que no puede quedarse encendido en una
    -- conexión del pool; y se restaura para que la siguiente consulta de la
    -- misma transacción no vea de más por haber pasado por aquí.
    PERFORM set_config('app.platform', 'on', true);

    SELECT s.tenant_id INTO found
      FROM public.tenant_settings s
     WHERE s.custom_domain = lower(p_domain)
       AND s.public_enabled;

    -- '' se lee como apagado: `app_platform_read()` compara con 'on'.
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN found;
END
$$
"""

_DOMAIN_OLD = """
CREATE OR REPLACE FUNCTION app_tenant_by_domain(p_domain text) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER AS $$
    SELECT tenant_id FROM tenant_settings
    WHERE custom_domain = lower(p_domain) AND public_enabled
$$
"""


# --- 2. La atribución del colaborador ----------------------------------------

_ATTRIBUTION_NEW = """
CREATE OR REPLACE FUNCTION app_attribution_for_customer(p_customer text)
RETURNS TABLE (
    attribution_id uuid,
    agreement_id uuid,
    rate numeric,
    already_accrued integer
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    RETURN QUERY
        SELECT t.id,
               a.id,
               a.rate,
               (SELECT count(*)::integer FROM public.partner_settlements s
                 WHERE s.attribution_id = t.id AND s.status <> 'reversed')
          FROM public.tenant_settings ts
          JOIN public.partner_attributions t ON t.tenant_id = ts.tenant_id
          JOIN public.partner_agreements a ON a.id = t.agreement_id
         WHERE ts.stripe_customer_id = p_customer
           -- Solo `outbound`: una factura NUESTRA a un cliente solo puede
           -- generar comisión hacia quien nos trajo a ese cliente.
           AND a.direction = 'outbound'
           -- Y solo si el acuerdo está vivo. Uno pausado deja de devengar
           -- desde ya, que es para lo que sirve pausarlo.
           AND a.status = 'active'
         LIMIT 1;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_ATTRIBUTION_OLD = """
CREATE OR REPLACE FUNCTION app_attribution_for_customer(p_customer text)
RETURNS TABLE (
    attribution_id uuid,
    agreement_id uuid,
    rate numeric,
    already_accrued integer
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT t.id,
           a.id,
           a.rate,
           (SELECT count(*)::integer FROM partner_settlements s
             WHERE s.attribution_id = t.id AND s.status <> 'reversed')
      FROM tenant_settings ts
      JOIN partner_attributions t ON t.tenant_id = ts.tenant_id
      JOIN partner_agreements a ON a.id = t.agreement_id
     WHERE ts.stripe_customer_id = p_customer
       AND a.direction = 'outbound'
       AND a.status = 'active'
     LIMIT 1
$$
"""


# --- 3. El borrado de cuenta -------------------------------------------------
#
# El cuerpo es el de la 0039 con tres cambios: `SET search_path = ''` con todo
# cualificado, el interruptor alrededor de los dos `UPDATE spots`, y nada más.
# Los comentarios de la 0039 se conservan porque explican decisiones que siguen
# vigentes.

_DELETE_ACCOUNT_NEW = """
CREATE OR REPLACE FUNCTION app_delete_account(p_user_id text)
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
    RETURN NEXT;
END
$$
"""

_DELETE_ACCOUNT_OLD = """
CREATE OR REPLACE FUNCTION app_delete_account(p_user_id text)
RETURNS TABLE (orgs_borradas int, spots_recalculados int)
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    v_bloqueada text;
    v_orgs text[];
    v_spots uuid[];
BEGIN
    SELECT o.id INTO v_bloqueada
    FROM member m
    JOIN organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    IF v_bloqueada IS NOT NULL THEN
        RAISE EXCEPTION 'sole_owner_with_members'
            USING DETAIL = v_bloqueada;
    END IF;

    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM member m
    JOIN organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM member x WHERE x."organizationId" = o.id) = 1;

    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM spot_ratings WHERE user_id = p_user_id;

    DELETE FROM organization WHERE id = ANY(v_orgs);
    DELETE FROM "user" WHERE id = p_user_id;

    UPDATE spots s SET
        rating_avg = sub.avg,
        rating_count = sub.count
    FROM (
        SELECT spot_id, AVG(rating)::numeric(3,2) AS avg, COUNT(*) AS count
        FROM spot_ratings WHERE spot_id = ANY(v_spots)
        GROUP BY spot_id
    ) sub
    WHERE s.id = sub.spot_id;

    UPDATE spots SET rating_avg = NULL, rating_count = 0
    WHERE id = ANY(v_spots)
      AND NOT EXISTS (SELECT 1 FROM spot_ratings r WHERE r.spot_id = spots.id);

    orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
    spots_recalculados := coalesce(array_length(v_spots, 1), 0);
    RETURN NEXT;
END
$$
"""


#: `CREATE OR REPLACE` conserva dueño y permisos, así que estos dos van aparte y
#: solo por `app_tenant_by_domain`, que salió de la 0001 con el `EXECUTE` por
#: defecto de PostgreSQL: concedido a `PUBLIC`.
_REVOKE_DOMAIN = "REVOKE ALL ON FUNCTION app_tenant_by_domain(text) FROM PUBLIC"
_GRANT_DOMAIN = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
        GRANT EXECUTE ON FUNCTION app_tenant_by_domain(text) TO aerset_app;
    END IF;
END
$$
"""


def upgrade() -> None:
    # asyncpg prepara cada sentencia y una preparada lleva un solo comando, así
    # que van de una en una y no como un script.
    op.execute(_DOMAIN_NEW)
    op.execute(_REVOKE_DOMAIN)
    op.execute(_GRANT_DOMAIN)
    op.execute(_ATTRIBUTION_NEW)
    op.execute(_DELETE_ACCOUNT_NEW)


def downgrade() -> None:
    op.execute(_DOMAIN_OLD)
    # El `EXECUTE` a `PUBLIC` no se devuelve: volver atrás en el arreglo no puede
    # significar volver a abrir una puerta.
    op.execute(_ATTRIBUTION_OLD)
    op.execute(_DELETE_ACCOUNT_OLD)
