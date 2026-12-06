# SPDX-License-Identifier: AGPL-3.0-or-later
"""Borrar una cuenta por una sola puerta, y cerrar la que estaba abierta.

Hasta ahora nadie borraba cuentas desde el producto, y por eso no se había visto
lo que pasa cuando se hace. Tres cosas, y ninguna avisa:

  1. **La organización sobrevive.** Cada cuenta tiene la suya
     (`databaseHooks.user.create.after`), y borrar el usuario hace CASCADE sobre
     `member` pero no sobre `organization`: queda viva, con sus proyectos y sus
     rodajes, y sin ningún miembro que pueda entrar. Con suscripción activa,
     Stripe le sigue cobrando a alguien que ya no puede entrar a cancelarla.
  2. **Las medias mienten.** `spot_ratings` es CASCADE, pero `spots.rating_avg`
     y `rating_count` están desnormalizadas y solo se recalculan dentro del
     endpoint de valorar. Borrar una cuenta deja spots DE OTRAS PERSONAS
     enseñando una media calculada sobre votos que ya no existen — y nadie se
     entera, porque el número sigue ahí y parece correcto.
  3. **Los ficheros se quedan.** Los documentos viven en `{tenant_id}/{uuid}`
     del bucket. Eso es de la parte de Python, no de aquí, pero se apunta porque
     la secuencia completa solo tiene sentido leída junta.

## Y el agujero que había debajo

Medido durante el desarrollo: **una eliminación en cascada IGNORA la RLS**. Con
el rol de la aplicación y el contexto de tenant puesto a OTRO tenant,
`DELETE FROM organization WHERE id = 'x'` se llevó por delante los documentos de
`x` sin una queja. Es coherente con cómo funciona PostgreSQL —las acciones
referenciales no pasan por las políticas— pero significa que hoy `aerset_app`
tiene en la mano un borrado entre tenants que ninguna política frena.

Así que el permiso se retira y el único camino pasa por esta función, que es el
mismo patrón que `app_apply_subscription()` y `app_award_points()`: la capacidad
peligrosa vive en una función `SECURITY DEFINER` que comprueba a quién pertenece
lo que va a tocar, y el rol de la aplicación se queda sin la versión cruda.

## El freno

Si alguien es el ÚNICO propietario de una organización con más gente dentro, la
función levanta un error y no borra nada. Borrarse no puede dejar a un equipo
sin dueño y sin forma de facturar: eso no es un caso raro que apañar después,
es la diferencia entre irse y llevarse por delante el trabajo de otros.

## Lo que sobrevive, a propósito

`spots`, `spot_photos`, `spot_tracks` y `spot_reports` son `ON DELETE SET NULL`.
Retirar una cuenta no le quita al mapa lo que esa persona aportó, y eso ya
estaba bien pensado desde la 0029.
"""

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION app_delete_account(p_user_id text)
        RETURNS TABLE (orgs_borradas int, spots_recalculados int)
        LANGUAGE plpgsql SECURITY DEFINER AS $$
        DECLARE
            v_bloqueada text;
            v_orgs text[];
            v_spots uuid[];
        BEGIN
            -- El freno, antes de tocar nada. Organizaciones donde esta persona
            -- es propietaria, hay más miembros y no hay otro propietario.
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

            -- Las organizaciones que se van con la persona: aquellas en las que
            -- está sola. Donde hay más gente, solo se marcha ella (su fila de
            -- `member` cae por CASCADE al borrar el usuario).
            SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
            FROM member m
            JOIN organization o ON o.id = m."organizationId"
            WHERE m."userId" = p_user_id
              AND (SELECT count(*) FROM member x WHERE x."organizationId" = o.id) = 1;

            -- Qué spots ha votado. Se anota AHORA porque el borrado del usuario
            -- se lleva sus votos por CASCADE, y después ya no habría forma de
            -- saber a cuáles hay que recalcularles la media.
            SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
            FROM spot_ratings WHERE user_id = p_user_id;

            DELETE FROM organization WHERE id = ANY(v_orgs);
            DELETE FROM "user" WHERE id = p_user_id;

            -- Y ahora sí: recalcular, no restar. Una media que se ajusta a mano
            -- deriva, y la deriva en un número por el que la gente elige a dónde
            -- conducir no la nota nadie hasta que está muy mal.
            UPDATE spots s SET
                rating_avg = sub.avg,
                rating_count = sub.count
            FROM (
                SELECT spot_id, AVG(rating)::numeric(3,2) AS avg, COUNT(*) AS count
                FROM spot_ratings WHERE spot_id = ANY(v_spots)
                GROUP BY spot_id
            ) sub
            WHERE s.id = sub.spot_id;

            -- Los que se quedaron sin ningún voto no aparecen en el GROUP BY de
            -- arriba, así que se ponen a cero aparte. Sin esto, un spot cuyo
            -- único voto era el de quien se va conservaría su media para
            -- siempre — el caso más probable de todos en una comunidad joven.
            UPDATE spots SET rating_avg = NULL, rating_count = 0
            WHERE id = ANY(v_spots)
              AND NOT EXISTS (SELECT 1 FROM spot_ratings r WHERE r.spot_id = spots.id);

            orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
            spots_recalculados := coalesce(array_length(v_spots, 1), 0);
            RETURN NEXT;
        END;
        $$
    """)

    op.execute("REVOKE ALL ON FUNCTION app_delete_account(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_delete_account(text) TO aerset_app")

    # Ver la cabecera: la cascada no pasa por la RLS, así que estos dos permisos
    # eran un borrado entre tenants a mano. El único camino es la función.
    op.execute("REVOKE DELETE ON organization FROM aerset_app")
    op.execute('REVOKE DELETE ON "user" FROM aerset_app')


def downgrade() -> None:
    op.execute("GRANT DELETE ON organization TO aerset_app")
    op.execute('GRANT DELETE ON "user" TO aerset_app')
    op.execute("DROP FUNCTION IF EXISTS app_delete_account(text)")
