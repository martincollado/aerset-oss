# SPDX-License-Identifier: AGPL-3.0-or-later
"""Los índices que sostienen la RLS, medidos con el rol de la aplicación (issue #187).

## Lo que se midió, y por qué no valía medirlo de otra manera

Una política de RLS es un predicado que PostgreSQL añade a TODAS las consultas de
esa tabla. No se ve en el SQL que escribe la aplicación, pero **el planificador
sí lo ve**, así que un `EXPLAIN` ejecutado como dueño o superusuario está
explicando otra consulta. El dueño local de este repositorio es superusuario
(`rolsuper`/`rolbypassrls` a `t`, medido), de modo que todo lo de aquí abajo se
midió con un rol `NOSUPERUSER NOBYPASSRLS` y con `app.tenant_id` puesto. El banco
es `scripts/rls_query_audit.py`: siembra en una transacción que siempre revierte,
con **60 tenants** —uno solo haría que la política no descartara nada— y con
48.702 rodajes, 194.806 permisos, 535.726 ítems de checklist, 532.385 filas de
consumo y 18.506 documentos, de los que el tenant medido se lleva 1.500 / 6.000 /
16.500 / 60.000 / 800. Medido el **2026-08-13** en el Postgres 18.4 local.

## El hallazgo: la política se quedaba el índice y el `WHERE` de la aplicación caía a filtro

Ninguna consulta caliente hace hoy un `Seq Scan` — eso también se midió, y es la
respuesta a la primera pregunta de la issue. Lo que sí pasaba es más sutil y solo
se ve en el `EXPLAIN`: en los `selectin` de la lista de rodajes, **el predicado
que añade la RLS se llevaba el `Index Cond` y el `shoot_id IN (…)` que escribe el
ORM se quedaba como `Filter`**::

    Index Scan usando idx_permit_requests_tenant
      Index Cond: (tenant_id = NULLIF(current_setting('app.tenant_id', true), ''))
      Filter:     (shoot_id = ANY ('{…500 uuids…}'))
      Filas leídas y tiradas: 4000

O sea 6.000 filas leídas para devolver 2.000. En `checklist_items` eran 16.500
leídas para devolver 5.500. Con un índice de una sola columna sobre `tenant_id`
no hay manera de hacerlo mejor: el planificador tiene que elegir una de las dos
mitades del predicado, y elige la que tiene índice.

**`idx_permit_requests_shoot` e `idx_checklist_items_shoot` no se usaban.**
Comprobado quitándolos y volviendo a medir: el plan no se movía (x1,0 y x0,9).
Un índice que se quita sin que nada cambie no estaba sosteniendo nada.

## Lo que hace esta migración, con su número

Todas las cifras salen de la MISMA pasada del banco (mejor de cinco por
consulta), para que se puedan sumar entre ellas.

**Y cada cambio se midió poniendo el compuesto Y QUITANDO lo que sobra, a la vez.**
Medir un índice nuevo dejando el viejo en su sitio miente en la dirección cómoda:
el planificador sigue eligiendo el pequeño —le sale más barato de recorrer— y el
compuesto se queda sin estrenar, así que la mejora se lee como «no sirve». Medido
en los dos modos: el compuesto de `permit_requests` **solo** da un 6,1%; el mismo
compuesto **con los sueltos fuera** da un 33,8%.

- **`permit_requests`**: `(tenant_id, shoot_id)`, y fuera los dos sueltos.
  El `selectin` de la lista pasa de **0,527 ms a 0,349 ms (-33,8%)** y las dos
  mitades del predicado entran en el `Index Cond`, así que no queda ni una fila
  leída y tirada (eran 4.000).
- **`checklist_items`**: `(tenant_id, shoot_id)`, y fuera los dos sueltos.
  De **1,222 ms a 0,678 ms (-44,5%)**, y desaparecen las 11.000 filas descartadas.
- **`documents`**: **no se crea nada, se QUITA**. `ix_documents_tenant_id` es
  prefijo estricto de `ix_documents_expiry (tenant_id, expires_on)` y era además
  el que el planificador elegía —por ser más pequeño de recorrer—, dejando sin
  estrenar al compuesto que existía justo para eso: quitando `ix_documents_expiry`
  el plan no se movía (x1,0), o sea que no lo usaba nadie. Sin el suelto, la lista
  de caducidades pasa de **0,072 ms a 0,048 ms (-33,3%)** y lee 194 filas en vez
  de 800. La lección que generaliza: **un índice de sobra no solo ocupa, tapa.**
  (El listado completo de documentos no se mueve: ±5% entre pasadas, o sea ruido.)
- **`usage_events`**: **solo se QUITA.** `ix_usage_events_tenant_id` es prefijo de
  los otros dos (`idx_usage_events_tenant_month` e `ix_usage_events_month`) y no
  lo lee nadie: quitarlo deja `monthly_usage` igual (-1,1%, o sea ruido). Lo que
  sí cambia es la escritura, que es donde se paga un índice en una tabla
  **append-only**: 20.000 altas pasan de **195,3 ms a 164,8 ms (-15,6%)**, el
  mejor de tres. Es la tabla que la issue nombra como sospechosa nº 1 «porque
  solo crece»; lo que la frena hoy no es leerla, es un índice que nadie lee.
- **`shoots`**: `(tenant_id, scheduled_date)` en lugar de `(tenant_id)`.
  **Es el más flojo y se dice**: la lista de rodajes no mejora (+3,3%, dentro del
  ruido — el planificador sigue eligiendo un `Bitmap Scan` y sigue ordenando
  1.500 filas), y lo que sí gana es el cruce de caducidades contra la agenda,
  **de 0,192 ms a 0,145 ms (-24,5%)**. Entra igualmente porque **es
  neutro en número de índices y estrictamente más capaz**: `idx_shoots_tenant`
  es un prefijo del nuevo, así que no se pierde ningún camino, y `scheduled_date`
  es el `ORDER BY` de la pantalla más caliente del producto.

**Comprobado sobre el esquema ya migrado**, que es la medida que de verdad
importa: con la 0083 aplicada y el banco sembrado encima, el `selectin` de
permisos sale a **0,362 ms**, el de checklist a **0,623 ms**, las caducidades a
**0,046 ms** y el cruce contra la agenda a **0,148 ms**, los cuatro con las dos
mitades del predicado dentro del `Index Cond`.

## Ningún `DROP` deja una clave foránea sin índice, y eso se comprobó

Un `ON DELETE CASCADE` sin índice en la columna que referencia recorre la tabla
hija entera por cada fila del padre. Los cinco que toca esto quedan cubiertos por
un índice que ya existe o por el que se crea aquí:

- `permit_requests.shoot_id` → `permit_requests_shoot_id_rule_code_key
  (shoot_id, rule_code)`, que es UNIQUE y lo tiene de prefijo.
- `checklist_items.shoot_id` → `ix_checklist_items_origin (shoot_id, origin, sort)`.
- `permit_requests.tenant_id`, `checklist_items.tenant_id` → los compuestos nuevos.
- `shoots.tenant_id` → `ix_shoots_agenda`.
- `documents.tenant_id` → `ix_documents_expiry`.
- `usage_events.tenant_id` → `ix_usage_events_month`.

## Lo que NO se toca, con su motivo

- **`ix_documents_expires_on (expires_on)`** parece de sobra —toda consulta de
  documentos lleva `tenant_id`, el trabajo del worker incluido, porque ese
  también pone el contexto tenant a tenant—, pero **no se ha medido** y aquí no
  se quita nada por parecerlo. Queda escrito para que alguien lo mida.
- **`ix_point_events_libro (user_id, created_at DESC) WHERE points <> 0`** se
  probó y **se descarta**: el libro mayor de spots ya está sostenido por
  `ix_point_events_user`, que sin él pasa de 0,034 ms a 6,70 ms con `Seq Scan`
  (**x197**), y el índice parcial encima solo daba un +5,9%, que es ruido.
- **`(tenant_id, category, kind, created_at DESC)` en `documents`** se probó para
  ahorrar la ordenación de la lista y dio **+5,5%**: ordenar 800 filas son 101 kB
  de quicksort. Un índice de cuatro columnas por eso no se paga.

## El bloqueo

`CREATE INDEX` y `DROP INDEX` toman un `ACCESS EXCLUSIVE` sobre su tabla. No se
usa `CONCURRENTLY` porque Alembic corre dentro de una transacción y esa forma no
cabe ahí; y no hace falta: **producción tiene hoy 2 rodajes, 6 permisos, 26 ítems
de checklist, 3 documentos y unos cientos de filas de consumo**, así que las
cinco tablas se reindexan en milisegundos. El día que eso deje de ser cierto, un
índice nuevo aquí se crea `CONCURRENTLY` fuera de Alembic.
"""

