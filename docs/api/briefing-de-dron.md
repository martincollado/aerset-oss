# Briefing de dron para terceros — contrato (issue #585)

Una clave de API de **solo lectura** de un estudio de Aerset abre UNA puerta: el briefing
de dron de un punto y una fecha. Su primer usuario es el servidor de Lightwake (su
ADR-047). No crea ningún rodaje y no escribe nada salvo la fila de uso que cuenta contra el
cupo mensual del estudio.

## Autenticación

```
Authorization: Bearer aek_<43 caracteres>
```

- La clave se crea, se lista y se revoca en **Ajustes → Claves de API** del estudio, solo
  por un administrador. El texto completo se enseña **una vez**, en la respuesta que la crea;
  después Aerset solo guarda su SHA-256 y sus 8 primeros caracteres.
- Ámbito único hoy: `drones:read`.
- Una clave **no abre ninguna ruta del estudio** y una sesión del estudio no abre esta.
- Revocar cierra la petición siguiente (sin caché). Si la persona que la creó sale del
  estudio, la clave deja de abrir.
- **Llámala solo desde un servidor.** Nunca en una URL, nunca en el navegador.

## Petición

`GET https://api.aerset.com/v1/drones/briefing` (stg: `https://api.aerset.app`)

| Parámetro | Obligatorio | Valores | Por defecto |
|---|---|---|---|
| `lat` | sí | −90 … 90 | — |
| `lon` | sí | −180 … 180 | — |
| `date` | no | `AAAA-MM-DD`, desde ayer hasta +365 días | hoy (UTC) |
| `height_m` | no | 1 … 120 | 120 (techo de la categoría abierta) |
| `environment` | no | `URBAN`, `RURAL`, `COASTAL`, `INDUSTRIAL`, `PROTECTED_NATURAL` | `URBAN` |

Sin `environment` se asume **`URBAN`**, el lado que exige más papeles: el producto falla
cerrado. La respuesta lo dice con `environment_assumed: true`.

## Respuesta 200

```jsonc
{
  "schema_version": "2026-12-02",
  "lat": 43.46, "lon": -3.80, "date": "2026-12-10", "height_m": 120,
  "environment": "URBAN", "environment_assumed": true,
  "requirements": { … },   // motor de permisos sobre el catálogo global, zonas UAS y espacios protegidos
  "airspace":     { … },   // zonas UAS y NOTAM de ese día, frecuencias
  "weather":      { … },   // previsión y veredicto de ESE día
  "aerodromes":   { … },   // aeródromos a 30 km, el más cercano primero
  "sections": {
    "requirements": {"available": true,  "reason": null},
    "airspace":     {"available": true,  "reason": null},
    "weather":      {"available": false, "reason": "beyond_forecast_horizon"},
    "aerodromes":   {"available": true,  "reason": null}
  },
  "quota":   {"used": 12, "limit": 2000},
  "sources": ["ENAIRE …", "Open-Meteo …", "…"],
  "disclaimer": "…",
  "checked_at": "2026-12-02T10:31:07Z"
}
```

- **Cada sección puede fallar sola y lo dice, y lo que manda es `sections`, nunca la lista.**
  Una sección que no se pudo consultar (`unavailable`) llega `null`. Con `provider_unavailable`
  o `beyond_forecast_horizon` la sección llega presente, con sus listas vacías y su fuente,
  y `sections.<nombre>.available` a `false`. Una lista vacía con `available: false` no
  significa «aquí no hay nada».
- Motivos (`reason`) estables: `unavailable` (fallo al consultar), `provider_unavailable`
  (el proveedor contestó que no tiene datos), `zones_unavailable` (requisitos calculados sin
  las zonas UAS), `beyond_forecast_horizon` (la fecha está más allá de lo que se prevé; no
  es un fallo).
- Un briefing en el que **ninguna** sección está disponible no cuenta para la cuota del mes.
- La meteorología comparte con las pantallas del estudio el freno por estudio frente al
  proveedor (300 consultas por minuto, 3000 por hora). Si se alcanza, `weather` llega como
  `unavailable` y el resto del briefing sigue.
- **Es consejo con sus fuentes, nunca un permiso.** `disclaimer` se enseña siempre junto a
  los datos, y cada sección lleva su fuente y su fecha.
- No se llama a ningún modelo de lenguaje en este camino.

## Errores

Cuerpo `{"detail": "…", "code": "…"}` en el idioma de la cuenta que creó la clave.

| HTTP | `code` | Cuándo |
|---|---|---|
| 401 | `api_key.invalid` | Clave inexistente, revocada o de alguien que ya no está en el estudio (misma respuesta para las tres) |
| 403 | `api_key.scope_missing` | La clave no tiene `drones:read` |
| 402 | `api_key.briefings_exhausted` / `api_key.briefings_ceiling` | Cupo mensual del estudio agotado (el segundo, en el plan más alto) |
| 422 | `briefing.date_out_of_range` | Fecha fuera de ayer … +365 días |
| 429 | `rate.api_key_briefing` | Más de 10 peticiones por minuto con la misma clave; cabecera `Retry-After` |

## Límites

- **Ritmo**: 10 briefings por minuto **por clave** (`rate_limits.API_KEY_BRIEFING_PER_MINUTE`).
  Cada briefing consulta servAIS dos veces, NOTAM y Open-Meteo, contra cubos compartidos.
- **Cupo mensual por estudio** (todas sus claves juntas): Gratis 50 · Piloto 500 ·
  Estudio 2.000 · Productora 10.000 (`entitlements.drone_briefings_per_month`). Se ve en
  `/v1/tenant` y en la página de uso del estudio.
- **5 claves vivas** por estudio, en todos los planes.

## Versionado

El camino lleva la versión mayor (`/v1/`) y cada respuesta lleva `schema_version`
(`aerset_domain.api_keys.BRIEFING_SCHEMA_VERSION`). Un campo **añadido** conserva la fecha;
un campo que cambia de significado o desaparece estrena fecha nueva. Las secciones
reutilizan los modelos de las rutas del estudio (`FlightRequirements`, `AirspaceLookup`,
`WeatherForecast`, `AerodromeLookup`): su forma la documenta el OpenAPI de la API.
