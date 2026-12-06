# SPDX-License-Identifier: AGPL-3.0-or-later
"""The radio frequencies of the aerodromes near a point: reading OurAirports' file (#341).

PURE: the file comes in as text, rows come out. Downloading it is the worker's
(`jobs/aerodrome_frequencies.py`, once a day), storing it is the table migration
**0019** created (`aerodrome_frequencies`) and serving it is `GET /v1/geo/frequencies`
and the live view of a shoot (`GET /v1/shoots/{id}/live`). The one-off importer
(`aerset_api/scripts/import_aerodromes.py`) reads its frequencies through
`to_frequency` too, so there is ONE reading of a row and not two that drift.

## Why this table and not a new one

Issue #341 asked for «una tabla nueva de referencia». It already existed: migration
0019 has been holding OurAirports' `airport-frequencies.csv` for Spain since
2026-07, filled by hand from `import_aerodromes.py` (the RUNBOOK's §11, «582
aeródromos + 249 frecuencias»). A second table with the same rows from the same file
would be two copies of one fact that start disagreeing on the first day one of them
is refreshed and the other is not. What was missing was not a table: it was
the REFRESH — a copy loaded once in July is a July copy — and that is the job.

## Licence and what this data is NOT

OurAirports dedicates its data to the **public domain** (https://ourairports.com/data/,
read 2026-10-01: «All data is released to the Public Domain»), so no attribution is
owed; it is named anyway, because the name is how a pilot judges whether to trust a
row. It is a volunteer transcription and **not the AIP**. Migration 0019 measured
what that costs — fewer rows than the AIP tables, and 25 kHz notation where the AIP
prints 8.33 kHz channel designators (118.1 for channel 118.105) — so every answer
travels with `VERIFY_IN_AIP` and the AIP's address. ENAIRE's AIP is the authoritative
list, and the product never copies it (README ADR-012: their notice forbids
reproducing the databases of the site).

## The service vocabulary, and why it is folded conservatively

The source's `type` column is free text. Measured on 2026-10-01 over the 378 Spanish
rows: `TWR` 63, `APP` 45, `GND` 42, `ATIS` 19, `CTAF` 12, `VHF` 6, `RADIO` 5, and a
tail of spellings — `twr`, `Tower`, `Approach`, `LEZG_APP`, `LEHC_AFIS`, `Info`,
`A/G`, `UNIC`, `auto informacion`… `service_of` folds ONLY the unambiguous synonyms
onto the six services #341 names (TWR, APP, GND, ATIS, AFIS, CTAF) and everything
else is `OTHER` with the source's own `kind` beside it. Guessing that an `INFO` is an
AFIS or a `RADIO` a CTAF would be us deciding which frequency a pilot calls, and a
wrong label on a frequency is worse than a bare one — the rule `_frequency_notation`
already applies in `routes/geo.py`.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

#: The file, on the project's own GitHub Pages (repository
#: `davidmegginson/ourairports-data`). The same URL the importer has used since 0019.
SOURCE_URL = "https://davidmegginson.github.io/ourairports-data/airport-frequencies.csv"
#: Where a person reads what the data is and its dedication.
DATA_PAGE_URL = "https://ourairports.com/data/"
#: The `source` column value, shared with `aerodromes` (migration 0018).
SOURCE = "ourairports"
#: Named wherever a frequency is shown. Copy, so Spanish, like the other attributions.
ATTRIBUTION = "Frecuencias: OurAirports · dominio público"
LICENCE = "Public domain"
#: The authoritative text. ENAIRE's AIP, which is where every one of these is checked.
AIP_URL = "https://aip.enaire.es/AIP/AIP-es.html"

#: The columns the file must carry, in the order it carries them today. A file whose
#: header differs is a file this module does not understand, and it is REFUSED
#: rather than read by position: a column added in the middle would shift every
#: frequency one place and nothing would fail.
EXPECTED_HEADER = ("id", "airport_ref", "airport_ident", "type", "description", "frequency_mhz")

#: A body past this is not the file we asked for (measured 2026-10-01: 1.301.981 B for
#: 30.382 rows worldwide).
MAX_BYTES = 16 * 1024 * 1024

#: The six services #341 names, in the order a pilot looks for them: who controls the
#: airspace first, then the information broadcasts, then the ground.
SERVICES = ("APP", "TWR", "AFIS", "ATIS", "GND", "CTAF")
OTHER = "OTHER"

#: Exact (case-insensitive) spellings that mean one of the six, and nothing looser.
_SYNONYMS: dict[str, str] = {
    "TWR": "TWR",
    "TOWER": "TWR",
    "APP": "APP",
    "APPROACH": "APP",
    "GND": "GND",
    "GROUND": "GND",
    "GMC": "GND",
    "ATIS": "ATIS",
    "ATIS DEP": "ATIS",
    "ATIS ARR": "ATIS",
    "AFIS": "AFIS",
    "CTAF": "CTAF",
}


class UnreadableFrequencies(ValueError):
    """The file is not the shape this module reads. Never «Spain has no frequencies»."""


@dataclass(frozen=True)
class FrequencyRow:
    """One row of the file, as it is stored in `aerodrome_frequencies`."""

    source_id: str
    airport_ident: str
    #: The source's own `type`, verbatim (trimmed, at most 20 characters, the column).
    kind: str
    description: str | None
    #: TEXT, never a float: see migration 0019 («118.1» must not become «118.10»).
    frequency: str
    #: OurAirports publishes 25 kHz frequencies throughout, never 8.33 kHz channel
    #: designators, so the notation is stated rather than guessed per row.
    notation: str = "MHZ"


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def to_frequency(record: dict) -> FrequencyRow | None:
    """One CSV record to one row, or `None` when it cannot be shown to a pilot.

    A row is dropped when it has no value, no service label, no airfield or no id.
    It is NOT dropped for being outside the VHF band: HF and UHF assignments are
    real, and silently deleting published data because it surprised us is how a
    dataset starts lying by omission (the importer's rule since 0019).
    """
    frequency = _clean(record.get("frequency_mhz"))
    kind = _clean(record.get("type"))
    ident = _clean(record.get("airport_ident"))
    source_id = _clean(record.get("id"))
    if not (frequency and kind and ident and source_id):
        return None
    return FrequencyRow(
        source_id=source_id[:64],
        airport_ident=ident,
        kind=kind[:20],
        # Often identical to `kind`; kept anyway, because where it differs it is the
        # call sign («Burgos Information»), which is what is said on air.
        description=_clean(record.get("description")),
        frequency=frequency[:20],
    )


def parse_csv(body: str) -> list[FrequencyRow]:
    """Every readable row of the file. Raises `UnreadableFrequencies` on a foreign shape.

    An empty file, a file with no data rows and a file whose header is not
    `EXPECTED_HEADER` are all refused: none of them is evidence that the world has
    no frequencies, and the caller must leave yesterday's rows alone.
    """
    if not body or not body.strip():
        raise UnreadableFrequencies("empty body")
    reader = csv.DictReader(io.StringIO(body))
    header = tuple(reader.fieldnames or ())
    if header != EXPECTED_HEADER:
        raise UnreadableFrequencies(f"unexpected header {header!r}")
    rows = [row for row in (to_frequency(record) for record in reader) if row is not None]
    if not rows:
        raise UnreadableFrequencies("no readable rows")
    return rows


def service_of(kind: str | None) -> str:
    """The service a row's `kind` names, folded conservatively (see the header).

    The ident-prefixed spellings ENAIRE's own naming leaks into the file
    (`LEZG_APP`, `LEHC_AFIS`) are read by their suffix, which is the only part that
    names a service; anything else unknown is `OTHER`.
    """
    if not kind:
        return OTHER
    folded = " ".join(kind.strip().upper().split())
    if folded in _SYNONYMS:
        return _SYNONYMS[folded]
    head, _, tail = folded.rpartition("_")
    if head and tail in SERVICES:
        return tail
    return OTHER


def service_rank(kind: str | None) -> int:
    """Sort key: the six services in `SERVICES` order, then everything else."""
    service = service_of(kind)
    return SERVICES.index(service) if service in SERVICES else len(SERVICES)
