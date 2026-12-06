# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import Spain's aerodromes, heliports and landing sites.

Runs as the OWNER role: `aerodromes` is platform reference data and the
application role only has SELECT on it.

    uv run python -m aerset_api.scripts.import_aerodromes

SOURCE: OurAirports, **public domain**, not ENAIRE — and that is the whole point
of this file, so it is worth writing down why.

ENAIRE publishes a richer list (755 facilities against 582 here, with the
operating company and the operating-hours code). We do not import it. Their legal
notice prohibits reproduction of the site's **databases** "salvo autorización
previa por escrito de ENAIRE", and its section on the AIP pulls both
`aip.enaire.es` and Insignia/servAIS under those same terms by name. A bulk copy
of their aerodrome table is exactly the reproduction that clause forbids. It is
the same reasoning that already keeps UAS geographical zones and NOTAM as live
queries in `routes/geo.py` (README ADR-012) — one rule, applied consistently.

What is NOT theirs is the underlying fact that an airfield sits at a coordinate
under an ICAO code. OurAirports publishes those facts under a public-domain
dedication, so building the inventory from it removes the question entirely
rather than answering it optimistically.

WHAT THIS COSTS, stated plainly so nobody rediscovers it as a bug: fewer rows
(582 vs 755), no operator company, no operating-hours code, and `iata_code` empty
on 530 of 582. Where an ENAIRE-only field genuinely matters — the CTR frequency
and the drone-coordination phone — the answer is a LIVE query with attribution
and a link out to their viewer, never a stored copy. See issue #50.

