# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mide los planes de las consultas calientes CON EL ROL DE LA APLICACIÓN (issue #187).

## La regla que manda sobre todas: aquí hay RLS

Una política de RLS es un predicado que PostgreSQL añade a todas las consultas de
esa tabla. No se ve en el SQL que escribe la aplicación, pero el planificador sí
lo ve. Por tanto **un `EXPLAIN` ejecutado como dueño o superusuario está
explicando OTRA consulta**, y el dueño local de este repositorio es superusuario
(`rolsuper`/`rolbypassrls` a `t`, medido), así que una medición hecha ahí no vale
nada. Todo lo que se mide aquí se mide con un rol `NOSUPERUSER NOBYPASSRLS` y con
el contexto de tenant puesto, que es la forma de producción.

## Cómo no se lleva nada por delante

**Todo ocurre dentro de UNA transacción que siempre termina en `ROLLBACK`**: el
rol de la sonda, los datos sintéticos, los índices candidatos y las estadísticas.
No hay ninguna ruta por la que este script escriba en la base — no acepta un
`--ejecutar` porque no hay nada que ejecutar de verdad.

Los datos sembrados son sintéticos y con VOLUMEN, que es la mitad del encargo: la
base local tiene dos rodajes y 385 filas de consumo, y con eso todo va rápido
porque no hay datos, que es la única razón por la que va rápido.

**Los tenants señuelo no son adorno.** Con un solo tenant, un índice que empieza
por `tenant_id` parece inútil: la política no descarta nada. Aquí se siembran 60
tenants y el nuestro se lleva una parte pequeña, que es la forma que tiene esto
en producción.

## Las consultas son las de verdad

No están escritas a mano: se capturaron del ORM (`scripts/…` no, del propio
`SHOOT_LOAD` de `routes/shoots.py`) y de los `text()` literales de
`routes/spots.py` y `tenancy.py`. Lo único que se sustituye son las listas de
`IN (…)` de los `selectin`, que se rellenan con los identificadores sembrados —
el número de elementos cambia el plan, así que se usa el que produciría la
pantalla de verdad.

Uso:

    uv run python scripts/rls_query_audit.py            # informe completo
    uv run python scripts/rls_query_audit.py --json     # para post-procesar
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field

import asyncpg

DSN = os.environ.get("AUDIT_DSN", "postgresql://aerset:aerset@localhost:5433/aerset")

#: Cuántos tenants hay en la base durante la medición. Uno solo haría que la
#: política de RLS no descartara nada y todo índice que empiece por `tenant_id`
#: pareciera inútil.
TENANTS = 60

#: El tenant que se mira. Los otros 59 son ruido, que es lo que hay al otro lado
#: de la política.
NUESTRO = 0

RODAJES_NUESTROS = 1_500
RODAJES_AJENOS = 800
PERMISOS_POR_RODAJE = 4
CHECKLIST_POR_RODAJE = 11
CONSUMO_NUESTRO = 60_000
CONSUMO_AJENO = 8_000
DOCS_NUESTROS = 800
DOCS_AJENOS = 300
USUARIOS = 800
#: El usuario que se mira lleva un libro mayor LARGO y los demás uno corto. La
#: asimetría es el punto: la consulta del libro ordena y recorta DESPUÉS de unir,
#: así que su coste lo decide cuántos asientos tiene ESA persona, no la tabla.
ASIENTOS_NUESTROS = 8_000
ASIENTOS_AJENOS = 100

#: Repeticiones de cada `EXPLAIN (ANALYZE)`. Se queda la MEDIANA: la primera
#: pasada paga la caché fría y una sola medida no es una medida.
VUELTAS = 5


def t(i: int) -> str:
    return f"perf-t{i:03d}"


# --- la siembra ---------------------------------------------------------------

