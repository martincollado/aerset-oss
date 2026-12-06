# SPDX-License-Identifier: AGPL-3.0-or-later
"""The infrastructure zones of RD 517/2024 (articles 38 and 39) and what ENAIRE publishes of them.

Issue #286. Pure and clockless, like `buildings.py`: in go the bytes ENAIRE's
servAIS answered; out come the zones, the literal articles and the distances the
articles set. What asks ENAIRE, caches and measures lives in
`aerset_api.enaire_infrastructure` and `aerset_api.routes.buildings`.

## Which articles, and the premise that was wrong

The issue pointed at «the articles after 40 (41-43)». Read on 2026-09-23 in the
consolidated text at boe.es, those are the AERODROME and CONTROLLED-AIRSPACE
zones (41: aerodromes and heliports; 42: controlled airspace and FIZ; 43: the
coordination procedure; 44: its exceptions) — the zones the product already
reads from ENAIRE's `ZGUAS_Aero` layer and the catalogue already carries as
`CTR_COORDINATION` and `AERODROME_PROXIMITY`. **The infrastructure articles come
BEFORE 40**:

- **Article 38** — zones for military security, national Defence and **State
  security**: «las infraestructuras e instalaciones afectas a la seguridad del
  Estado». No distance: flying over them needs the prior and express permission
  of the holder or of the authority the Ministry of Defence designates.
- **Article 39** — zones protecting the facilities and infrastructures where
  **essential services** are provided: energy plants, refineries and fuel depots;
  ports, railways, ROADS and other transport; water, gas and electricity supply
  and distribution; ICT; and, outside urban environments, police stations,
  hospitals and public health centres. The zone extends **25 m** from a linear
  infrastructure, **10 m** from a non-linear one (from the fence when there is
  one), and **50 m above** its highest point; inside it no UAS operation without
  the holder's prior and express permission (apartado 3).

## What ENAIRE publishes of them, measured on 2026-09-23

ENAIRE's servAIS `SRV_UAS_ZG_data_V2` has a layer the product had never asked
for: **`ZGUAS_Infraestructuras` (layer 0), 14.104 polygons**. Grouped by
`provider`/`type`:

- **13.917 are ADIF's railway zones** (`CONDITIONAL`, `purpose=NOTIFICATION`,
  `variant=CUSTOMIZED`), square tiles of ~200 m that ENAIRE's own message
  describes as a «Zona Geográfica Particular» managed by ADIF, up to 120 m AGL.
- **187 are facility zones** (`REQ_AUTHORIZATION`, `reasons=SENSITIVE`,
  `purpose=AUTHORIZATION`): lighthouses, LPG depots, energy parks, ENAIRE's own
  facilities, a data centre, government buildings — the holders who, under
  article 36.6, handed their information to the entity that publishes the common
  digital format.

**What is NOT there**: roads, power lines, water and gas networks, telecom
masts, hospitals, health centres, police stations, and every infrastructure of
article 38. The National Catalogue of Critical Infrastructures is classified
(Ley 8/2011) and no open dataset replaces it. So an empty answer from this layer
is «ENAIRE publishes no infrastructure zone here», and the screen says in the
same breath that most of what the articles protect is not in our sources —
never «no hay infraestructuras».

## What this module does NOT carry

ENAIRE's `message` for these zones embeds the CONTACT of a person (a named
e-mail address, a phone number) and it is not asked for: the product shows the
holder, the limits, ENAIRE's date and the link to ENAIRE's viewer, which is where
that contact is published. `email` and `phone` are not in `ZONE_FIELDS` for the
same reason, and the recorded fixtures therefore carry none.

## The quotes stay in Spanish

As in `buildings.py`: a legal text is not interface (CLAUDE.md, «El segundo
idioma»). The API serves them; the screen explains around them.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from enum import StrEnum

from aerset_domain.buildings import LegalQuote

# ---------------------------------------------------------------------------
# 1 · The norm
# ---------------------------------------------------------------------------

ART_38_1_C = LegalQuote(
    reference="RD 517/2024 · artículo 38, apartado 1, letra c)",
    text=(
        "c) Las infraestructuras e instalaciones afectas a la seguridad del Estado y sus zonas "
        "asociadas, en particular, sus zonas de seguridad."
    ),
)

ART_38_2 = LegalQuote(
    reference="RD 517/2024 · artículo 38, apartado 2",
    text=(
        "2. Para realizar vuelos de UAS sobre las zonas citadas en el apartado 1, el operador "
        "deberá contar, además de con las autorizaciones correspondientes en función de su "
        "categoría, con el permiso previo y expreso del titular o del gestor responsable de las "
        "infraestructuras, instalaciones o terrenos a sobrevolar o, en su caso, de la autoridad "
        "que determine el Ministerio de Defensa, quien lo emitirá en las condiciones que "
        "determine, si fuera el caso."
    ),
)

ART_39_1 = LegalQuote(
    reference="RD 517/2024 · artículo 39, apartado 1",
    text=(
        "1. Son zonas geográficas de UAS generales por razón de la protección de las "
        "instalaciones e infraestructuras en las que se prestan servicios esenciales para la "
        "comunidad, aquellas en las que existen infraestructuras o instalaciones que, de acuerdo "
        "con su normativa específica, prestan servicios esenciales para la comunidad, y en todo "
        "caso las siguientes: a) Centrales energéticas, industrias petroquímicas o químicas, "
        "refinerías, servicios de suministro y depósitos de combustible; b) Infraestructuras "
        "portuarias y ferroviarias, carreteras y demás infraestructuras de transporte, excepto "
        "los aeródromos y helipuertos, los cuales se regirán por su zona geográfica de UAS "
        "general por razón de la seguridad operacional en el entorno de aeródromos y "
        "helipuertos, civiles y militares; c) Infraestructuras de servicios de suministro y "
        "distribución de agua, gas, y electricidad; d) Infraestructuras de tecnologías de la "
        "información y comunicaciones; e) Cuando no estén incluidas en las zonas geográficas de "
        "UAS generales por razón de la seguridad ciudadana y la protección de personas y bienes "
        "en entornos urbanos, se consideran instalaciones en las que se prestan servicios "
        "esenciales para la comunidad: 1.º Los cuarteles, comisarías y recintos de las Fuerzas y "
        "Cuerpos de Seguridad; 2.º Los hospitales de titularidad pública o privada; 3.º Los "
        "centros de salud de titularidad pública."
    ),
)

ART_39_2_A = LegalQuote(
    reference="RD 517/2024 · artículo 39, apartado 2, letra a)",
    text=(
        "a) Horizontalmente: 1.º En el caso de infraestructuras lineales, hasta una distancia "
        "horizontal de 25 metros medidos desde los extremos exteriores de sus laterales. En el "
        "caso de infraestructuras que integren un conjunto de lineales, las distancias "
        "horizontales se medirán desde los extremos exteriores de los laterales de los lineales "
        "más externos del conjunto, salvo en el caso de infraestructuras lineales ferroviarias, "
        "en las que el punto de referencia desde el que se medirán las distancias horizontales "
        "será desde los ejes de las vías más externas del conjunto. 2.º En el caso de "
        "infraestructuras no lineales, a una distancia horizontal de 10 metros respecto de la "
        "superficie cubierta por la instalación o la infraestructura. Cuando las "
        "infraestructuras a que se refieren los números precedentes, tanto lineales como no "
        "lineales, estuvieran rodeadas total o parcialmente por algún tipo de vallado o "
        "limitación perimetral exterior análoga, las distancias horizontales previstas en los "
        "números anteriores se medirán perpendicularmente desde la parte externa del vallado o "
        "limitación perimetral exterior análoga, sin que dicha distancia pueda ser, en ningún "
        "caso, inferior a la definida en los números precedentes."
    ),
)

ART_39_2_B = LegalQuote(
    reference="RD 517/2024 · artículo 39, apartado 2, letra b)",
    text=(
        "b) Verticalmente, a una altura mínima de 50 metros sobre el punto más elevado de la "
        "infraestructura o instalación afectada."
    ),
)

ART_39_3 = LegalQuote(
    reference="RD 517/2024 · artículo 39, apartado 3",
    text=(
        "3. Dentro de las zonas geográficas de UAS generales por razón de la protección de las "
        "instalaciones e infraestructuras en la que se prestan servicios esenciales para la "
        "comunidad, no se podrán realizar operaciones con UAS salvo permiso previo y expreso del "
        "titular o del gestor responsable de la instalación o infraestructura y, en su caso, en "
        "las condiciones que éste determine."
    ),
)

#: In the order they are read: what the zones are, how far they reach, what they
#: demand, and then article 38, whose infrastructures are the ones nobody publishes.
QUOTES: tuple[LegalQuote, ...] = (
    ART_39_1,
    ART_39_2_A,
    ART_39_2_B,
    ART_39_3,
    ART_38_1_C,
    ART_38_2,
)

#: Article 39.2.a.1.º — from the outer edge of a LINEAR infrastructure (a road,
#: a railway: from the axis of the outermost tracks).
LINEAR_DISTANCE_M = 25
#: Article 39.2.a.2.º — from the surface a NON-linear one covers.
NON_LINEAR_DISTANCE_M = 10
#: Article 39.2.b — above its highest point.
ABOVE_THE_TOP_M = 50

# ---------------------------------------------------------------------------
# 2 · What ENAIRE publishes
# ---------------------------------------------------------------------------

#: servAIS, the UAS zones service the product already reads (`ZGUAS_Aero` is
#: layer 2 in `routes/geo.py`); layer 0 is `ZGUAS_Infraestructuras`.
ZONES_URL = (
    "https://servais.enaire.es/insigniads/rest/services/NSF_SRV/"
    "SRV_UAS_ZG_data_V2/MapServer/0/query"
)
#: What is asked for, and what is deliberately NOT: `message`, `email` and
#: `phone` carry a named person's contact (see the module header).
ZONE_FIELDS = (
    "identifier,name,type,reasons,purpose,provider,name_authority,otherReasonInfo,"
    "siteURL,lower,lowerReference,upper,upperReference,uom,updateDateTime"
)
#: The same sentence `routes/geo.py` prints under every ENAIRE datum, and the
#: same licence caveat (README ADR-012): ENAIRE's legal notice asks for written
#: authorisation to reuse its data, not obtained; the product attributes, shows
#: ENAIRE's own date and links to the viewer, where the last word is.
ATTRIBUTION = "Zonas de infraestructuras: ENAIRE. La última palabra la tiene su visor oficial."
VIEWER_URL = "https://drones.enaire.es/"

#: The radius asked around the point, in metres. The zones ENAIRE draws ALREADY
#: include the article's 25 m / 10 m, so «contains the point» is the question;
#: the radius is for the zones a flight around the point can walk into, and it is
#: the A3 radius so both halves of the page read the same circle.
SEARCH_RADIUS_M = 150
#: Same rounding margin as the Catastro's cache key (`buildings.KEY_MARGIN_M`).
KEY_MARGIN_M = 10


class ZoneFamily(StrEnum):
    """Which of the two populations of the layer a zone belongs to (see the header)."""

    #: ADIF's railway zones, a particular zone ENAIRE publishes on its behalf.
    RAILWAY = "railway"
    #: A facility whose holder handed its data in (article 36.6).
    FACILITY = "facility"


class InfrastructureError(Exception):
    """ENAIRE's answer could not be read. Fail closed: never an empty list."""


