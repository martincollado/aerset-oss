# SPDX-License-Identifier: AGPL-3.0-or-later
"""The six Spanish VOLMET stations, as the AIP prints them.

VOLMET is a **continuous broadcast of aeronautical meteorology** — the METAR of
the main airports plus QNH and TREND — transmitted in the aeronautical VHF voice
band by ENAIRE. It is not a service you call and it is not a table of an
aerodrome: it is an EN-ROUTE service of national scope, and that is exactly why
it is a THIRD provenance in this product and not a row of either of the two that
already exist.

## Where this sits among the frequencies this product already shows

`docs/decisiones/metar-taf-dossier.md` §4 measured the three and the distinction
is the whole point of keeping them apart:

- `AerodromeFrequency` (`routes/geo.py`) is a stored row of an airfield's own
  published communications table — our `aerodrome_frequencies`, a public-domain
  dataset with its own vintage.
- `RadioFrequency` (`routes/geo.py`) is ENAIRE's LIVE contact frequency for the
  airspace over a point, fetched per request.
- **This is neither.** It is a national en-route broadcast, transcribed by hand
  from the AIP, and nobody answers on it. Merging any two of the three would hide
  which is which precisely where an operator needs to know.

## The discipline is migration 0064's: a curated constant carries its provenance

Every figure below was read from the official document, not from a search result
and not from memory: `SOURCE_URL`, `VINTAGE` and `REVIEWED_AT` say which document,
which AIRAC amendment and the day somebody contrasted it. **A frequency number
that nobody verified is the exact failure 0064 exists to prevent** — and here it
costs more than a wrong date on a screen, because what is on the other side is a
radio somebody tunes.

The verification is the one recorded in the dossier (lane 53a, 2026-08-25): AIP
España, GEN 3.5, section 7 «SERVICIO VOLMET», pages GEN 3.5-36 to GEN 3.5-38,
AIRAC AMDT 07/26, WEF 06-AUG-26. All six stations are H24, all six broadcast
continuously (`CNS`) and all six carry «Informe MET, QNH y TREND».

## THE ICAO CODES ARE OURS, NOT THE AIP'S

**The AIP prints NAMES, never location indicators.** `MADRID`, `LAS PALMAS`, and
a list of aerodromes written as `Madrid-Barajas`, `Gran Canaria`, `Alicante-Elche`.
Every `icao` field below is therefore a DERIVATION of ours, made so that «nearest»
can be computed against a coordinate at all, and each one carries the reasoning
that produced it. Under 0064 what is CITED and what is DERIVED are not written
the same way, so:

- `name`, `call_sign`, `frequency`, `aip_marking`, `schedule`, `broadcast` and
  `aerodromes_broadcast` are TRANSCRIBED from the AIP and may only change when
  the AIP does.
- `icao`, `lat` and `lon` are DERIVED by us. The coordinates are the ones our own
  `aerodromes` table holds for that indicator (`AERODROME_SOURCE` /
  `AERODROME_VINTAGE`), copied here so this module stays pure — `shared-domain`
  cannot query — and crossed back against the table by
  `apps/api/tests/test_volmet.py`, which is what stops the copy drifting.

## «Nearest» is honest about what it can and cannot say

`stations_by_distance` measures the great circle from the flight's point to the
coordinate of the aerodrome the station is NAMED AFTER. That is a real,
reproducible quantity and it is the only one available; it is **not** a statement
about reception.

**VHF coverage is not a radius around an airport.** It is line of sight from the
transmitter — which is not necessarily at that airport — and it depends on the
listener's height above ground, on the terrain in between and on the transmitter's
power. At a few metres over a valley floor a station 40 km away may be unreadable
while one 300 km away is perfectly clear from 1.000 ft. So the nearest station by
distance is the reasonable place to start listening and nothing more, and every
surface that prints it has to say so — the copy on the shoot's operations screen
carries that caveat next to the figure, not in a footnote.

Which is also why `stations_by_distance` returns ALL SIX, sorted, instead of one:
the other five stay reachable, exactly like the NOTAM this screen sets aside.

## What this module does NOT assert

It does not say the broadcast will be received, it does not say a METAR heard on
it applies to the point of the flight, and it does not replace any check or any
filing. It is information about where an aeronautical weather bulletin is on the
air.
"""

from dataclasses import dataclass, field
from datetime import date

from aerset_domain.geotrack import haversine_m

#: The document every transcribed field below comes from.
SOURCE_URL = "https://aip.enaire.es/aip/contenido_AIP/GEN/LE_GEN_3_5_es.pdf"

#: WHICH edition of it. «AIP España, GEN 3.5» on its own does not identify a
#: text: that section moves with every AIRAC cycle, and a frequency is exactly
#: the kind of value an amendment moves.
VINTAGE = "AIP España · GEN 3.5 · AIRAC AMDT 07/26 · WEF 06-AUG-26"

#: When the six rows were contrasted against the document, one by one. It is the
#: verification recorded in `docs/decisiones/metar-taf-dossier.md` §4.
REVIEWED_AT = date(2026, 8, 25)

