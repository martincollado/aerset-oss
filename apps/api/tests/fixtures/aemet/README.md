# AEMET OpenData fixtures (issue #287)

| file | provenance |
|---|---|
| `no_key.txt` | **Recorded** 2026-09-23 by `scripts/record_meteo_fixtures.py`: `GET …/observacion/convencional/todas` with no `api_key` header answers **HTTP 200 with an empty body**. |
| `bad_key.json` | **Recorded** the same day: the 401 AEMET answers to a key that is not a JWT. |
| `datos_expired.json` | **Recorded** the same day from a `datos` URL a search engine had indexed (`/opendata/sh/55c2971b`): once a `datos` link expires it answers **HTTP 200**, `Content-Type: application/json;charset=ISO-8859-15`, with `{"estado": 404, "descripcion": "datos expirados"}` — an object where the table should be a list. |
| `todas_datos.json` | **HAND-BUILT, not recorded**: there is no AEMET key yet (owner step in `docs/PENDIENTE-DUENO.md`). The field names (`idema`, `ubi`, `lat`, `lon`, `alt`, `fint`, `vv`, `vmax`, `ta`, `hr`, `pres`, `vis`) and the `fint` shape without an offset are the ones AEMET's observation rows carry (a published example: `"idema":"5783"`, `"fint":"2018-09-28T13:00:00"`, `"ubi":"SEVILLA/SAN PABLO"`); the stations are SYNTHETIC (`X000n`) and so are the values. Encoded ISO-8859-15, like the real `datos`. **Re-record it with `AEMET_API_KEY=… uv run python scripts/record_meteo_fixtures.py --aemet` the day the key exists** and read the diff. |
