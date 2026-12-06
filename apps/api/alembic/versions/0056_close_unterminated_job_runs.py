# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cerrar las ejecuciones que se quedaron en `running` para siempre.

## Qué pasó

`job_runs.detail` es `jsonb` y el UPDATE que cierra la fila le pasaba el `dict`
de Python tal cual. asyncpg no lo acepta —quiere una cadena— así que los dos
únicos trabajos que devuelven `dict` (`token_sweep` y `storage_sweep`) fallaban
al cerrar. El trabajo corría entero; lo que no se escribía era su final. Ver
`apps/worker/src/aerset_worker/recording.py` y la issue #126. El arreglo del
código va en el mismo cambio que esta migración; esto es solo lo que quedó atrás.

Medido antes de escribir esto (idéntico en stg y en pro): 52 `ok`, 6 `error`,
5 `running` — y `detail` vacío en las 63.

## Por qué no se quedan como están

Porque mienten en la dirección peor. `running` con `finished_at` a NULL es el
estado que esta tabla existe para señalar: un proceso que murió a mitad. El
panel lo cuenta como tal («empezaron hace más de una hora y nunca terminaron. El
proceso murió a medias») y aquí eso es falso: el proceso no murió, terminó bien
y no supo decirlo. Dejarlas es dejar cinco alarmas permanentes de una avería que
no existe, y una alarma que siempre está encendida es una alarma apagada.

## Por qué `unknown` y no `ok` ni `error`

No sabemos cómo acabaron. `ok` sería inventarse un éxito; `error` sería
inventarse un fallo —y además pintaría de rojo el contador de fallos de 7 días
de un trabajo que no ha fallado nunca, que es exactamente la enfermedad que la
issue denuncia. `unknown` dice lo único que consta: se ejecutó y su final no se
escribió. Misma regla que el veredicto GIS de un spot y que `specs_source` en la
0055 — una respuesta parcial aterriza en «desconocido», nunca en el extremo
cómodo.

`status` es `text` sin restricción a propósito (0025), así que el valor nuevo no
necesita esquema. Lo que sí necesita es que quien lo lee lo entienda: la
pantalla de operación pintaba como «ok» todo lo que no fuera `error` ni
`running`, y se ha añadido su rama en el mismo cambio (`operacion.astro`). Un
estado nuevo que la interfaz traduce por «ok» habría sido cambiar una mentira
por otra.

## El alcance, y por qué no se nombran los trabajos

Por edad y no por `job_id`: `finished_at IS NULL` con más de una hora. Ninguno de
estos trabajos pasa de unos cientos de milisegundos, así que una hora no puede
alcanzar a una ejecución viva —incluida la que pudiera estar corriendo mientras
esto migra— y es el mismo corte que ya usa el panel para contar las colgadas.
Enumerar `token_sweep` y `storage_sweep` habría arreglado los dos casos de hoy y
ninguno de los de mañana: la avería era del registro, no de esos dos trabajos.

Y no se borra ninguna fila. La fila ES la prueba de que el barrido se ejecutó
esos días; borrarla dejaría un hueco indistinguible de un trabajo que dejó de
estar programado, que es el otro fallo silencioso que esta tabla vigila.
"""

from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None

#: Lo que se escribe en `error`. No es un error del trabajo y el texto lo dice:
#: quien abra el panel dentro de seis meses tiene que poder distinguir esto de
#: un fallo de verdad sin ir a buscar la migración.
NOTA = (
    "Ejecución sin cierre registrado: el UPDATE final fallaba al escribir "
    "`detail` (issue #126). El trabajo se ejecutó; su resultado no se guardó."
)


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE job_runs
           SET finished_at = now(),
               status = 'unknown',
               error = coalesce(error, '{NOTA}')
         WHERE finished_at IS NULL
           AND status = 'running'
           AND started_at < now() - INTERVAL '1 hour'
        """
    )


def downgrade() -> None:
    # Se devuelven solo las que marcó esta migración, por su nota. Una fila que
    # ya viniera con `error` propio no la tocó el UPDATE de arriba y tampoco la
    # toca esta vuelta atrás.
    op.execute(
        f"""
        UPDATE job_runs
           SET finished_at = NULL,
               status = 'running',
               error = NULL
         WHERE status = 'unknown'
           AND error = '{NOTA}'
        """
    )
