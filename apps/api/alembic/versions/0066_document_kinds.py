# SPDX-License-Identifier: AGPL-3.0-or-later
"""Un tipo por papel, y la compañía del seguro donde se pueda leer.

Issue #82. `DocumentKind` tenía un cajón de sastre —`QUALIFICATION`, comentado en
el propio código como «A1/A3, A2, STS, radiofonista»— y eso no es una etiqueta
imprecisa: `aerset_domain.dossier.DOCUMENTS_BY_RULE` es lo único que traduce
un veredicto del motor de permisos a un papel, así que un tipo que no existe es
una distinción que el producto no puede hacer. Un A1/A3 daba por acreditada la
salida «A2 a 30 m» de `SPECIFIC_CATEGORY_DECL`, que es justamente la operación
que un A1/A3 no ampara.

## Lo ya guardado NO se reclasifica, y es una decisión medida

Medido el 2026-08-12 leyendo las tres bases:

| entorno | filas | reparto |
|---|---|---|
| producción | 3 (1 tenant) | `OPERATOR_REGISTRATION` 1, `INSURANCE` 1, `QUALIFICATION` 1 |
| staging | 1 | `OPERATOR_REGISTRATION` 1 |
| local | 6 | `OPERATOR_REGISTRATION` 3, `QUALIFICATION` 1, `INSURANCE` 1, `EARO` 1 |

`OTHER`: **cero filas en los tres entornos**. Así que esto no afecta a 300 filas,
afecta a una — y aun así no se toca, por lo que dice esa única fila:

- La `QUALIFICATION` de producción es un `Certificado de conocimientos teóricos
  de piloto a distancia` que su dueño tituló **`Certificado A1, A3, STS`**. Un
  solo PDF que acredita varias cosas. No hay ningún valor nuevo al que moverlo
  que no mienta, y `QUALIFICATION` pasa a significar exactamente eso: titulación
  cuyo alcance no consta.
- Y la fila que lo remata está en local: el MISMO certificado de AESA archivado
  como `OPERATOR_REGISTRATION`. Una reclasificación por título o por el
  `doc_type` que guardó el OCR habría propagado un error de archivado a un
  veredicto de papeleo. **Lo que no se puede saber sin volver a leer el papel se
  le pregunta a quien lo tiene.**

Lo que sí hay es un camino para hacerlo de uno en uno y a mano: la pantalla de
documentos ofrece el tipo nuevo y el `PATCH` lo acepta.

## Lo que sí cambia el esquema

1. **`issuer`**: la compañía del seguro (`doc_number` ya era la póliza) y, en
   general, quién emite el papel. Es una sugerencia como las fechas hasta que
   alguien la confirma.
2. **Un `CHECK` sobre `kind`**, que hasta hoy era un `varchar(40)` libre: la
   columna aceptaba cualquier cadena que llegara del formulario. Va **`NOT
   VALID`** a propósito. La medida de arriba dice que las 10 filas de los tres
   entornos están dentro del vocabulario, así que validarlo pasaría; lo que no
   se puede afirmar es lo que haya escrito otro tenant entre esa consulta y el
   despliegue, y el precio de equivocarse es que el `Job` de migración falle y
   se lleve por delante el despliegue entero. `NOT VALID` obliga a lo nuevo y
   deja lo viejo como está, que es la misma decisión que la de no reclasificar.
   `VALIDATE CONSTRAINT` es el siguiente paso, cuando alguien cuente las filas
   otra vez.

`UNCLASSIFIED` entra en el vocabulario y **no está en `DOCUMENTS_BY_RULE`**:
es donde cae una lectura automática que no está segura. Antes ese papel habría
ido a `OTHER`, que sí respalda `PROTECTED_AREA_AUTH`, así que un documento
cualquiera archivado en «Permisos de vuelo → Otros» hacía constar como aportada
la autorización de un espacio natural.

Revision ID: 0066
Revises: 0065
Create Date: 2026-08-12
"""

import sqlalchemy as sa
from alembic import op

revision = "0066"
# La 0065 la escribe otro agente de esta oleada y puede que todavía no exista en
# el árbol. La cadena se declara igual: `alembic upgrade head` fallará con un
# «revision not found» ruidoso si falta, que es infinitamente mejor que dos
# cabezas paralelas descubiertas en producción.
down_revision = "0065"
branch_labels = None
depends_on = None

#: El vocabulario, escrito aquí a mano A PROPÓSITO. La migración no puede
#: importar de `aerset_domain.enums`: una migración es una foto del esquema en
#: una fecha, y si leyera el enum, retirar un valor mañana reescribiría lo que
#: esta migración dijo ayer. Misma regla que la ventana de `EXTENSION_TOKEN_IDLE_DAYS`
#: al revés: allí el parámetro viaja porque tiene que poder cambiar, aquí la
#: lista se copia porque no.
#:
#: `packages/shared-domain/tests/test_document_kinds.py` cruza las dos copias y
#: falla si se separan.
KINDS = (
    "OPERATOR_REGISTRATION",
    "PILOT_TRAINING_A1_A3",
    "PILOT_COMPETENCE_A2",
    "RADIO_OPERATOR",
    "QUALIFICATION",
    "INSURANCE",
    "OPERATIONS_MANUAL",
    "SAFETY_STUDY",
    "STS_ES_01",
    "STS_ES_02",
    "STS_EU_01",
    "STS_EU_02",
    "STS_DECLARATION",
    "MIR_REQUEST",
    "EARO",
    "OTHER",
    "UNCLASSIFIED",
)

CHECK = "ck_documents_kind"


def upgrade() -> None:
    op.add_column("documents", sa.Column("issuer", sa.String(200)))
    valores = ", ".join(f"'{k}'" for k in KINDS)
    op.execute(
        f'ALTER TABLE "documents" ADD CONSTRAINT {CHECK} CHECK (kind IN ({valores})) NOT VALID'
    )


def downgrade() -> None:
    op.execute(f'ALTER TABLE "documents" DROP CONSTRAINT IF EXISTS {CHECK}')
    op.drop_column("documents", "issuer")