SIEMBRA = f"""
INSERT INTO organization (id, name, slug, "createdAt")
SELECT 'perf-t'||lpad(i::text,3,'0'), 'Perf '||i, 'perf-t'||lpad(i::text,3,'0'), now()
FROM generate_series(0, {TENANTS - 1}) i;

INSERT INTO "user" (id, name, email)
SELECT 'perf-u'||lpad(i::text,4,'0'), 'Piloto '||i, 'perf'||i||'@example.invalid'
FROM generate_series(0, {USUARIOS - 1}) i;

INSERT INTO projects (id, tenant_id, title, slug, status)
SELECT uuidv7(), 'perf-t'||lpad(i::text,3,'0'), 'Proyecto '||i, 'proyecto-'||i, 'ACTIVE'
FROM generate_series(0, {TENANTS - 1}) i;

INSERT INTO locations (id, tenant_id, name, lat, lon, environment)
SELECT uuidv7(), 'perf-t'||lpad(i::text,3,'0'), 'Localización '||i, 43.4, -3.8, 'RURAL'
FROM generate_series(0, {TENANTS - 1}) i;

-- Los rodajes: el nuestro se lleva {RODAJES_NUESTROS} y cada señuelo {RODAJES_AJENOS}.
INSERT INTO shoots (id, tenant_id, project_id, location_id, scheduled_date, status, created_at, updated_at)
SELECT uuidv7(), o.id, p.id, l.id,
       current_date + ((random() * 720)::int - 360),
       (ARRAY['PLANNED','READY','DONE'])[1 + floor(random() * 3)::int],
       now() - (random() * interval '400 days'),
       now()
FROM organization o
JOIN projects  p ON p.tenant_id  = o.id
JOIN locations l ON l.tenant_id  = o.id
CROSS JOIN LATERAL generate_series(
    1,
    CASE WHEN o.id = '{t(NUESTRO)}' THEN {RODAJES_NUESTROS} ELSE {RODAJES_AJENOS} END
) g
WHERE o.id LIKE 'perf-t%';

INSERT INTO permit_requests (id, tenant_id, shoot_id, rule_code, title, status, deadline)
SELECT uuidv7(), s.tenant_id, s.id,
       'RULE_'||g, 'Trámite '||g,
       (ARRAY['PENDING','SUBMITTED','APPROVED'])[1 + floor(random() * 3)::int],
       s.scheduled_date - g
FROM shoots s
CROSS JOIN generate_series(1, {PERMISOS_POR_RODAJE}) g
WHERE s.tenant_id LIKE 'perf-t%';

INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, state, sort, origin)
SELECT uuidv7(), s.tenant_id, s.id,
       'Ítem '||g, 'SECCION', 'TODO', g,
       CASE WHEN g > {CHECKLIST_POR_RODAJE - 3} THEN 'OPERATIONAL' ELSE 'ENGINE' END
FROM shoots s
CROSS JOIN generate_series(1, {CHECKLIST_POR_RODAJE}) g
WHERE s.tenant_id LIKE 'perf-t%';

-- El consumo: append-only y la tabla que solo crece.
INSERT INTO usage_events (id, tenant_id, created_at, kind, model, input_tokens, output_tokens, cost_nanoeuros)
SELECT uuidv7(), o.id,
       now() - (random() * interval '400 days'),
       (ARRAY['agent_query','document_ocr','map_load','storyboard','agent_embedding','weather_forecast'])[1 + floor(random() * 6)::int],
       'gemini-3.5-flash-lite', 5000, 150, 373060
FROM organization o
CROSS JOIN LATERAL generate_series(
    1,
    CASE WHEN o.id = '{t(NUESTRO)}' THEN {CONSUMO_NUESTRO} ELSE {CONSUMO_AJENO} END
) g
WHERE o.id LIKE 'perf-t%';

INSERT INTO documents (id, tenant_id, category, kind, title, storage_key, filename, expires_on, created_at)
SELECT uuidv7(), o.id,
       (ARRAY['PILOT','FLIGHT_PERMIT'])[1 + floor(random() * 2)::int],
       (ARRAY['INSURANCE','OPERATOR_REGISTRATION','QUALIFICATION','UNCLASSIFIED'])[1 + floor(random() * 4)::int],
       'Documento '||g, 'k/'||gen_random_uuid(), 'doc.pdf',
       CASE WHEN random() < 0.75 THEN current_date + ((random() * 900)::int - 200) END,
       now() - (random() * interval '400 days')
FROM organization o
CROSS JOIN LATERAL generate_series(
    1,
    CASE WHEN o.id = '{t(NUESTRO)}' THEN {DOCS_NUESTROS} ELSE {DOCS_AJENOS} END
) g
WHERE o.id LIKE 'perf-t%';

-- El libro mayor de la comunidad: sin `tenant_id`, la frontera es el AUTOR.
INSERT INTO point_events (id, user_id, kind, points, created_at)
SELECT uuidv7(), u.id,
       (ARRAY['spot_created','spot_access','spot_review','catalog_proposed','agent_query'])[1 + floor(random() * 5)::int],
       CASE WHEN random() < 0.2 THEN 0 ELSE 5 + floor(random() * 20)::int END,
       now() - (random() * interval '500 days')
FROM "user" u
CROSS JOIN LATERAL generate_series(
    1,
    CASE WHEN u.id = 'perf-u0000' THEN {ASIENTOS_NUESTROS} ELSE {ASIENTOS_AJENOS} END
) g
WHERE u.id LIKE 'perf-u%';
"""

TABLAS = (
    "shoots",
    "permit_requests",
    "checklist_items",
    "usage_events",
    "documents",
    "point_events",
    "projects",
    "locations",
)


# --- las consultas, tal y como las emite el producto --------------------------


@dataclass
class Consulta:
    clave: str
    titulo: str
    origen: str
    sql: str
    args: list = field(default_factory=list)
    #: Los índices que se prueban contra ESTA consulta.
    candidatos: list[str] = field(default_factory=list)


