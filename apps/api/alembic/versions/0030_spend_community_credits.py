# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gastar los créditos de la comunidad: la promesa, cumplida.

La 0029 dejó los créditos entrando —aportar un spot da 3, que te lo verifiquen
da 5— y la pantalla de comunidad los presenta como «consultas al asistente».
**Y no los gastaba nadie.** El cupo del agente se contaba solo contra el plan,
así que alguien podía documentar veinte sitios, acumular sesenta créditos y
seguir topándose con el mismo muro el día 20 del mes.

Eso convierte la gamificación en un marcador decorativo, que es peor que no
tenerla: le pides veinte minutos a alguien por documentar un spot y le pagas
con un número que no compra nada.

## Por qué una función y no un UPDATE

El mismo motivo que en la 0029: **los créditos son moneda**. El rol de la
aplicación no puede escribir `credits_balance` ni el libro mayor, y esa barrera
es lo que hace que un fallo en el endpoint del agente sea un error y no una
fuga de saldo. Gastar tiene que pasar por la misma puerta que ingresar.

## Por qué el gasto también se apunta

El saldo tiene que poder explicarse sumando el libro mayor, en los dos
sentidos. Un asiento negativo por cada consulta es lo que permite responder a
«¿por qué tengo 12 y no 15?» sin adivinar. El índice único de la 0029 es por
`(usuario, hito, spot)` y solo aplica con `spot_id NOT NULL`, así que estos
asientos —sin spot— no chocan entre sí: se pueden gastar créditos muchas veces.

## Atómico a propósito

`WHERE credits_balance > 0` dentro del propio UPDATE, y el resultado se decide
por el número de filas tocadas. Leer el saldo y luego restarlo serían dos pasos,
y dos peticiones simultáneas del mismo usuario podrían gastar el mismo crédito
dos veces.
"""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION app_spend_credit(p_user_id text) RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER AS $$
        DECLARE
            v_gastados integer;
        BEGIN
            UPDATE community_profile
               SET credits_balance = credits_balance - 1,
                   updated_at = now()
             WHERE user_id = p_user_id
               AND credits_balance > 0;

            GET DIAGNOSTICS v_gastados = ROW_COUNT;
            IF v_gastados = 0 THEN
                RETURN false;
            END IF;

            -- El asiento negativo. `points` se queda a 0: gastar un credito no
            -- quita reputacion, que es justo la diferencia entre las dos
            -- monedas — los puntos son lo que hiciste, los creditos lo que te
            -- queda por gastar.
            INSERT INTO point_events (user_id, kind, points, credits, note)
            VALUES (p_user_id, 'agent_query', 0, -1, 'Consulta al asistente');

            RETURN true;
        END;
        $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION app_spend_credit TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_spend_credit")
