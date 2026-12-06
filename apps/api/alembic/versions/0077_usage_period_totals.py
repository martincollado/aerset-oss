# SPDX-License-Identifier: AGPL-3.0-or-later
"""El consumo del periodo con SU FECHA: cuándo se escribió el último evento.

Issue #179 (contabilidad financiera). El libro financiero exige que **cada cifra
lleve la fecha del dato, no la de la consulta**: la facturación de GCP llega con
horas de retraso, Stripe es inmediato, y un total que suma un dato de hace cinco
segundos con uno de hace seis horas no cuadra con ningún día.

De todas las líneas de ese libro, la del consumo medido era la única que no podía
dar su fecha. `app_platform_usage_detail` (migración 0074) devuelve llamadas,
llamadas tarifadas y coste, y ni una marca de tiempo — así que la única fecha
disponible para esa fila era la de la consulta, que es exactamente lo que la
issue prohíbe.

## Lo que añade, y por qué la fecha no es decorativa

`ultimo_evento` es `max(created_at)` de la ventana. Aquí no mide retraso —el
consumo se escribe en el instante en que se gasta, sin ninguna latencia— sino
otra cosa que hoy no se ve en ningún sitio: **si el contador dejó de escribir**.
Un `record_usage` que deja de correr no da error, no rompe nada y no aparece en
ninguna alerta; lo único que hace es que esa fecha se quede quieta mientras el
producto sigue gastando dinero. Con la fecha delante, se ve.

`primer_evento` va al lado por el mismo motivo por el que la 0074 puso el
denominador junto al cero: una fecha final sola no dice si la ventana está entera
o si empezó a medirse a mitad de mes.

## Por qué agrega por `kind` y NO por tenant

Es la frontera entre los dos libros (ADR-037). Lo financiero es la empresa y el
mes: hay UNA respuesta correcta. El reparto por tenant es analítico —repartir un
coste común es una decisión de modelo— y ya lo sirve `app_platform_usage_detail`.
Devolver aquí el `tenant_id` invitaría a construir el reparto desde el libro
equivocado.

Se conserva el par `calls` / `calls_con_coste` de la 0074 porque sin el
denominador el `coalesce(sum(...), 0)` vuelve a leerse como «el coste» cuando es
«el coste de lo que se pudo tarifar»: `sum()` ignora los nulos y `count(*)` no.

## Función nueva, no un `ALTER` de la 0074

Cambiar el `RETURNS TABLE` de una función obliga a soltarla y recrearla, y la
0074 la usa `/analitica`, que esta issue no toca. Aditivo: lo que funcionaba
sigue igual.

Y el patrón entero de la 0052, que es lo que permite leerla como el dueño:
`SECURITY DEFINER`, `search_path` vacío, el interruptor `app.platform` encendido
dentro y devuelto a como estaba, y `EXECUTE` revocado de `PUBLIC` — una
definidora abierta a `PUBLIC` sería la fuga entre tenants que aquella migración
existe para no abrir.

La ventana es **semiabierta** (`>= p_since AND < p_until`), como la 0074: con
`<=` por arriba, el evento de la medianoche exacta cuenta en los dos meses.
"""

from alembic import op

revision = "0077"
#: La 0076 (`agent_sessions_are_private`) es de otra rebanada de la misma oleada.
#: Se encadena detrás y no en paralelo: dos migraciones colgando de la 0075 son
#: dos cabezas, y `alembic upgrade head` se niega a elegir.
down_revision = "0076"
branch_labels = None
depends_on = None


_SIGNATURE = "app_platform_usage_periodo(timestamptz, timestamptz)"

_FUNCTION = """
CREATE FUNCTION app_platform_usage_periodo(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    kind varchar,
    calls bigint,
    calls_con_coste bigint,
    coste_conocido bigint,
    primer_evento timestamptz,
    ultimo_evento timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.kind,
               count(*)::bigint,
               -- El denominador de la 0074, conservado: `count(<columna>)` cuenta
               -- los NO NULOS, y sin él el coste de abajo se lee como el total.
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint,
               min(u.created_at),
               -- La columna de esta migración. Una fecha que se queda quieta es
               -- un contador que dejó de escribir, y eso no da error en ningún
               -- sitio.
               max(u.created_at)
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
        GROUP BY u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def upgrade() -> None:
    op.execute(_FUNCTION)
    op.execute(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_SIGNATURE}")