def consultas(nuestro: str, usuario: str, ids_rodaje: list[uuid.UUID]) -> list[Consulta]:
    #: Los `selectin` de SQLAlchemy expanden la lista de padres en literales. Una
    #: pantalla de rodajes carga TODOS los del tenant, así que la lista es tan
    #: larga como rodajes tenga — SQLAlchemy la trocea de 500 en 500.
    lote = ids_rodaje[:500]
    en_rodajes = ", ".join(f"'{i}'::uuid" for i in lote)

    return [
        Consulta(
            "shoots_list",
            f"Lista de rodajes — la consulta raíz ({len(ids_rodaje)} filas)",
            "routes/shoots.py::list_shoots",
            """
            SELECT shoots.project_id, shoots.location_id, shoots.scheduled_date,
                   shoots.is_night, shoots.status, shoots.notes, shoots.created_by,
                   shoots.start_time, shoots.end_time, shoots.max_height_m,
                   shoots.operation_type, shoots.operator_id, shoots.id,
                   shoots.tenant_id, shoots.created_at, shoots.updated_at
            FROM shoots WHERE shoots.tenant_id = $1 ORDER BY shoots.scheduled_date
            """,
            [nuestro],
            ["CREATE INDEX ix_shoots_agenda ON shoots (tenant_id, scheduled_date)"],
        ),
        Consulta(
            "shoots_permits",
            f"Lista de rodajes — `selectin` de permisos ({len(lote)} padres)",
            "routes/shoots.py::SHOOT_LOAD",
            f"""
            SELECT permit_requests.shoot_id, permit_requests.rule_code,
                   permit_requests.title, permit_requests.authority,
                   permit_requests.status, permit_requests.deadline,
                   permit_requests.submitted_at, permit_requests.reference,
                   permit_requests.notes, permit_requests.unverified_inputs,
                   permit_requests.id, permit_requests.tenant_id,
                   permit_requests.created_at, permit_requests.updated_at
            FROM permit_requests WHERE permit_requests.shoot_id IN ({en_rodajes})
            """,
            [],
            [
                "CREATE INDEX ix_permit_requests_tenant_shoot "
                "ON permit_requests (tenant_id, shoot_id)"
            ],
        ),
        Consulta(
            "shoots_checklist",
            f"Lista de rodajes — `selectin` de checklist ({len(lote)} padres)",
            "routes/shoots.py::SHOOT_LOAD",
            f"""
            SELECT checklist_items.shoot_id, checklist_items.label,
                   checklist_items.section, checklist_items.state,
                   checklist_items.sort, checklist_items.origin, checklist_items.id,
                   checklist_items.tenant_id, checklist_items.created_at,
                   checklist_items.updated_at
            FROM checklist_items WHERE checklist_items.shoot_id IN ({en_rodajes})
            """,
            [],
            [
                "CREATE INDEX ix_checklist_items_tenant_shoot "
                "ON checklist_items (tenant_id, shoot_id)"
            ],
        ),
        Consulta(
            "shoot_detail",
            "Ficha del rodaje — la consulta raíz",
            "routes/shoots.py::_load_shoot",
            """
            SELECT shoots.project_id, shoots.location_id, shoots.scheduled_date,
                   shoots.is_night, shoots.status, shoots.id, shoots.tenant_id
            FROM shoots WHERE shoots.id = $1 AND shoots.tenant_id = $2
            """,
            [ids_rodaje[0], nuestro],
            [],
        ),
        Consulta(
            "shoot_detail_permits",
            "Ficha del rodaje — permisos de UN rodaje",
            "routes/shoots.py::SHOOT_LOAD",
            f"""
            SELECT permit_requests.shoot_id, permit_requests.rule_code,
                   permit_requests.status, permit_requests.deadline, permit_requests.id
            FROM permit_requests WHERE permit_requests.shoot_id IN ('{ids_rodaje[0]}'::uuid)
            """,
            [],
            [],
        ),
        Consulta(
            "monthly_usage",
            "`monthly_usage` — el cupo mensual sobre usage_events",
            "tenancy.py::monthly_usage",
            """
            SELECT count(*) FROM usage_events
            WHERE usage_events.tenant_id = $1
              AND usage_events.kind = $2
              AND usage_events.created_at >= date_trunc('month', now())
            """,
            [nuestro, "agent_query"],
            [],
        ),
        Consulta(
            "documents_list",
            "Lista de documentos",
            "routes/documents.py::list_documents",
            """
            SELECT documents.category, documents.kind, documents.title,
                   documents.expires_on, documents.confirmed, documents.id,
                   documents.tenant_id, documents.created_at
            FROM documents WHERE documents.tenant_id = $1
            ORDER BY documents.category, documents.kind, documents.created_at DESC
            """,
            [nuestro],
            [
                "CREATE INDEX ix_documents_orden "
                "ON documents (tenant_id, category, kind, created_at DESC)"
            ],
        ),
        Consulta(
            "documents_expiring",
            "Documentos con caducidad a 90 días",
            "routes/documents.py::expiring_documents",
            """
            SELECT documents.id, documents.title, documents.expires_on
            FROM documents
            WHERE documents.tenant_id = $1
              AND documents.expires_on IS NOT NULL
              AND documents.expires_on <= current_date + 90
            """,
            [nuestro],
            [],
        ),
        Consulta(
            "shoots_expiring_clash",
            "Documentos con caducidad — los rodajes con los que choca",
            "routes/documents.py::expiring_documents",
            """
            SELECT shoots.scheduled_date FROM shoots
            WHERE shoots.tenant_id = $1 AND shoots.scheduled_date >= current_date
            ORDER BY shoots.scheduled_date
            """,
            [nuestro],
            ["CREATE INDEX ix_shoots_agenda ON shoots (tenant_id, scheduled_date)"],
        ),
        Consulta(
            "spots_ledger",
            "Libro mayor de spots",
            "routes/spots.py::my_points",
            """
            SELECT e.kind, e.points, e.note, e.created_at,
                   s.slug AS spot_slug, s.name AS spot_name,
                   e.spot_id IS NULL AS sin_spot
            FROM point_events e
            LEFT JOIN spots s ON s.id = e.spot_id
            WHERE e.points <> 0
            ORDER BY e.created_at DESC
            LIMIT 50
            """,
            [],
            [
                "CREATE INDEX ix_point_events_libro "
                "ON point_events (user_id, created_at DESC) WHERE points <> 0"
            ],
        ),
    ]


