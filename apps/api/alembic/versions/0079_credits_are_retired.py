# SPDX-License-Identifier: AGPL-3.0-or-later
"""Puntos sí, créditos no: la comunidad se queda con UNA moneda, y no se gasta.

Issue #77. La economía de la comunidad repartía dos cosas a la vez:

  - **puntos**, que son estatus (dan nivel y nada más), y
  - **créditos**, que eran combustible del asistente — o sea **dinero de verdad
    en llamadas al modelo**, entregado a cambio de aportar.

Valorar un spot pagaba 1 crédito. Cuatrocientas valoraciones eran cuatrocientas
consultas al modelo regaladas y dos mil puntos, sin haber pisado ninguno de los
sitios. La economía pagaba por generar volumen justo en el lugar donde el
producto necesita criterio, y eso es avaricia con forma de gamificación.

Se retiran los créditos ENTEROS. El uso de plataforma se paga con el plan.

## Por qué AHORA

Cambiar una economía antes de que haya usuarios es una decisión de producto;
hacerlo después es quitarle algo a gente que ya lo tenía. La beta cerrada está a
punto de abrirse, así que esta es la última ventana barata.

**Medido el 2026-08-12 antes de decidir nada** (el interruptor `app.platform`
encendido, que es lo que hace falta para que el rol dueño vea estas tablas con
`FORCE`):

| Entorno | Asientos | Puntos concedidos | Créditos concedidos | Créditos gastados | Saldo vivo |
|---|---|---|---|---|---|
| staging | 0 | 0 | 0 | 0 | 0 |
| local (datos de desarrollo) | 63 | 450 | 51 | 44 | 7 |
| producción | **no medido** | | | | |

Producción no se pudo medir: el token de gcloud está caducado y la sesión no era
interactiva. Por eso esta migración **no da por hecho que el saldo sea cero**:
lo que hace es cerrarlo, sea el que sea, y dejar por escrito cuánto era.

## El saldo no se borra: se CIERRA con su asiento

La 0029 escribió la promesa de que «un saldo raro siempre se puede explicar
sumando el libro mayor». Poner los saldos a cero con un `UPDATE` a secas rompe
esa promesa justo el día que más importa, y deja a quien tuviera créditos con un
número que desapareció sin que nada lo cuente.

Así que por cada perfil con saldo se apunta primero un asiento de cierre
(`kind = 'credits_retired'`, `points = 0`, `credits = -saldo`) y después se pone
el saldo a cero. Después de esto `sum(credits)` por usuario vuelve a cuadrar con
`credits_balance` — vale cero por los dos lados—, la historia sigue entera, y si
algún día hubiera que compensar a alguien la cantidad exacta está en su fila.

`points_total` **no se toca**: los puntos son lo que esa persona hizo, y esto no
cambia lo que hizo.

## `app_spend_credit` se va, y esa es la mitad que de verdad cierra la puerta

Con `AWARDS` sin créditos ya no entra ninguno, pero una función que los gasta y
sobrevive a su propia fuente es una ruta que sobrevive a su puerta — la lección
de la #157. Después del cierre solo puede devolver `false` para todo el mundo y
para siempre. Se borra, y con ella su `GRANT`.

Lo que la llamaba era `tenancy.enforce_agent_query`, y esa rama se va en el
mismo cambio: pasado el cupo del plan ya no hay una segunda puerta.

## Lo que NO se toca, y por qué

- **`app_award_points` conserva su firma**, `p_credits integer DEFAULT 0`
  incluido. Es `SECURITY DEFINER` sobre tablas `FORCE` y ya se arregló una vez
  por eso (0052): reescribirla para quitarle un parámetro que ya nadie pasa es
  aceptar el riesgo de la quinta trampa de este repositorio a cambio de nada.
  Lo que impide que vuelvan los créditos no es su firma, es que `Award` ya no
  tiene el campo y que **no queda nada que los gaste**.
- **Las columnas siguen**: `point_events.credits` es historia, y borrar una
  columna es irreversible (mismo criterio que `tenant_settings.custom_domain` en
  la #157). `community_profile.credits_balance` se queda a cero con un
  `COMMENT` que dice desde cuándo y por qué, para que quien la encuentre dentro
  de un año no tenga que adivinar si es una función a medio hacer.
- **Ninguna restricción `CHECK`**: la que haría falta —`credits = 0`— no puede
  validarse contra las filas históricas, y meterla `NOT VALID` obligaría a
  añadir una entrada a `NOT_VALIDATED_WITH_REASON`, que es una lista que solo puede
  encoger (#174). La ausencia se fija en los tests, no en el esquema.

## El interruptor

`point_events` y `community_profile` son `FORCE`, así que el rol dueño —que es
quien corre Alembic— **ve cero filas sin `app.platform` encendido**, sin ningún
error. Un cierre de saldos que se ejecuta contra una tabla que responde vacía es
exactamente el fallo que documenta la 0052, y aquí saldría verde. Se enciende al
principio y se apaga al final.
"""

