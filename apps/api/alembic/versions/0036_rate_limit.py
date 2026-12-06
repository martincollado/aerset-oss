# SPDX-License-Identifier: AGPL-3.0-or-later
"""El contador de los topes, en Postgres y no en memoria.

El limitador de `/api/geocode` nació como un `Map` en memoria del proceso de
Astro. Funcionaba con una réplica y dejaba de funcionar con dos: cada pod
llevaba su propia cuenta, así que el tope real se multiplicaba por el número de
pods sin que nada lo dijera. Y se reiniciaba en cada despliegue.

La regla del repo prohíbe Redis, y aquí no hace falta: PG18 hace este trabajo de
sobra. Es un `UPDATE` de una fila por ventana — microsegundos — y a cambio el
tope es real, compartido entre réplicas y sobrevive a un reinicio.

## Por qué la tabla es tan pequeña

Una fila por «cubo»: `geocode:ip:203.0.113.9` o `geocode:global`. Nada de
historial — esto no es analítica, es un semáforo. Lo que se quiera medir de
verdad va al contador de costes, que es otra cosa y otro sitio.

## Y por qué la ventana se guarda en la fila

Se podría borrar y recrear, pero entonces dos peticiones simultáneas crearían
dos filas. Guardando `window_start` el reinicio de ventana es parte del mismo
`UPDATE` atómico: si la ventana caducó, se pone el contador a 1; si no, se suma.
Una sola sentencia, sin carreras.

Es dato de PLATAFORMA, no de tenant: no lleva `tenant_id` ni RLS. La app
necesita escribir aquí, así que se le dan los permisos justos sobre esta tabla y
nada más.
"""

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS rate_limit (
            bucket TEXT PRIMARY KEY,
            count INTEGER NOT NULL DEFAULT 0,
            window_start TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )

    # Una sola sentencia que cuenta Y decide, sin leer antes: dos peticiones a
    # la vez no pueden colarse por el hueco entre el SELECT y el UPDATE porque
    # no hay hueco. Devuelve el contador ya actualizado; quien llama compara.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_rate_hit(
            p_bucket TEXT,
            p_window_seconds INTEGER
        ) RETURNS INTEGER
        LANGUAGE sql
        AS $$
            INSERT INTO rate_limit (bucket, count, window_start)
            VALUES (p_bucket, 1, now())
            ON CONFLICT (bucket) DO UPDATE SET
                -- Ventana caducada: vuelve a empezar. Si no, suma.
                count = CASE
                    WHEN rate_limit.window_start < now() - make_interval(secs => p_window_seconds)
                    THEN 1
                    ELSE rate_limit.count + 1
                END,
                window_start = CASE
                    WHEN rate_limit.window_start < now() - make_interval(secs => p_window_seconds)
                    THEN now()
                    ELSE rate_limit.window_start
                END
            RETURNING count;
        $$
        """
    )

    # La app escribe aquí y en ningún otro sitio nuevo. `rate_limit` no lleva
    # `tenant_id` porque no es de nadie: es el semáforo de la plataforma.
    op.execute("GRANT SELECT, INSERT, UPDATE ON rate_limit TO aerset_app")
    op.execute("GRANT EXECUTE ON FUNCTION app_rate_hit(TEXT, INTEGER) TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_rate_hit(TEXT, INTEGER)")
    op.execute("DROP TABLE IF EXISTS rate_limit")