# --- lo que sostiene HOY cada política ----------------------------------------

#: Índice que existe HOY → consultas que se vuelven a medir SIN él.
#:
#: Enseñar un `Index Scan` no demuestra que un índice sostenga una política:
#: demuestra que el planificador encontró alguno. Lo que lo demuestra es
#: quitarlo. Un índice que se quita y no mueve el plan no estaba sosteniendo
#: nada — y eso también es un hallazgo, porque ocupa disco y frena cada
#: escritura.
APOYOS: dict[str, list[str]] = {
    "idx_shoots_tenant": ["shoots_list", "shoots_expiring_clash"],
    "idx_permit_requests_shoot": ["shoots_permits", "shoot_detail_permits"],
    "idx_checklist_items_shoot": ["shoots_checklist"],
    "ix_checklist_items_origin": ["shoots_checklist"],
    "ix_documents_expiry": ["documents_list", "documents_expiring"],
    "ix_usage_events_month": ["monthly_usage"],
    "ix_point_events_user": ["spots_ledger"],
}

#: Cómo se repone cada uno. Está escrito a mano y no leído de `pg_indexes` a
#: propósito: si el DDL de reposición se derivara del catálogo, un error al
#: quitarlo se arrastraría a todas las medidas siguientes sin dar la cara.
REPONER: dict[str, str] = {
    "idx_shoots_tenant": "CREATE INDEX idx_shoots_tenant ON shoots (tenant_id)",
    "idx_permit_requests_shoot": (
        "CREATE INDEX idx_permit_requests_shoot ON permit_requests (shoot_id)"
    ),
    "idx_checklist_items_shoot": (
        "CREATE INDEX idx_checklist_items_shoot ON checklist_items (shoot_id)"
    ),
    "ix_checklist_items_origin": (
        "CREATE INDEX ix_checklist_items_origin ON checklist_items (shoot_id, origin, sort)"
    ),
    "ix_documents_expiry": "CREATE INDEX ix_documents_expiry ON documents (tenant_id, expires_on)",
    "ix_usage_events_month": (
        "CREATE INDEX ix_usage_events_month ON usage_events (tenant_id, kind, created_at)"
    ),
    "ix_point_events_user": (
        "CREATE INDEX ix_point_events_user ON point_events (user_id, created_at)"
    ),
    "idx_permit_requests_tenant": (
        "CREATE INDEX idx_permit_requests_tenant ON permit_requests (tenant_id)"
    ),
    "idx_checklist_items_tenant": (
        "CREATE INDEX idx_checklist_items_tenant ON checklist_items (tenant_id)"
    ),
    "ix_documents_tenant_id": "CREATE INDEX ix_documents_tenant_id ON documents (tenant_id)",
    "ix_usage_events_tenant_id": (
        "CREATE INDEX ix_usage_events_tenant_id ON usage_events (tenant_id)"
    ),
}

#: Lo que de verdad haría una migración: poner el compuesto Y QUITAR los que se
#: quedan de sobra.
#:
#: Medir un índice nuevo dejando en su sitio el viejo miente en la dirección
#: cómoda: el planificador sigue eligiendo el pequeño —que le sale más barato de
#: recorrer— y el compuesto se queda sin estrenar, así que la mejora se lee como
#: «no sirve». Un índice de una sola columna que es PREFIJO de otro no aporta
#: nada y además compite.
COMBINACIONES: list[tuple[str, list[str], list[str]]] = [
    (
        "permit_requests: compuesto (tenant_id, shoot_id) y fuera los dos sueltos",
        [
            "CREATE INDEX ix_permit_requests_tenant_shoot ON permit_requests (tenant_id, shoot_id)",
            "DROP INDEX idx_permit_requests_tenant",
            "DROP INDEX idx_permit_requests_shoot",
        ],
        ["shoots_permits", "shoot_detail_permits"],
    ),
    (
        "checklist_items: compuesto (tenant_id, shoot_id) y fuera el suelto de tenant",
        [
            "CREATE INDEX ix_checklist_items_tenant_shoot ON checklist_items (tenant_id, shoot_id)",
            "DROP INDEX idx_checklist_items_tenant",
            "DROP INDEX idx_checklist_items_shoot",
        ],
        ["shoots_checklist"],
    ),
    (
        "documents: fuera el suelto de tenant, que tapaba al compuesto que ya existe",
        ["DROP INDEX ix_documents_tenant_id"],
        ["documents_list", "documents_expiring"],
    ),
    (
        "usage_events: fuera el suelto de tenant, PREFIJO de los otros dos",
        ["DROP INDEX ix_usage_events_tenant_id"],
        ["monthly_usage"],
    ),
    (
        "shoots: compuesto (tenant_id, scheduled_date) y fuera el suelto de tenant",
        [
            "CREATE INDEX ix_shoots_agenda ON shoots (tenant_id, scheduled_date)",
            "DROP INDEX idx_shoots_tenant",
        ],
        ["shoots_list", "shoots_expiring_clash"],
    ),
]