#: Where the DERIVED coordinates come from: our own `aerodromes` table, which is
#: OurAirports. Written beside the values because they are a second copy of rows
#: that live in the database, and a copy with no stated origin is how the two
#: drift with nobody noticing.
AERODROME_SOURCE = "Aeródromos: OurAirports · dominio público (tabla `aerodromes`)"
AERODROME_VINTAGE = "2026-07-27"


@dataclass(frozen=True, slots=True)
class VolmetStation:
    """One row of the AIP's VOLMET table, plus the coordinate we derived for it."""

    #: The station's name AS THE AIP PRINTS IT, in capitals. Transcribed.
    name: str
    #: The call sign of the broadcast, e.g. «Madrid VOLMET A3E». Transcribed.
    call_sign: str
    #: The figure, as printed, without a unit. Transcribed.
    frequency: str
    #: What the AIP writes in the notation column: `"C"` (8.33 kHz channel
    #: designator) or `"MHz"`. Transcribed, and NOT interpreted here — see
    #: `notation_of`, and see `_frequency_notation` in `routes/geo.py`, which is
    #: the rule this has to agree with.
    aip_marking: str
    #: Hours of service, as printed. All six are H24 today.
    schedule: str
    #: Broadcast period, as printed. `CNS` is «radiodifusiones continuas».
    broadcast: str
    #: The aerodromes whose report goes out on it, WITH THE AIP'S OWN SPELLING —
    #: names, never location indicators. Transcribed, and deliberately not
    #: mapped: the mapping would be one derivation per name, and none of them is
    #: needed to answer «what will I hear on this frequency».
    aerodromes_broadcast: tuple[str, ...]
    #: DERIVED BY US: the location indicator of the aerodrome the station is
    #: named after. See the module header. Each station says why below.
    icao: str
    #: DERIVED BY US: that aerodrome's coordinate, copied from our `aerodromes`
    #: table. NOT the transmitter's position, which the AIP does not publish.
    lat: float
    lon: float
    #: Why this station maps to that indicator. Written per station because the
    #: derivation is ours and 0064 asks for what is derived to say so.
    icao_reasoning: str = field(default="")


#: What every station broadcasts, as the AIP prints it. Identical across the six,
#: so it is written once — a value repeated six times is six chances to transcribe
#: it five ways.
CONTENT = "Informe MET, QNH y TREND"

#: The six stations, in the order the AIP lists them.
#:
#: The five `C` and the one `MHz` are not a formatting accident and the dossier
#: measured why they agree with code this repository already had: 126.205,
#: 127.605, 126.005 and 126.605 end in `05` and 128.380 ends in `80`, all five of
#: which are 8.33 kHz channel designator decimals; 126.200 ends in `00`, which is
#: not one, consistent with the AIP marking it in MHz. The document and
#: `_CHANNEL_833_TAILS` agree without having consulted each other.
STATIONS: tuple[VolmetStation, ...] = (
    VolmetStation(
        name="MADRID",
        call_sign="Madrid VOLMET A3E",
        frequency="126.205",
        aip_marking="C",
        schedule="H24",
        broadcast="CNS",
        aerodromes_broadcast=(
            "Madrid-Barajas",
            "Barcelona-El Prat",
            "Sevilla",
            "Málaga",
            "Valencia",
            "Alicante-Elche",
            "Bilbao",
            "Lisboa",
            "Bordeaux",
        ),
        icao="LEMD",
        lat=40.493407,
        lon=-3.572249,
        icao_reasoning=(
            "The AIP names the station MADRID and opens its list with "
            "«Madrid-Barajas»; LEMD is that airport in our `aerodromes` table."
        ),
    ),
    VolmetStation(
        name="BARCELONA",
        call_sign="Barcelona VOLMET A3E",
        frequency="127.605",
        aip_marking="C",
        schedule="H24",
        broadcast="CNS",
        aerodromes_broadcast=(
            "Madrid-Barajas",
            "Barcelona-El Prat",
            "Palma de Mallorca",
            "Málaga",
            "Ibiza",
            "Girona",
            "Menorca",
            "Toulouse",
            "Marseille",
        ),
        icao="LEBL",
        lat=41.2971,
        lon=2.07846,
        icao_reasoning=(
            "BARCELONA, whose list names «Barcelona-El Prat»; LEBL is that "
            "airport in our `aerodromes` table."
        ),
    ),
    VolmetStation(
        name="ALICANTE",
        call_sign="Alicante VOLMET A3E",
        frequency="126.005",
        aip_marking="C",
        schedule="H24",
        broadcast="CNS",
        aerodromes_broadcast=(
            "Madrid-Barajas",
            "Palma de Mallorca",
            "Málaga",
            "Valencia",
            "Alicante-Elche",
            "Ibiza",
            "Granada-Jaén",
            "Alger",
            "Oran",
        ),
        icao="LEAL",
        lat=38.2822,
        lon=-0.558156,
        icao_reasoning=(
            "ALICANTE, whose list names «Alicante-Elche»; LEAL is that airport "
            "in our `aerodromes` table."
        ),
    ),
    VolmetStation(
        name="SANTIAGO",
        call_sign="Santiago VOLMET A3E",
        frequency="126.605",
        aip_marking="C",
        schedule="H24",
        broadcast="CNS",
        aerodromes_broadcast=(
            "Madrid-Barajas",
            "Barcelona-El Prat",
            "Asturias",
            "Santiago",
            "Lisboa",
            "Porto",
            "Faro",
            "Brest",
            "Nantes",
        ),
        icao="LEST",
        lat=42.896301,
        lon=-8.41514,
        icao_reasoning=(
            "SANTIAGO, whose list names «Santiago»; LEST is that airport in our `aerodromes` table."
        ),
    ),
    VolmetStation(
        name="SEVILLA",
        call_sign="Sevilla VOLMET A3E",
        frequency="128.380",
        aip_marking="C",
        schedule="H24",
        broadcast="CNS",
        aerodromes_broadcast=(
            "Madrid-Barajas",
            "Sevilla",
            "Málaga",
            "Gibraltar",
            "Lisboa",
            "Faro",
            "Casablanca",
            "Tanger",
            "Rabat",
        ),
        icao="LEZL",
        lat=37.417999,
        lon=-5.89311,
        icao_reasoning=(
            "SEVILLA, whose list names «Sevilla»; LEZL is that airport in our `aerodromes` table."
        ),
    ),
    VolmetStation(
        name="LAS PALMAS",
        call_sign="Las Palmas VOLMET A3E",
        frequency="126.200",
        aip_marking="MHz",
        schedule="H24",
        broadcast="CNS",
        aerodromes_broadcast=(
            "Gran Canaria",
            "Tenerife Norte",
            "Tenerife Sur",
            "Fuerteventura",
            "Lanzarote",
            "Casablanca",
            "Marrakech",
            "Agadir",
            "Madrid-Barajas",
            "Lisboa",
        ),
        icao="GCLP",
        lat=27.9319,
        lon=-15.3866,
        icao_reasoning=(
            "THE ONE WHERE THE TWO NAMES DIFFER, so it is the derivation most "
            "worth stating: the station is LAS PALMAS —the city, which is also "
            "the FIR— and the airport that serves it is printed «Gran Canaria» "
            "in its own list. GCLP is Gran Canaria Airport in our `aerodromes` "
            "table. The AIP publishes no indicator for either."
        ),
    ),
)