from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- permit_requests: las dos mitades del predicado, en un solo índice -----
    op.execute(
        "CREATE INDEX ix_permit_requests_tenant_shoot ON permit_requests (tenant_id, shoot_id)"
    )
    op.execute("DROP INDEX IF EXISTS idx_permit_requests_tenant")
    # No se usaba: la clave única (shoot_id, rule_code) ya lo tiene de prefijo.
    op.execute("DROP INDEX IF EXISTS idx_permit_requests_shoot")

    # --- checklist_items: lo mismo ---------------------------------------------
    op.execute(
        "CREATE INDEX ix_checklist_items_tenant_shoot ON checklist_items (tenant_id, shoot_id)"
    )
    op.execute("DROP INDEX IF EXISTS idx_checklist_items_tenant")
    # Cubierto por ix_checklist_items_origin (shoot_id, origin, sort).
    op.execute("DROP INDEX IF EXISTS idx_checklist_items_shoot")

    # --- documents: aquí no se crea nada, se destapa el que ya había -----------
    op.execute("DROP INDEX IF EXISTS ix_documents_tenant_id")

    # --- usage_events: el que frena cada alta de la tabla que solo crece -------
    op.execute("DROP INDEX IF EXISTS ix_usage_events_tenant_id")

    # --- shoots: el mismo índice, con la fecha que ordena la pantalla ----------
    op.execute("CREATE INDEX ix_shoots_agenda ON shoots (tenant_id, scheduled_date)")
    op.execute("DROP INDEX IF EXISTS idx_shoots_tenant")


