# SPDX-License-Identifier: AGPL-3.0-or-later
"""El semáforo, pero diciendo también CUÁNDO se puede volver (issue #88).

La 0036 dejó `app_rate_hit(bucket, ventana)`, que cuenta y decide en una sola
sentencia y devuelve el contador. Eso basta para «¿paso o no paso?» y no basta
para la mitad de la issue #88 que dice **«el 429 explica qué pasa y cuándo se
puede volver»**.

## Por qué no vale calcularlo fuera

Quien llama sabe el largo de la ventana, así que la tentación es contestar
`Retry-After: <ventana entera>`. Es una mentira en la dirección segura —siempre
dice de más— y con una ventana de una hora esa mentira es de hasta 59 minutos:
le dice «vuelve dentro de una hora» a alguien al que le quedaban treinta
segundos. Un límite de ritmo que se comunica peor de lo que es se lee como una
avería, y este repositorio ya se ha comido cuatro veces la lección de que un
tope comunicado como un fallo se lee como un producto roto.

El dato existe y está en la fila: `window_start`. Lo que faltaba era devolverlo.

## Por qué una función NUEVA y no un `ALTER` de la 0036

Porque la vieja tiene tres consumidores vivos —`/api/geocode`, el freno por IP de
la lista de espera y `routes/waitlist.py`— y dos de ellos son TypeScript leyendo
`app_rate_hit($1, $2)` por su nombre y su forma. Cambiar la firma de una función
que ya usa alguien es un despliegue coordinado a cambio de nada: las dos
conviven, cuentan sobre la MISMA tabla y el mismo cubo, y la vieja se retira el
día que su último consumidor pase por aquí.

## La cuenta atrás sale de `window_start`, no de un `now()` distinto

Todo pasa dentro de la misma sentencia, así que `now()` —que es la hora de la
TRANSACCIÓN, no del reloj— vale lo mismo en el `UPDATE` y en el `RETURNING`. Dos
lecturas del reloj podrían dar una espera negativa justo en el borde de la
ventana; ésta no puede.

`GREATEST(1, ...)`: cero segundos de espera se lee como «vuelve ya» y quien
vuelva ya se lleva otro 429. Un segundo es la respuesta honesta más pequeña.

## Sigue sin ser analítica

La 0036 lo dejó escrito y sigue valiendo: esto es un semáforo, no un histórico.
Una fila por cubo, sin historia. Lo que haya que MEDIR va a `usage_events`, y lo
que haya que VER de este semáforo va al log — `rate_limit_excedido`, con su
`request_id`, que es lo que un tablero de Grafana puede contar sin que aquí haya
que guardar nada.
"""

from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_rate_hit_window(
            p_bucket TEXT,
            p_window_seconds INTEGER
        ) RETURNS TABLE (hits INTEGER, reset_seconds INTEGER)
        LANGUAGE sql
        AS $$
            INSERT INTO rate_limit (bucket, count, window_start)
            VALUES (p_bucket, 1, now())
            ON CONFLICT (bucket) DO UPDATE SET
                -- Ventana caducada: vuelve a empezar. Si no, suma. Igual que la
                -- 0036: una sola sentencia, sin hueco entre leer y escribir.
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
            RETURNING
                rate_limit.count,
                -- Lo que le queda a ESTA ventana, del mismo `now()` que acaba de
                -- decidir arriba. Nunca cero: ver la cabecera.
                GREATEST(
                    1,
                    CEIL(EXTRACT(EPOCH FROM (
                        rate_limit.window_start
                        + make_interval(secs => p_window_seconds)
                        - now()
                    )))
                )::INTEGER;
        $$
        """
    )

    # El rol de la aplicación ya tiene SELECT/INSERT/UPDATE sobre `rate_limit`
    # desde la 0036; lo que falta es poder ejecutar esta función.
    op.execute("GRANT EXECUTE ON FUNCTION app_rate_hit_window(TEXT, INTEGER) TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_rate_hit_window(TEXT, INTEGER)")
