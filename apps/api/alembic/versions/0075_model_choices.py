# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qué modelo de Gemini se usa, elegible desde el panel y distinto por plan.

Issue #99. Gemini es el mayor coste medido del producto y `/analitica` (issue
#180) ya enseña ese coste por acción y por plan, así que poder dar modelo barato
al plan bajo y bueno al alto es margen directo. Hasta hoy el nombre vivía en
`GEMINI_MODEL`, en el ConfigMap base: igual para los cuatro planes y a un
despliegue de distancia.

## LA CONTRAPARTIDA, QUE ES LA MITAD DE ESTA MIGRACIÓN

Sacar el modelo del ConfigMap **lo saca de GitOps**. Un cambio en el repositorio
se revisa, queda en el histórico y se revierte; un interruptor en un panel no —
salvo que se registre. Así que la tabla no guarda un ajuste: guarda **el
histórico de las decisiones**, y el valor vigente es la última fila.

**Una sola tabla, y por eso no puede mentir.** La alternativa evidente —una tabla
de ajustes con su tabla de auditoría al lado— tiene dos verdades sobre la misma
cosa, y se separan el día que alguien escriba en una y no en la otra (un `UPDATE`
a mano, una migración de datos, un `ON CONFLICT` mal escrito). Aquí no hay dónde
separarse: **el valor vigente ES la última fila del registro**, así que cambiar
el modelo sin dejar rastro exige borrar historia, no olvidarse de escribirla.

## Lo que lleva cada fila, y por qué `previous_model` no sobra

`changed_by`, `created_at` y `model` contestan «quién, cuándo, a qué».
`previous_model` contesta «de qué», y **no es derivable de la propia tabla**: el
valor efectivo antes del primer cambio no está aquí, viene del código
(`entitlements.PLAN_MODELS`) o, en su día, del ConfigMap. Reconstruirlo dentro de
seis meses significaría saber qué traía el código entonces; escrito en la fila,
la línea del histórico se lee sola. Es la misma razón por la que `usage_events`
congela `unit_prices`: el rastro no puede depender de lo que hoy diga otra cosa.

## Dato de PLATAFORMA, no de tenant

Sin `tenant_id`, sin RLS y con `GRANT SELECT` para `aerset_app`: la misma
figura que `studio_invite` (0028), `permit_rules` y `protected_areas`. Un permiso
de solo lectura es más fuerte que una política, porque no hay nada que puentear —
y esta tabla decide un GASTO, así que la API que atiende a los tenants no puede
poder escribirla ni con un primitivo de escritura de por medio. El `REVOKE`
explícito hace falta: la 0026 dejó un `ALTER DEFAULT PRIVILEGES` que da DML
entero sobre toda tabla nueva.

**No lleva RLS y por eso no le aplica la trampa del `FORCE`** que este
repositorio ha pagado siete veces: el panel conecta como el dueño y aquí no hay
ninguna política que le devuelva cero filas.

## El desempate por `id` no es decorativo

`now()` es la hora de la TRANSACCIÓN, así que dos filas escritas juntas empatan
al microsegundo y un empate no lo ordena nadie: el plan decidiría cuál es «la
última». Ya pasó con `agent_messages` (issue #76), donde el modelo recibía el
turno del revés. `id` es `uuidv7()`, monótono y por FILA, así que
`ORDER BY created_at DESC, id DESC` tiene una respuesta y siempre la misma.

## Y `model` puede ser NULL: es cómo se DESHACE

Una fila con `model IS NULL` significa «vuelve al valor del despliegue», o sea
al que trae `entitlements.PLAN_MODELS`. Sin ese valor, deshacer una elección
obligaría a volver a escribir a mano el nombre que traía el código — que es
copiar una constante a una fila y quedarse con la copia vieja para siempre.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_choices",
        # `uuidv7()` es NATIVO en PG18 y ordena por inserción real, que es
        # justamente lo que desempata a `created_at` (ver la cabecera).
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # `asistente` | `ocr` | `storyboard`. Los valores los enumera
        # `aerset_domain.model_eligibility.SUPERFICIES`; aquí van con `CHECK` para que una
        # superficie inventada sea un error de escritura y no una fila que no lee
        # nadie — el modo de fallo silencioso de esta tabla sería justo ese.
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column("plan", sa.Text(), nullable=False),
        # NULL = vuelve al valor del código. Ver la cabecera.
        sa.Column("model", sa.Text(), nullable=True),
        # El valor EFECTIVO justo antes de esta fila, incluido cuando venía del
        # código. No se puede derivar de esta tabla; ver la cabecera.
        sa.Column("previous_model", sa.Text(), nullable=True),
        # La dirección de quien lo cambió desde el panel. Texto y no una FK a
        # `user`, igual que `studio_invite.invited_by`: quien administra la
        # plataforma está en `BACKOFFICE_ALLOWED_EMAILS`, que es configuración, y
        # no tiene por qué existir como fila.
        sa.Column("changed_by", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "surface IN ('asistente', 'ocr', 'storyboard')", name="ck_model_choices_surface"
        ),
        sa.CheckConstraint(
            "plan IN ('FREE', 'BASIC', 'PRO', 'EXPERT')", name="ck_model_choices_plan"
        ),
    )
    # La consulta caliente es «¿qué modelo le toca a este plan?», y corre en cada
    # llamada al asistente. El índice deja la respuesta en la primera fila de
    # cada grupo, con el mismo orden que usa el `DISTINCT ON` de la aplicación.
    op.execute(
        "CREATE INDEX ix_model_choices_vigente "
        "ON model_choices (plan, surface, created_at DESC, id DESC)"
    )
    # La API LEE y no escribe jamás: escribe el panel, como dueño. Sin el REVOKE
    # explícito la tabla nace con DML entero para `aerset_app` (0026), y
    # entonces un primitivo de escritura en la API de tenant permitiría cambiar
    # el modelo con el que se atiende a TODOS los planes — un gasto, decidido
    # desde el sitio con más superficie expuesta del producto.
    op.execute("GRANT SELECT ON model_choices TO aerset_app")
    op.execute("REVOKE INSERT, UPDATE, DELETE ON model_choices FROM aerset_app")


def downgrade() -> None:
    op.drop_table("model_choices")