#: `usage_events` es append-only y la tabla que solo crece, así que un índice de
#: más ahí no se paga en disco: se paga en cada `INSERT`. La issue lo pide con
#: esas palabras («ocupan disco y frenan cada escritura») y aquí se mide en vez
#: de repetirse.
ALTAS_DE_PRUEBA = 20_000

INSERTAR = f"""
INSERT INTO usage_events (id, tenant_id, created_at, kind, model, input_tokens, output_tokens, cost_nanoeuros)
SELECT uuidv7(), 'BANCO', now() - (random() * interval '400 days'),
       (ARRAY['agent_query','document_ocr','map_load'])[1 + floor(random() * 3)::int],
       'gemini-3.5-flash-lite', 5000, 150, 373060
FROM generate_series(1, {ALTAS_DE_PRUEBA})
"""


async def _coste_de_escribir(con, tenant: str) -> float:
    """Milisegundos de `INSERT` de {ALTAS_DE_PRUEBA} filas, el mejor de tres."""
    tiempos = []
    for _ in range(3):
        punto = f"sp_{uuid.uuid4().hex[:8]}"
        await con.execute(f"SAVEPOINT {punto}")
        inicio = time.perf_counter()
        await con.execute(INSERTAR.replace("'BANCO'", f"'{tenant}'"))
        tiempos.append((time.perf_counter() - inicio) * 1000)
        # Se deshace: lo que se mide es escribir, no dejar las filas puestas.
        await con.execute(f"ROLLBACK TO SAVEPOINT {punto}")
    return min(tiempos)


async def _entrar(con, sonda: str, tenant: str, usuario: str) -> None:
    """Volver al rol de la aplicación con su contexto puesto.

    El contexto se pone con `SET LOCAL` (`is_local => true`), así que hay que
    reponerlo cada vez que se sale al dueño para tocar un índice. Sin esto, la
    medida siguiente se haría con el contexto vacío, que en una tabla `FORCE` son
    cero filas — y un plan sobre cero filas es rapidísimo y no significa nada.
    """
    await con.execute(f'SET ROLE "{sonda}"')
    await con.execute("SELECT set_config('app.tenant_id', $1, true)", tenant)
    await con.execute("SELECT set_config('app.user_id', $1, true)", usuario)


# --- medir --------------------------------------------------------------------


