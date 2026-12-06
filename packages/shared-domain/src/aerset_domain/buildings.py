# SPDX-License-Identifier: AGPL-3.0-or-later
"""The buildings around a point and what RD 517/2024 article 40 says about them.

Issue #280. Pure and clockless, like `regime.py` and the permit engine: in go the
bytes the Dirección General del Catastro answered and the aircraft of a shoot,
out come the footprints, the literal article and which horizontal distance the
article sets for each aircraft. Everything that talks to the Catastro, to
PostGIS or to a tenant's rows lives in `aerset_api.cadastre` and
`aerset_api.routes.buildings`.

## The article, and why it is transcribed here and not in the catalogue

`RD 517/2024, artículo 40` («Zonas geográficas de UAS generales por razón de la
seguridad ciudadana y la protección de personas y bienes en entornos urbanos»).
Apartado 1 defines «entornos urbanos», apartado 3.b forbids overflying buildings
in the open category and sets two horizontal distances —5 m for a C1 of 250 g or
more, 30 m (5 m with an active low-speed mode) for a C2 under 4 kg—, and
apartado 4 lets the building's owner, manager or the competent body exempt or
reduce them on prior request.

**Read on 2026-09-23 against the CONSOLIDATED text at boe.es** (`act.php?id=
BOE-A-2024-11377`, «Última actualización publicada el 11/07/2025», no amendment
note on article 40) **and against the original publication** in the corpus PDF
(BOE núm. 136, 5 de junio de 2024, págs. 65388-65389). The two agree word for
word. The lesson of `regime.py` —the corpus copy of Reg. 2019/947 carried an
expired date— is why both were opened; and a page summariser asked for the
article the same day returned a fluent and completely INVENTED article 40
(«una zona geográfica donde la concentración de edificios es tal…»). The quotes
below were cut out of the HTML with a script, never from a summary.

The quotes stay in SPANISH in every language of the product: a legal text is
not interface (CLAUDE.md, «El segundo idioma», the frontier rule). The screen
explains around them in the reader's language.

## What this module does NOT assert

It does not say the flight may be made, and it never says «no hay edificios». It
says which footprints the Catastro publishes inside the radius, how far each one
is from the point, and which distance the article sets for each aircraft. The
Catastro draws BUILDING FOOTPRINTS: the article also protects «zonas de recreo,
patios y zonas análogas», and those are not in this layer. That gap is said on
the screen, not implied.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from aerset_domain.permits.open_category import (
    OUTSIDE_OPEN_CATEGORY,
    SUBCATEGORY_A3,
    operation_subcategories,
)
from aerset_domain.regime import OPEN_040_1, OPEN_040_2

# ---------------------------------------------------------------------------
# 1 · The norm
# ---------------------------------------------------------------------------

#: Where the text was transcribed from. The consolidated text, which is the one
#: in force; the same URL the seed and the migrations already cite for RD 517.
BOE_RD_517 = "https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377"

#: Which consolidation. «RD 517/2024» alone does not identify a text.
VINTAGE_517 = "texto consolidado, última actualización publicada el 11/07/2025"

#: The reading session, one date for the four quotes.
REVIEWED = date(2026, 9, 23)


@dataclass(frozen=True)
class LegalQuote:
    """A LITERAL fragment of RD 517/2024. `text` is transcribed, never summarised."""

    reference: str
    text: str
    source_url: str = BOE_RD_517
    vintage: str = VINTAGE_517
    reviewed_at: date = REVIEWED


ART_40_1 = LegalQuote(
    reference="RD 517/2024 · artículo 40, apartado 1",
    text=(
        "Son zonas geográficas de UAS generales por razón de la seguridad ciudadana y la "
        "protección de personas y bienes en entornos urbanos, las asociadas a los entornos "
        "urbanos. A estos efectos, se consideran «entornos urbanos» aquellos que se circunscriban "
        "a alguna de las superficies siguientes: a) Núcleos de población con áreas consolidadas "
        "por la edificación; b) Áreas residenciales, comerciales o industriales cuyos terrenos "
        "cuenten, acumulativamente, al menos, con accesos rodados, vías públicas pavimentadas "
        "para acceso peatonal, evacuación de aguas y alumbrado público; y c) Áreas recreativas, "
        "que sean de acceso público y en las existan construcciones o instalaciones, permanentes "
        "o eventuales para el ocio, el recreo o el deporte, entre las que, en todo caso, se "
        "encuentran las playas que reúnan ambos requisitos así como los parques o jardines de "
        "competencia de las Entidades locales."
    ),
)

ART_40_3_B = LegalQuote(
    reference="RD 517/2024 · artículo 40, apartado 3, letra b)",
    text=(
        "b) Para realizar operaciones en entornos urbanos en la categoría «abierta» el piloto a "
        "distancia debe garantizar que la aeronave no tripulada no sobrevuele edificios, "
        "construcciones estables similares a edificios, casas, ni cualquier otro domicilio de "
        "personas físicas, incluyendo en todos los casos sus zonas de recreo, patios y zonas "
        "análogas, ya sean de titularidad pública o privada, y además:"
    ),
)

ART_40_3_B_1 = LegalQuote(
    reference="RD 517/2024 · artículo 40, apartado 3, letra b), 1.º",
    text=(
        "1.º Cuando se trate de operaciones en la categoría «abierta» de la sección "
        "UAS.OPEN.020 del Reglamento de Ejecución con UAS de clase C1 con una MTOM, incluida su "
        "carga útil, igual o superior a 250 gramos, el piloto a distancia, durante la operación, "
        "debe mantener la aeronave no tripulada a una distancia de seguridad horizontal de al "
        "menos 5 metros de edificios, construcciones estables similares a edificios, casas, así "
        "como de cualquier otro domicilio de personas físicas, incluyendo en todos los casos sus "
        "zonas de recreo, patios y zonas análogas, ya sean de titularidad pública o privada, aun "
        "cuando la operación se realice fuera de dichas zonas;"
    ),
)

ART_40_3_B_2 = LegalQuote(
    reference="RD 517/2024 · artículo 40, apartado 3, letra b), 2.º",
    text=(
        "2.º Cuando se trate de operaciones en categoría «abierta» de la sección UAS.OPEN.030 "
        "del Reglamento de Ejecución, con UAS de clase C2 con una MTOM, incluida su carga útil "
        "inferior a 4 kilogramos, el piloto a distancia, durante la operación, mantendrá la "
        "aeronave no tripulada a una distancia de seguridad horizontal de al menos 30 metros de "
        "edificios, construcciones estables similares a edificios, casas, así como de cualquier "
        "otro domicilio de personas físicas, incluyendo en todos los casos sus zonas de recreo, "
        "patios y zonas análogas, ya sean de titularidad pública o privada, aun cuando la "
        "operación se realice fuera de dichas zonas. El piloto a distancia podrá reducir la "
        "anterior distancia de seguridad horizontal a un mínimo de 5 metros, cuando utilice UAS "
        "de clase C2 con una función activa del modo de baja velocidad."
    ),
)

ART_40_4 = LegalQuote(
    reference="RD 517/2024 · artículo 40, apartado 4",
    text=(
        "4. No obstante lo previsto en la letra b) del apartado 3, el órgano competente, el "
        "titular o administrador responsable del edificio o construcción estable similar a un "
        "edificio, casa o domicilio de personas físicas, incluyendo en todos los casos sus zonas "
        "de recreo, patios y zonas análogas, previa solicitud del operador de UAS interesado, "
        "podrá eximirle, con carácter previo a la operación, de la prohibición de sobrevuelo del "
        "primer párrafo de la letra b), así como de las distancias de seguridad establecidas en "
        "sus números 1.º y 2.º, o reducirlas, siempre que se cumpla con el resto de las "
        "condiciones operacionales y de aquéllas otras de las zonas geográficas de UAS que en su "
        "caso sean también aplicables al lugar de la operación."
    ),
)

#: In the order they are read on the screen: what the rule is, the two numbers,
#: the way out, and the definition that decides whether any of it applies.
QUOTES: tuple[LegalQuote, ...] = (ART_40_3_B, ART_40_3_B_1, ART_40_3_B_2, ART_40_4, ART_40_1)

#: The two horizontal distances the article sets, in metres. The map draws both
#: around every footprint whatever the aircraft, so the reader sees both lines.
C1_DISTANCE_M = 5
C2_DISTANCE_M = 30
#: The floor apartado 3.b.2.º allows a C2 with an active low-speed mode.
C2_LOW_SPEED_DISTANCE_M = 5
#: 1.º applies from this MTOM up («igual o superior a 250 gramos»).
C1_MIN_MTOM_G = 250
#: 2.º applies below this MTOM («inferior a 4 kilogramos»).
C2_MAX_MTOM_G = 4000
#: Above this the flight is not in the open category (Reg. 2019/947 art. 4.1.b),
#: and the article's scope —«en la categoría "abierta"»— is gone with it.
OPEN_CATEGORY_MAX_G = 25_000

# ---------------------------------------------------------------------------
# 2 · Scope: urban environment, open category
# ---------------------------------------------------------------------------


class Scope(StrEnum):
    """Whether apartado 3.b reaches this location, by the environment ANNOTATED on it.

    The product cannot decide what an «entorno urbano» is on the ground —apartado 1
    defines it by surfaces we do not hold— so it reads the environment the operator
    typed and says both halves: under `URBAN` the article applies; under anything
    else it would not, UNLESS the point is in one of the three surfaces the
    definition names, which the screen quotes so the operator can judge.
    """

    URBAN = "urban"
    NOT_URBAN = "not_urban"


def scope_for(environment: str | None) -> Scope:
    return Scope.URBAN if (environment or "").upper() == "URBAN" else Scope.NOT_URBAN


class DistanceRule(StrEnum):
    """Which part of apartado 3.b sets a horizontal distance for ONE aircraft."""

    #: Confirmed C1 and MTOM ≥ 250 g → 3.b.1.º, 5 m.
    C1_FIVE_METRES = "c1_five_metres"
    #: Confirmed C2 and MTOM < 4 kg → 3.b.2.º, 30 m, 5 m with the low-speed mode.
    C2_THIRTY_METRES = "c2_thirty_metres"
    #: The marking (confirmed, or none) is one 3.b sets no number for. The
    #: overflight prohibition of its first paragraph still rules.
    NO_DISTANCE_FOR_THIS_AIRCRAFT = "no_distance_for_this_aircraft"
    #: A real class is in the inventory and nobody has confirmed the label on the
    #: airframe (#232). The distance DEPENDS on the confirmed class, and is not
    #: asserted until then.
    MARKING_NOT_CONFIRMED = "marking_not_confirmed"
    #: C1 or C2 confirmed and no weight: the article's thresholds are by MTOM.
    NO_WEIGHT = "no_weight"
    #: 25 kg or more: not the open category, so not this apartado.
    OUTSIDE_OPEN_CATEGORY = "outside_open_category"


@dataclass(frozen=True)
class AircraftReading:
    """What apartado 3.b says about one aircraft, and nothing more."""

    rule: DistanceRule
    #: The distance the article sets for this aircraft, or `None` when it sets none
    #: or it cannot be asserted.
    distance_m: int | None
    #: How far it may come down (the C2 low-speed floor), or `None`.
    reducible_to_m: int | None
    #: With `MARKING_NOT_CONFIRMED`: the distance the article WOULD set if the
    #: recorded class is confirmed. Never presented as the one that applies.
    if_confirmed_m: int | None


def _unmarked(marking: str) -> bool:
    # `LEGACY` and `None` are the same fact written twice (see `catalog.py`).
    return marking in {"", "LEGACY"}


def _by_class(marking: str, weight_g: int | None) -> tuple[DistanceRule, int | None, int | None]:
    if marking == "C1":
        if weight_g is None:
            return DistanceRule.NO_WEIGHT, None, None
        if weight_g >= C1_MIN_MTOM_G:
            return DistanceRule.C1_FIVE_METRES, C1_DISTANCE_M, None
        return DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT, None, None
    if marking == "C2":
        if weight_g is None:
            return DistanceRule.NO_WEIGHT, None, None
        if weight_g < C2_MAX_MTOM_G:
            return DistanceRule.C2_THIRTY_METRES, C2_DISTANCE_M, C2_LOW_SPEED_DISTANCE_M
        return DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT, None, None
    return DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT, None, None


def read_aircraft(
    weight_g: int | None, eas_class: str | None, *, marking_confirmed: bool
) -> AircraftReading:
    """The distance apartado 3.b sets for this aircraft.

    **An unconfirmed class is NOT C1 or C2** (#232, `regime.cited_regime`): the
    class in the inventory may be the catalogue's, which describes that model's
    current production and not this unit. So a real class without
    `class_label_confirmed_at` answers `MARKING_NOT_CONFIRMED` and carries what
    the distance would be in `if_confirmed_m`, never in `distance_m`.
    """
    if weight_g is not None and weight_g >= OPEN_CATEGORY_MAX_G:
        return AircraftReading(DistanceRule.OUTSIDE_OPEN_CATEGORY, None, None, None)
    marking = (eas_class or "").upper()
    if _unmarked(marking):
        return AircraftReading(DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT, None, None, None)
    rule, distance, floor_m = _by_class(marking, weight_g)
    if marking_confirmed:
        return AircraftReading(rule, distance, floor_m, None)
    if marking in {"C1", "C2"}:
        # The only two markings 3.b sets a number for. Whether it applies hangs on
        # the label being on the airframe, so the number travels as conditional.
        return AircraftReading(DistanceRule.MARKING_NOT_CONFIRMED, None, None, distance)
    # A C0/C3/C4… sets no number whether or not the label is there: nothing here
    # depends on the confirmation, so say what the article says.
    return AircraftReading(DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT, None, None, None)


# ---------------------------------------------------------------------------
# 3 · The Catastro's answer
# ---------------------------------------------------------------------------

#: The service. INSPIRE download service for Buildings (BU) of the Dirección
#: General del Catastro, WFS 2.0.0, GML 3.2.1.
BUILDINGS_WFS = "https://ovc.catastro.meh.es/INSPIRE/wfsBU.aspx"
#: The cadastral parcels service, asked ONLY when the buildings answer is empty,
#: to tell «no building here» from «this cadastre does not cover here». See
#: `aerset_api.cadastre`.
PARCELS_WFS = "https://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"

#: The attribution the licence asks for, printed wherever the data is shown.
ATTRIBUTION = "Fuente: Dirección General del Catastro"
#: The licence, read on 2026-09-23 from the official metadata record
#: (`ES_SDGC_BU` in the IDEE catalogue): «CC BY 4.0 DG Catastro», anchored to
#: this URL, with «No limitations» on access and «No conditions apply» on use.
LICENCE = "CC BY 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
#: Where a person reads what the service is.
SOURCE_URL = "https://www.catastro.hacienda.gob.es/webinspire/index.html"

#: The CRS asked for, and THE AXIS-ORDER TRAP of this service. With this URN the
#: WFS reads the BBOX as `lat,lon,lat,lon` and writes every `posList` as
#: `lat lon` pairs. Measured on 2026-09-23 over Puerta del Sol: the `lat,lon`
#: box returns 54 buildings; the same numbers as `lon,lat` return the exception
#: «No records founded for BBOX and SRS provided» — HTTP 200, no error, i.e.
#: EXACTLY the answer of an empty field. Get the order wrong and the product
#: says there are no buildings in the middle of Madrid.
SRS_URN = "urn:ogc:def:crs:EPSG::4326"

#: The ExceptionText the service returns, with HTTP 200, when the box holds
#: nothing (and ALSO when the axis order is wrong, and ALSO in Navarra and the
#: País Vasco, which it does not cover). The Spanish is the service's own.
NO_RECORDS = "No records founded"


class CadastreError(Exception):
    """The answer could not be read as a Catastro answer. Fail closed."""


class _DtdForbidden(Exception):
    pass


class _NoDtd(ET.TreeBuilder):
    """No `<!DOCTYPE>`, so no entity bomb. The shape of `community/tracks.py`."""

    def doctype(self, name: str, pubid: str, system: str) -> None:
        raise _DtdForbidden


def _parse(data: bytes) -> ET.Element:
    try:
        return ET.fromstring(data, parser=ET.XMLParser(target=_NoDtd()))
    except _DtdForbidden:
        raise CadastreError("the answer carries a DTD") from None
    except ET.ParseError as exc:
        raise CadastreError(f"unreadable XML: {exc}") from None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _exception_text(root: ET.Element) -> str | None:
    """The `ExceptionText` of an OWS ExceptionReport, or `None` if it is not one."""
    if _local(root.tag) != "ExceptionReport":
        return None
    for node in root.iter():
        if _local(node.tag) == "ExceptionText":
            return (node.text or "").strip()
    return ""


def _check(root: ET.Element) -> bool:
    """`True` when the answer is a readable feature collection, `False` when empty.

    «No records» is the ONLY exception that means empty. Any other exception —a
    malformed request, an overloaded server— is a failure, never an empty list.
    """
    text = _exception_text(root)
    if text is None:
        if _local(root.tag) != "FeatureCollection":
            raise CadastreError(f"unexpected root element {_local(root.tag)}")
        return True
    if text.startswith(NO_RECORDS):
        return False
    raise CadastreError(f"the service answered an exception: {text[:200]}")


@dataclass(frozen=True)
class Footprint:
    """One building as the Catastro publishes it, in WGS84 `(lon, lat)` order."""

    #: The cadastral reference (`localId`), what a person looks up in the Sede.
    reference: str
    #: INSPIRE `currentUse` code, e.g. `1_residential`. `None` when absent.
    current_use: str | None
    #: INSPIRE `conditionOfConstruction`, e.g. `functional`, `ruin`.
    condition: str | None
    #: Polygons, each a list of rings (exterior first), each ring `[(lon, lat), …]`.
    polygons: tuple[tuple[tuple[tuple[float, float], ...], ...], ...]

    @property
    def vertices(self) -> int:
        return sum(len(ring) for polygon in self.polygons for ring in polygon)


def _ring(pos_list: str) -> tuple[tuple[float, float], ...]:
    """A `posList` in `lat lon` order, SWAPPED to `(lon, lat)`. See `SRS_URN`."""
    numbers = [float(n) for n in pos_list.split()]
    if len(numbers) % 2:
        raise CadastreError("a posList with an odd number of coordinates")
    return tuple((numbers[i + 1], numbers[i]) for i in range(0, len(numbers), 2))


def _polygons(geometry: ET.Element) -> tuple[tuple[tuple[tuple[float, float], ...], ...], ...]:
    polygons: list[tuple[tuple[tuple[float, float], ...], ...]] = []
    for node in geometry.iter():
        if _local(node.tag) not in {"PolygonPatch", "Polygon"}:
            continue
        rings: list[tuple[tuple[float, float], ...]] = []
        for part in node:
            kind = _local(part.tag)
            if kind not in {"exterior", "interior"}:
                continue
            for pos in part.iter():
                if _local(pos.tag) == "posList" and pos.text:
                    ring = _ring(pos.text)
                    if kind == "exterior":
                        rings.insert(0, ring)
                    else:
                        rings.append(ring)
        if rings and len(rings[0]) >= 4:
            polygons.append(tuple(rings))
    return tuple(polygons)


def _text_of(element: ET.Element, name: str) -> str | None:
    for node in element.iter():
        if _local(node.tag) == name:
            value = (node.text or "").strip()
            return value or None
    return None


def parse_buildings(data: bytes) -> list[Footprint]:
    """Every `bu-ext2d:Building` of a WFS answer. `[]` only for «No records».

    Raises `CadastreError` for anything that is not a feature collection or the
    one exception that means empty, so the caller fails CLOSED.
    """
    root = _parse(data)
    if not _check(root):
        return []
    found: list[Footprint] = []
    for element in root.iter():
        if _local(element.tag) != "Building":
            continue
        geometry = next((n for n in element.iter() if _local(n.tag) == "Surface"), None)
        if geometry is None:
            geometry = next((n for n in element.iter() if _local(n.tag) == "MultiSurface"), None)
        if geometry is None:
            continue
        polygons = _polygons(geometry)
        if not polygons:
            continue
        reference = _text_of(element, "localId") or element.get(
            "{http://www.opengis.net/gml/3.2}id", ""
        ).removeprefix("ES.SDGC.BU.")
        found.append(
            Footprint(
                reference=reference,
                current_use=_text_of(element, "currentUse"),
                condition=_text_of(element, "conditionOfConstruction"),
                polygons=polygons,
            )
        )
    return found


# --- The HEIGHTS: building parts and their floors (the 3D views, #303) ------------

#: Metres per floor above ground, to turn the Catastro's floor count into an
#: extrusion height. **It is an ESTIMATE and not a measurement**, and the screens
#: say so: the Catastro publishes floors, never a height. The value is the one
#: OpenMapTiles applies to an OpenStreetMap `building:levels` (3,66 m, the rule
#: behind `render_height`), chosen so a building drawn from the Catastro and its
#: neighbour drawn from OpenStreetMap are estimated ALIKE and a street does not
#: step at the edge of the Catastro's box. A real storey in Spain is often nearer
#: 3 m and a ground floor taller; roofs, parapets and plant rooms are not counted.
METRES_PER_FLOOR = 3.66

#: The typename that carries the floors. **`BU.BUILDING` does not**: measured on
#: 2026-09-23, `numberOfFloorsAboveGround` is `xsi:nil`, `other:unpopulated`, in
#: every one of the 211 buildings of the recorded Madrid, Santander and Ávila
#: answers. The count lives on the building's PARTS (one per volume of different
#: height), a second call over the same box: 478 parts, 1,2 MB, 3,6 s over Puerta
#: del Sol the same day.
BUILDING_PARTS_TYPENAME = "BU.BUILDINGPART"


@dataclass(frozen=True)
class BuildingPart:
    """One volume of a building, as the Catastro publishes it, `(lon, lat)` order."""

    #: `localId`, e.g. `0244604VK4704C_part1`.
    reference: str
    #: Floors above ground; `None` when the Catastro leaves it empty.
    floors: int | None
    polygons: tuple[tuple[tuple[tuple[float, float], ...], ...], ...]

    @property
    def vertices(self) -> int:
        return sum(len(ring) for polygon in self.polygons for ring in polygon)

    @property
    def height_m(self) -> float | None:
        """`floors * METRES_PER_FLOOR`, or `None`: a part with no count is not
        guessed, and a part with zero floors above ground (a courtyard, a ramp)
        has no height to draw."""
        return part_height_m(self.floors)


def part_height_m(floors: int | None) -> float | None:
    if floors is None or floors <= 0:
        return None
    return round(floors * METRES_PER_FLOOR, 2)


def parse_building_parts(data: bytes) -> list[BuildingPart]:
    """Every `bu-ext2d:BuildingPart` of a WFS answer. `[]` only for «No records».

    The same fail-closed contract as `parse_buildings`: anything that is not a
    feature collection or the one «empty» exception raises `CadastreError`.
    """
    root = _parse(data)
    if not _check(root):
        return []
    found: list[BuildingPart] = []
    for element in root.iter():
        if _local(element.tag) != "BuildingPart":
            continue
        geometry = next(
            (n for n in element.iter() if _local(n.tag) in {"Surface", "MultiSurface"}), None
        )
        if geometry is None:
            continue
        polygons = _polygons(geometry)
        if not polygons:
            continue
        raw = _text_of(element, "numberOfFloorsAboveGround")
        try:
            floors = int(raw) if raw is not None else None
        except ValueError:
            floors = None
        reference = _text_of(element, "localId") or element.get(
            "{http://www.opengis.net/gml/3.2}id", ""
        ).removeprefix("ES.SDGC.BU.")
        found.append(BuildingPart(reference=reference, floors=floors, polygons=polygons))
    return found


def has_parcels(data: bytes) -> bool:
    """Whether a cadastral-parcels answer holds at least one parcel.

    Raises `CadastreError` like `parse_buildings`: a failure here is not «no
    coverage», it is «could not tell».
    """
    root = _parse(data)
    if not _check(root):
        return False
    return any(_local(node.tag) == "CadastralParcel" for node in root.iter())


# ---------------------------------------------------------------------------
# 4 · The box that is asked for
# ---------------------------------------------------------------------------

#: The radius SERVED: buildings whose footprint is within this distance of the
#: point. 100 m is three times the widest distance the article sets (30 m).
#:
#: **Measured on 2026-09-23 and chosen by latency, not by the service's cap.** The
#: service documents a limit of «caja de 4km2 y 5.000 elementos»; with a WGS84
#: box it did not refuse even 25 km² (a rural box answered in 66 s). What binds
#: is TIME, roughly proportional to the buildings returned: over Puerta del Sol
#: and Santander's town hall a 50 m radius answered in 1,3-1,6 s (8-12
#: buildings), 100 m in 5,7-8,0 s (51-64, ~245-300 KB), 200 m in 28,9-30,6 s
#: (273-276, ~1,3 MB), and a 1,5 km radius over Madrid did not answer inside
#: 90 s. The 200-300 m the issue suggested would be half a minute per miss.
SEARCH_RADIUS_M = 100

#: The point is rounded to this many decimals to make the cache key (~11 m of
#: latitude at 4). The box is centred on the ROUNDED point, so it is widened by
#: `KEY_MARGIN_M` to still contain the whole served radius around the real one.
KEY_DECIMALS = 4
KEY_MARGIN_M = 10

_M_PER_DEG_LAT = 111_320.0


def cache_key(lat: float, lon: float) -> tuple[float, float]:
    return (round(lat, KEY_DECIMALS), round(lon, KEY_DECIMALS))


def box_for(key: tuple[float, float]) -> tuple[float, float, float, float]:
    """`(south, west, north, east)` in degrees around a cache key.

    Half-side `SEARCH_RADIUS_M + KEY_MARGIN_M`. The margin covers the rounding:
    at 4 decimals the rounded point is at most ~8 m from the real one.
    """
    lat, lon = key
    half = SEARCH_RADIUS_M + KEY_MARGIN_M
    dlat = half / _M_PER_DEG_LAT
    dlon = half / (_M_PER_DEG_LAT * max(math.cos(math.radians(lat)), 1e-6))
    return (
        round(lat - dlat, 6),
        round(lon - dlon, 6),
        round(lat + dlat, 6),
        round(lon + dlon, 6),
    )


def bbox_param(box: tuple[float, float, float, float]) -> str:
    """The WFS `bbox` value, in the service's `lat,lon` order for `SRS_URN`."""
    south, west, north, east = box
    return f"{south},{west},{north},{east}"


def to_geojson(footprint: Footprint) -> dict:
    """A GeoJSON geometry (`[lon, lat]`), which is what PostGIS and MapLibre read."""
    polygons = [
        [[list(point) for point in ring] for ring in polygon] for polygon in footprint.polygons
    ]
    if len(polygons) == 1:
        return {"type": "Polygon", "coordinates": polygons[0]}
    return {"type": "MultiPolygon", "coordinates": polygons}


# ---------------------------------------------------------------------------
# 5 · Subcategory A3: 150 m from residential, commercial, industrial or
#     recreational areas (Reg. (UE) 2019/947, UAS.OPEN.040, point 2) — #286
# ---------------------------------------------------------------------------
#
# The distance is the regulation's and it is quoted from `regime.OPEN_040_2`,
# the SAME constant the flight manual prints: one transcription, read against the
# consolidated text (see `regime.py`, and CLAUDE.md for the re-reading of
# 2026-09-23). A second copy here would be a second text able to drift.
#
# ## What the Catastro can and cannot say about those four kinds of area
#
# The norm speaks of AREAS; the Catastro publishes BUILDINGS with an INSPIRE
# `currentUse` code. Measured on 2026-09-23 over 160 m boxes the codes that come
# back are exactly six: `1_residential`, `2_agriculture`, `3_industrial`,
# `4_1_office`, `4_2_retail` and `4_3_publicServices`, plus a building with no
# code at all (3 of 165 in Santander). So:
#
# - residential ← `1_…`; commercial ← `4_1_…` (office) and `4_2_…` (retail);
#   industrial ← `3_…`. Those three map onto three of the norm's four words and
#   are counted.
# - `4_3_publicServices` (schools, hospitals, sports halls, churches) is COUNTED
#   too, and said apart: it is where a «recreational» use would land if the
#   Catastro held it as a building, and the closed side is to count it.
# - `2_agriculture` is NOT counted: a barn is not one of the four areas.
# - A building with no code is «uso no publicado» and is reported, never read as
#   «not one of the four».
# - **Recreational AREAS are not in this layer at all**: a park, a beach or a
#   sports ground without a building is not a footprint. Measured over the
#   Retiro: 11 buildings in a 160 m box (kiosks as retail, depots as industrial)
#   inside a park the Catastro holds as ONE urban parcel. The screen says the gap.
#
# Hence the word the screen uses: an ESTIMATE from the Catastro's use codes,
# never «there is no residential area within 150 m».

#: UAS.OPEN.040 point 2: «de un mínimo de 150 m». `test_buildings.py` checks the
#: number against the quoted text.
A3_DISTANCE_M = 150

#: The quotes the A3 section prints: the 150 m and, before it, point 1, which is
#: the condition the 150 m exists to serve. Transcribed ONCE, in `regime.py`.
A3_QUOTES = (OPEN_040_1, OPEN_040_2)

#: The wider box, asked ONLY when the 100 m answer does not already settle the
#: question (see `a3_evidence`). Half-side 150 + the same rounding margin.
A3_KEY_MARGIN_M = KEY_MARGIN_M

#: How many buildings the wider box may bring back (the WFS `count`, which the
#: service honours and `resultType=hits` or `propertyName` it ignores — measured
#: 2026-09-23). The latency is proportional to what comes back: over Puerta del
#: Sol a full 160 m box is 170 buildings, 788 KB and 19-21 s; `count=60` is 7,8 s
#: and `count=5` is 1,0 s. The wider box is only asked where the 100 m disc held
#: no counted building, i.e. where it is sparse (3-6 s measured on a village edge
#: in Ávila), so 60 is the ceiling of the rare case in between — a point in a
#: park next to a dense district — and not the common one. **The service returns
#: `count + 1` features** (61 for 60, 101 for 100): the cap is detected with `>=`.
A3_WIDE_COUNT = 60


class AreaUse(StrEnum):
    """What a building's INSPIRE `currentUse` code says, in the words of UAS.OPEN.040."""

    RESIDENTIAL = "residential"
    COMMERCIAL = "commercial"
    INDUSTRIAL = "industrial"
    PUBLIC_SERVICES = "public_services"
    AGRICULTURE = "agriculture"
    #: No code, or a code the six measured ones do not cover.
    UNPUBLISHED = "unpublished"


#: The uses COUNTED as one of the areas UAS.OPEN.040 point 2 names (see above).
A3_COUNTED: frozenset[AreaUse] = frozenset(
    {AreaUse.RESIDENTIAL, AreaUse.COMMERCIAL, AreaUse.INDUSTRIAL, AreaUse.PUBLIC_SERVICES}
)

#: The reading order of the uses on the screen and in a sentence.
AREA_USES: tuple[AreaUse, ...] = (
    AreaUse.RESIDENTIAL,
    AreaUse.COMMERCIAL,
    AreaUse.INDUSTRIAL,
    AreaUse.PUBLIC_SERVICES,
    AreaUse.AGRICULTURE,
    AreaUse.UNPUBLISHED,
)


def area_use(code: str | None) -> AreaUse:
    """The INSPIRE `CurrentUseValue` code of a building, as one of the norm's words.

    By PREFIX, because the INSPIRE code list nests (`1_1_singleResidence`…) and
    the Catastro publishes the top level today: a future `1_2_…` is still
    residential. Anything else is `UNPUBLISHED`, never «not counted».
    """
    value = (code or "").strip()
    if value.startswith("1_"):
        return AreaUse.RESIDENTIAL
    if value.startswith("2_"):
        return AreaUse.AGRICULTURE
    if value.startswith("3_"):
        return AreaUse.INDUSTRIAL
    if value.startswith(("4_1", "4_2")):
        return AreaUse.COMMERCIAL
    if value.startswith("4_3"):
        return AreaUse.PUBLIC_SERVICES
    return AreaUse.UNPUBLISHED


def wide_box_for(key: tuple[float, float]) -> tuple[float, float, float, float]:
    """`box_for` for the A3 radius: half-side `A3_DISTANCE_M + A3_KEY_MARGIN_M`."""
    lat, lon = key
    half = A3_DISTANCE_M + A3_KEY_MARGIN_M
    dlat = half / _M_PER_DEG_LAT
    dlon = half / (_M_PER_DEG_LAT * max(math.cos(math.radians(lat)), 1e-6))
    return (
        round(lat - dlat, 6),
        round(lon - dlon, 6),
        round(lat + dlat, 6),
        round(lon + dlon, 6),
    )


class A3Rule(StrEnum):
    """Whether the 150 m of UAS.OPEN.040 reaches ONE aircraft of the shoot here."""

    #: The operation can only be A3 (an unmarked aircraft of 250 g or more, a C3,
    #: a C4, or a class nobody confirmed on the airframe — #232) → 150 m.
    A3_ONLY = "a3_only"
    #: A C2 away from an urban environment may fly A2 or A3; flown in A3, 150 m.
    A3_OR_A2 = "a3_or_a2"
    #: A1 (under 250 g, a confirmed C0/C1) or, in an urban environment, a C2 that
    #: can only be A2: the A3 distance is not this aircraft's regime.
    NOT_A3 = "not_a3"
    #: An A3-only aircraft in an urban environment, or 25 kg and over: the open
    #: category does not reach the operation, so neither does its 150 m.
    OUTSIDE_OPEN_CATEGORY = "outside_open_category"
    #: No weight: no subcategory can be named.
    NO_WEIGHT = "no_weight"


@dataclass(frozen=True)
class A3Reading:
    rule: A3Rule
    #: What `open_category.operation_subcategories` answered (`("A2", "A3")`…).
    subcategories: tuple[str, ...]

    @property
    def reaches(self) -> bool:
        """The 150 m can apply to a flight of this aircraft."""
        return self.rule in {A3Rule.A3_ONLY, A3Rule.A3_OR_A2}


def read_a3(
    weight_g: int | None,
    eas_class: str | None,
    *,
    marking_confirmed: bool,
    environment: str | None,
) -> A3Reading:
    """Whether A3's 150 m reaches this aircraft at this location.

    **The subcategory is the permit engine's** (`open_category.
    operation_subcategories`, the `subcategory` key of wave 92), fed with the
    aircraft AND the environment annotated on the location. What this adds is
    #232: an unconfirmed class is NOT a class, so it is passed as unmarked —
    exactly what `regime.cited_regime` does for the flight manual. That fails
    closed: an unconfirmed C1 of 900 g reads as A3 and carries the 150 m.
    """
    marking = (eas_class or "").upper()
    rests_on_the_class = not _unmarked(marking) and marking_confirmed
    subcategories = operation_subcategories(
        weight_g, eas_class if rests_on_the_class else None, environment
    )
    if subcategories is None:
        return A3Reading(A3Rule.NO_WEIGHT, ())
    if SUBCATEGORY_A3 in subcategories:
        rule = A3Rule.A3_ONLY if subcategories == (SUBCATEGORY_A3,) else A3Rule.A3_OR_A2
        return A3Reading(rule, subcategories)
    if subcategories == (OUTSIDE_OPEN_CATEGORY,):
        return A3Reading(A3Rule.OUTSIDE_OPEN_CATEGORY, subcategories)
    return A3Reading(A3Rule.NOT_A3, subcategories)


@dataclass(frozen=True)
class MeasuredBuilding:
    """A footprint as PostGIS measured it: its use code and metres from the point."""

    current_use: str | None
    distance_m: float


@dataclass(frozen=True)
class A3Evidence:
    """What the Catastro's buildings say about the A3 distance, and how far we looked.

    `settled` is the whole point: `True` when the answer to «is there a counted
    building within 150 m, and how near is the nearest?» is COMPLETE — either a
    counted building was found (the nearest one is then within what was searched,
    so nothing nearer was missed), or the full 150 m disc was searched and the
    answer did not hit the service's cap. `False` means the question stays open,
    and a caller says so instead of reading it as «none».
    """

    #: The radius the buildings were complete to: 100 (the art. 40 answer
    #: settled it) or 150 (the wider box was asked).
    searched_m: int
    settled: bool
    #: The nearest COUNTED building, in metres, and its use. `None` when none.
    nearest_m: float | None
    nearest_use: AreaUse | None
    #: Every use found within `min(searched_m, 150)`, counted or not, in
    #: `AREA_USES` order, with how many buildings of each.
    uses: tuple[tuple[AreaUse, int], ...]

    @property
    def counted_uses(self) -> tuple[AreaUse, ...]:
        return tuple(use for use, _ in self.uses if use in A3_COUNTED)

    @property
    def unpublished(self) -> int:
        return next((n for use, n in self.uses if use is AreaUse.UNPUBLISHED), 0)


def a3_evidence(
    measured: list[MeasuredBuilding] | tuple[MeasuredBuilding, ...],
    *,
    searched_m: int,
    complete: bool,
) -> A3Evidence:
    """Reduce measured footprints to the A3 answer.

    `measured` holds the buildings of ONE search, each with its distance to the
    real point; `searched_m` is the radius that search is complete to (100 for
    the art. 40 box, 150 for the wider one) and `complete` is `False` when the
    wider box came back at the service's cap. Only buildings within
    `min(searched_m, A3_DISTANCE_M)` are read — a building at 108 m in the 100 m
    box is outside what that box guarantees and is left for the wider search.
    """
    horizon = min(searched_m, A3_DISTANCE_M)
    inside = [m for m in measured if m.distance_m <= horizon]
    counted = sorted(
        (m for m in inside if area_use(m.current_use) in A3_COUNTED), key=lambda m: m.distance_m
    )
    tally: dict[AreaUse, int] = {}
    for m in inside:
        use = area_use(m.current_use)
        tally[use] = tally.get(use, 0) + 1
    nearest = counted[0] if counted else None
    return A3Evidence(
        searched_m=searched_m,
        # A counted building settles existence and the nearest distance whatever
        # the cap: anything nearer would have been inside the same search. With
        # none found, only a full, uncapped 150 m search settles it.
        settled=nearest is not None or (complete and searched_m >= A3_DISTANCE_M),
        nearest_m=round(nearest.distance_m, 1) if nearest else None,
        nearest_use=area_use(nearest.current_use) if nearest else None,
        uses=tuple((use, tally[use]) for use in AREA_USES if use in tally),
    )


def a3_reach(readings: list[A3Reading] | tuple[A3Reading, ...]) -> bool | None:
    """Whether A3's 150 m reaches the SHOOT, from its aircraft's readings.

    `True` when any aircraft may fly A3 here; `None` when there is no aircraft or
    one has no weight (the subcategory cannot be named, so neither can the
    answer); `False` only when every aircraft was read and none reaches it.
    """
    if not readings:
        return None
    if any(reading.reaches for reading in readings):
        return True
    if any(reading.rule is A3Rule.NO_WEIGHT for reading in readings):
        return None
    return False
