# SPDX-License-Identifier: AGPL-3.0-or-later
"""El consumo medido, con el hueco a la vista: cuántas llamadas van SIN coste.

Issue #180 (contabilidad analítica). La lectura que ya existía —
`app_platform_usage()` de la 0052 — devuelve `coalesce(sum(cost_nanoeuros), 0)`,
y ahí hay una pérdida de información que no se ve desde fuera:

    SELECT sum(cost_nanoeuros) FROM usage_events   -- IGNORA los NULL

`cost_nanoeuros` es **nullable a propósito** (ver la cabecera de `UsageEvent`):
hay filas antiguas escritas antes de que se midiera el coste, y hay filas que
nunca llevan coste por diseño — una carga de mapa, o un embedding con un backend
propio. Un `sum()` las deja fuera de la suma y las deja DENTRO del `count(*)`,
así que quien mira la pantalla ve un coste medio por llamada más barato de lo
que es y no tiene forma de saberlo. «No lo sé» se convierte en «fue gratis», que
es el mismo pecado que la #143 prohíbe en los totales, una capa más abajo y
mucho más fácil de cometer.

## Lo que añade esta función, y por qué es una columna y no un criterio

`calls_con_coste` es `count(cost_nanoeuros)`, que en SQL cuenta **solo los no
nulos**. Va al lado de `calls` a propósito: la resta es el número de filas que no
se pueden tarifar, y es lo que el panel tiene que enseñar en vez de esconder.

Con esa columna delante, el `coalesce(..., 0)` de `coste_conocido` deja de
mentir: significa «la suma de lo que SÍ se sabe», y el consumidor sabe sobre
cuántas filas está calculada. Sin ella significaba «el coste», que es falso.
**El cero solo es honesto si viaja con su denominador.**

## Por qué una función nueva y no un `ALTER` de la de la 0052

`app_platform_usage(timestamptz)` la llaman hoy el panel de negocio
(`tenants.py`) y el worker (`margin.py`). Cambiarle la forma del `RETURNS TABLE`
obliga a soltar y recrear la función, y a tocar dos consumidores que esta issue
no toca — el ingreso de esos dos caminos es cosa de la #179. Una función nueva
es aditiva: lo que ya funcionaba sigue igual y lo nuevo entra por su puerta.

## Y la ventana es SEMIABIERTA

`>= p_since AND < p_until`. Con `<=` por arriba, el evento escrito exactamente a
medianoche del día 1 cuenta en los dos meses — un descuadre pequeño, constante y
muy difícil de ver, porque solo se nota comparando dos periodos que se tocan.

Sigue el patrón entero de la 0052, que es lo único que hace que esto se pueda
leer como el dueño: `SECURITY DEFINER`, `search_path` vacío, el interruptor
`app.platform` encendido dentro y devuelto a como estaba, y `EXECUTE` revocado
de `PUBLIC` — una definidora abierta a `PUBLIC` sería la fuga entre tenants que
aquella migración existe para no abrir.
"""

from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


_SIGNATURE = "app_platform_usage_detail(timestamptz, timestamptz)"

_FUNCTION = """
CREATE FUNCTION app_platform_usage_detail(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    tenant_id text,
    kind varchar,
    calls bigint,
    calls_con_coste bigint,
    coste_conocido bigint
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
               -- `count(<columna>)` cuenta los NO NULOS. Esta es la columna
               -- entera de esta migración: sin ella, la suma de abajo se lee
               -- como «el coste» cuando es «el coste de lo que se pudo tarifar».
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
        GROUP BY u.tenant_id, u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def upgrade() -> None:
    op.execute(_FUNCTION)
    op.execute(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_SIGNATURE}")
