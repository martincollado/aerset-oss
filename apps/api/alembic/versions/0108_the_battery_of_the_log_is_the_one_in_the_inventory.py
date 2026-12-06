# SPDX-License-Identifier: AGPL-3.0-or-later
"""La batería del registro es la del inventario, y lo que dijo de sí misma se guarda (#245).

La 0105 guardó los cinco números de serie que el registro trae, y el de la batería
se quedó ahí: una cadena en una columna, al lado de una tabla `equipment` que tiene
esa misma cadena escrita a mano en `serial`. Nadie las cruzaba. Esta migración las
cruza, guarda lo que el registro dice de la SALUD de ese paquete, y añade la tabla
de etiquetas por vuelo.

## Lo que el registro trae de verdad, MEDIDO antes de escribir una columna

Los treinta y cinco registros reales del dueño (2022-10 a 2026-05, un Mini 3 Pro)
se descifraron contra DJI el **2026-09-09** y se recorrieron registro a registro
para esto. De la mitad CRUDA salen tres variantes de `SmartBatteryGroup`:

| variante | por registro | lo único que trae ella |
|---|---|---|
| `SmartBatteryStatic` | **1** | `designed_capacity`, `loop_times`, `full_voltage`, `battery_life`, `battery_type`, un `serial_number` ENTERO |
| `SmartBatteryDynamic` | ~850 | `full_capacity`, `remained_capacity`, `temperature`, `capacity_percent` |
| `SmartBatterySingleVoltage` | ~835 | `cell_voltages` |

Las dos últimas ya las guarda la 0105 dentro del blob (`batteryFullCapacity`,
`batteryTemp`, `cellVoltageN`), así que **lo que estas columnas añaden es la
primera fila**: los ciclos y la capacidad de diseño, que no están en ningún otro
sitio, más los dos máximos por vuelo que hoy solo se pueden saber descomprimiendo
la telemetría de un vuelo entero.

## LA TRAMPA, y es la razón de que esto esté escrito aquí

`designed_capacity`, `full_voltage` y `loop_times` son **punto fijo x256**,
mientras `SmartBatteryDynamic.full_capacity` en el mismo registro es mAh a pelo.
Medido sobre los treinta y cinco:

    designed_capacity    627.200 → 2.450 mAh   (el paquete 2S del Mini 3 Pro)
    designed_capacity    985.600 → 3.850 mAh   (el paquete Plus)
    full_voltage       1.889.280 → 7.380 mV
    loop_times  0 · 256 · 512 · 768 · 1.024 · 1.536 · 2.048 → 0 · 1 · 2 · 3 · 4 · 6 · 8

Los ocho valores distintos de `loop_times` son múltiplos exactos de 256 y, para la
batería que aparece en quince de los registros, la sucesión **SUBE con el
calendario** (0 en 2022-10, 8 en 2026-05). Un campo de bits no hace eso. Guardar
el número crudo habría puesto «2.048 ciclos» y «627 Ah» en una pantalla de
mantenimiento: cifras 256 veces lo que midió el instrumento, la misma familia de
fallo que leer `details.videoTime` como segundos. El divisor vive en
`djilog.BATTERY_FIXED_POINT` y el que convierte es el dominio, no esta tabla.

## Lo que esta flota NO trae, dicho en voz alta

- **`battery_life` vale 0 en 34 de 34** registros con fila estática. Así que el
  «% de vida» que el paquete declara **no se publica**: la salud se calcula
  `plena / diseñada`, que sí está medida.
- **`SmartBatteryStatic.serial_number` es un ENTERO** (62.293, 40.533, …) y no es
  el número que se lee en la pegatina. El alfanumérico está en `recover.batterySn`
  (`52XPK82CA20LCJ`), que es lo que `flights.battery_sn` ya guarda desde la 0105 y
  por tanto lo que se cruza con el inventario.
- **Uno de los treinta y cinco no trae `SmartBatteryStatic` ninguna**, así que sus
  ciclos y su capacidad de diseño salen a `NULL`. De ahí que las dos columnas sean
  anulables y de ahí, sobre todo, que **la salud en % NO se guarde**: un porcentaje
  al que le falta el denominador es un nulo que se lee como un cero, y «0 % de
  salud» es la única cifra de esta pantalla que manda a alguien a comprar una
  batería que está bien. La deriva `djilog.BatteryHealth.health_pct`.

## Por qué `battery_id` Y `battery_sn`, las dos

El número de serie es una MEDIDA y no cambia nunca; el enlace es una afirmación
sobre nuestro inventario de hoy y se puede corregir, deshacer, o llegar meses
tarde —cuando alguien por fin dé de alta el paquete—. Derivar uno del otro en cada
lectura habría metido un `JOIN` contra un `varchar` en toda pantalla que lista
vuelos, y una batería reserializada habría cambiado en silencio de qué vuelos era.

`ON DELETE SET NULL` y no `RESTRICT`, al contrario que `equipment_id`: un vuelo no
puede existir sin la aeronave con la que se voló, y puede perfectamente existir
después de que la batería se haya tirado — que es el final normal de una batería y
no puede ser el motivo de que no se pueda borrar del inventario.

**La clave foránea es COMPUESTA**, decimosexta vez: `(battery_id, tenant_id) →
equipment (id, tenant_id)`, contra el `UNIQUE` `uq_equipment_id_tenant`. Con una
simple es escribible un vuelo del tenant A apuntando a la batería de B, y borrar
esa batería pondría el `NULL` **sin pasar por ninguna política**, porque una acción
referencial no pasa por la RLS (medido en la 0039).

## El relleno de lo ya guardado, que es determinista y por eso se hace aquí

`UPDATE ... FROM equipment` casando `serial` con `battery_sn` dentro del MISMO
tenant. No es una reclasificación como la que la 0066 se negó a hacer: allí había
que adivinar qué acreditaba un PDF, aquí se compara una cadena con la misma cadena.
Lo que no hace es inventar filas de inventario: un SN que no está dado de alta se
queda sin enlazar, y la propuesta de importación lo DICE
(`FlightImportJobOut.battery_in_inventory`) para que la pantalla lo pinte.

## `flight_tags`: por qué una tabla y no un `text[]`

Porque `GET /v1/flights?tag=` filtra por una, y un filtro sobre una columna array
o recorre todos los vuelos o necesita un GIN que luego hay que mantener a la par de
un `CHECK` que no se puede escribir sobre los elementos de un array. Y porque cada
etiqueta necesita su `kind`: **`auto` es una afirmación sobre lo que midió el
registro** —una reimportación tiene que poder volver a escribirla— y **`manual` es
la palabra de una persona sobre su propio vuelo**, que nada puede sobrescribir. Con
un array, «sustituir las manuales y dejar las automáticas» es leer, filtrar y
reescribir la columna entera, o sea una carrera con la siguiente importación.

Una etiqueta manual **no puede tomar un nombre automático** (lo comprueba la ruta,
no la base: el vocabulario automático vive en el dominio y una migración no importa
del dominio). Si pudiera, el siguiente `confirm` la adoptaría como suya.

## QUIÉN LEE LO NUEVO, enumerado antes de encender la RLS

| Quién | Rol | Por dónde |
|---|---|---|
| el estudio, en el libro de vuelo y en Equipo | app | política de tenant de `flights` (0010) y de `flight_tags`, `SELECT` |
| el estudio, al confirmar una importación | app | `UPDATE` sobre `flights` (permiso de TABLA, ver la comprobación del final) e `INSERT` en `flight_tags` |
| el estudio, al etiquetar a mano | app | `INSERT` / `DELETE` sobre `flight_tags`, política de tenant |
| la exportación del libro | app | la misma política; las cinco columnas nuevas entran en `EXPORT_COLUMNS` |
| **el aviso de baterías** (`battery_health_sweep`) | dueño | fija `app.tenant_id` por estudio, igual que `document_expiry`, y escribe en `notifications` |
| el borrado de cuenta | dueño | cascada de `flights` y de `organization` |

**No hay política de plataforma y no es un olvido.** El barrido de baterías NO es
como el importador: aquel reclama de una cola que es de todos los estudios a la
vez y por eso necesita las definidoras `app_platform_*` con el interruptor de la
0052; este recorre tenant a tenant fijando `app.tenant_id`, que es exactamente la
forma de `document_expiry`, y con ella la política de tenant ya le abre las filas.
Con `FORCE` y sin política de plataforma, un `SELECT` liso del dueño sobre
`flight_tags` devuelve cero filas y ningún error — que es lo correcto, porque nadie
tiene que hacer ese `SELECT`.

## `app_confirm_flight_import` NO se toca, y es una decisión

El encargo de esta oleada decía que la definidora rellenara `battery_id`. No lo
hace, y el motivo es que **no hace falta ningún privilegio para ello**: el rol de
la aplicación tiene `SELECT` sobre `equipment` por su política de tenant y `UPDATE`
de TABLA sobre `flights`, así que el enlace lo escribe la misma sentencia que ya
escribe las nueve columnas de la 0105 (`_DJI_FLIGHT_COLUMNS`) — un solo escritor de
la fila del vuelo, que es la ruta. Lo que la definidora tiene que hacer es lo que
la 0105 le dio y la 0106 le amplió: cerrar el trabajo, comprobando el tenant a mano
porque el interruptor le deja ver todas las filas. Reescribir una definidora de la
que cuelga toda la importación para no ganar ni un permiso es riesgo sin premio.

Revision ID: 0108
Revises: 0107
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0108"
down_revision = "0107"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: El rol de la aplicación, escrito y no leído de un ajuste: una migración es la
#: foto del esquema en una fecha. Igual que 0098, 0100, 0102, 0104, 0105 y 0107.
_APP_ROLE = "aerset_app"

_TAGS = "flight_tags"

#: Las cinco columnas de salud, en el orden en el que se leen en una pantalla.
#: Los nombres son los del `DjiFlightSummary` y los de la propuesta: si divergen,
#: la confirmación falla en voz alta con un `UndefinedColumn` en vez de escribir
#: media fila (la razón que `_DJI_FLIGHT_COLUMNS` tiene escrita).
_HEALTH_COLUMNS = (
    "battery_cycles",
    "battery_full_capacity_mah",
    "battery_designed_capacity_mah",
    "battery_max_cell_deviation_v",
    "battery_max_temperature_c",
)

#: Los dos valores de `flight_tags.kind`. Ver la cabecera: no son intercambiables.
_TAG_KINDS = ("auto", "manual")

#: La forma de una etiqueta, TRANSCRITA de `djilog.TAG_PATTERN` a propósito: una
#: migración no importa del dominio, porque el dominio se mueve y esto tiene que
#: seguir aplicándose igual a una base que ya lo corrió. Lo cruza
#: `packages/shared-domain/tests/test_flight_tags.py`, la disciplina de la 0093 con
#: las diecinueve comunidades y de la 0107 con el contrato del contexto.
_TAG_PATTERN = "^[a-z0-9][a-z0-9_.-]{0,39}$"

#: Las cuatro operaciones que el rol de la aplicación va a intentar sobre las
#: etiquetas, y por tanto las cuatro que la política tiene que cubrir. `FOR ALL`
#: las cubre de una; están enumeradas para poder COMPROBARLO al final, que es lo
#: que `test_grants_have_a_policy.py` mira desde fuera.
_OPERATIONS = ("SELECT", "INSERT", "UPDATE", "DELETE")


def _quoted(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    conn = op.get_bind()

    # --- 1 · La batería del registro, cruzada con el inventario --------------
    op.add_column("flights", sa.Column("battery_id", UUID(as_uuid=True), nullable=True))
    # **`SET NULL (battery_id)` con la columna ENTRE PARÉNTESIS, y esto es lo que
    # hay que leer despacio.** Un `ON DELETE SET NULL` sobre una clave COMPUESTA
    # pone a nulo TODAS las columnas que referencian — `tenant_id` incluida — y
    # `flights.tenant_id` es `NOT NULL`: o sea que borrar una batería del inventario
    # daba un 500 con `null value in column "tenant_id"`, y la operación normal es
    # tirar una batería vieja. Lo cazó `test_deleting_a_battery_from_the_inventory_
    # keeps_the_flights` en la primera pasada, y por eso ese test existe.
    #
    # La lista de columnas del `SET NULL` es de PostgreSQL 15 en adelante; esta base
    # es la 18. Se escribe con SQL a pelo porque `op.create_foreign_key` no tiene
    # forma de expresarla.
    op.execute(
        "ALTER TABLE flights ADD CONSTRAINT fk_flights_battery "
        "FOREIGN KEY (battery_id, tenant_id) REFERENCES equipment (id, tenant_id) "
        "ON DELETE SET NULL (battery_id)"
    )
    # El índice es de la pantalla de Equipo: «la serie de esta batería» es
    # `WHERE battery_id = ?`, y sin él es un recorrido del libro entero. Parcial,
    # porque la enorme mayoría de las filas no tienen batería enlazada (un vuelo
    # tecleado no la tiene, y uno importado solo si el SN estaba dado de alta).
    op.create_index(
        "ix_flights_battery",
        "flights",
        ["battery_id", "flown_on"],
        postgresql_where=sa.text("battery_id IS NOT NULL"),
    )

    # --- 2 · Lo que el paquete dijo de sí mismo ------------------------------
    op.add_column("flights", sa.Column("battery_cycles", sa.Integer(), nullable=True))
    op.add_column("flights", sa.Column("battery_full_capacity_mah", sa.Integer(), nullable=True))
    op.add_column(
        "flights", sa.Column("battery_designed_capacity_mah", sa.Integer(), nullable=True)
    )
    op.add_column(
        "flights", sa.Column("battery_max_cell_deviation_v", sa.Numeric(4, 3), nullable=True)
    )
    op.add_column(
        "flights", sa.Column("battery_max_temperature_c", sa.Numeric(4, 1), nullable=True)
    )

    # Los `CHECK` se añaden `NOT VALID` y se VALIDAN acto seguido, y las dos mitades
    # tienen su motivo:
    #
    # - `NOT VALID` primero porque es la forma que no toma un `ACCESS EXCLUSIVE`
    #   largo sobre `flights` — la que la 0066 eligió para `documents.kind`.
    # - **Y `VALIDATE` inmediatamente después porque aquí no puede violarlos NADIE**:
    #   las cinco columnas se acaban de crear en esta misma transacción y valen
    #   `NULL` en todas las filas, así que la validación recorre una tabla en la que
    #   la restricción es trivialmente cierta y toma un `SHARE UPDATE EXCLUSIVE`, que
    #   no bloquea ni lecturas ni escrituras normales.
    #
    # Dejarlas sin validar habría sido una restricción que solo promete algo sobre lo
    # nuevo mientras lo viejo no se ha contado — y lo viejo aquí no existe. Es lo que
    # `test_validated_constraints.py` mira desde fuera, y tiene razón: una
    # restricción `NOT VALID` para siempre es una restricción que nadie ha comprobado.
    #
    # Cada uno rechaza una cifra que ya se ha visto una vez en este producto:
    # un contador negativo, una capacidad de cero —que es la que un `int(0)` de un
    # campo ausente escribiría, y que haría `health_pct` dividir por cero—, y una
    # desviación de celdas de varios voltios, que es lo que sale de comparar una
    # celda viva contra un cero (ver `djilog._CELL_ALIVE_V`).
    for column, condition in (
        ("battery_cycles", "battery_cycles >= 0"),
        ("battery_full_capacity_mah", "battery_full_capacity_mah > 0"),
        ("battery_designed_capacity_mah", "battery_designed_capacity_mah > 0"),
        (
            "battery_max_cell_deviation_v",
            "battery_max_cell_deviation_v >= 0 AND battery_max_cell_deviation_v < 1",
        ),
        (
            "battery_max_temperature_c",
            "battery_max_temperature_c > -50 AND battery_max_temperature_c < 150",
        ),
    ):
        op.execute(
            f"ALTER TABLE flights ADD CONSTRAINT ck_flights_{column} "
            f"CHECK ({column} IS NULL OR ({condition})) NOT VALID"
        )
        op.execute(f"ALTER TABLE flights VALIDATE CONSTRAINT ck_flights_{column}")

    # --- 3 · El relleno de lo ya guardado -----------------------------------
    #
    # Determinista y por eso aquí: se compara una cadena con la misma cadena,
    # dentro del mismo tenant. Ver la cabecera. `e.serial <> ''` porque una cadena
    # vacía en el inventario casaría con cualquier registro sin batería si algún
    # día `battery_sn` llegara vacío en vez de nulo.
    linked = conn.execute(
        sa.text(
            """
            UPDATE flights f
               SET battery_id = e.id
              FROM equipment e
             WHERE e.tenant_id = f.tenant_id
               AND e.category = 'BATTERY'
               AND e.serial IS NOT NULL
               AND e.serial <> ''
               AND e.serial = f.battery_sn
               AND f.battery_sn IS NOT NULL
               AND f.battery_id IS NULL
            """
        )
    ).rowcount

    # --- 4 · Las etiquetas ---------------------------------------------------
    op.create_table(
        _TAGS,
        sa.Column(
            "id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
        ),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("flight_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tag", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(6), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_tags_flight",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["organization.id"], ondelete="CASCADE", name="fk_flight_tags_tenant"
        ),
        # Un vuelo no puede llevar dos veces la misma palabra, la escriba quien la
        # escriba. Es además lo que hace que `ON CONFLICT DO NOTHING` sea la forma
        # correcta para el importador: reconfirmar el mismo registro no escribe una
        # segunda fila.
        sa.UniqueConstraint("flight_id", "tag", name="uq_flight_tags_flight_tag"),
        sa.CheckConstraint(f"kind IN ({_quoted(_TAG_KINDS)})", name="ck_flight_tags_kind"),
        # La forma, en la base y no solo en la ruta. Sin esto una etiqueta con un
        # espacio o una mayúscula entra sin dar error y luego `?tag=` no la
        # encuentra nunca: el fallo más silencioso que puede tener un filtro.
        sa.CheckConstraint(f"tag ~ '{_TAG_PATTERN}'", name="ck_flight_tags_shape"),
    )
    op.create_index("ix_flight_tags_tenant", _TAGS, ["tenant_id"])
    # La consulta del filtro: «los vuelos de este estudio con esta etiqueta».
    op.create_index("ix_flight_tags_tag", _TAGS, ["tenant_id", "tag"])

    # --- La frontera ---------------------------------------------------------
    op.execute(f"ALTER TABLE {_TAGS} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TAGS} FORCE ROW LEVEL SECURITY")

    # En las DOS direcciones. `FOR ALL` con `USING` y `WITH CHECK`, la forma de
    # `flights` (0010) y de las cuatro tablas de la 0105: sin el `WITH CHECK` un
    # `UPDATE` podría mover la fila al tenant de otro y no daría ningún error.
    op.execute(
        f"CREATE POLICY {_TAGS}_tenant_isolation ON {_TAGS} FOR ALL "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )

    # Ni un `REVOKE` y ninguna política de plataforma, y las dos son decisiones.
    # Las cuatro operaciones que la 0026 reparte a toda tabla nueva son las cuatro
    # que el estudio necesita aquí: lee sus etiquetas, escribe las manuales, las
    # borra, y el importador escribe las automáticas por el mismo rol. Lo de fuera
    # del estudio está en la tabla de la cabecera.

    # --- Lo que se lee DE VUELTA --------------------------------------------
    #
    # Cinco comprobaciones porque contestan cinco preguntas distintas, y una
    # migración que solo comprueba que no ha levantado no comprueba nada (0095,
    # 0098, 0104, 0105, 0107).

    # 1 · `FORCE`, o el dueño se salta las políticas.
    forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE relname = :t"), {"t": _TAGS}
    ).scalar_one()
    if not forced:
        raise RuntimeError(
            f"{_TAGS} no salió FORCE. Sin FORCE el DUEÑO se salta las políticas, y el dueño "
            "es el worker y el panel: verían las etiquetas de todos los estudios."
        )

    # 2 · Que la política CUBRA lo que el rol puede intentar. Es la pregunta de
    # `test_grants_have_a_policy.py` («un GRANT sin política que lo case es un cero
    # silencioso»), hecha aquí para que la migración no deje la trampa puesta.
    for operation in _OPERATIONS:
        has_grant = conn.execute(
            sa.text("SELECT has_any_column_privilege(:r, :t, :op)")
            if operation != "DELETE"
            else sa.text("SELECT has_table_privilege(:r, :t, :op)"),
            {"r": _APP_ROLE, "t": _TAGS, "op": operation},
        ).scalar_one()
        applicable = conn.execute(
            sa.text(
                "SELECT count(*) FROM pg_policies WHERE tablename = :t "
                "AND permissive = 'PERMISSIVE' AND cmd IN ('ALL', :op)"
            ),
            {"t": _TAGS, "op": operation},
        ).scalar_one()
        if has_grant and not applicable:
            raise RuntimeError(
                f"{_APP_ROLE} tiene {operation} sobre {_TAGS} y ninguna política permisiva "
                "puede casarlo: PostgreSQL contestaría cero filas y ningún error, con la "
                "fila delante de la consulta (issue #211)."
            )
        if operation != "DELETE" and not has_grant:
            raise RuntimeError(
                f"{_APP_ROLE} NO tiene {operation} sobre {_TAGS}. La 0026 lo reparte a toda "
                "tabla nueva, así que si falta es que algo lo revocó: el estudio no podría "
                "etiquetar sus vuelos y la ruta contestaría un 500 por permisos."
            )

    # 3 · Que el rol pueda escribir las CINCO columnas nuevas de `flights`.
    #
    # **Esta es la comprobación que no se puede saltar**, y el motivo es la 0105:
    # allí se revocó el `INSERT` de tabla sobre `flight_import_jobs` y se concedió
    # por COLUMNA. Un `GRANT` por columna no se estira a una columna que llega
    # después, así que una tabla en ese régimen se queda sin permiso sobre lo nuevo
    # **y el síntoma es un `permission denied` en la confirmación de un vuelo**, no
    # aquí. `flights` NO está en ese régimen —tiene los cuatro permisos de tabla—,
    # y eso es justo lo que hay que comprobar en vez de suponer.
    for column in ("battery_id", *_HEALTH_COLUMNS):
        allowed = conn.execute(
            sa.text("SELECT has_column_privilege(:r, 'flights', :c, 'UPDATE')"),
            {"r": _APP_ROLE, "c": column},
        ).scalar_one()
        if not allowed:
            raise RuntimeError(
                f"{_APP_ROLE} no puede UPDATE flights.{column}. La confirmación de una "
                "importación escribe esa columna en la misma sentencia que las nueve de la "
                "0105, así que sin el permiso el vuelo no se crea — y el fallo aparecería en "
                "la petición de un piloto y no en esta migración."
            )

    # 4 · Que los dos `CHECK` de la etiqueta MUERDAN, y que muerda EL QUE SE
    # ESPERA. Escritos y no comprobados serían dos frases; y comprobarlos con un
    # `except IntegrityError` a secas pasaría **por el motivo equivocado**, porque
    # el `tenant_id` de la sonda no existe en `organization` y hay una clave
    # foránea esperando detrás. Un `CHECK` se evalúa antes que el disparador de una
    # FK, así que el nombre correcto es el que tiene que aparecer. Es la sonda de
    # la 0107, aplicada a otra tabla.
    #
    # **Y la sonda del `kind` se cambió porque la primera pasaba por el motivo
    # equivocado, que es exactamente lo que estas líneas existen para evitar.** Con
    # `'automatica'` la que salta es la ANCHURA de la columna
    # (`StringDataRightTruncationError` sobre un `varchar(6)`), que además llega
    # como `DBAPIError` y no como `IntegrityError`: la migración se caía en vez de
    # comprobar nada. El valor equivocado que un cliente manda de verdad cabe en
    # seis caracteres —el enum en mayúsculas— y es ese el que tiene que rebotar
    # contra el `CHECK`.
    probes = (
        ("Etiqueta CON MAYÚSCULAS", "auto", "ck_flight_tags_shape", "con mayúsculas"),
        ("dos palabras", "auto", "ck_flight_tags_shape", "con un espacio"),
        ("_empieza-por-guion", "auto", "ck_flight_tags_shape", "que no empieza por letra"),
        ("valida", "AUTO", "ck_flight_tags_kind", "con el kind en mayúsculas"),
    )
    # The probe writes as a TENANT: in the cluster the migration role is
    # NOSUPERUSER NOBYPASSRLS, so under FORCE RLS the policy's WITH CHECK refuses
    # the row before any CHECK runs and the probe fails for the wrong reason —
    # exactly what killed the 0107 hook (d339714) and, on 2026-09-09, this one.
    # Transaction-local, so nothing leaks past the migration.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0108', true)"))
    for tag, kind, expected, why in probes:
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_TAGS}(tenant_id, flight_id, tag, kind) "
                        "VALUES ('sonda-0108', gen_random_uuid(), :tag, :kind)"
                    ),
                    {"tag": tag, "kind": kind},
                )
        except sa.exc.IntegrityError as exc:
            if expected not in str(exc):
                raise RuntimeError(
                    f"la etiqueta {why} fue rechazada, pero NO por {expected}: "
                    f"{str(exc)[:200]}. Una sonda que pasa por el motivo equivocado deja la "
                    "restricción sin comprobar."
                ) from exc
            continue
        raise RuntimeError(
            f"una etiqueta {why} entró en {_TAGS}: el CHECK no muerde, y una etiqueta que "
            "`?tag=` no puede encontrar nunca es el fallo más silencioso de un filtro."
        )

    # 5 · Que la clave foránea de la batería sea la COMPUESTA y no una simple.
    # Escrita con `create_foreign_key` y dos columnas, sí — y lo que se comprueba
    # es lo que quedó en el catálogo, que es la única versión que protege algo.
    keyed = conn.execute(
        sa.text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'fk_flights_battery'"
        )
    ).scalar_one_or_none()
    if not keyed or "tenant_id" not in keyed:
        raise RuntimeError(
            "fk_flights_battery no lleva `tenant_id`: con una clave simple es escribible un "
            f"vuelo apuntando a la batería de otro estudio, y el `SET NULL` de un borrado "
            f"cruzaría la frontera sin pasar por ninguna política (medido en la 0039). "
            f"Quedó: {keyed}"
        )

    print(
        f"0108 · flights gana battery_id (FK compuesta, SET NULL) y {len(_HEALTH_COLUMNS)} "
        f"columnas de salud con CHECK; {linked} vuelo(s) ya guardado(s) enlazado(s) por "
        f"número de serie; {_TAGS} FORCE con política en las cuatro operaciones y las dos "
        "sondas del CHECK muerden."
    )


def downgrade() -> None:
    # La política, los índices y los dos `CHECK` se van con la tabla.
    op.drop_table(_TAGS)

    for column in ("battery_id", *_HEALTH_COLUMNS):
        op.execute(f"ALTER TABLE flights DROP CONSTRAINT IF EXISTS ck_flights_{column}")
    op.drop_index("ix_flights_battery", table_name="flights")
    op.drop_constraint("fk_flights_battery", "flights", type_="foreignkey")
    for column in ("battery_id", *_HEALTH_COLUMNS):
        op.drop_column("flights", column)