async def _explain(con: asyncpg.Connection, c: Consulta) -> tuple[float, dict]:
    fila = await con.fetchval(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {c.sql}", *c.args)
    plan = json.loads(fila)[0]
    return plan["Execution Time"], plan["Plan"]


async def medir(con: asyncpg.Connection, c: Consulta) -> tuple[float, dict]:
    await _explain(con, c)  # calentar: la primera pasada paga la caché fría
    muestras = [await _explain(con, c) for _ in range(VUELTAS)]
    # El MÍNIMO y no la mediana: lo que se compara aquí es trabajo de CPU sobre
    # datos ya en memoria, así que todo lo que sobra del mínimo es ruido del
    # portátil. Con la mediana, dos índices que no se tocan salían moviéndose un
    # 40% el uno al otro, que es exactamente cómo se lee una mejora que no existe.
    return min(muestras, key=lambda m: m[0])


def resumen(plan: dict, profundidad: int = 0) -> str:
    """El plan por nodo, con lo que de verdad contesta la pregunta de la issue.

    `Index Cond` contra `Filter` es la lectura importante: lo que entra en el
    `Index Cond` lo resuelve el índice; lo que cae en `Filter` es una fila leída
    del montón y descartada después. Cuando el predicado que la RLS añade
    aparece como `Filter`, el índice NO sostiene la política — que es
    exactamente lo que la issue pide comprobar con `EXPLAIN`, no suponer.
    """
    sangria = "  " * profundidad
    tipo = plan["Node Type"]
    rel = plan.get("Relation Name") or ""
    idx = plan.get("Index Name") or ""
    cabeza = f"{sangria}{tipo}"
    if rel:
        cabeza += f" [{rel}]"
    if idx:
        cabeza += f" usando {idx}"
    cabeza += (
        f" · {plan.get('Actual Rows')} filas"
        f" · {plan.get('Shared Hit Blocks', 0) + plan.get('Shared Read Blocks', 0)} bloques"
    )
    lineas = [cabeza]
    for etiqueta, clave in (
        ("Index Cond", "Index Cond"),
        ("Filter", "Filter"),
        ("Recheck", "Recheck Cond"),
    ):
        if plan.get(clave):
            texto = " ".join(str(plan[clave]).split())
            if len(texto) > 150:
                texto = texto[:147] + "…"
            lineas.append(f"{sangria}    {etiqueta}: {texto}")
    if plan.get("Rows Removed by Filter"):
        lineas.append(f"{sangria}    Filas leídas y tiradas: {plan['Rows Removed by Filter']}")
    if plan.get("Sort Method"):
        lineas.append(f"{sangria}    {plan['Sort Method']}, {plan.get('Sort Space Used')} kB")
    for h in plan.get("Plans", []):
        lineas.append(resumen(h, profundidad + 1))
    return "\n".join(lineas)


def hay_seq_scan(plan: dict, tablas: set[str]) -> list[str]:
    encontrados = []
    if plan["Node Type"] == "Seq Scan" and plan.get("Relation Name") in tablas:
        encontrados.append(plan["Relation Name"])
    for h in plan.get("Plans", []):
        encontrados += hay_seq_scan(h, tablas)
    return encontrados


# --- el guion -----------------------------------------------------------------


async def main(como_json: bool) -> int:
    con = await asyncpg.connect(DSN)
    tx = con.transaction()
    await tx.start()
    salida: dict = {}
    try:
        sonda = f"rls_perf_{uuid.uuid4().hex[:8]}"
        dueño = await con.fetchval("SELECT current_user")

        # --- la sonda, con la forma de producción --------------------------------
        await con.execute(
            f'CREATE ROLE "{sonda}" NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT'
        )
        # Los privilegios de la aplicación, ni uno más: la pertenencia los
        # traslada, y los ATRIBUTOS (`SUPERUSER`, `BYPASSRLS`) no se heredan.
        # Deliberadamente NO se le hace miembro del dueño: eso le haría encajar en
        # las políticas de plataforma (`TO <dueño>`) de la 0052, que es el otro
        # camino y no el que mide esta auditoría.
        await con.execute(f'GRANT aerset_app TO "{sonda}"')

        print("# Sembrando…", file=sys.stderr)
        await con.execute(SIEMBRA)
        for t_ in TABLAS:
            await con.execute(f"ANALYZE {t_}")

        nuestro = t(NUESTRO)
        ids = [
            r["id"]
            for r in await con.fetch(
                "SELECT id FROM shoots WHERE tenant_id = $1 ORDER BY scheduled_date",
                nuestro,
            )
        ]
        usuario = "perf-u0000"

        conteos = {t_: await con.fetchval(f"SELECT count(*) FROM {t_}") for t_ in TABLAS}
        # `point_events` NO tiene `tenant_id`, y esa ausencia es de diseño: es la
        # tercera clase de dato de este repositorio, donde la frontera es el AUTOR
        # (`app_current_user()`). Contarla por tenant sería inventarle una tenencia.
        nuestras = {
            t_: await con.fetchval(f"SELECT count(*) FROM {t_} WHERE tenant_id = $1", nuestro)
            if t_ != "point_events"
            else await con.fetchval(
                "SELECT count(*) FROM point_events WHERE user_id = $1", "perf-u0000"
            )
            for t_ in TABLAS
        }

        # --- las medidas del DUEÑO, que es lo que NO hay que hacer ---------------
        # Se toman a propósito para poder enseñar la diferencia: el dueño local es
        # superusuario, así que aquí la RLS no existe.
        cs = consultas(nuestro, usuario, ids)
        por_clave = {c.clave: c for c in cs}
        como_dueño = {}
        for c in cs:
            if c.clave in ("spots_ledger",):
                continue
            ms, _ = await medir(con, c)
            como_dueño[c.clave] = ms

        # --- a partir de aquí, el rol de la aplicación ---------------------------
        await con.execute(f'SET ROLE "{sonda}"')

        superusuaria, salta = await con.fetchrow(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        )
        assert not superusuaria and not salta, (
            "La sonda es superusuaria o salta la RLS. Todo lo que midiera este "
            "script sería una consulta distinta de la que corre en producción."
        )

        # ANTI-VACUIDAD. Sin contexto, una tabla `FORCE` tiene que contestar CERO.
        # Si contesta filas, este proceso está mirando la base como el dueño y
        # cualquier plan que saque es el plan equivocado.
        sin_contexto = await con.fetchval("SELECT count(*) FROM shoots")
        assert sin_contexto == 0, (
            f"Sin contexto de tenant se ven {sin_contexto} rodajes. La RLS no está "
            "actuando sobre la sonda y la medición entera es inválida."
        )

        await con.execute("SELECT set_config('app.tenant_id', $1, true)", nuestro)
        await con.execute("SELECT set_config('app.user_id', $1, true)", usuario)

        visibles = await con.fetchval("SELECT count(*) FROM shoots")
        assert visibles == nuestras["shoots"], (
            f"Con el contexto puesto se ven {visibles} rodajes y el tenant tiene "
            f"{nuestras['shoots']}. La política no está filtrando lo que debería."
        )
        ajenos = await con.fetchval(
            "SELECT count(*) FROM shoots WHERE tenant_id = $1", t(NUESTRO + 1)
        )
        assert ajenos == 0, "Se ven rodajes de otro tenant: la política no aísla."

        print(f"# Sonda: {sonda} · dueño: {dueño}", file=sys.stderr)
        print(f"# Sin contexto: 0 rodajes · con contexto: {visibles}", file=sys.stderr)

        # --- el antes -------------------------------------------------------------
        antes = {}
        for c in cs:
            ms, plan = await medir(con, c)
            antes[c.clave] = {
                "ms": ms,
                "plan": resumen(plan),
                "seq_scan": hay_seq_scan(plan, set(TABLAS)),
            }

        # --- ¿qué sostiene HOY cada política? ------------------------------------
        # La issue pide comprobar con `EXPLAIN` que cada política de RLS tiene
        # detrás un índice, y eso no se demuestra viendo un `Index Scan`: se
        # demuestra QUITANDO el índice y viendo qué pasa. Si al quitarlo el plan
        # no se mueve, ese índice no estaba sosteniendo nada.
        sin_apoyo = {}
        for indice, claves in APOYOS.items():
            await con.execute("RESET ROLE")
            await con.execute(f"DROP INDEX {indice}")
            for t_ in TABLAS:
                await con.execute(f"ANALYZE {t_}")
            await _entrar(con, sonda, nuestro, usuario)
            for clave in claves:
                c = por_clave[clave]
                ms, plan = await medir(con, c)
                sin_apoyo[f"{indice}|{clave}"] = {
                    "ms": ms,
                    "plan": resumen(plan),
                    "seq_scan": hay_seq_scan(plan, set(TABLAS)),
                }
            # Se repone antes de pasar al siguiente: si no, cada medida llevaría
            # dentro los índices que faltan de las anteriores.
            await con.execute("RESET ROLE")
            await con.execute(REPONER[indice])
            for t_ in TABLAS:
                await con.execute(f"ANALYZE {t_}")
            await _entrar(con, sonda, nuestro, usuario)

        # --- cada índice candidato, uno a uno ------------------------------------
        indices = []
        objetivos: dict[str, list[str]] = {}
        for c in cs:
            for ddl in c.candidatos:
                if ddl not in objetivos:
                    indices.append(ddl)
                    objetivos[ddl] = []
                objetivos[ddl].append(c.clave)

        despues: dict[str, dict] = {}
        for ddl in indices:
            await con.execute("RESET ROLE")
            await con.execute(ddl)
            for t_ in TABLAS:
                await con.execute(f"ANALYZE {t_}")
            await _entrar(con, sonda, nuestro, usuario)
            for c in cs:
                ms, plan = await medir(con, c)
                despues.setdefault(c.clave, {})[ddl] = {
                    "ms": ms,
                    "plan": resumen(plan),
                    "seq_scan": hay_seq_scan(plan, set(TABLAS)),
                }
            # Cada candidato se mide SOLO, no acumulado: dos índices puestos a la
            # vez no dejan decir cuál de los dos hizo el trabajo.
            await con.execute("RESET ROLE")
            await con.execute(f"DROP INDEX {ddl.split()[2]}")
            for t_ in TABLAS:
                await con.execute(f"ANALYZE {t_}")
            await _entrar(con, sonda, nuestro, usuario)

        # --- las combinaciones: lo que haría una migración de verdad --------------
        combinaciones = []
        for titulo, ddls, claves in COMBINACIONES:
            await con.execute("RESET ROLE")
            for ddl in ddls:
                await con.execute(ddl)
            for t_ in TABLAS:
                await con.execute(f"ANALYZE {t_}")
            await _entrar(con, sonda, nuestro, usuario)
            medidas = {}
            for clave in claves:
                ms, plan = await medir(con, por_clave[clave])
                medidas[clave] = {"ms": ms, "plan": resumen(plan)}
            combinaciones.append({"titulo": titulo, "ddls": ddls, "medidas": medidas})
            # Se deshace entera antes de la siguiente, por lo mismo de siempre:
            # dos cambios a la vez no dejan decir cuál hizo el trabajo.
            await con.execute("RESET ROLE")
            for ddl in reversed(ddls):
                if ddl.startswith("CREATE INDEX"):
                    await con.execute(f"DROP INDEX {ddl.split()[2]}")
                else:
                    await con.execute(REPONER[ddl.split()[2]])
            for t_ in TABLAS:
                await con.execute(f"ANALYZE {t_}")
            await _entrar(con, sonda, nuestro, usuario)

        # --- lo que cuesta ESCRIBIR con un índice de más -------------------------
        await con.execute("RESET ROLE")
        con_indice = await _coste_de_escribir(con, nuestro)
        await con.execute("DROP INDEX ix_usage_events_tenant_id")
        sin_indice = await _coste_de_escribir(con, nuestro)
        await con.execute(REPONER["ix_usage_events_tenant_id"])
        for t_ in TABLAS:
            await con.execute(f"ANALYZE {t_}")
        await _entrar(con, sonda, nuestro, usuario)

        salida = {
            "escritura": {
                "filas": ALTAS_DE_PRUEBA,
                "con_indice_de_sobra_ms": con_indice,
                "sin_indice_de_sobra_ms": sin_indice,
            },
            "combinaciones": combinaciones,
            "conteos": conteos,
            "del_tenant": nuestras,
            "como_dueño_sin_rls": como_dueño,
            "antes": antes,
            "sin_apoyo": sin_apoyo,
            "despues": despues,
            "indices": indices,
            "objetivos": objetivos,
            "consultas": {c.clave: {"titulo": c.titulo, "origen": c.origen} for c in cs},
        }
    finally:
        await tx.rollback()
        await con.close()

    if como_json:
        print(json.dumps(salida, indent=2, ensure_ascii=False))
        return 0

    _informe(salida)
    return 0


def _informe(s: dict) -> None:
    print("\n=== VOLUMEN SEMBRADO (sintético, revertido al terminar) ===")
    for t_, n in s["conteos"].items():
        print(f"  {t_:20s} {n:>9,d} filas   (del tenant medido: {s['del_tenant'][t_]:,d})")

    print("\n=== ANTES: el rol de la aplicación, con contexto de tenant ===")
    print(f"{'consulta':32s} {'ms (app)':>10s} {'ms (dueño)':>11s}  seq scan por la política")
    for clave, dato in s["antes"].items():
        dueño = s["como_dueño_sin_rls"].get(clave)
        d = f"{dueño:10.2f}" if dueño is not None else "         —"
        seq = ", ".join(dato["seq_scan"]) or "—"
        print(f"{clave:32s} {dato['ms']:10.2f} {d:>11s}  {seq}")

    print("\n=== ¿QUÉ SOSTIENE HOY CADA POLÍTICA? (se quita el índice y se vuelve a medir) ===")
    for clave_apoyo, dato in s["sin_apoyo"].items():
        indice, consulta = clave_apoyo.split("|")
        base = s["antes"][consulta]["ms"]
        factor = dato["ms"] / base if base else 0
        seq = ", ".join(dato["seq_scan"])
        print(
            f"  sin {indice:30s} → {consulta:24s} "
            f"{base:8.2f} → {dato['ms']:9.2f} ms (x{factor:5.1f})"
            + (f"  SEQ SCAN: {seq}" if seq else "")
        )

    print("\n=== DESPUÉS, cada índice candidato MEDIDO SOLO ===")
    for ddl in s["indices"]:
        nombre = ddl.split()[2]
        objetivo = s["objetivos"][ddl]
        print(f"\n-- {nombre}   (objetivo: {', '.join(objetivo)})\n   {ddl}")
        for clave, dato in s["antes"].items():
            d = s["despues"][clave][ddl]
            delta = (dato["ms"] - d["ms"]) / dato["ms"] * 100 if dato["ms"] else 0
            marca = " <-- objetivo" if clave in objetivo else ""
            print(f"   {clave:30s} {dato['ms']:9.3f} → {d['ms']:9.3f} ms ({delta:+6.1f}%){marca}")

    e = s["escritura"]
    delta = (
        (e["con_indice_de_sobra_ms"] - e["sin_indice_de_sobra_ms"])
        / e["con_indice_de_sobra_ms"]
        * 100
    )
    print("\n=== LO QUE CUESTA ESCRIBIR EN LA TABLA QUE SOLO CRECE ===")
    print(f"  {e['filas']:,d} altas en usage_events, el mejor de tres:")
    print(
        f"    con ix_usage_events_tenant_id (prefijo de los otros dos): {e['con_indice_de_sobra_ms']:8.1f} ms"
    )
    print(
        f"    sin él:                                                  {e['sin_indice_de_sobra_ms']:8.1f} ms  ({delta:+.1f}%)"
    )

    print("\n=== LO QUE HARÍA UNA MIGRACIÓN: poner el compuesto Y quitar lo que sobra ===")
    for combo in s["combinaciones"]:
        print(f"\n-- {combo['titulo']}")
        for ddl in combo["ddls"]:
            print(f"     {ddl}")
        for clave, d in combo["medidas"].items():
            base = s["antes"][clave]["ms"]
            delta = (base - d["ms"]) / base * 100 if base else 0
            print(f"   {clave:26s} {base:9.3f} → {d['ms']:9.3f} ms ({delta:+6.1f}%)")
            for linea in d["plan"].splitlines():
                print("      " + linea)

    print("\n=== PLANES CON EL ROL DE LA APLICACIÓN (antes de tocar nada) ===")
    for clave, dato in s["antes"].items():
        print(f"\n-- {clave}: {s['consultas'][clave]['titulo']}")
        print(f"   origen: {s['consultas'][clave]['origen']}  ·  {dato['ms']:.3f} ms")
        for linea in dato["plan"].splitlines():
            print("   " + linea)

    print("\n=== PLANES DE LOS CANDIDATOS QUE GANAN ===")
    for ddl in s["indices"]:
        nombre = ddl.split()[2]
        for clave in s["objetivos"][ddl]:
            base = s["antes"][clave]["ms"]
            d = s["despues"][clave][ddl]
            if not base or (base - d["ms"]) / base < 0.15:
                continue
            print(f"\n-- {clave} con {nombre}: {base:.3f} → {d['ms']:.3f} ms")
            for linea in d["plan"].splitlines():
                print("   " + linea)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Auditoría de planes bajo RLS (#187)")
    p.add_argument("--json", action="store_true", help="volcar el crudo")
    raise SystemExit(asyncio.run(main(p.parse_args().json)))
