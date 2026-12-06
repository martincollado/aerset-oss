# Recorded answers of the Dirección General del Catastro (issue #280)

Real bodies of the Catastro's INSPIRE WFS, kept as files because the shape of a
provider's answer is a fact about the provider and not about our test. Recorded on
**2026-09-23** by `scripts/record_cadastre_fixtures.py`, which asks EXACTLY what
`aerset_api.cadastre` asks: `version=2.0.0`, `srsname=urn:ogc:def:crs:EPSG::4326`
and the box of `aerset_domain.buildings.box_for` around the rounded point —
**latitude first**, the axis-order trap of this service.

| File | Service | Point | What it is |
|---|---|---|---|
| `madrid_buildings.xml` | `BU.BUILDING` | 40.4169, -3.7035 (Puerta del Sol) | 68 buildings, 323 KB |
| `santander_buildings.xml` | `BU.BUILDING` | 43.4623, -3.8099 (town hall) | 82 buildings, 386 KB |
| `pamplona_buildings.xml` / `_parcels.xml` | both | 42.8125, -1.6458 | «No records» to both: foral cadastre |
| `bilbao_buildings.xml` / `_parcels.xml` | both | 43.2630, -2.9350 | «No records» to both: foral cadastre |
| `rural_buildings.xml` / `_parcels.xml` | both | 40.9000, -4.9000 (Ávila) | an EMPTY feature collection, and parcels |
| `village_edge_buildings.xml` / `_parcels.xml` | both | 40.8890, -4.9250 (Ávila) | nothing in the 100 m box, parcels under it (#286) |

And the WIDER box of A3's 150 m (#286), asked with `buildings.wide_box_for` and
`count=60` (`buildings.A3_WIDE_COUNT`), recorded the same day:

| File | Point | What it is |
|---|---|---|
| `village_edge_buildings_wide.xml` | 40.8890, -4.9250 | 21 buildings, an industrial one at ~144 m |
| `rural_buildings_wide.xml` | 40.9000, -4.9000 | nothing within 150 m either |
| `madrid_buildings_wide.xml` | 40.4169, -3.7035 | 61 buildings for `count=60`: the service returns `count + 1`, i.e. AT the cap |

Nothing was edited. The «No records» answers are HTTP 200 with an OWS
`ExceptionReport`, byte for byte as the service sends them; the rural buildings
answer is a `FeatureCollection` with no member, which is the service's other way
of saying empty.

The data is the Catastro's, under **CC BY 4.0** («Fuente: Dirección General del
Catastro»), per the official metadata record `ES_SDGC_BU`.

And the building PARTS (`BU.BUILDINGPART`, the typename that carries the floors
the 3D views extrude, #303), recorded on **2026-09-23** over the same 100 m box
with `record_cadastre_fixtures.py parts`:

| File | Point | What it is |
|---|---|---|
| `santillana_parts.xml` | 43.3895, -4.1065 (Santillana del Mar) | 120 parts, 296 KB |
| `pamplona_parts.xml` | 42.8125, -1.6458 | «No records»: foral cadastre |

A dense capital is too heavy to keep here: Puerta del Sol answered 478 parts in
1,2 MB and Santander's town hall 696 in 1,7 MB the same day.
