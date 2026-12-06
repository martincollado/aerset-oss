# One real OpenFreeMap vector tile

`14_7968_6160.pbf` — the z14 tile over a field west of Ávila (40,70 N, −4,90 E),
downloaded on 2026-09-23 from the tile set the TileJSON named that day:

    curl -s --compressed -o 14_7968_6160.pbf \
      https://tiles.openfreemap.org/planet/20260913_164504_pt/14/7968/6160.pbf

7.767 bytes, seven layers (`building`, `landuse`, `place`, `poi`, `transportation`,
`transportation_name`, `waterway`) and ONE building feature: OpenMapTiles merged
three farm sheds of the same height into a single feature (id 4016100780,
`render_height` 5, i.e. the default for a building with no height and no floors),
two of them in the tile's buffer — negative coordinates. That is why it was chosen:
small, and it carries the two shapes `scene3d.summarize_buildings` has to get right.

© OpenStreetMap contributors (ODbL), via OpenMapTiles and OpenFreeMap.