@dataclass(frozen=True)
class InfrastructureZone:
    """One zone as ENAIRE publishes it. Rings in `(lon, lat)` order, ArcGIS's own."""

    identifier: str | None
    name: str | None
    family: ZoneFamily
    #: ED-318 `type` (`REQ_AUTHORIZATION`, `CONDITIONAL`…), as published.
    kind: str | None
    #: ED-318 `purpose` (`AUTHORIZATION`, `NOTIFICATION`).
    purpose: str | None
    #: Who manages it: `name_authority`, else `provider`. `None` when neither.
    holder: str | None
    #: An institutional page ENAIRE publishes for it (ADIF's form), or `None`.
    site_url: str | None
    lower: float | None
    lower_reference: str | None
    upper: float | None
    upper_reference: str | None
    uom: str | None
    #: ENAIRE's own edit date, `YYYY-MM-DD`.
    updated: str | None
    rings: tuple[tuple[tuple[float, float], ...], ...]

    @property
    def vertices(self) -> int:
        return sum(len(ring) for ring in self.rings)


def _text(value: object) -> str | None:
    """A published string, unescaped, trimmed, and `None` when empty."""
    if value is None:
        return None
    cleaned = re.sub(r"\s+", " ", html.unescape(str(value))).strip()
    return cleaned or None