IDEMPOTENT: keyed on the OurAirports identifier, so a re-run updates in place.
Nothing is ever deleted — a facility vanishing from a feed is far more likely to
be a bad download than a closed airport.
"""

import asyncio
import csv
import io
import json
from datetime import UTC, datetime

import httpx2
import structlog
from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_domain.aerodrome_frequencies import SOURCE_URL as FREQUENCIES_SOURCE_URL
from aerset_domain.aerodrome_frequencies import to_frequency as frequency_row
from aerset_domain.persistence.database import build_engine, build_session_factory

log = structlog.get_logger()

# The project's own canonical export. Public domain: "OurAirports is a free site
# where visitors can explore the world's airports… the data is in the public
# domain" — https://ourairports.com/data/
SOURCE_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
#: The communications table, same project and same public-domain dedication.
#: The AIP's AIXM datasets were checked first and carry no frequencies at all,
#: so this is the only bulk source that is ours to keep — see migration 0019.
FREQUENCIES_URL = FREQUENCIES_SOURCE_URL
SOURCE = "ourairports"
#: Shown to the operator wherever this data appears. The licence needs no
#: attribution — the dedication is public domain — but naming the source is how
#: someone judges whether to trust a row, which matters more here than the
#: licence does.
ATTRIBUTION = "OurAirports · dominio público"
COUNTRY = "ES"

FEET_TO_M = 0.3048

# OurAirports' vocabulary mapped onto ours. Kept explicit rather than passed
# through, because these drive what an operator is shown: a `closed` airfield
# must not be presented like a live one.
KIND_BY_TYPE = {
    "large_airport": "AD",
    "medium_airport": "AD",
    "small_airport": "AD",
    "heliport": "HP",
    "seaplane_base": "LS",
    "balloonport": "LS",
    "closed": "ABANDONED",
}


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    v = value.strip()
    return v or None


def to_row(r: dict) -> dict | None:
    """One CSV record to one row, or None when it cannot be placed on a map."""
    ident = _clean(r.get("ident"))
    try:
        lat = float(r["latitude_deg"])
        lon = float(r["longitude_deg"])
    except TypeError, ValueError, KeyError:
        return None
    if not ident:
        return None
    # Spain including the Canaries, Ceuta and Melilla. A row outside this box
    # means the coordinate columns were swapped somewhere, and dropping it loudly
    # beats drawing an airfield in the Gulf of Guinea — the lon/lat inversion is
    # the mistake that once cost this codebase a silent zero-row MITECO query.
    if not (27.0 <= lat <= 44.5 and -19.0 <= lon <= 5.0):
        log.warning("aerodrome_outside_spain", ident=ident, lat=lat, lon=lon)
        return None

    elevation_ft = _clean(r.get("elevation_ft"))
    # An ICAO code is four letters. OurAirports puts a local identifier in
    # `ident` when there is no ICAO one, so storing that as `icao` would invent
    # codes that do not exist.
    icao = ident if len(ident) == 4 and ident.isalpha() else None

    return {
        "source_id": ident,
        "icao": icao,
        "iata": _clean(r.get("iata_code")),
        "name": _clean(r.get("name")) or ident,
        "kind": KIND_BY_TYPE.get(_clean(r.get("type")) or "", "LS"),
        "lat": lat,
        "lon": lon,
        "elevation_m": round(float(elevation_ft) * FEET_TO_M, 1) if elevation_ft else None,
        # OurAirports carries no operating company; the field stays NULL rather
        # than being filled with something plausible.
        "operator_name": None,
        "city": _clean(r.get("municipality")),
        "hours_code": None,
        "attributes": json.dumps(
            {k: v for k, v in r.items() if v and v.strip()}, ensure_ascii=False
        ),
    }


UPSERT = text(
    """
    INSERT INTO aerodromes (
        source_id, icao, iata, name, kind, lat, lon, elevation_m,
        operator_name, city, hours_code, attributes, source, dataset_vintage, imported_at
    ) VALUES (
        :source_id, :icao, :iata, :name, :kind, :lat, :lon, :elevation_m,
        :operator_name, :city, :hours_code, CAST(:attributes AS jsonb),
        :source, :dataset_vintage, now()
    )
    ON CONFLICT (source_id) DO UPDATE SET
        icao = EXCLUDED.icao,
        iata = EXCLUDED.iata,
        name = EXCLUDED.name,
        kind = EXCLUDED.kind,
        lat = EXCLUDED.lat,
        lon = EXCLUDED.lon,
        elevation_m = EXCLUDED.elevation_m,
        city = EXCLUDED.city,
        attributes = EXCLUDED.attributes,
        source = EXCLUDED.source,
        dataset_vintage = EXCLUDED.dataset_vintage,
        imported_at = now()
    """
)


UPSERT_FREQUENCY = text(
    """
    INSERT INTO aerodrome_frequencies (
        aerodrome_id, source_id, kind, description, frequency,
        notation, source, dataset_vintage, imported_at
    )
    SELECT a.id, :source_id, :kind, :description, :frequency,
           :notation, :source, :dataset_vintage, now()
    FROM aerodromes a
    WHERE a.source_id = :airport_ident
    ON CONFLICT (source_id) DO UPDATE SET
        kind = EXCLUDED.kind,
        description = EXCLUDED.description,
        frequency = EXCLUDED.frequency,
        notation = EXCLUDED.notation,
        dataset_vintage = EXCLUDED.dataset_vintage,
        imported_at = now()
    """
)


def to_frequency(r: dict) -> dict | None:
    """One CSV record to the importer's row dict, or None when it cannot be shown.

    The reading itself is `aerset_domain.aerodrome_frequencies.to_frequency`,
    shared with the worker's daily refresh (#341), so the one-off import and the
    job cannot disagree about what a row is. Dropped when it has no value, no
    service label, no airfield or no id; NOT dropped for sitting outside the VHF
    band (HF and UHF assignments are real).
    """
    row = frequency_row(r)
    if row is None:
        return None
    return {
        "source_id": row.source_id,
        "airport_ident": row.airport_ident,
        "kind": row.kind,
        "description": row.description,
        "frequency": row.frequency,
        "notation": row.notation,
    }


async def main() -> None:
    settings = get_settings()
    engine = build_engine(settings.admin_database_url)
    factory = build_session_factory(engine)

    async with httpx2.AsyncClient(timeout=120, follow_redirects=True) as client:
        r = await client.get(SOURCE_URL)
        r.raise_for_status()
        records = [
            rec for rec in csv.DictReader(io.StringIO(r.text)) if rec.get("iso_country") == COUNTRY
        ]
        fr = await client.get(FREQUENCIES_URL)
        fr.raise_for_status()
        freq_records = list(csv.DictReader(io.StringIO(fr.text)))

    rows, skipped = [], 0
    for rec in records:
        row = to_row(rec)
        if row is None:
            skipped += 1
            continue
        rows.append(row)

    if not rows:
        # An empty answer must leave yesterday's data alone: a download that
        # failed halfway is not evidence that Spain has no airfields.
        log.error("no_rows_fetched", note="source returned nothing; table left untouched")
        await engine.dispose()
        return

    # The day the file was fetched. OurAirports has no release number, so the
    # date is the honest answer to "how old is this".
    vintage = datetime.now(tz=UTC).date().isoformat()

    # Only frequencies whose airfield we actually imported. The feed is global,
    # and a row pointing at an ident outside Spain simply matches nothing — the
    # INSERT ... SELECT drops it without an error, which is the intent.
    idents = {row["source_id"] for row in rows}
    freq_rows = []
    for rec in freq_records:
        if rec.get("airport_ident") not in idents:
            continue
        frequency = to_frequency(rec)
        if frequency is not None:
            freq_rows.append(frequency)

    async with factory() as session:
        for row in rows:
            await session.execute(UPSERT, {**row, "source": SOURCE, "dataset_vintage": vintage})
        # After the aerodromes, always: the frequency upsert resolves its foreign
        # key by looking the airfield up by `source_id`, so a new airfield and its
        # frequencies land in the right order within the one transaction.
        for row in freq_rows:
            await session.execute(
                UPSERT_FREQUENCY, {**row, "source": SOURCE, "dataset_vintage": vintage}
            )
        await session.commit()

        summary = (
            await session.execute(
                text(
                    "SELECT kind, count(*), count(icao) "
                    "FROM aerodromes GROUP BY kind ORDER BY count(*) DESC"
                )
            )
        ).all()

    log.info(
        "import_done",
        source=ATTRIBUTION,
        vintage=vintage,
        fetched=len(rows),
        skipped=skipped,
        frequencies=len(freq_rows),
    )
    for kind, n, with_icao in summary:
        log.info("kind", kind=kind, rows=n, with_icao=with_icao)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
