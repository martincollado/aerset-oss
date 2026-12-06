# SPDX-License-Identifier: AGPL-3.0-or-later
"""El contexto de un vuelo se calcula UNA vez y se guarda, porque parte de él caduca (#244).

La 0105 guardó lo que la aeronave MIDIÓ. Esta guarda lo que la plataforma sabe de
ese mismo vuelo y la aeronave no: qué zonas UAS cubría el track, qué NOTAM podían
alcanzarlo, qué espacios protegidos atravesó y de quién son, cómo se compara la
altura volada con el límite del punto, qué terreno y qué obstáculos había debajo,
y qué tiempo y qué Kp hacía a esa hora.

## Por qué es una TABLA y no un cálculo en cada lectura

Porque una de las fuentes **no se puede volver a preguntar**, y está medido. El
servicio de NOTAM de ENAIRE publica solo los que están en vigor: el 2026-09-08 se
midió la capa UAS entera — **823 NOTAM y NINGUNO caducado**, el primer fin de
vigencia seis minutos después de la medición. O sea que lo que estaba en vigor el
día de un vuelo y ha caducado desde entonces no está en ninguna fuente que
tengamos, y la única forma de que ese dato exista mañana es haberlo escrito hoy.

Lo demás se guarda por la misma razón por la que se guarda una proyección: son
seis llamadas a terceros por vuelo y una pantalla se abre muchas veces. Pero la
razón que lo decide es la de arriba, y por eso la fila es **el registro de una
consulta con su fecha** (`computed_at`) y no una caché: una caché se puede tirar.

## `POST …/context/recompute` existe, y por eso hace falta `version`

Volver a calcular es legítimo —la primera vez pudo fallar la mitad de las
secciones— y a la vez es lo que hace que dos filas de esta tabla puedan no ser
comparables. `version` es la versión del CÁLCULO: sube cuando cambia lo que
calculamos aunque los nombres de los campos no cambien (una fuente nueva, otro
paso de muestreo, una comparación corregida). El contrato del DOCUMENTO viaja
dentro del `payload` (`contract`), que es la pregunta de un cliente y no la
nuestra. Dos números porque son dos preguntas: «¿puedo leer esto?» y «¿merece la
pena conservar esta fila?».

## EL ESQUEMA DEL `payload`, que es el contrato con la hoja de vuelo y con la web

Escrito aquí entero **a propósito**: `apps/web/src/lib/replay/context.ts` lo
normaliza y la hoja de vuelo v2 lee esta columna, y ninguno de los dos importa el
modelo Pydantic. Un contrato que solo existe en un `class` es un contrato que se
mueve sin que nadie lo lea.

    {
      "contract": "flight_context.v1",
      "sections": {
        "window":  {"available": true, "reason_key": null|str, "sources": [],
                    "date": "2026-05-14", "start": "10:12"|null, "end": "10:18"|null,
                    "duration_min": 6|null,
                    "start_utc": "…+00:00"|null, "end_utc": "…+00:00"|null,
                    "max_height_m_agl": 118.5|null},
        "track":   {"available": true, "reason_key": null|str, "sources": [],
                    "source": "telemetry"|"polyline",
                    "point_count": 4323, "sampled": 42, "step_m": 100.0,
                    "length_m": 4180},
        "zones":   {"available": bool, "reason_key": null|str, "sources": [...],
                    "zones": [{"name","identifier","kind","lower_limit","upper_limit",
                               "message","updated_at","rings",
                               "segments":[{"from_index","to_index","from_t_ms","to_t_ms"}],
                               "samples_inside": int}]},
        "notam":   {"available": bool, "reason_key": null|str, "sources": [...],
                    "partial": bool,
                    "notams": [{"notam_id","valid_from","valid_to","lower_text",
                                "upper_text","text","notes":[...],
                                "period","schedule","height"}]},
        "protected_areas": {"available": bool, "reason_key": null|str, "sources": [...],
                    "areas": [{"name","designation","designation_code","authority",
                               "region","segments":[...],"samples_inside": int}]},
        "height":  {"available": bool, "reason_key": null|str, "sources": [...],
                    "limit_m": 120.0, "limit_basis": "CATALOGUE"|"ZONE",
                    "limit_zone": null|str, "height_max_m": 118.5|null,
                    "max_allowed_height_m": null, "go_home_height_m": null,
                    "flags": {"out_of_limit": bool, "near_height_limit": bool,
                              "near_distance_limit": bool, "limit_reached_events": int}},
        "terrain": {"available": bool, "reason_key": null|str, "sources": [...],
                    "elevation_m": 12.0|null,
                    "samples": [{"index","t_ms","lat","lon","ground_m","height_m","amsl_m"}],
                    "obstacles": {"available": bool, "reason_key": null|str,
                                  "buffer_m": 500, "total": int,
                                  "obstacles": [{"kind","name","top_m","height_m",
                                                 "lighted","marked","above_ceiling_m"}]}},
        "weather": {"available": bool, "reason_key": null|str, "sources": [...],
                    "wind_ms": float|null, "gusts_ms": float|null,
                    "temperature_c": float|null, "precipitation_mm": float|null,
                    "cloud_cover_pct": int|null,
                    "visibility_m": null, "precipitation_probability": null,
                    "summary": null},
        "kp":      {"available": bool, "reason_key": null|str, "sources": [...],
                    "kp": float|null, "at": "21:00"|null, "at_utc": "…Z"|null,
                    "status": "def"|"prel"|null, "scale": "G1"|null}
      }
    }

Cinco cosas del esquema que NO son detalles:

1. **`reason_key` es una CLAVE y nunca una frase.** El `payload` se guarda, así
   que una frase castellana congelada aquí sería el idioma equivocado para quien
   lea la hoja de vuelo el año que viene — en la única parte del producto donde
   poder discutirnos el dato es todo el coste (#226, la forma que tomó `notam.py`).
   Las palabras las compone el borde con `messages.context_reason`, y la
   ruta devuelve además `reason` ya compuesto en el idioma de quien pregunta. **Lo
   que hay en la columna es la clave; lo que hay en la respuesta es la frase.**
2. **Una sección DISPONIBLE puede llevar `reason_key`.** `zones` lo lleva siempre:
   ENAIRE no publica vigencia temporal por zona —medido, `validFrom`, `validTo`,
   `startDateTime`, `endDateTime`, `startTime`, `endTime` y `limitedApplicability`
   vacíos en las **1.678** filas de la capa, `day` = `ANY`—, así que lo que se
   puede contestar es «las zonas publicadas hoy» y no «las de la hora del vuelo».
   Una sección que no dijera cuál de las dos es está contestando otra pregunta.
3. **Los espacios protegidos NO llevan `rings`, y es una MEDIDA.** Una zona de
   ENAIRE trae su contorno porque son polígonos pequeños (las cuatro de Santander,
   de 8 a 253 vértices, 18,5 KB entre todas). Un espacio de MITECO es otro orden
   de cosa: medido sobre las 3.796 filas de `protected_areas`, el
   `ST_AsGeoJSON` medio son **138 KB** y el mayor **5,1 MB**; simplificado a
   0,0005° el mayor sigue en 40 KB, más que este `payload` entero (27 KB medidos
   sobre un vuelo de 4.323 puntos). Uno solo multiplicaría el documento por uno y
   medio, y uno malo por casi doscientos — para dibujar un polígono que no
   contesta ninguna de las dos preguntas de esta sección: **qué tramo del vuelo
   quedó dentro y a quién hay que pedirle permiso**. El nombre y el gestor
   contestan las dos.
4. **Y la sección de meteorología sale `available:false` HOY por el PLAN, no por
   la red.** Medido el 2026-09-09 en `open-meteo.com/en/pricing`: la fila que
   agrupa «Historical Weather API» con los productos de Climate, Ensemble y
   Previous Runs es ✅ en Free, **❌ en Standard** —que es el plan que contrató la
   #182— y ✅ en Professional. Y Free es justo la columna cuya primera fila dice
   «Commercial use ❌». O sea que las dos salidas están cerradas y por motivos
   distintos: el plan que tiene el producto prohíbe cobrar, y el plan que permite
   cobrar no tiene el producto. Lo dice `ARCHIVE_IS_ON_THE_PLAN`, una constante y
   no un ajuste, porque es un hecho del contrato y no del entorno.
5. **`visibility_m`, `precipitation_probability`, `max_allowed_height_m` y
   `go_home_height_m` son `null` SIEMPRE, y por motivos distintos.** Los dos
   primeros no los publica el archivo de Open-Meteo (medido: unidad `undefined` y
   24 de 24 horas a `null`, mientras temperatura, viento, rachas, precipitación y
   nubosidad vienen completas); los dos últimos SÍ están en el registro de DJI y
   **no** están entre las columnas que `djilog._SERIES` guarda, así que ninguna
   fila nuestra los tiene. Están en el esquema porque la #244 los pide por su
   nombre, y valen `null` porque poner 120 debajo de una etiqueta que dice «lo que
   la aeronave creía» sería inventarse una medida.

## QUIÉN LEE ESTA TABLA, enumerado antes de encender la RLS

| Quién | Rol | Por dónde |
|---|---|---|
| el estudio, al abrir la reproducción | app | política de tenant, `SELECT` |
| el estudio, al calcularlo o recalcularlo | app | política de tenant, `INSERT` / `UPDATE` |
| el estudio, al tirar la caja negra | app | política de tenant, `DELETE` |
| el borrado de cuenta | dueño | cascada de `flights` y de `organization` |

**No hay camino de plataforma, y es una decisión y no un olvido**: es la misma
ausencia que `flight_telemetry` y `flight_events` (0105) y que
`app_platform_agent_sessions` (0076). El panel no mira el contexto del vuelo de
nadie, y el barrido del almacén no tiene nada que barrer aquí porque esta tabla no
apunta a ningún objeto. Con `FORCE` y sin política de plataforma, un `SELECT` del
dueño devuelve cero filas y ningún error — que es lo correcto, porque nadie tiene
que hacer ese `SELECT`.

## `app_delete_account` NO se toca, y eso está comprobado y no supuesto

La 0105 tuvo que ampliarla porque `flight_photos` guarda BYTES en el bucket y una
cascada no borra objetos. Aquí no hay ninguno: la fila cae por la clave foránea
compuesta cuando cae el vuelo, y por `tenant_id → organization` cuando cae la
cuenta. Ampliar esa función para no añadir ninguna clave habría sido un `DROP` y un
`CREATE` de una definidora por nada.

## La clave foránea es COMPUESTA, decimoquinta vez

`(flight_id, tenant_id) → flights (id, tenant_id)`, contra el `UNIQUE` que creó la
0105. Con una FK simple es escribible un contexto del tenant A colgando del vuelo
de B, y borrar el vuelo de B se lo llevaría **sin pasar por ninguna política**,
porque una acción referencial no pasa por la RLS (medido en la 0039).

Revision ID: 0107
Revises: 0106
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0107"
down_revision = "0106"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: El rol de la aplicación, escrito y no leído de un ajuste: una migración es la
#: foto del esquema en una fecha. Igual que 0098, 0100, 0102, 0104 y 0105.
_APP_ROLE = "aerset_app"

_TABLE = "flight_context"

#: El contrato del documento, transcrito de `aerset_domain.flight_context`
#: **a propósito**: una migración no importa del dominio, porque el dominio se
#: mueve y esto tiene que seguir aplicándose igual a una base que ya lo corrió.
#: Lo cruza `packages/shared-domain/tests/test_flight_context.py`, la disciplina
#: de la 0093 con las diecinueve comunidades y de la 0105 con los sucesos.
_CONTRACT = "flight_context.v1"

#: Las cuatro operaciones que el rol de la aplicación va a intentar, y por tanto
#: las cuatro que la política de tenant tiene que cubrir. `FOR ALL` las cubre de
#: una; están enumeradas para poder COMPROBARLO al final, que es lo que
#: `test_grants_have_a_policy.py` mira desde fuera.
_OPERATIONS = ("SELECT", "INSERT", "UPDATE", "DELETE")


def upgrade() -> None:
    conn = op.get_bind()

    op.create_table(
        _TABLE,
        # El vuelo es la clave: una fila por vuelo. Un `id` propio sería una
        # segunda forma de nombrar lo mismo — el argumento de `flight_telemetry`.
        sa.Column("flight_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        # La fecha de la CONSULTA, que es el dato que hace útil a la fila: el
        # contexto de un vuelo de mayo consultado en mayo y consultado en
        # septiembre no son la misma cosa, y sin esta columna no habría forma de
        # decir cuál se está leyendo.
        sa.Column(
            "computed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # La versión del CÁLCULO. Ver la cabecera: no es la del documento.
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_context_flight",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_flight_context_tenant",
        ),
        sa.CheckConstraint("version > 0", name="ck_flight_context_version"),
        # El documento tiene que decir de qué contrato es. Un `jsonb` que no lo
        # dice es el que se lee con el lector equivocado y no falla: contesta
        # campos a `null`. Es la comprobación que `decode_replay` hace sobre la
        # cabecera del blob, escrita aquí como propiedad de la base.
        #
        # **`coalesce` y no `->> = ...` a secas, y la sonda de abajo es lo que lo
        # descubrió.** Sobre un documento SIN la clave, `->>` devuelve `NULL`, y un
        # `CHECK` que evalúa a `NULL` **se cumple** —desconocido no es falso—, así
        # que la forma obvia dejaba entrar exactamente el payload sin contrato que
        # esta restricción existe para rechazar.
        sa.CheckConstraint(
            f"coalesce(payload ->> 'contract', '') = '{_CONTRACT}'",
            name="ck_flight_context_contract",
        ),
        # Ocho secciones y el objeto tiene que estar: una fila con
        # `sections: null` pasaría el `CHECK` de arriba y dejaría a la pantalla
        # pintando ocho paneles vacíos que parecen una respuesta.
        #
        # **La MISMA trampa del `NULL`, segunda vez en cuatro líneas, y también la
        # cazó la sonda**: sobre un documento sin la clave, `payload -> 'sections'`
        # es `NULL` de SQL, `jsonb_typeof(NULL)` es `NULL`, y un `CHECK` nulo se
        # cumple. El `coalesce` por fuera convierte «no está» en un valor que se
        # puede comparar, que es lo que hace que la restricción diga algo.
        sa.CheckConstraint(
            "coalesce(jsonb_typeof(payload -> 'sections'), 'ausente') = 'object'",
            name="ck_flight_context_has_sections",
        ),
    )
    op.create_index("ix_flight_context_tenant", _TABLE, ["tenant_id"])

    # `EXTENDED` y NO `EXTERNAL`, al revés que los tres blobs de la 0105, y la
    # diferencia es medida: aquellos llevan gzip dentro, así que comprimirlos
    # cuesta CPU y no gana un byte. Esto es JSON con nombres de campo repetidos y
    # geometría de zonas —15 a 20 KB por vuelo—, que es exactamente lo que TOAST
    # comprime bien. `EXTENDED` es el valor por omisión de `jsonb`, así que esto
    # no es un `ALTER`: es la decisión escrita donde se buscaría.

    # --- La frontera ---------------------------------------------------------
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")

    # En las DOS direcciones. `FOR ALL` con `USING` y `WITH CHECK`, la forma de
    # `flights` (0010) y de las cuatro tablas de la 0105: sin el `WITH CHECK` un
    # `UPDATE` podría mover la fila al tenant de otro y no daría ningún error.
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} FOR ALL "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )

    # Ninguna política de plataforma, ningún `REVOKE` y ninguna definidora. Los
    # tres son decisiones y están en la cabecera: nadie lee esta tabla desde
    # fuera del estudio, y el `payload` lo escribe la API porque es la API la que
    # lo calcula — al revés que la `proposal` de la 0105, que sale del descifrado
    # y por eso lleva `GRANT` por columna.

    # --- Lo que se lee DE VUELTA --------------------------------------------
    #
    # Cuatro comprobaciones porque contestan cuatro preguntas distintas, y una
    # migración que solo comprueba que no ha levantado no comprueba nada (0095,
    # 0098, 0104, 0105). Ninguna pasa por la RLS: son catálogos.
    forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE relname = :t"),
        {"t": _TABLE},
    ).scalar_one()
    if not forced:
        raise RuntimeError(
            f"{_TABLE} no salió FORCE. Sin FORCE el DUEÑO se salta las políticas, y el "
            "dueño es el worker y el panel: verían el contexto de todos los estudios."
        )

    # Que la política CUBRA lo que el rol puede intentar. Es la pregunta de
    # `test_grants_have_a_policy.py` («un GRANT sin política que lo case es un
    # cero silencioso»), hecha aquí para que la migración no deje la trampa
    # puesta y haya que descubrirla en la suite.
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

    # Que los dos `CHECK` del documento MUERDAN, y que muerda EL QUE SE ESPERA.
    #
    # Escritos y no comprobados serían dos frases: la primera versión de la
    # restricción del contrato aceptaba el documento sin contrato, porque `->>`
    # sobre una clave ausente da `NULL` y un `CHECK` nulo se cumple. Y comprobarlo
    # con un `except IntegrityError` a secas habría pasado igual **por el motivo
    # equivocado**: el `tenant_id` de la sonda no existe en `organization`, así que
    # la fila tenía una clave foránea esperándola detrás. De ahí que se mire el
    # NOMBRE de la restricción que salta — un `CHECK` de Postgres se evalúa antes
    # que el disparador de una FK, así que el nombre correcto es el que tiene que
    # aparecer, y si aparece el de la FK es que el `CHECK` no vio nada.
    probes = (
        ('{"sections": {}}', "ck_flight_context_contract", "sin contrato"),
        ('{"contract": "' + _CONTRACT + '"}', "ck_flight_context_has_sections", "sin secciones"),
        (
            '{"contract": "otro.v9", "sections": {}}',
            "ck_flight_context_contract",
            "con otro contrato",
        ),
    )
    # The probe writes as a TENANT, not as the migration role. Locally that role
    # is a superuser and FORCE ROW LEVEL SECURITY steps aside for it; in the
    # cluster it is `NOSUPERUSER NOBYPASSRLS`, so without a tenant context the
    # policy's `WITH CHECK` refuses the row BEFORE any `CHECK` runs — and the
    # probe fails for the wrong reason. Found in staging on 2026-09-09: the
    # PreSync hook died three times on «new row violates row-level security
    # policy». `set_config(..., true)` is transaction-local, so nothing leaks.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0107', true)"))
    for payload, expected, why in probes:
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_TABLE}(flight_id, tenant_id, version, payload) "
                        "VALUES (gen_random_uuid(), 'sonda-0107', 1, CAST(:p AS jsonb))"
                    ),
                    {"p": payload},
                )
        except sa.exc.ProgrammingError as exc:
            raise RuntimeError(
                f"la sonda {why} no llegó al CHECK: {str(exc)[:160]}. Si es «row-level "
                "security policy», el rol de migración no salta la RLS y falta el "
                "contexto de tenant que se fija justo antes de estas sondas."
            ) from exc
        except sa.exc.IntegrityError as exc:
            if expected not in str(exc):
                raise RuntimeError(
                    f"el payload {why} fue rechazado, pero NO por {expected}: "
                    f"{str(exc)[:200]}. Una sonda que pasa por el motivo equivocado "
                    "deja la restricción sin comprobar."
                ) from exc
            continue
        raise RuntimeError(
            f"un payload {why} entró en {_TABLE}: el CHECK no muerde y un documento "
            "ilegible se leería como campos a null."
        )

    print(
        f"0107 · {_TABLE} FORCE con política en las cuatro operaciones, "
        f"contrato «{_CONTRACT}» exigido por CHECK (las dos sondas muerden), "
        "sin camino de plataforma y sin objetos que barrer."
    )


def downgrade() -> None:
    # La política, el índice y los `CHECK` se van con la tabla.
    op.drop_table(_TABLE)