from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None

#: La firma con la que la 0052 dejó a `app_spend_credit`. Se escribe entera
#: porque `DROP FUNCTION` sin argumentos falla si algún día hay una sobrecarga.
_SPEND_ARGS = "text"


def upgrade() -> None:
    # Sin esto los dos statements de abajo tocan cero filas y no dicen nada.
    op.execute("SELECT set_config('app.platform', 'on', false)")

    # 1. El asiento de cierre, uno por perfil con saldo. `points = 0`: cerrar
    #    una moneda que era combustible no puede costarle reputación a nadie.
    op.execute(
        """
        INSERT INTO point_events (user_id, kind, points, credits, note)
        SELECT user_id,
               'credits_retired',
               0,
               -credits_balance,
               'Cierre de los créditos de comunidad (issue #77). '
               'El saldo se retira; los puntos y el nivel se quedan.'
          FROM community_profile
         WHERE credits_balance <> 0
        """
    )

    # 2. Y ahora sí, a cero. `updated_at` se mueve porque el perfil cambió.
    op.execute(
        """
        UPDATE community_profile
           SET credits_balance = 0,
               updated_at = now()
         WHERE credits_balance <> 0
        """
    )

    # 3. La puerta de salida. Sin fuente y sin sumidero, la moneda no existe.
    op.execute(f"DROP FUNCTION IF EXISTS app_spend_credit({_SPEND_ARGS})")

    op.execute(
        """
        COMMENT ON COLUMN community_profile.credits_balance IS
        'RETIRADA (issue #77, migración 0079, 2026-08-12). Los créditos de '
        'comunidad ya no existen: ninguna aportación los concede y no hay '
        'función que los gaste. Se queda a cero. La columna no se borra porque '
        'borrarla es irreversible y porque `point_events.credits` sigue '
        'explicando los saldos que hubo.'
        """
    )
    op.execute(
        """
        COMMENT ON COLUMN point_events.credits IS
        'HISTORIA. Hasta la 0079 cada aportación repartía créditos además de '
        'puntos y el asistente los gastaba. Las filas viejas conservan su '
        'valor y el asiento `credits_retired` cierra cada saldo. Nada nuevo '
        'escribe aquí un valor distinto de cero.'
        """
    )

    op.execute("SELECT set_config('app.platform', '', false)")


def downgrade() -> None:
    """Devuelve la función; **no devuelve los saldos**.

    Un `downgrade` que reconstruyera los saldos a partir de los asientos de
    cierre sería fabricar dinero a partir de un apunte contable, y además no
    sabría distinguir el cierre de esta migración del de una segunda pasada.
    Si alguna vez hay que reponer un saldo, el importe exacto de cada persona
    está en su fila `credits_retired` y reponerlo es un acto con dueño.
    """
    op.execute("SELECT set_config('app.platform', 'on', false)")
    op.execute("COMMENT ON COLUMN community_profile.credits_balance IS NULL")
    op.execute("COMMENT ON COLUMN point_events.credits IS NULL")
    op.execute(
        """
        CREATE FUNCTION app_spend_credit(p_user_id text) RETURNS boolean
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            prev text := current_setting('app.platform', true);
            v_gastados integer;
        BEGIN
            PERFORM set_config('app.platform', 'on', true);

            UPDATE public.community_profile
               SET credits_balance = credits_balance - 1,
                   updated_at = now()
             WHERE user_id = p_user_id
               AND credits_balance > 0;

            GET DIAGNOSTICS v_gastados = ROW_COUNT;
            IF v_gastados = 0 THEN
                PERFORM set_config('app.platform', coalesce(prev, ''), true);
                RETURN false;
            END IF;

            INSERT INTO public.point_events (user_id, kind, points, credits, note)
            VALUES (p_user_id, 'agent_query', 0, -1, 'Consulta al asistente');

            PERFORM set_config('app.platform', coalesce(prev, ''), true);
            RETURN true;
        END
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION app_spend_credit({_SPEND_ARGS}) FROM PUBLIC")
    op.execute(
        f"""
        DO $do$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT EXECUTE ON FUNCTION app_spend_credit({_SPEND_ARGS}) TO aerset_app;
            END IF;
        END
        $do$
        """
    )
    op.execute("SELECT set_config('app.platform', '', false)")
