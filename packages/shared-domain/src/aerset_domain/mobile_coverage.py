# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mobile coverage at the pilot's point, phase 1: a LINK to the official map, never data.

Issue #305, from the study #291 (`docs/decisiones/cobertura-movil-dossier.md`).
What this module holds is the whole of what phase 1 knows:

1. **The vocabulary** of the per-shoot «I need a network for…» choice and of the
   pilot's after-the-shoot note. Migration 0145 writes the same literals as its
   CHECKs; `test_mobile_coverage.py` crosses the two.
2. **The address of the ministry's «Mapa de Servicios de Banda Ancha Móvil»**,
   centred on a point. The map is linked, never embedded, never downloaded and
   never scraped: its layers declare no reuse licence (`licenseInfo` empty, the
   raster with `exportTilesAllowed: false`, dossier §2.3), and phase 2 — reading
   it — waits for the reuse request of §10.

## What the official map IS, said wherever it is linked

Coverage that the OPERATORS DECLARE to the ministry, as of 30 June of the
edition's year, outdoors and at ground level, 4G and 5G, on a grid of 50 m. It is
not a measurement, not a guarantee, and it says nothing about the signal at
altitude — Cost 231-Hata is out of range once a drone takes off (dossier §3.1)
and nothing public models it. Every screen that links the map carries that
sentence; the copy lives in the web catalogue and the PDF, the facts it rests on
(publisher, edition, date) live here.

## The centred address, MEASURED and not guessed (2026-09-23)

The map is an ArcGIS Experience Builder app. Its published configuration
(`/sharing/rest/content/items/<id>/data`) has two pages, `5G` (the default) and
`4G`, each with ONE map widget: `widget_683` and `widget_756`. Experience
Builder reads `#<widget>=center:<x>%2C<y>%2C<wkid>,scale:<n>` (its own URL
parameter docs; the commas INSIDE the value are encoded, the one between
parameters is not). Loaded in a real browser on 2026-09-23, both pages opened
with their map view centred on the coordinates given — read back from the
app's own map-view manager, a `window` global of Experience Builder:
`[-3.8044, 43.4623]` at scale 25 000 on 5G, and `[-5.8593, 43.3614]` on 4G.

**What can break it, and why that fails safe**: the ministry republishing the
app (a new edition, a new widget id). An unknown widget id is ignored and the map
opens on its national view — which is exactly the phase-1 fallback the issue asks
for, so every screen also prints the coordinates to type in. Re-measure when the
2025 edition appears; `MEASURED_ON` says when this was last true.

The map opens with its own terms-and-conditions dialog: the pilot accepts them
in the ministry's page, never us.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from urllib.parse import quote


class ConnectivityNeed(StrEnum):
    """What the crew needs a network FOR, at the pilot's point (dossier §5).

    Informational only: it changes what the shoot REMINDS the pilot of, and it is
    never an input of the permit engine nor a layer of the traffic light.
    """

    #: RTK corrections over the network (NTRIP), in the controller or the phone.
    NETWORK_RTK = "network_rtk"
    #: A live stream (RTMP) from the pilot's device: needs upload, not presence.
    LIVE_STREAM = "live_stream"
    #: Telemetry or a cellular link that has to reach somebody off site.
    TELEMETRY = "telemetry"
    #: Downloading zones, NOTAMs, files or maps on site.
    FIELD_DOWNLOADS = "field_downloads"


class CoverageObserved(StrEnum):
    """After the shoot, what the pilot found. The pilot's word, never ours."""

    PRESENT = "present"
    INTERMITTENT = "intermittent"
    ABSENT = "absent"


#: The width of the note, which is the form field's and not a measurement.
NOTE_MAX_CHARS = 500


def canonical_needs(values: Iterable[ConnectivityNeed | str]) -> list[ConnectivityNeed]:
    """The needs without repeats, in the enum's order.

    One order for every writer, so two submissions of the same choice store the
    same array and two screens list it the same way. An unknown value raises
    `ValueError`: the route has already refused it with a 422 by then, so
    reaching here with one is a caller's bug and must not be swallowed.
    """
    chosen = {ConnectivityNeed(v) for v in values}
    return [need for need in ConnectivityNeed if need in chosen]


@dataclass(frozen=True, slots=True)
class OfficialMap:
    """The ministry's map as a thing we CITE: who publishes it and as of when."""

    #: The name the ministry prints on its own page, verbatim.
    name: str
    publisher: str
    #: The date the operators' declarations refer to — read in the app's own
    #: panel: «cobertura referida a 30 de junio de 2024».
    data_as_of: date
    #: Where the ministry lists its broadband maps (the page that links the app).
    source_page: str
    app_url: str
    #: `(technology, page, map widget)`, from the app's published config.
    pages: tuple[tuple[str, str, str], ...]


MINISTRY_MAP = OfficialMap(
    name="Mapa de Servicios de Banda Ancha Móvil 2024",
    publisher="Ministerio para la Transformación Digital y de la Función Pública",
    data_as_of=date(2024, 6, 30),
    source_page=(
        "https://digital.gob.es/telecomunicaciones-infraestructuras-digitales/"
        "areas-interes/banda-ancha/informacion-cobertura/mapas-servicios-banda-ancha"
    ),
    app_url="https://experience.arcgis.com/experience/ef9f55c81f304e5185fcdd7cecf98e7f",
    pages=(("5G", "5G", "widget_683"), ("4G", "4G", "widget_756")),
)

#: When the centred address above was last checked in a browser.
MEASURED_ON = date(2026, 9, 23)

#: The scale the map opens at: 1:25 000 shows a few streets around the point,
#: enough to see which 50 m cells the pilot stands in.
MAP_SCALE = 25_000

#: The spatial reference of the coordinates we pass: WGS84, what `locations`
#: stores. The app converts it to its own Web Mercator.
_WGS84 = 4326


@dataclass(frozen=True, slots=True)
class MapLink:
    technology: str
    url: str


def map_links(lat: float | None, lon: float | None) -> list[MapLink]:
    """One link per technology, centred on the point when there is one.

    Without coordinates the links open the national view of each page — the
    same map, and the screen says the point is missing instead of pretending.
    Coordinates out of range are treated as missing: a centre the app cannot
    place would open somewhere arbitrary, which is worse than the national view.
    """
    has_point = lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180
    links: list[MapLink] = []
    for technology, page, widget in MINISTRY_MAP.pages:
        url = f"{MINISTRY_MAP.app_url}/page/{quote(page)}"
        if has_point:
            # Commas INSIDE the value are encoded, the one between parameters is
            # not — Experience Builder's own rule since its February 2024 release.
            centre = quote(f"{lon:.5f},{lat:.5f},{_WGS84}", safe="")
            url += f"#{widget}=center:{centre},scale:{MAP_SCALE}"
        links.append(MapLink(technology=technology, url=url))
    return links
