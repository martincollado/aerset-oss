# SPDX-License-Identifier: AGPL-3.0-or-later
"""El `CHECK` de `documents.kind` deja de ser una promesa sobre el futuro.

Issue #174, de la #82. La 0066 añadió `ck_documents_kind` **`NOT VALID`** a
propósito: obliga a lo nuevo, deja lo viejo como está y **no puede tumbar un
despliegue** por una fila que nadie había contado. Su propia cabecera dejó
escrito el siguiente paso — «`VALIDATE CONSTRAINT`, cuando alguien cuente las
filas otra vez». Esto es contarlas.

## Contado antes de validar, en los tres entornos (2026-08-12)

| entorno | documentos | `UNCLASSIFIED` | filas que violarían el `CHECK` |
|---|---|---|---|
| producción | 3 | 0 | **0** |
| staging | 1 | 0 | **0** |
| local | 6 | 0 | **0** |

Y `ck_documents_kind` era, en los tres, la **única** restricción del esquema con
`convalidated = false`: ni otro `CHECK`, ni una clave foránea. Esa era la
pregunta que abría la issue y la contesta el mismo recorrido de `pg_constraint`
que a partir de hoy corre en cada suite.

**Si alguna fila hubiera violado el `CHECK`, el arreglo NO era ampliarlo.** La
0066 ya dejó el criterio: lo archivado no se reclasifica solo, porque
reclasificar por el título o por el `doc_type` del OCR propaga un error de
archivado a un veredicto de papeleo. Habría que preguntarle a quien tiene el
papel, de una en una, por la pantalla de documentos.

## Por qué esto no es una operación de riesgo

`ALTER TABLE … VALIDATE CONSTRAINT` toma un **`SHARE UPDATE EXCLUSIVE`**: no
bloquea lecturas ni escrituras normales, solo se excluye con otro DDL sobre la
misma tabla. Recorre la tabla una vez y no reescribe ni una fila. Es justamente
lo contrario del `ADD CONSTRAINT` validado que la 0066 evitó, que sí toma un
`ACCESS EXCLUSIVE` mientras cuenta.

Lo único que puede fallar es encontrarse una fila fuera del vocabulario, y para
eso está la tabla de arriba. Con 3 filas en producción el coste medido es un
no-op; el argumento para hacerlo HOY es que cada mes que pasa hay más filas que
mirar y más probabilidades de que alguna obligue a una decisión.

## Lo que de verdad cierra la deuda no está en este fichero

Está en `apps/api/tests/test_validated_constraints.py`: un recorrido de
`pg_constraint` que cae si aparece una restricción sin validar sin una excepción
escrita con su motivo, con la lista pudiendo solo encoger. Un `NOT VALID` es una
decisión sensata que se convierte en deuda invisible en cuanto nadie recuerda
que existe, y hasta hoy no había nada que lo recordara. Misma disciplina que
`NO_RLS_WITH_REASON`, y por la misma razón: el recorrido del catálogo del
sistema es lo que encontró `extension_tokens`.

Revision ID: 0070
Revises: 0069
Create Date: 2026-08-12
"""

from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None

#: El nombre que le puso la 0066. Se escribe aquí a mano y no se importa de
#: aquella migración: una migración es una foto del esquema en una fecha.
CHECK = "ck_documents_kind"


def upgrade() -> None:
    op.execute(f'ALTER TABLE "documents" VALIDATE CONSTRAINT {CHECK}')


def downgrade() -> None:
    """No-op, y es lo honesto: PostgreSQL no sabe **des**validar.

    No existe ningún `ALTER TABLE … INVALIDATE CONSTRAINT`. Lo único que
    devolvería `convalidated` a `false` es tirar la restricción y volver a
    añadirla `NOT VALID`, lo cual (a) es una restricción distinta con otro oid,
    (b) toma un `ACCESS EXCLUSIVE` que el `VALIDATE` no tomó, y (c) no le sirve
    a nadie: una restricción validada es estrictamente más fuerte que la misma
    sin validar, así que dejarla puesta al bajar no rompe ningún esquema
    anterior. Deshacer esta migración es un no-op a propósito, no un olvido.
    """
