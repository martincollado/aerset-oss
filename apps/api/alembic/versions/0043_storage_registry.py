# SPDX-License-Identifier: AGPL-3.0-or-later
"""Saber qué hay guardado y cuánto ocupa, sin un segundo sitio donde mentir.

Hoy cada tabla guarda su propia clave de almacén por su cuenta —`documents`,
`spot_photos`, `spot_tracks` y ahora `storyboard_frames`— y nadie las mira
juntas. Consecuencia concreta: no se puede responder «cuánto ocupa este tenant»
sin escribir la unión a mano cada vez, y `costs.py` YA modela el precio del
almacenamiento, o sea que ese número hace falta para calcular un margen.

## Una vista, no una tabla de registro

Un `stored_objects` propio permitiría detectar huérfanos, pero sería un SEGUNDO
sitio donde vive la verdad, y se desincroniza el día que alguien escriba sin
pasar por él — que es el día que nadie recuerda. La vista no puede
desincronizarse porque no guarda nada: lee las mismas filas que ya mandan.

Lo que la vista NO da es el huérfano al revés (fichero en el bucket sin fila).
Eso se saca listando el bucket y restando, y es un trabajo de barrido, no de
esquema.

## La RLS se hereda, y eso es lo elegante

Una vista sin `security_invoker` corre con los permisos de quien la creó — el
rol dueño— y se saltaría la RLS de `documents`. Con `security_invoker = true`
las políticas se evalúan con el rol que consulta: la aplicación ve lo de su
tenant y el back office, que entra como dueño, lo ve todo. Sin esa opción esto
sería un agujero entre tenants con forma de comodidad.

## Lo comunitario sale con `tenant_id` nulo

Un spot no es de nadie (migración 0029), pero SÍ cuesta almacenamiento a la
plataforma. Dejarlo fuera daría una respuesta limpia y falsa a «cuánto estamos
guardando». Va dentro, marcado, para que las dos preguntas —la del tenant y la
de la plataforma— se contesten con la misma vista.
"""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # El boceto era el único fichero del producto que no anotaba su tamaño, así
    # que el storyboard habría entrado en el registro pesando cero.
    op.add_column("storyboard_frames", sa.Column("sketch_size_bytes", sa.Integer()))

    op.execute("""
        CREATE VIEW stored_objects
        WITH (security_invoker = true) AS
            SELECT d.tenant_id, 'documentos' AS kind, d.storage_key,
                   d.size_bytes, d.created_at
            FROM documents d
            WHERE d.storage_key IS NOT NULL
        UNION ALL
            SELECT f.tenant_id, 'storyboard', f.sketch_storage_key,
                   f.sketch_size_bytes, f.sketch_generated_at
            FROM storyboard_frames f
            WHERE f.sketch_storage_key IS NOT NULL
        UNION ALL
            -- Sin tenant a propósito: es de la comunidad, pero lo paga la
            -- plataforma. Ver la cabecera.
            SELECT NULL, 'spot_photos', p.storage_key, p.size_bytes, p.created_at
            FROM spot_photos p
            WHERE p.storage_key IS NOT NULL
        UNION ALL
            SELECT NULL, 'spot_tracks', t.storage_key, t.size_bytes, t.created_at
            FROM spot_tracks t
            WHERE t.storage_key IS NOT NULL
    """)

    op.execute("GRANT SELECT ON stored_objects TO aerset_app")


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS stored_objects")
    op.drop_column("storyboard_frames", "sketch_size_bytes")
