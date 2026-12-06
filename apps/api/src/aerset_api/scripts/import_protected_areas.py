# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import Spanish protected areas from MITECO, served by IEPNB.

Runs as the OWNER role: `protected_areas` is platform reference data and the
application role only has SELECT on it.

    uv run python -m aerset_api.scripts.import_protected_areas

Two datasets, one table:

  ENP      Espacios Naturales Protegidos — national and regional figures, and
           the only source that carries the managing authority, which is the
           thing RD 1180/2018 art. 19.2 actually requires you to contact.
  RN2000   Red Natura 2000 — ZEPA / LIC / ZEC. Its `designacion` column is NULL
           on every row, so the designation is derived from the identifier
           suffix instead (`ES4220018_LIC_ZEC`).

Licence: MITECO data is reusable under Ley 37/2007 with attribution. The source
and the vintage are stored per row because the attribution has to name both
wherever the data is shown.

WHY A BULK IMPORT IS FINE HERE and would not be for ENAIRE: this licence permits
commercial reuse; ENAIRE grants nothing. See README ADR-013.
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

import httpx2
import structlog
from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_domain.persistence.database import build_engine, build_session_factory

log = structlog.get_logger()

WFS_BASE = "https://geoserver.iepnb.es/geoserver"
PAGE_SIZE = 200
# Some polygons are very large; the service is not fast on big pages.
TIMEOUT = httpx2.Timeout(180.0, connect=30.0)

DATASETS = [
    {"source": "ENP", "path": "ENP/wfs", "type_name": "ENP:enp"},
    {"source": "RN2000", "path": "RN2000/wfs", "type_name": "RN2000:rn2000"},
]

# `ES4220018_LIC_ZEC` -> "LIC/ZEC". RN2000 rows have no designation column.
RN2000_SUFFIXES = {
    "LIC_ZEC": ("LIC/ZEC", "ZEC"),
    "ZEC": ("Zona Especial de Conservación", "ZEC"),
    "LIC": ("Lugar de Importancia Comunitaria", "LIC"),
    "ZEPA": ("Zona de Especial Protección para las Aves", "ZEPA"),
}


def classify(source: str, props: dict[str, Any]) -> tuple[str | None, str | None]:
    """Designation label and short code for one feature."""
    if source == "ENP":
        return props.get("designacion"), props.get("cod_desig")

    ident = str(props.get("id_espacio_proteg") or "")
    ref = str(props.get("id_ref") or "")
    suffix = ident[len(ref) :].strip("_") if ident.startswith(ref) else ""
    if suffix in RN2000_SUFFIXES:
        return RN2000_SUFFIXES[suffix]
    return "Red Natura 2000", "RN2000"


async def fetch_page(client: httpx2.AsyncClient, ds: dict, start: int) -> list[dict]:
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": ds["type_name"],
        "outputFormat": "application/json",
        "count": PAGE_SIZE,
        "startIndex": start,
        # Ask for lon/lat ordering explicitly. Left to its own devices the
        # service declares urn:ogc:def:crs:EPSG::4326, which is lat/lon, and
        # GeoJSON consumers silently read every polygon inside out.
        "srsName": "EPSG:4326",
    }
    r = await client.get(f"{WFS_BASE}/{ds['path']}", params=params)
    r.raise_for_status()
    return r.json().get("features", [])


UPSERT = text(
    """
    INSERT INTO protected_areas
        (source, source_id, name, designation, designation_code,
         authority, region, attributes, dataset_vintage, geom)
    VALUES
        (:source, :source_id, :name, :designation, :code,
         :authority, :region, CAST(:attributes AS jsonb), :vintage,
         ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)))
    ON CONFLICT (source, source_id) DO UPDATE SET
        name = EXCLUDED.name,
        designation = EXCLUDED.designation,
        designation_code = EXCLUDED.designation_code,
        authority = EXCLUDED.authority,
        region = EXCLUDED.region,
        attributes = EXCLUDED.attributes,
        dataset_vintage = EXCLUDED.dataset_vintage,
        geom = EXCLUDED.geom,
        imported_at = now()
    """
)


