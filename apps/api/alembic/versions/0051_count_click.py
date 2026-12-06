# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contar un clic sin que la RLS del colaborador se lo coma.

## La tercera vez que muerde lo mismo

Es el mismo fallo que la 0048 y que la 0049: se pone una política por
organización y luego se escribe una consulta que lee esa tabla desde OTRO
contexto. Aquí el que pulsa es un cliente cualquiera y la colocación pertenece
a la organización del colaborador, así que
`WHERE p.id = :id` no ve ninguna fila y el clic no se cuenta.

**Y esta vez lo escondió un arreglo mío.** El `WHERE EXISTS` se puso para que un
id desconocido no reventara con una violación de clave foránea, y de paso
convirtió «la RLS me está tapando la fila» en «no había fila»: cero filas, 204,
nada. Sin el arreglo habría dado un error ruidoso.

La lección, escrita donde toca: **cada vez que se enciende RLS en una tabla, hay
que repasar quién más la lee.** Las tres veces el síntoma fue el mismo — algo que
deja de ocurrir en silencio— y las tres se descubrió probando, no leyendo.

## Contar no es leer

La función incrementa y no devuelve nada de la colocación, así que no filtra a
un cliente ni el título ni de quién es. Solo hace posible que el contador suba.
"""

from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION app_count_placement_click(p_placement uuid)
        RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_filas integer;
        BEGIN
            INSERT INTO placement_stats (placement_id, day, clicks)
            SELECT p.id, current_date, 1
              FROM partner_placements p
             WHERE p.id = p_placement
            ON CONFLICT (placement_id, day)
            DO UPDATE SET clicks = placement_stats.clicks + 1;

            GET DIAGNOSTICS v_filas = ROW_COUNT;
            -- Devuelve 0 para un id que no existe, y eso NO es un error: lo
            -- llama el navegador con lo que haya en el DOM, y una colocación
            -- retirada mientras alguien tenía la página abierta es normal.
            RETURN v_filas;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_count_placement_click FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_count_placement_click TO aerset_app")

    # Y la impresión, por lo mismo: se cuenta al servir desde
    # `app_placements_for_surface`, que sí es SECURITY DEFINER, pero el UPSERT de
    # después lo hacía la aplicación contra `placement_stats` a pelo. Esa tabla
    # no lleva RLS, así que funcionaba — y funcionaba por casualidad. El día que
    # se le ponga política, se rompería igual y en silencio.
    op.execute("""
        CREATE FUNCTION app_count_placement_impressions(p_placements uuid[])
        RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_filas integer;
        BEGIN
            INSERT INTO placement_stats (placement_id, day, impressions)
            SELECT p.id, current_date, 1
              FROM partner_placements p
             WHERE p.id = ANY(p_placements)
            ON CONFLICT (placement_id, day)
            DO UPDATE SET impressions = placement_stats.impressions + 1;

            GET DIAGNOSTICS v_filas = ROW_COUNT;
            RETURN v_filas;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_count_placement_impressions FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_count_placement_impressions TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_count_placement_impressions(uuid[])")
    op.execute("DROP FUNCTION IF EXISTS app_count_placement_click(uuid)")
