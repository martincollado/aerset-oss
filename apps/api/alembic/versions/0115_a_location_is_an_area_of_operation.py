# SPDX-License-Identifier: AGPL-3.0-or-later
"""Una localización es una ZONA y no un punto: `location_areas` (#260).

El dueño, 2026-09-09: «cuando hagamos la elección de una localización, que sea una
sección en vez de un punto — un rodaje se hace sobre varios puntos; una
localización puede tener varios puntos o regiones y se calcula en base a eso».

Hasta hoy una localización era `lat`/`lon` y TRES CASILLAS A MANO (`in_ctr`,
`near_aerodrome`, `in_protected_area`) que alimentan el motor de permisos. Un
punto contesta «¿qué hay debajo de este metro cuadrado?»; una grabación se hace
sobre hectáreas, y la pregunta verdadera es **qué parte de la zona cae en qué
zona publicada y cuál es el peor caso de todas**.

## Por qué `geography` y no `geometry`

Porque la pregunta que se hace de esta columna es «cuántos metros cuadrados» y
«qué fracción», y con `geometry(4326)` esas dos respuestas salen en GRADOS
CUADRADOS — un número que no falla, que se puede pintar en una pantalla y que no
significa nada. `protected_areas.geom` es `geometry(MultiPolygon,4326)` porque su
pregunta es de intersección y no de superficie, así que las dos columnas se
cruzan con un `::geometry` explícito y `::geography` de vuelta para medir.

`area_m2` es **GENERADA** (`ST_Area(geom)`) y no calculada por la API por lo
mismo que el `CHECK` del contrato de la 0107: una superficie que escribe el
cliente es una superficie que puede no ser la de la geometría que hay al lado, y
entonces hay dos verdades sobre el mismo polígono. Medido aquí: `ST_Area` sobre
`geography` es `IMMUTABLE`, que es lo que una columna generada exige.

## Un círculo se guarda como POLÍGONO y además conserva su centro y su radio

Las dos cosas, y no es redundancia. El polígono es lo que se intersecta —una
consulta espacial no sabe de círculos—, y el centro con el radio son lo que la
persona DIJO: un buffer de 64 lados vuelto a leer como círculo daría un radio de
299,7 m donde alguien escribió 300, y a la tercera edición sería otro. La forma
que se guarda para calcular no puede ser la que se enseña para editar.

De ahí los dos `CHECK`: un círculo sin centro ni radio no se puede volver a
editar, y un polígono CON centro y radio es un círculo que alguien deformó y del
que quedó una etiqueta mintiendo.

## QUIÉN LEE ESTA TABLA, enumerado antes de encender la RLS

| Quién | Rol | Por dónde |
|---|---|---|
| el estudio, al dibujar y listar sus áreas | app | política de tenant, `SELECT` |
| el estudio, al crear o mover un área | app | política de tenant, `INSERT`/`UPDATE` |
| el estudio, al borrarla | app | política de tenant, `DELETE` |
| la evaluación por región (`GET …/assessment`) | app | política de tenant, `SELECT` |
| el borrado de cuenta | dueño | cascada de `locations` y de `organization` |

**Ningún camino de plataforma y ninguno del worker, y las dos son decisiones.**
El panel no mira dónde graba un estudio, y de los dos trabajos del worker que
tocan `locations` —`spot_suggestions` y `history_export`— el primero lee `lat`/
`lon` para proponer un spot y el segundo hace `LEFT JOIN` por el nombre: ninguno
pregunta por la zona. El día que uno lo haga, esto es `FORCE` sin política de
plataforma, así que contestará **cero filas y ningún error** — que es la trampa
de la casa (#211) y por eso está escrita aquí y no descubierta allí.

`app_delete_account()` NO se toca, y está comprobado y no supuesto: la fila cae
por la clave foránea compuesta cuando cae la localización, y por `tenant_id →
organization` cuando cae la cuenta. No hay ni un byte en ningún bucket colgando
de esta tabla, que es la única razón por la que la 0105 tuvo que ampliarla.

## La clave foránea es COMPUESTA, decimosexta vez — y por eso `locations` estrena UNIQUE

`(location_id, tenant_id) → locations (id, tenant_id)`. Con una FK simple es
escribible un área del tenant A colgando de la localización de B, y borrar la
localización de B se la llevaría **sin pasar por ninguna política**, porque una
acción referencial no pasa por la RLS (medido en la 0039). `locations` no tenía
el `UNIQUE (id, tenant_id)` contra el que apuntar —es de la 0001, anterior a la
disciplina—, así que lo crea esta migración. No cambia ninguna fila: `id` ya es
la clave primaria, de modo que el par no podía repetirse.

## Y las tres casillas dejan de ser SOLO manuales

`conditions_source` dice de dónde salen: `MANUAL` (alguien las marcó, que es lo
único que había hasta hoy y por eso es el valor por omisión de las filas que ya
existen), `MEASURED` (las derivó la evaluación de las áreas) u `OVERRIDE` (la
medida decía una cosa, la persona dice otra). El motor de permisos **sigue
leyendo los tres booleanos y nada más**: su contrato no se mueve, porque quien
firma un vuelo no tiene por qué aprender de dónde vino un dato para que le
apliquen la misma norma.

`OVERRIDE` exige motivo escrito, y eso es un `CHECK` y no una validación de la
API: contradecir a la medida sin decir por qué es exactamente lo que dentro de un
año nadie va a poder explicar. Y al revés — un motivo colgando de una fila
`MEASURED` es un motivo que alguien va a leer como vigente.

Revision ID: 0115
Revises: 0114
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0115"
down_revision = "0114"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: El rol de la aplicación, escrito y no leído de un ajuste: una migración es la
#: foto del esquema en una fecha. Igual que 0098, 0100, 0102, 0104, 0105 y 0107.
_APP_ROLE = "aerset_app"

_TABLE = "location_areas"

#: Las cuatro operaciones que el rol de la aplicación va a intentar, y por tanto
#: las cuatro que la política de tenant tiene que cubrir. `FOR ALL` las cubre de
#: una; están enumeradas para poder COMPROBARLO al final, que es lo que
#: `test_grants_have_a_policy.py` mira desde fuera.
_OPERATIONS = ("SELECT", "INSERT", "UPDATE", "DELETE")

#: Las dos formas que alguien dibuja. Transcritas y no importadas de
#: `aerset_domain.location_areas` **a propósito**: una migración no importa del
#: dominio, porque el dominio se mueve y esto tiene que seguir aplicándose igual a
#: una base que ya lo corrió. Lo cruza `packages/shared-domain/tests/
#: test_location_areas.py`, la disciplina de la 0093, la 0105 y la 0107.
_KINDS = ("circle", "polygon")

#: De dónde salen las tres casillas. Misma transcripción y mismo cruce.
_SOURCES = ("MANUAL", "MEASURED", "OVERRIDE")


def upgrade() -> None:
    conn = op.get_bind()

    # --- Contra qué puede apuntar una FK compuesta ---------------------------
    op.create_unique_constraint("uq_locations_id_tenant", "locations", ["id", "tenant_id"])

    op.create_table(
        _TABLE,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("location_id", UUID(as_uuid=True), nullable=False),
        # Un área tiene NOMBRE porque una zona de actuación son varias y la lista
        # de la pantalla tiene que decir cuál es cuál: «el aparcamiento», «la
        # ladera norte». Sin nombre son tres polígonos idénticos en una tabla.
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("centre_lat", sa.Float(), nullable=True),
        sa.Column("centre_lon", sa.Float(), nullable=True),
        sa.Column("radius_m", sa.Float(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["location_id", "tenant_id"],
            ["locations.id", "locations.tenant_id"],
            ondelete="CASCADE",
            name="fk_location_areas_location",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_location_areas_tenant",
        ),
        sa.CheckConstraint("kind IN " + str(_KINDS), name="ck_location_areas_kind"),
        sa.CheckConstraint("length(btrim(name)) > 0", name="ck_location_areas_named"),
        # Un círculo SIN su centro y su radio no se puede volver a editar: lo que
        # quedaría es un polígono de 64 lados con una etiqueta que dice círculo.
        sa.CheckConstraint(
            "kind <> 'circle' OR ("
            "centre_lat IS NOT NULL AND centre_lon IS NOT NULL "
            "AND radius_m IS NOT NULL AND radius_m > 0)",
            name="ck_location_areas_circle_keeps_its_centre",
        ),
        # Y un polígono CON centro y radio es la mentira simétrica.
        sa.CheckConstraint(
            "kind <> 'polygon' OR (centre_lat IS NULL AND centre_lon IS NULL AND radius_m IS NULL)",
            name="ck_location_areas_polygon_has_no_radius",
        ),
    )
    # `geography` y no `geometry`: ver la cabecera. Se añaden por SQL y no como
    # `sa.Column` porque el tipo es de PostGIS y este proyecto no lleva
    # `geoalchemy2` —`protected_areas` tampoco—, y porque `area_m2` es una columna
    # GENERADA sobre la anterior: tiene que existir `geom` para poder derivarla.
    op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN geom geography(Polygon,4326) NOT NULL")
    op.execute(
        f"ALTER TABLE {_TABLE} ADD COLUMN area_m2 double precision "
        "GENERATED ALWAYS AS (ST_Area(geom)) STORED"
    )

    # El índice espacial. GiST y no BRIN: lo que se pregunta es intersección con
    # unas pocas decenas de filas por estudio, no un barrido ordenado.
    op.execute(f"CREATE INDEX ix_location_areas_geom ON {_TABLE} USING GIST (geom)")
    # El índice que sirve a la pantalla: todas las áreas de UNA localización.
    op.create_index("ix_location_areas_location", _TABLE, ["tenant_id", "location_id"])

    # --- De dónde salen las tres casillas ------------------------------------
    op.add_column(
        "locations",
        sa.Column(
            "conditions_source",
            sa.String(12),
            nullable=False,
            server_default="MANUAL",
        ),
    )
    op.add_column("locations", sa.Column("override_reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_locations_conditions_source",
        "locations",
        "conditions_source IN " + str(_SOURCES),
    )
    # El motivo y el `OVERRIDE` viajan juntos EN LAS DOS DIRECCIONES: sin motivo
    # no hay contradicción que nadie pueda explicar el año que viene, y un motivo
    # sobre una fila medida es un motivo que se lee como vigente y no lo está.
    op.create_check_constraint(
        "ck_locations_override_says_why",
        "locations",
        "(conditions_source = 'OVERRIDE') = (length(btrim(coalesce(override_reason, ''))) > 0)",
    )

    # --- La frontera ---------------------------------------------------------
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")

    # En las DOS direcciones. `FOR ALL` con `USING` y `WITH CHECK`, la forma de
    # `locations` (0001) y de `flight_context` (0107): sin el `WITH CHECK` un
    # `UPDATE` podría mover el área al tenant de otro y no daría ningún error.
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} FOR ALL "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )

    # Ni un `GRANT` explícito: `ALTER DEFAULT PRIVILEGES` (infra/db/init) ya da al
    # rol de la aplicación las cuatro operaciones sobre toda tabla que crea el
    # dueño, y en el clúster lo hace `spec.managed.roles`. Lo que sí se comprueba
    # abajo es que esas cuatro TIENEN política que las case.

    # --- Lo que se lee DE VUELTA --------------------------------------------
    #
    # Una migración que solo comprueba que no ha levantado no comprueba nada
    # (0095, 0098, 0104, 0105, 0107). Ninguna de estas pasa por la RLS excepto la
    # sonda, que fija su propio contexto de tenant.
    forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE relname = :t"),
        {"t": _TABLE},
    ).scalar_one()
    if not forced:
        raise RuntimeError(
            f"{_TABLE} no salió FORCE. Sin FORCE el DUEÑO se salta las políticas, y el "
            "dueño es el worker y el panel: verían la zona de actuación de todos los "
            "estudios."
        )

    for operation in _OPERATIONS:
        has_grant = conn.execute(
            sa.text("SELECT has_any_column_privilege(:r, :t, :op)")
            if operation != "DELETE"
            else sa.text("SELECT has_table_privilege(:r, :t, :op)"),
            {"r": _APP_ROLE, "t": _TABLE, "op": operation},
        ).scalar_one()
        applicable = conn.execute(
            sa.text(
                "SELECT count(*) FROM pg_policies "
                "WHERE tablename = :t AND permissive = 'PERMISSIVE' "
                "  AND cmd IN ('ALL', :op)"
            ),
            {"t": _TABLE, "op": operation},
        ).scalar_one()
        if has_grant and not applicable:
            raise RuntimeError(
                f"{_APP_ROLE} tiene {operation} sobre {_TABLE} y ninguna política "
                "permisiva puede casarlo: PostgreSQL contestaría cero filas y ningún "
                "error, con la fila delante de la consulta (issue #211)."
            )

    # La sonda escribe COMO UN TENANT y no como el rol de migración. En local ese
    # rol es superusuario y `FORCE ROW LEVEL SECURITY` se aparta para él; en el
    # clúster es `NOSUPERUSER NOBYPASSRLS`, así que sin contexto de tenant el
    # `WITH CHECK` de la política rechaza la fila ANTES de que corra ningún
    # `CHECK` — y la sonda falla por el motivo equivocado. Lo aprendió la 0107 en
    # staging (tres PreSync muertos). `set_config(..., true)` es local a la
    # transacción, así que no se escapa nada. Se fija ANTES del savepoint para que
    # deshacerlo no lo deshaga también.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0115', true)"))

    # 1 · Que los dos `CHECK` de la forma MUERDAN, y que muerda EL QUE SE ESPERA.
    #
    # Un `except IntegrityError` a secas pasaría igual **por el motivo
    # equivocado**: el `tenant_id` de la sonda no existe en `organization`, así
    # que la fila tiene una clave foránea esperándola detrás. Un `CHECK` de
    # Postgres se evalúa ANTES que el disparador de una FK, así que el nombre
    # correcto es el que tiene que aparecer, y si aparece el de la FK es que el
    # `CHECK` no vio nada. Es literalmente lo que la 0107 dejó escrito.
    square = "POLYGON((-3.81 43.46, -3.80 43.46, -3.80 43.47, -3.81 43.47, -3.81 43.46))"
    probes = (
        (
            "circle",
            "NULL, NULL, NULL",
            "ck_location_areas_circle_keeps_its_centre",
            "un círculo sin centro ni radio",
        ),
        (
            "polygon",
            "43.46, -3.80, 300",
            "ck_location_areas_polygon_has_no_radius",
            "un polígono con radio",
        ),
        ("polygon", "NULL, NULL, NULL", "ck_location_areas_kind", "una forma que no existe"),
    )
    for i, (kind, extras, expected, why) in enumerate(probes):
        # La tercera sonda es la del vocabulario, y su `kind` tiene que ser uno
        # que NO esté en la lista: se escribe aquí y no arriba para que la tabla
        # de sondas se lea como «tres formas rechazadas» y no como una excepción.
        written = "freehand" if expected == "ck_location_areas_kind" else kind
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_TABLE}"
                        "(tenant_id, location_id, name, kind, geom, "
                        " centre_lat, centre_lon, radius_m) "
                        "VALUES ('sonda-0115', gen_random_uuid(), :n, :k, "
                        f"ST_GeogFromText('{square}'), {extras})"
                    ),
                    {"n": f"sonda {i}", "k": written},
                )
        except sa.exc.ProgrammingError as exc:
            raise RuntimeError(
                f"la sonda «{why}» no llegó al CHECK: {str(exc)[:160]}. Si es «row-level "
                "security policy», el rol de migración no salta la RLS y falta el "
                "contexto de tenant que se fija justo antes de estas sondas."
            ) from exc
        except sa.exc.IntegrityError as exc:
            if expected not in str(exc):
                raise RuntimeError(
                    f"«{why}» fue rechazado, pero NO por {expected}: {str(exc)[:200]}. Una "
                    "sonda que pasa por el motivo equivocado deja la restricción sin "
                    "comprobar."
                ) from exc
            continue
        raise RuntimeError(
            f"entró {why} en {_TABLE}: el CHECK no muerde, y una zona de actuación mal "
            "formada se evalúa sin dar ningún error."
        )

    # 2 · Que `area_m2` sea DE VERDAD la superficie de la geometría, medida.
    #
    # Una columna generada es una promesa hasta que alguien la lee. Esta sonda
    # necesita las claves foráneas de verdad —organización y localización—, así
    # que las crea y deshace el savepoint entero: lo que queda en la base es lo
    # mismo que había.
    with conn.begin_nested() as probe:
        conn.execute(
            sa.text(
                'INSERT INTO "organization"(id, name, slug) '
                "VALUES ('sonda-0115', 'sonda 0115', 'sonda-0115')"
            )
        )
        location_id = conn.execute(
            sa.text(
                "INSERT INTO locations(id, tenant_id, name, environment) "
                "VALUES (gen_random_uuid(), 'sonda-0115', 'sonda', 'RURAL') RETURNING id"
            )
        ).scalar_one()
        measured = conn.execute(
            sa.text(
                f"INSERT INTO {_TABLE}(tenant_id, location_id, name, kind, geom) "
                "VALUES ('sonda-0115', :l, 'sonda', 'polygon', "
                f"ST_GeogFromText('{square}')) RETURNING area_m2"
            ),
            {"l": location_id},
        ).scalar_one()
        # El cuadrado son 0,01° de longitud por 0,01° de latitud a 43,46 N:
        # ~807 m por ~1.112 m, o sea unas 90 ha. Se comprueba el ORDEN DE MAGNITUD
        # y no la cifra, porque lo que esta sonda vigila es que no salgan GRADOS
        # cuadrados (1e-4, el fallo silencioso de `geometry`) ni cero.
        if not (5e5 < measured < 1.5e6):
            raise RuntimeError(
                f"area_m2 salió {measured} para un cuadrado de 0,01° por 0,01°, que son unas "
                "90 hectáreas. Si es del orden de 1e-4 la columna está midiendo GRADOS "
                "cuadrados, que es un número que se puede pintar y no significa nada."
            )
        # Y que el `OVERRIDE` sin motivo no entre, sobre la MISMA localización.
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text("UPDATE locations SET conditions_source = 'OVERRIDE' WHERE id = :l"),
                    {"l": location_id},
                )
        except sa.exc.IntegrityError as exc:
            if "ck_locations_override_says_why" not in str(exc):
                raise RuntimeError(
                    f"el OVERRIDE sin motivo fue rechazado, pero no por su CHECK: {str(exc)[:200]}"
                ) from exc
        else:
            raise RuntimeError(
                "una localización quedó en OVERRIDE sin motivo escrito: contradecir a la "
                "medida sin decir por qué es lo que dentro de un año nadie va a poder "
                "explicar."
            )
        probe.rollback()

    print(
        f"0115 · {_TABLE} FORCE con política en las cuatro operaciones, area_m2 generada "
        f"y medida ({int(measured):,} m² para 0,01° por 0,01°), las tres formas mal hechas "
        "rechazadas por su propio CHECK, y las casillas de locations con procedencia."
    )


def downgrade() -> None:
    # La política, los dos índices y los cuatro `CHECK` se van con la tabla.
    op.drop_table(_TABLE)
    op.drop_constraint("ck_locations_override_says_why", "locations", type_="check")
    op.drop_constraint("ck_locations_conditions_source", "locations", type_="check")
    op.drop_column("locations", "override_reason")
    op.drop_column("locations", "conditions_source")
    op.drop_constraint("uq_locations_id_tenant", "locations", type_="unique")