def notation_of(aip_marking: str) -> str:
    """`"CHANNEL"` or `"MHZ"`, from what the AIP printed.

    **Same rule as `routes/geo.py::_frequency_notation`, and the same reason.**
    Since 8.33 kHz spacing, a `C` in that column is a channel DESIGNATOR and the
    designator is not the carrier: channel 126.205 transmits on 126.200 MHz.
    Someone reading «126.205 MHz» into a 25 kHz radio finds no such frequency,
    and someone reading «126.2» into an 8.33 radio is on the wrong channel — so
    which of the two it is has to be printed, never guessed from the digits.

    Here the marking is DECLARED for all six, which is the branch that decides in
    `_frequency_notation` too: a declared notation wins over the decimals. The
    decimals are the fallback there and are not needed here, so the rule is not
    copied — what proves the two agree is `apps/api/tests/test_volmet.py`, which
    runs `_frequency_notation` over these same six figures, with the marking and
    without it, and requires the same answer. Two forms of one fact, crossed:
    the pattern of migrations 0055 and 0090.
    """
    marking = aip_marking.strip().lower()
    if marking == "mhz":
        return "MHZ"
    if marking in {"c", "channel", "canal"}:
        return "CHANNEL"
    raise ValueError(f"unknown AIP notation marking: {aip_marking!r}")


@dataclass(frozen=True, slots=True)
class StationDistance:
    """A station and how far the flight's point is from the aerodrome it is named
    after. See the module header for what that distance does and does not mean."""

    station: VolmetStation
    km: float


def stations_by_distance(lat: float, lon: float) -> list[StationDistance]:
    """All six stations, nearest first.

    ALL SIX, deliberately. The nearest one is where to start listening; the other
    five are not wrong answers, because coverage is line of sight and not a
    radius — a caller that wants only the first can take it, and one that hides
    the rest would be presenting distance as if it were reception.

    Great circle, which is the honest measure over hundreds of kilometres. Ties
    are broken by the AIP's own order, because `sorted` is stable and `STATIONS`
    is in that order: an arbitrary tiebreak on a distance is the family of bug
    migration 0078 paid for.
    """
    measured = [
        StationDistance(
            station=s,
            km=round(haversine_m(lat, lon, s.lat, s.lon) / 1000.0, 1),
        )
        for s in STATIONS
    ]
    return sorted(measured, key=lambda m: m.km)


def nearest_station(lat: float, lon: float) -> StationDistance:
    """The first of `stations_by_distance`. There is always one: the table is a
    constant of six rows, so this cannot answer «none» and no caller has to
    handle that case."""
    return stations_by_distance(lat, lon)[0]