def _number(value: object) -> float | None:
    try:
        return None if value is None else float(value)
    except TypeError, ValueError:
        return None


def _family(attributes: dict) -> ZoneFamily:
    who = " ".join(
        filter(None, [_text(attributes.get("provider")), _text(attributes.get("name_authority"))])
    ).upper()
    reason = (_text(attributes.get("otherReasonInfo")) or "").lower()
    if "ADIF" in who or "ferroviari" in reason:
        return ZoneFamily.RAILWAY
    return ZoneFamily.FACILITY


def parse_zones(payload: object) -> list[InfrastructureZone]:
    """Every zone of an ArcGIS `query` answer.

    **A missing ArcGIS service answers HTTP 200 with a JSON error body**, the
    rule `routes/geo.py` and `flight_context._arcgis` already write: that, or
    anything without a `features` list, is `InfrastructureError` — never `[]`,
    because an outage read as «no zones» is the one answer this must not give.
    """
    if not isinstance(payload, dict) or "error" in payload:
        raise InfrastructureError("an ArcGIS error body or no JSON object")
    features = payload.get("features")
    if not isinstance(features, list):
        raise InfrastructureError("no features list")
    zones: list[InfrastructureZone] = []
    for feature in features:
        attributes = feature.get("attributes") or {}
        geometry = feature.get("geometry") or {}
        rings = tuple(
            tuple((float(point[0]), float(point[1])) for point in ring)
            for ring in geometry.get("rings") or []
            if len(ring) >= 4
        )
        updated = _text(attributes.get("updateDateTime"))
        zones.append(
            InfrastructureZone(
                identifier=_text(attributes.get("identifier")),
                name=_text(attributes.get("name")),
                family=_family(attributes),
                kind=_text(attributes.get("type")),
                purpose=_text(attributes.get("purpose")),
                holder=_text(attributes.get("name_authority")) or _text(attributes.get("provider")),
                site_url=_text(attributes.get("siteURL")),
                lower=_number(attributes.get("lower")),
                lower_reference=_text(attributes.get("lowerReference")),
                upper=_number(attributes.get("upper")),
                upper_reference=_text(attributes.get("upperReference")),
                uom=_text(attributes.get("uom")),
                updated=updated[:10] if updated else None,
                rings=rings,
            )
        )
    return zones


def to_geojson(zone: InfrastructureZone) -> dict:
    """A GeoJSON `Polygon` (`[lon, lat]`). ENAIRE's rings are already lon-first.

    ArcGIS writes the holes of a polygon as further rings; with one polygon per
    feature (all 14.104 measured are one ring) that is a `Polygon` whose first
    ring is the outline.
    """
    return {
        "type": "Polygon",
        "coordinates": [[list(point) for point in ring] for ring in zone.rings],
    }


def query_params(lat: float, lon: float) -> dict[str, str | int]:
    """The ArcGIS query around a point: intersects within `SEARCH_RADIUS_M + KEY_MARGIN_M`.

    `outSR=4326` is not optional when geometry is asked for — the service projects
    to Web Mercator otherwise (the sentence `geo.py::_point_query` already writes).
    """
    return {
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "distance": SEARCH_RADIUS_M + KEY_MARGIN_M,
        "units": "esriSRUnit_Meter",
        "outFields": ZONE_FIELDS,
        "returnGeometry": "true",
        "outSR": 4326,
        "f": "json",
    }