def to_row(source: str, feature: dict, vintage: str) -> dict | None:
    """One WFS feature to the parameters of `UPSERT`, or None when it is skipped.

    The ONE mapping from the service's vocabulary to ours. The recorded sample the
    tests seed a fresh database with (`import_recorded`, issue #285) goes through it
    too, so a test that pins Santoña reads a row built exactly like the import's.
    """
    props = feature.get("properties") or {}
    geometry = feature.get("geometry")
    if not geometry:
        return None
    # RN2000 marks withdrawn sites rather than deleting them.
    if str(props.get("dado_de_baja") or "0") not in {"0", "None", ""}:
        return None

    source_id = str(props.get("id_espacio_proteg") or props.get("id") or "")
    if not source_id:
        return None

    designation, code = classify(source, props)
    return {
        "source": source,
        "source_id": source_id,
        "name": props.get("nombre") or source_id,
        "designation": designation,
        "code": code,
        "authority": props.get("nombre_organismo"),
        "region": props.get("nombres_ccaa_filtro"),
        # The service leaks raw Java array handles in a couple of
        # columns; they are useless and noisy, so drop them.
        "attributes": json.dumps(
            {k: v for k, v in props.items() if not (isinstance(v, str) and v.startswith("[L"))},
            ensure_ascii=False,
        ),
        "vintage": vintage,
        "geom": json.dumps(geometry),
    }


async def import_features(session, source: str, features: list[dict], vintage: str) -> list[str]:
    """Upsert these features of one dataset; return the `source_id` of each row written."""
    written = []
    for feature in features:
        row = to_row(source, feature, vintage)
        if row is None:
            continue
        await session.execute(UPSERT, row)
        written.append(row["source_id"])
    return written


async def import_dataset(session, client: httpx2.AsyncClient, ds: dict, vintage: str) -> int:
    source = ds["source"]
    total = 0
    start = 0

    while True:
        features = await fetch_page(client, ds, start)
        if not features:
            break

        total += len(await import_features(session, source, features, vintage))
        await session.commit()
        log.info("imported_page", source=source, start=start, running_total=total)
        start += PAGE_SIZE

    return total


def read_recorded(path: str | Path) -> dict:
    """A RECORDED set of features on disk, parsed. Sync on purpose: it is read once."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


async def import_recorded(session, document: dict) -> list[tuple[str, str]]:
    """Upsert a recorded set of features, offline; return the `(source, source_id)` written.

    The document is `{"dataset_vintage": …, "datasets": {"ENP": FeatureCollection,
    "RN2000": FeatureCollection}}`, i.e. the service's own answers kept on disk —
    `apps/api/tests/fixtures/miteco/protected_areas_sample.json` is the one that
    exists, eight real features clipped around the places the tests pin (#285). It
    does NOT commit: whoever seeds decides the transaction, and whoever seeds is
    also who removes what this returns.
    """
    vintage = str(document["dataset_vintage"])
    written: list[tuple[str, str]] = []
    for source, collection in document["datasets"].items():
        ids = await import_features(session, source, collection["features"], vintage)
        written.extend((source, source_id) for source_id in ids)
    return written


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--vintage",
        default="2025",
        help="Dataset vintage recorded per row; shown with the attribution.",
    )
    args = parser.parse_args()

    settings = get_settings()
    engine = build_engine(settings.admin_database_url)
    factory = build_session_factory(engine)

    async with httpx2.AsyncClient(timeout=TIMEOUT) as client, factory() as session:
        counts = {}
        for ds in DATASETS:
            counts[ds["source"]] = await import_dataset(session, client, ds, args.vintage)

        rows = (
            await session.execute(
                text(
                    "SELECT source, count(*), count(authority) "
                    "FROM protected_areas GROUP BY source ORDER BY source"
                )
            )
        ).all()

    log.info("import_done", imported=counts, in_table={r[0]: r[1] for r in rows})
    for source, n, with_authority in rows:
        log.info("dataset", source=source, rows=n, with_authority=with_authority)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