def downgrade() -> None:
    # Bajar repone exactamente lo que había, con los nombres de la 0001, la 0012
    # y la 0016. No es un no-op: sin esto, subir y bajar dejaría las cinco tablas
    # sin ningún índice sobre `tenant_id`, o sea la RLS sin nada que la sostenga.
    op.execute("CREATE INDEX idx_shoots_tenant ON shoots (tenant_id)")
    op.execute("DROP INDEX IF EXISTS ix_shoots_agenda")

    op.execute("CREATE INDEX ix_usage_events_tenant_id ON usage_events (tenant_id)")
    op.execute("CREATE INDEX ix_documents_tenant_id ON documents (tenant_id)")

    op.execute("CREATE INDEX idx_checklist_items_shoot ON checklist_items (shoot_id)")
    op.execute("CREATE INDEX idx_checklist_items_tenant ON checklist_items (tenant_id)")
    op.execute("DROP INDEX IF EXISTS ix_checklist_items_tenant_shoot")

    op.execute("CREATE INDEX idx_permit_requests_shoot ON permit_requests (shoot_id)")
    op.execute("CREATE INDEX idx_permit_requests_tenant ON permit_requests (tenant_id)")
    op.execute("DROP INDEX IF EXISTS ix_permit_requests_tenant_shoot")
