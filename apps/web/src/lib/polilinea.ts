// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Google's encoded polyline, back into coordinates.
 *
 * `aerset_domain.geotrack.encode_polyline` writes it when a GPX is uploaded:
 * a spot's approach route is stored ALREADY simplified and encoded, once, and
 * what is stored takes on the order of a tenth of what «lat,lon» separated by
 * commas takes. While the page asked the static maps API for an image there was
 * no need to decode it —it travelled as it was in `path=enc:`— and since we
 * draw the map ourselves (issue #212) there is.
 *
 * **It is decoded on the SERVER**, in the `.astro` that paints the page, and
 * the result goes down to the browser as JSON. It is not a preference: what the
 * screen needs is a geometry, and sending the encoded text down would mean
 * putting this loop into the browser bundle to save a few hundred bytes on the
 * only page where it is used.
 *
 * It imports nothing, just like `packages/numbers`, so it can be read and
 * tested with nothing around it.
 */

/**
 * `enc:` → `[[lon, lat], …]`, in the order of GeoJSON and of MapLibre.
 *
 * The format is differences between consecutive points at 1e5, zigzagged and in
 * five-bit chunks. Two things you cannot see by reading the algorithm:
 *
 * - **It returns `[lon, lat]` and the format stores `lat, lon`.** The swap is
 *   done here, once, and not in whoever draws: it is exactly the error that put
 *   Santander off the coast of Somalia when every caller did it.
 * - **A string that cannot be read returns whatever it had read**, it never
 *   throws. It is the same rule as the zone payload of `LocationMap.astro`: a
 *   malformed datum does not draw the route, and the page stays whole.
 */
export function decodificaPolilinea(codificada: string): [number, number][] {
  const points: [number, number][] = [];
  let i = 0;
  let lat = 0;
  let lon = 0;

  while (i < codificada.length) {
    let result = 0;
    let desplazamiento = 0;
    let byte = 0;
    // A value is groups of five bits with the sixth marking «sigue».
    do {
      if (i >= codificada.length) return points;
      byte = codificada.charCodeAt(i++) - 63;
      if (byte < 0) return points;
      result |= (byte & 0x1f) << desplazamiento;
      desplazamiento += 5;
    } while (byte >= 0x20);
    lat += result & 1 ? ~(result >> 1) : result >> 1;

    result = 0;
    desplazamiento = 0;
    do {
      if (i >= codificada.length) return points;
      byte = codificada.charCodeAt(i++) - 63;
      if (byte < 0) return points;
      result |= (byte & 0x1f) << desplazamiento;
      desplazamiento += 5;
    } while (byte >= 0x20);
    lon += result & 1 ? ~(result >> 1) : result >> 1;

    points.push([lon / 1e5, lat / 1e5]);
  }
  return points;
}
