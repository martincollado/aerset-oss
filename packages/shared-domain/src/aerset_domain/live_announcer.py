# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ANNOUNCER of «Rodando»: an alert's `reason` + `facts` said as one phrase (#341, wave D).

Three layers turn an alert into sound, and this is the middle one:

    the LISTENING queue (web, deterministic)  →  the ANNOUNCER (this)  →  a VOICE
      decides WHEN something is said             decides WHAT is said      decides HOW

PURE: no I/O, no clock, no catalogue import. It takes the `reason` the engine
decided (`live_alerts.AlertReason` values, plus `REPORT_REASON` for the periodic
report the web composes every N minutes of flight) and the typed `facts` the
backend serves beside it (`LiveAlertFactsOut`), and returns one phrase in one of
two STYLES:

- **natural** (the default, the pilot can change it): «Hay una avioneta a 3
  kilómetros al norte, a 1.500 pies, acercándose.»
- **aeronautical**, ICAO-style phraseology: digits one by one, `decimal`,
  thousands as «uno mil quinientos», the ICAO spelling alphabet for identifiers:
  «Tráfico, norte, tres kilómetros, uno mil quinientos pies, convergente.»

## Why it exists TWICE, and what keeps the two copies equal

The browser composes the phrase for the SYSTEM voice with no network (a valley is
exactly where an alert matters), so the web carries a twin:
`packages/live-core/announcer.ts`. The server composes it again for the
PREMIUM voice, because `POST /v1/live/voice/speak` synthesises ONLY phrases this
module produces — never text from the client, or the endpoint would be a free
text-to-speech service for anybody with a session. The two are crossed by a
golden file (`tests/fixtures/live_announcer_golden.json`), which pytest writes
from this module and vitest reads: a twin that drifts is a red test on the web
side, not a voice that says one thing while the card says another.

So numbers are formatted BY HAND here (no `locale`, no `f"{:,}"` rounding): the
JavaScript twin has to reproduce every byte, and `round()` in Python rounds half
to even while `Math.round` rounds half up. `_round_half_up` is the one rule.

## It ADVISES and never grants (#223)

Every phrase is «our sources say X». None says a flight may go ahead, none says
the sky is clear, and the one sentence that describes an ABSENCE — the periodic
report with no visible traffic — carries its other half: not all traffic
broadcasts its position. `test_live_announcer.py` runs every phrase of the golden
file through `no_promises.ALL_SHAPES`.

## What it deliberately does NOT say

- **The aircraft's NAME.** `facts.aircraft` is the operator's free text from the
  inventory; the premium voice would synthesise whatever somebody typed there.
  The phrase says «de tu aeronave» / «orientativo» from `own_limit` instead.
- **A registration.** The traffic layer never holds one (#296: no registration,
  callsign or ICAO address), so the ICAO alphabet spells NOTAM identifiers and the
  G rung of a geomagnetic storm, never an aircraft.
- **The wind's direction.** The facts carry speed against a limit, not a
  direction, and the phrase does not invent one.
- **A person's NAME (#372).** A crew call («El observador pide parar») names the
  caller's ROLE on the shoot, a closed vocabulary; the name is account free text
  and the screen prints it beside the call. And the crew's FREE-TEXT call
  (`CREW_CUSTOM_REASON`) is composed here for the screen and the system voice and
  is never in `REASONS`: the premium voice does not read what somebody typed.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

Style = Literal["natural", "aeronautical"]
STYLES: tuple[str, ...] = ("natural", "aeronautical")
#: The owner's default (2026-10-01): natural, changeable by the pilot.
DEFAULT_STYLE: Style = "natural"

#: The periodic report the web raises every N minutes of FLIGHT (wave D). Not an
#: `AlertReason`: nothing on the server decides it, the clock of the flight does.
REPORT_REASON = "live.report.periodic"

#: The CREW's calls (#372, «la torre»): a person of the shoot raising an alert from
#: Rodando — stop, land, hold, traffic in a sector, people entering, battery. A
#: closed list on purpose: each one is a phrase this module composes from the
#: alert's TYPE and the caller's crew ROLE, so the premium voice can say it and the
#: cache can keep it («El observador pide parar» is said a thousand times and paid
#: once). THE SAME LIST as `session_channel.ALERT_TYPES` minus `custom` and the
#: `CHECK` of the migration that stores them.
CREW_ALERT_TYPES: tuple[str, ...] = ("stop", "land", "hold", "traffic", "people", "battery")
CREW_REASONS: tuple[str, ...] = tuple(f"crew.{kind}" for kind in CREW_ALERT_TYPES)
#: The crew's FREE-TEXT call («Aviso de la tripulación. El piloto dice: …», ≤ 80
#: characters). Composed here for the SCREEN and the SYSTEM voice, and deliberately
#: NOT in `REASONS`: `/v1/live/voice/speak` refuses it (422) and its facts model has
#: no text field, so the premium voice never becomes a free text-to-speech service —
#: the guarantee of wave D, kept. The reasoning (cost and abuse) is in the header of
#: `routes/live_channel.py`.
CREW_CUSTOM_REASON = "crew.custom"
#: Who called, by the crew ROLE on this shoot (`shoot_crew.role`), or `crew` when
#: the account has none. Never a name (see `Words.crew_who`).
CREW_ROLES: tuple[str, ...] = ("pilot", "observer", "crew")

#: Every reason the PREMIUM voice can say. The API refuses anything else with 422
#: `voice.invalid_phrase`; `test_live_announcer.py` crosses it with `AlertReason`.
REASONS: tuple[str, ...] = (
    "live.traffic.approaching",
    "live.traffic.track_unknown",
    "live.wind.now",
    "live.wind.next_hour",
    "live.notam.active",
    "live.notam.soon",
    "live.light.sunset",
    "live.light.civil_dusk",
    "live.kp.storm",
    "live.data.stale",
    "live.data.unavailable",
    "live.data.connection_lost",
    REPORT_REASON,
    *CREW_REASONS,
)
#: Every reason this module can COMPOSE: the premium ones plus the crew's free text,
#: which only the system voice and the screen ever say.
COMPOSABLE: tuple[str, ...] = (*REASONS, CREW_CUSTOM_REASON)

SECTORS: tuple[str, ...] = ("n", "ne", "e", "se", "s", "sw", "w", "nw")


@dataclass(frozen=True)
class Words:
    """Every word the two styles use, in one language."""

    decimal_mark: str
    thousands_mark: str
    digits: tuple[str, ...]
    #: `9` in ICAO English is «niner»; Spanish has no such word.
    point: str
    thousand: str
    hundreds: tuple[str, ...]
    alphabet: Mapping[str, str]
    slash: str
    #: `n` … `nw` after «a 3 km …» (natural) and alone (aeronautical).
    to_sector: Mapping[str, str]
    sector: Mapping[str, str]
    #: Emitter category → the noun with its article (natural) — `None` key = unknown.
    craft: Mapping[str, str]
    craft_other: str
    km: str
    feet: str
    ms: str
    minutes: str
    #: A duration said in words: «1 hora y 49 minutos».
    hour: str
    hours: str
    minute: str
    and_: str
    # --- natural --------------------------------------------------------------------
    traffic_there_is: str
    traffic_at: str
    traffic_altitude: str
    traffic_altitude_unknown: str
    traffic_closing: str
    traffic_track_unknown: str
    traffic_total: str
    wind_forecast_now: str
    wind_forecast_at: str
    factor_wind: str
    factor_gusts: str
    factor_aloft: str
    over_limit_own: str
    over_limit_generic: str
    notam_active: str
    notam_floor: str
    notam_check: str
    notam_schedule_unknown: str
    notam_soon: str
    light_sunset: str
    light_civil_dusk: str
    kp_storm: str
    data_stale: str
    data_unavailable: str
    connection_lost: str
    sources: Mapping[str, str]
    age_seconds: str
    age_minutes: str
    age_hours: str
    report_light: Mapping[str, str]
    report_light_gone: str
    report_wind: str
    report_wind_gusts: str
    report_limit: str
    report_traffic_one: str
    report_traffic_many: str
    #: `, a {feet} pies` after the nearest aircraft's direction, when known.
    report_where_altitude: str
    report_traffic_none: str
    report_traffic_unknown: str
    report_frequency: str
    # --- aeronautical ------------------------------------------------------------------
    a_traffic: str
    a_closing: str
    a_track_unknown: str
    a_altitude_unknown: str
    a_contacts: str
    a_wind: str
    a_wind_at: str
    a_factor: Mapping[str, str]
    a_limit_own: str
    a_limit_generic: str
    a_notam: str
    a_notam_active: str
    a_notam_soon: str
    a_notam_from: str
    a_notam_schedule_unknown: str
    a_sunset: str
    a_civil_dusk: str
    a_kp: str
    a_data: str
    a_data_stale: str
    a_data_unavailable: str
    a_connection_lost: str
    a_report_light: str
    a_report_wind: str
    a_report_gusts: str
    a_report_limit: str
    a_report_traffic: str
    a_report_nearest: str
    a_report_traffic_none: str
    a_report_traffic_unknown: str
    a_frequency: str
    # --- the openings of each intent (`voice_intents.py`), natural then aeronautical --
    open_traffic: str
    open_wind: str
    open_caution: str
    open_info: str
    open_report: str
    #: `{clock}`: the local time of the report, «17:45» (spelled in the aeronautical style).
    open_report_at: str
    open_data: str
    a_open_traffic: str
    a_open_wind: str
    a_open_caution: str
    a_open_info: str
    a_open_report: str
    a_open_report_at: str
    a_open_data: str
    # --- the CREW (`crew.*`, #372): a person of the shoot calling an alert ----------
    #: The opening of every crew call, natural then aeronautical.
    open_crew: str
    a_open_crew: str
    #: Who called it, by the CREW ROLE on this shoot (`pilot`, `observer`, `crew` when
    #: the account has no role on it) — never the person's name: a name is free text
    #: the premium voice would synthesise for whoever typed it.
    crew_who: Mapping[str, str]
    a_crew_who: Mapping[str, str]
    #: One template per crew alert type: `{who}`, `{where}` (traffic's sector) and
    #: `{text}` (the custom call — composed for the SYSTEM voice and the screen only,
    #: never synthesised: `crew.custom` is not in `REASONS`).
    crew_say: Mapping[str, str]
    a_crew_say: Mapping[str, str]
    # --- pronunciation: what an acronym SOUNDS like, for every voice -----------------
    #: `(token, natural, aeronautical)`: a whole-word, case-sensitive replacement run
    #: over the phrase AFTER it is composed, so the system voice and ElevenLabs say
    #: the same thing («nótam», never «n-o-t-a-m»).
    lexicon: tuple[tuple[str, str, str], ...]
    #: ENAIRE's item F said aloud: «120M» → «120 metros», «FL095» → «nivel de vuelo…».
    metres: str
    flight_level: str


_ALPHABET_ES = {
    "A": "Alfa", "B": "Bravo", "C": "Charlie", "D": "Delta", "E": "Eco", "F": "Foxtrot",
    "G": "Golf", "H": "Hotel", "I": "India", "J": "Juliet", "K": "Kilo", "L": "Lima",
    "M": "Mike", "N": "November", "O": "Oscar", "P": "Papa", "Q": "Quebec", "R": "Romeo",
    "S": "Sierra", "T": "Tango", "U": "Uniform", "V": "Víctor", "W": "Whiskey",
    "X": "Xray", "Y": "Yankee", "Z": "Zulu",
}  # fmt: skip
_ALPHABET_EN = {
    **_ALPHABET_ES,
    "E": "Echo",
    "J": "Juliett",
    "V": "Victor",
    "X": "X-ray",
}

ES = Words(
    decimal_mark=",",
    thousands_mark=".",
    digits=("cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"),
    point="decimal",
    thousand="mil",
    hundreds=(
        "",
        "cien",
        "doscientos",
        "trescientos",
        "cuatrocientos",
        "quinientos",
        "seiscientos",
        "setecientos",
        "ochocientos",
        "novecientos",
    ),
    alphabet=_ALPHABET_ES,
    slash="barra",
    to_sector={
        "n": "al norte",
        "ne": "al noreste",
        "e": "al este",
        "se": "al sureste",
        "s": "al sur",
        "sw": "al suroeste",
        "w": "al oeste",
        "nw": "al noroeste",
    },
    sector={
        "n": "norte",
        "ne": "noreste",
        "e": "este",
        "se": "sureste",
        "s": "sur",
        "sw": "suroeste",
        "w": "oeste",
        "nw": "noroeste",
    },
    craft={
        "A1": "una avioneta",
        "A2": "una avioneta",
        "A3": "un avión",
        "A4": "un avión",
        "A5": "un avión",
        "A7": "un helicóptero",
        "B1": "un planeador",
        "B2": "un globo",
        "B4": "un ultraligero",
        "B6": "un dron",
    },
    craft_other="una aeronave",
    km="kilómetros",
    feet="pies",
    ms="metros por segundo",
    minutes="minutos",
    hour="hora",
    hours="horas",
    minute="minuto",
    and_=" y ",
    traffic_there_is="Hay {craft}",
    traffic_at=" a {distance} {km} {sector}",
    traffic_altitude=", a {feet} pies",
    traffic_altitude_unknown=", altitud desconocida",
    traffic_closing=", acercándose.",
    traffic_track_unknown=", rumbo desconocido.",
    traffic_total=" Hay {count} en total.",
    wind_forecast_now="Viento previsto ahora: ",
    wind_forecast_at="Viento previsto a las {hour}: ",
    factor_wind="viento de {measured} {ms}",
    factor_gusts="rachas de {measured} {ms}",
    factor_aloft="a {height} metros de altura, viento de {measured} {ms}",
    over_limit_own=", por encima del límite de {limit} de tu aeronave.",
    over_limit_generic=", por encima del límite orientativo de {limit}.",
    notam_active="NOTAM {notam} activo en el punto",
    notam_floor=" desde {floor}",
    notam_check=". Consulta su texto.",
    notam_schedule_unknown=" No se pudo leer su horario: se trata como activo.",
    notam_soon="El NOTAM {notam} se activa en {minutes} minutos, a las {clock}",
    light_sunset="Puesta de sol en {minutes} minutos, a las {clock}.",
    light_civil_dusk="Fin del crepúsculo civil en {minutes} minutos, a las {clock}.",
    kp_storm="Tormenta geomagnética {scale}, índice Kp {kp}. Puede degradar el GNSS.",
    data_stale="Los datos de {source} tienen {age}.",
    data_unavailable="Sin datos de {source}.",
    connection_lost="Sin conexión con Aerset. Los avisos pueden no estar al día.",
    sources={
        "traffic": "tráfico",
        "weather": "meteorología",
        "notam": "NOTAM",
        "kp": "actividad geomagnética",
    },
    age_seconds="{n} segundos",
    age_minutes="{n} minutos",
    age_hours="{n} horas",
    report_light={
        "sunset": " Quedan {duration} hasta la puesta de sol.",
        "civil_dusk": " Quedan {duration} hasta el fin del crepúsculo civil.",
    },
    report_light_gone=" Ya ha terminado el crepúsculo civil.",
    report_wind=" Viento previsto {wind} {ms}",
    report_wind_gusts=", rachas {gusts}",
    report_limit=", límite {limit}",
    report_traffic_one=" Tráfico visible: {craft} a {distance} {km}{where}.",
    report_traffic_many=(
        " Tráfico visible: {count} aeronaves; la más cercana, a {distance} {km}{where}."
    ),
    report_where_altitude=", a {feet} pies",
    report_traffic_none=(" No vemos tráfico que emita su posición; no todo el tráfico la emite."),
    report_traffic_unknown=" Sin datos de tráfico.",
    report_frequency=" Frecuencia más cercana: {frequency}.",
    a_traffic="{sector}, {distance} kilómetros",
    a_closing=", convergente.",
    a_track_unknown=", rumbo desconocido.",
    a_altitude_unknown=", altitud desconocida",
    a_contacts=" Contactos, {count}.",
    a_wind="Viento previsto, {factor} {measured} metros por segundo",
    a_wind_at="Viento previsto a las {hour}, {factor} {measured} metros por segundo",
    a_factor={"WIND": "medio", "GUSTS": "rachas", "WIND_ALOFT": "en altura"},
    a_limit_own=", límite propio {limit}.",
    a_limit_generic=", límite orientativo {limit}.",
    a_notam="NOTAM, {notam}",
    a_notam_active=", activo en el punto",
    a_notam_soon=", activo en {minutes} minutos",
    a_notam_from=", desde {floor}",
    a_notam_schedule_unknown=", horario no legible, activo.",
    a_sunset="Puesta de sol en {minutes} minutos.",
    a_civil_dusk="Fin del crepúsculo civil en {minutes} minutos.",
    a_kp="Actividad geomagnética, {scale}, Kp {kp}.",
    a_data="Datos, {source}",
    a_data_stale=", antigüedad {age}.",
    a_data_unavailable=", no disponibles.",
    a_connection_lost="Enlace con Aerset perdido.",
    a_report_light=" Luz, {minutes} minutos.",
    a_report_wind=" Viento {wind}",
    a_report_gusts=", rachas {gusts}",
    a_report_limit=", límite {limit}",
    a_report_traffic=" Tráfico, {count}",
    a_report_nearest=", el más próximo {distance} kilómetros{where}",
    a_report_traffic_none=" Tráfico que emita posición, ninguno; no todo el tráfico la emite.",
    a_report_traffic_unknown=" Tráfico, sin datos.",
    a_frequency=" Frecuencia, {frequency}.",
    open_traffic="Atención, tráfico.",
    open_wind="Atención, viento.",
    open_caution="Precaución.",
    open_info="Información.",
    open_report="Parte.",
    open_report_at="Parte de las {clock}.",
    open_data="Aviso del sistema.",
    a_open_traffic="Tráfico, tráfico.",
    a_open_wind="Viento, viento.",
    a_open_caution="Precaución.",
    a_open_info="Información.",
    a_open_report="Parte.",
    a_open_report_at="Parte, {clock}.",
    a_open_data="Sistema.",
    open_crew="Aviso de la tripulación.",
    a_open_crew="Tripulación.",
    crew_who={
        "pilot": "El piloto",
        "observer": "El observador",
        "crew": "Alguien de la tripulación",
    },
    a_crew_who={"pilot": "Piloto", "observer": "Observador", "crew": "Tripulación"},
    crew_say={
        "stop": "{who} pide parar.",
        "land": "{who} pide aterrizar ya.",
        "hold": "{who} pide esperar.",
        "traffic": "{who} avisa de tráfico{where}.",
        "people": "{who} avisa de personas entrando en la zona.",
        "battery": "{who} avisa de batería baja.",
        "custom": "{who} dice: {text}",
    },
    a_crew_say={
        "stop": "{who}: alto.",
        "land": "{who}: aterrice ya.",
        "hold": "{who}: mantenga.",
        "traffic": "{who}: tráfico{where}.",
        "people": "{who}: personas en la zona.",
        "battery": "{who}: batería baja.",
        "custom": "{who}: {text}",
    },
    lexicon=(
        ("NOTAM", "nótam", "nótam"),
        ("VOLMET", "vólmet", "vólmet"),
        ("ATIS", "átis", "átis"),
        ("METAR", "métar", "métar"),
        ("Kp", "ka pe", "ka pe"),
        ("UAS", "u a ese", "u a ese"),
        ("AGL", "sobre el terreno", "sobre el terreno"),
        ("AMSL", "sobre el nivel del mar", "sobre el nivel del mar"),
        ("MSL", "sobre el nivel del mar", "sobre el nivel del mar"),
        ("QNH", "cu ene hache", "cu ene hache"),
        ("SFC", "la superficie", "superficie"),
        ("GND", "el suelo", "suelo"),
        ("GNSS", "ge ene ese ese", "ge ene ese ese"),
    ),
    metres="metros",
    flight_level="nivel de vuelo",
)

EN = Words(
    decimal_mark=".",
    thousands_mark=",",
    digits=("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "niner"),
    point="decimal",
    thousand="thousand",
    hundreds=(
        "",
        "one hundred",
        "two hundred",
        "three hundred",
        "four hundred",
        "five hundred",
        "six hundred",
        "seven hundred",
        "eight hundred",
        "niner hundred",
    ),
    alphabet=_ALPHABET_EN,
    slash="stroke",
    to_sector={
        "n": "to the north",
        "ne": "to the north-east",
        "e": "to the east",
        "se": "to the south-east",
        "s": "to the south",
        "sw": "to the south-west",
        "w": "to the west",
        "nw": "to the north-west",
    },
    sector={
        "n": "north",
        "ne": "north-east",
        "e": "east",
        "se": "south-east",
        "s": "south",
        "sw": "south-west",
        "w": "west",
        "nw": "north-west",
    },
    craft={
        "A1": "a light aircraft",
        "A2": "a light aircraft",
        "A3": "an aeroplane",
        "A4": "an aeroplane",
        "A5": "an aeroplane",
        "A7": "a helicopter",
        "B1": "a glider",
        "B2": "a balloon",
        "B4": "an ultralight",
        "B6": "a drone",
    },
    craft_other="an aircraft",
    km="kilometres",
    feet="feet",
    ms="metres per second",
    minutes="minutes",
    hour="hour",
    hours="hours",
    minute="minute",
    and_=" and ",
    traffic_there_is="There is {craft}",
    traffic_at=" {distance} {km} {sector}",
    traffic_altitude=", at {feet} feet",
    traffic_altitude_unknown=", altitude unknown",
    traffic_closing=", closing.",
    traffic_track_unknown=", track unknown.",
    traffic_total=" {count} in total.",
    wind_forecast_now="Forecast wind now: ",
    wind_forecast_at="Forecast wind at {hour}: ",
    factor_wind="wind of {measured} {ms}",
    factor_gusts="gusts of {measured} {ms}",
    factor_aloft="at {height} metres, wind of {measured} {ms}",
    over_limit_own=", above your aircraft's limit of {limit}.",
    over_limit_generic=", above the reference limit of {limit}.",
    notam_active="NOTAM {notam} active at the point",
    notam_floor=" from {floor}",
    notam_check=". Read its text.",
    notam_schedule_unknown=" Its schedule could not be read: treated as active.",
    notam_soon="NOTAM {notam} becomes active in {minutes} minutes, at {clock}",
    light_sunset="Sunset in {minutes} minutes, at {clock}.",
    light_civil_dusk="End of civil twilight in {minutes} minutes, at {clock}.",
    kp_storm="Geomagnetic storm {scale}, Kp index {kp}. It may degrade GNSS.",
    data_stale="The {source} data is {age} old.",
    data_unavailable="No {source} data.",
    connection_lost="No connection to Aerset. The alerts may not be current.",
    sources={
        "traffic": "traffic",
        "weather": "weather",
        "notam": "NOTAM",
        "kp": "geomagnetic",
    },
    age_seconds="{n} seconds",
    age_minutes="{n} minutes",
    age_hours="{n} hours",
    report_light={
        "sunset": " {duration} left until sunset.",
        "civil_dusk": " {duration} left until the end of civil twilight.",
    },
    report_light_gone=" Civil twilight has already ended.",
    report_wind=" Forecast wind {wind} {ms}",
    report_wind_gusts=", gusts {gusts}",
    report_limit=", limit {limit}",
    report_traffic_one=" Visible traffic: {craft} at {distance} {km}{where}.",
    report_traffic_many=(
        " Visible traffic: {count} aircraft; the nearest, {distance} {km}{where}."
    ),
    report_where_altitude=", at {feet} feet",
    report_traffic_none=(
        " We see no traffic broadcasting its position; not all traffic broadcasts it."
    ),
    report_traffic_unknown=" No traffic data.",
    report_frequency=" Nearest frequency: {frequency}.",
    a_traffic="{sector}, {distance} kilometres",
    a_closing=", converging.",
    a_track_unknown=", track unknown.",
    a_altitude_unknown=", altitude unknown",
    a_contacts=" Contacts, {count}.",
    a_wind="Forecast wind, {factor} {measured} metres per second",
    a_wind_at="Forecast wind at {hour}, {factor} {measured} metres per second",
    a_factor={"WIND": "mean", "GUSTS": "gusts", "WIND_ALOFT": "aloft"},
    a_limit_own=", own limit {limit}.",
    a_limit_generic=", reference limit {limit}.",
    a_notam="NOTAM, {notam}",
    a_notam_active=", active at the point",
    a_notam_soon=", active in {minutes} minutes",
    a_notam_from=", from {floor}",
    a_notam_schedule_unknown=", schedule unreadable, active.",
    a_sunset="Sunset in {minutes} minutes.",
    a_civil_dusk="End of civil twilight in {minutes} minutes.",
    a_kp="Geomagnetic activity, {scale}, Kp {kp}.",
    a_data="Data, {source}",
    a_data_stale=", age {age}.",
    a_data_unavailable=", unavailable.",
    a_connection_lost="Link with Aerset lost.",
    a_report_light=" Light, {minutes} minutes.",
    a_report_wind=" Wind {wind}",
    a_report_gusts=", gusts {gusts}",
    a_report_limit=", limit {limit}",
    a_report_traffic=" Traffic, {count}",
    a_report_nearest=", nearest {distance} kilometres{where}",
    a_report_traffic_none=(
        " Traffic broadcasting its position, none; not all traffic broadcasts it."
    ),
    a_report_traffic_unknown=" Traffic, no data.",
    a_frequency=" Frequency, {frequency}.",
    open_traffic="Traffic alert.",
    open_wind="Wind alert.",
    open_caution="Caution.",
    open_info="Advisory.",
    open_report="Report.",
    open_report_at="Report, {clock}.",
    open_data="System alert.",
    a_open_traffic="Traffic, traffic.",
    a_open_wind="Wind, wind.",
    a_open_caution="Caution.",
    a_open_info="Advisory.",
    a_open_report="Report.",
    a_open_report_at="Report, {clock}.",
    a_open_data="System.",
    open_crew="Crew call.",
    a_open_crew="Crew.",
    crew_who={"pilot": "The pilot", "observer": "The observer", "crew": "Someone in the crew"},
    a_crew_who={"pilot": "Pilot", "observer": "Observer", "crew": "Crew"},
    crew_say={
        "stop": "{who} asks to stop.",
        "land": "{who} asks to land now.",
        "hold": "{who} asks to hold.",
        "traffic": "{who} reports traffic{where}.",
        "people": "{who} reports people entering the area.",
        "battery": "{who} reports a low battery.",
        "custom": "{who} says: {text}",
    },
    a_crew_say={
        "stop": "{who}: stop.",
        "land": "{who}: land now.",
        "hold": "{who}: hold.",
        "traffic": "{who}: traffic{where}.",
        "people": "{who}: people in the area.",
        "battery": "{who}: low battery.",
        "custom": "{who}: {text}",
    },
    lexicon=(
        ("NOTAM", "NO-tam", "NO-tam"),
        ("VOLMET", "VOL-met", "VOL-met"),
        ("Kp", "K-P", "K-P"),
        ("AGL", "above ground", "above ground"),
        ("AMSL", "above mean sea level", "above mean sea level"),
        ("MSL", "above mean sea level", "above mean sea level"),
        ("QNH", "Q-N-H", "Q-N-H"),
        ("SFC", "the surface", "surface"),
        ("GND", "the ground", "ground"),
    ),
    metres="metres",
    flight_level="flight level",
)

WORDS: dict[str, Words] = {"es": ES, "en": EN}


# --- numbers, by hand (the twin must reproduce every byte) ----------------------------


def _round_half_up(value: float, decimals: int) -> float:
    factor = 10**decimals
    return math.floor(value * factor + 0.5) / factor


def _group(digits: str, mark: str) -> str:
    out = ""
    for i, ch in enumerate(reversed(digits)):
        if i and i % 3 == 0:
            out = mark + out
        out = ch + out
    return out


def number(value: float, w: Words, *, decimals: int = 1) -> str:
    """`2,5` / `2.5`, `1.500` / `1,500`; a trailing zero is dropped."""
    rounded = _round_half_up(abs(value), decimals)
    whole = int(rounded)
    frac = round((rounded - whole) * 10**decimals) if decimals else 0
    sign = "-" if value < 0 and (whole or frac) else ""
    text = _group(str(whole), w.thousands_mark)
    if frac:
        text += w.decimal_mark + str(frac).rjust(decimals, "0").rstrip("0")
    return sign + text


def spell_digits(text: str, w: Words) -> str:
    """Each digit of `text` as its word; `.`/`,` → «decimal»; other characters dropped."""
    words: list[str] = []
    for ch in text:
        if ch.isdigit():
            words.append(w.digits[int(ch)])
        elif ch in ".,":
            words.append(w.point)
    return " ".join(words)


def spell_number(value: float, w: Words, *, decimals: int = 1) -> str:
    """ICAO: `12` → «uno dos», `2.5` → «dos decimal cinco»."""
    rounded = _round_half_up(abs(value), decimals)
    whole = int(rounded)
    frac = round((rounded - whole) * 10**decimals) if decimals else 0
    text = str(whole)
    if frac:
        text += "." + str(frac).rjust(decimals, "0").rstrip("0")
    return spell_digits(text, w)


def spell_feet(feet: float, w: Words) -> str:
    """ICAO altitude: to the nearest hundred; thousands digit by digit, then the hundreds.

    `1500` → «uno mil quinientos» / «one thousand five hundred»; `11000` → «uno uno
    mil»; `500` → «quinientos». Zero is «cero».
    """
    hundreds_total = math.floor(abs(feet) / 100 + 0.5)
    thousands, hundreds = divmod(hundreds_total, 10)
    parts: list[str] = []
    if thousands:
        parts.append(f"{spell_digits(str(thousands), w)} {w.thousand}")
    if hundreds:
        parts.append(w.hundreds[hundreds])
    return " ".join(parts) if parts else w.digits[0]


def spell_code(code: str, w: Words) -> str:
    """An identifier with the ICAO alphabet: `A1234/26` → «Alfa uno dos tres cuatro barra dos seis»."""
    words: list[str] = []
    for ch in code.upper():
        if ch.isdigit():
            words.append(w.digits[int(ch)])
        elif ch in w.alphabet:
            words.append(w.alphabet[ch])
        elif ch == "/":
            words.append(w.slash)
    return " ".join(words)


def spell_id(code: str, w: Words) -> str:
    """An identifier said NATURALLY: letters as they are, digits one by one, «barra».

    `A0421/26` → «A cero cuatro dos uno barra dos seis». The aeronautical style uses
    `spell_code` (the ICAO alphabet) instead; a voice reading «A0421/26» on its own
    says «A cuatrocientos veintiuno», which is not how anybody reads a NOTAM.
    """
    words: list[str] = []
    for ch in code.upper():
        if ch.isdigit():
            words.append(w.digits[int(ch)])
        elif "A" <= ch <= "Z":
            words.append(ch)
        elif ch == "/":
            words.append(w.slash)
    return " ".join(words)


def spell_clock(clock: str, w: Words) -> str:
    """`15:00` → «uno cinco cero cero»."""
    return spell_digits(clock.replace(":", ""), w)


def sector_of(facts: Mapping[str, object]) -> str:
    sector = facts.get("sector")
    if isinstance(sector, str) and sector in SECTORS:
        return sector
    bearing = facts.get("bearing_deg")
    if isinstance(bearing, int | float):
        return SECTORS[math.floor((float(bearing) % 360.0) / 45.0 + 0.5) % 8]
    return "n"


def _craft(facts: Mapping[str, object], w: Words) -> str:
    category = facts.get("category")
    return w.craft.get(category, w.craft_other) if isinstance(category, str) else w.craft_other


def _num(facts: Mapping[str, object], key: str) -> float | None:
    value = facts.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _int(facts: Mapping[str, object], key: str) -> int | None:
    value = _num(facts, key)
    return None if value is None else math.floor(value + 0.5)


def _age(seconds: int | None, w: Words, aero: bool) -> str:
    if seconds is None:
        return "—"
    if seconds < 120:
        n, template = seconds, w.age_seconds
    elif seconds < 2 * 3600:
        n, template = math.floor(seconds / 60 + 0.5), w.age_minutes
    else:
        n, template = math.floor(seconds / 3600 + 0.5), w.age_hours
    return template.format(n=spell_digits(str(n), w) if aero else str(n))


# --- pronunciation: the same sounds for every voice ---------------------------------

_METRES = re.compile(r"^([0-9]+)M$")
_FEET = re.compile(r"^([0-9]+)FT$")
_LEVEL = re.compile(r"^FL([0-9]+)$")


def speak_floor(floor: str, w: Words, aero: bool) -> str:
    """ENAIRE's item F said aloud, token by token: `120M AGL` → «120 metros AGL».

    The acronyms that are left (`AGL`, `SFC`…) go through `normalise` with the rest of
    the phrase. A token it does not know stays as it is.
    """
    out: list[str] = []
    for token in floor.split():
        if m := _METRES.match(token):
            n = m.group(1)
            out.append(
                f"{spell_digits(n, w) if aero else number(int(n), w, decimals=0)} {w.metres}"
            )
        elif m := _FEET.match(token):
            n = m.group(1)
            out.append(f"{spell_digits(n, w) if aero else number(int(n), w, decimals=0)} {w.feet}")
        elif m := _LEVEL.match(token):
            out.append(f"{w.flight_level} {spell_digits(m.group(1), w)}")
        else:
            out.append(token)
    return " ".join(out)


def _replace_token(text: str, token: str, said: str) -> str:
    """Every WHOLE-WORD occurrence of `token` (ASCII word boundaries, case-sensitive).

    Written without a lookbehind so the TypeScript twin can be byte-identical.
    """
    pattern = re.compile(r"(^|[^A-Za-z0-9])" + re.escape(token) + r"(?![A-Za-z0-9])")
    return pattern.sub(lambda m: m.group(1) + said, text)


def normalise(text: str, w: Words, aero: bool) -> str:
    """The pronunciation pass: each acronym of `w.lexicon` as it is SAID."""
    for token, natural, aeronautical in w.lexicon:
        text = _replace_token(text, token, aeronautical if aero else natural)
    return text


def _first_upper(text: str) -> str:
    return text[:1].upper() + text[1:]


# --- the phrases --------------------------------------------------------------------


def _traffic(reason: str, f: Mapping[str, object], w: Words, aero: bool) -> str:
    distance = _num(f, "distance_km") or 0.0
    sector = sector_of(f)
    feet = _num(f, "altitude_ft")
    count = _int(f, "count") or 1
    unknown_track = reason == "live.traffic.track_unknown" or f.get("closing") is None
    if aero:
        text = w.a_traffic.format(
            sector=_first_upper(w.sector[sector]), distance=spell_number(distance, w)
        )
        text += f", {spell_feet(feet, w)} {w.feet}" if feet is not None else w.a_altitude_unknown
        text += w.a_track_unknown if unknown_track else w.a_closing
        if count > 1:
            text += w.a_contacts.format(count=spell_digits(str(count), w))
        return text
    text = w.traffic_there_is.format(craft=_craft(f, w))
    text += w.traffic_at.format(distance=number(distance, w), km=w.km, sector=w.to_sector[sector])
    if feet is not None:
        rounded = math.floor(feet / 100 + 0.5) * 100
        text += w.traffic_altitude.format(feet=number(rounded, w, decimals=0))
    else:
        text += w.traffic_altitude_unknown
    text += w.traffic_track_unknown if unknown_track else w.traffic_closing
    if count > 1:
        text += w.traffic_total.format(count=count)
    return text


def _wind(reason: str, f: Mapping[str, object], w: Words, aero: bool) -> str:
    factor = f.get("factor") if f.get("factor") in ("WIND", "GUSTS", "WIND_ALOFT") else "WIND"
    measured = _num(f, "measured_ms") or 0.0
    limit = _num(f, "limit_ms")
    hour = f.get("hour") if isinstance(f.get("hour"), str) else None
    own = bool(f.get("own_limit"))
    next_hour = reason == "live.wind.next_hour" and hour
    if aero:
        template = w.a_wind_at if next_hour else w.a_wind
        text = template.format(
            hour=spell_clock(hour, w) if hour else "",
            factor=w.a_factor[str(factor)],
            measured=spell_number(measured, w),
        )
        if limit is not None:
            text += (w.a_limit_own if own else w.a_limit_generic).format(
                limit=spell_number(limit, w)
            )
        else:
            text += "."
        return text
    lead = w.wind_forecast_at.format(hour=hour) if next_hour else w.wind_forecast_now
    subject = {
        "WIND": w.factor_wind,
        "GUSTS": w.factor_gusts,
        "WIND_ALOFT": w.factor_aloft,
    }[str(factor)].format(
        measured=number(measured, w),
        ms=w.ms,
        height=number(_num(f, "height_m") or 0.0, w, decimals=0),
    )
    text = lead + subject
    if limit is not None:
        text += (w.over_limit_own if own else w.over_limit_generic).format(limit=number(limit, w))
    else:
        text += "."
    return text


def _notam(reason: str, f: Mapping[str, object], w: Words, aero: bool) -> str:
    notam_id = f.get("notam_id") if isinstance(f.get("notam_id"), str) else None
    floor = f.get("floor_text") if isinstance(f.get("floor_text"), str) else None
    minutes = _int(f, "minutes")
    clock = f.get("clock") if isinstance(f.get("clock"), str) else None
    if floor:
        floor = speak_floor(floor, w, aero)
    if aero:
        text = w.a_notam.format(notam=spell_code(notam_id, w) if notam_id else "—")
        if reason == "live.notam.soon":
            text += w.a_notam_soon.format(minutes=spell_digits(str(minutes or 0), w))
        else:
            text += w.a_notam_active
        if floor:
            text += w.a_notam_from.format(floor=floor)
        if reason == "live.notam.active" and f.get("schedule_known") is False:
            return text + w.a_notam_schedule_unknown
        return text + "."
    name = spell_id(notam_id, w) if notam_id else "—"
    if reason == "live.notam.soon":
        text = w.notam_soon.format(notam=name, minutes=minutes or 0, clock=clock or "—")
    else:
        text = w.notam_active.format(notam=name)
    if floor:
        text += w.notam_floor.format(floor=floor)
    text += w.notam_check
    if reason == "live.notam.active" and f.get("schedule_known") is False:
        text += w.notam_schedule_unknown
    return text


def _light(reason: str, f: Mapping[str, object], w: Words, aero: bool) -> str:
    minutes = _int(f, "minutes") or 0
    clock = f.get("clock") if isinstance(f.get("clock"), str) else "—"
    sunset = reason == "live.light.sunset"
    if aero:
        return (w.a_sunset if sunset else w.a_civil_dusk).format(
            minutes=spell_digits(str(minutes), w)
        )
    return (w.light_sunset if sunset else w.light_civil_dusk).format(minutes=minutes, clock=clock)


def _kp(f: Mapping[str, object], w: Words, aero: bool) -> str:
    scale = f.get("scale") if isinstance(f.get("scale"), str) else "—"
    kp = _num(f, "kp")
    if aero:
        return w.a_kp.format(
            scale=spell_code(str(scale), w),
            kp=spell_number(kp, w) if kp is not None else "—",
        )
    return w.kp_storm.format(scale=scale, kp=number(kp, w) if kp is not None else "—")


def _data(reason: str, f: Mapping[str, object], w: Words, aero: bool) -> str:
    if reason == "live.data.connection_lost":
        return w.a_connection_lost if aero else w.connection_lost
    source = w.sources.get(str(f.get("source")), w.sources["weather"])
    if aero:
        text = w.a_data.format(source=source)
        if reason == "live.data.stale":
            return text + w.a_data_stale.format(age=_age(_int(f, "age_s"), w, aero=True))
        return text + w.a_data_unavailable
    if reason == "live.data.stale":
        return w.data_stale.format(source=source, age=_age(_int(f, "age_s"), w, aero=False))
    return w.data_unavailable.format(source=source)


def _duration(minutes: int, w: Words) -> str:
    """«1 hora y 49 minutos», «45 minutos», «2 horas»."""
    hours, rest = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} {w.hour if hours == 1 else w.hours}")
    if rest or not hours:
        parts.append(f"{rest} {w.minute if rest == 1 else w.minutes}")
    return w.and_.join(parts)


def _where(f: Mapping[str, object], w: Words, aero: bool) -> str:
    """The nearest aircraft's direction and altitude, when the facts carry them."""
    out = ""
    sector = f.get("sector")
    if isinstance(sector, str) and sector in SECTORS:
        out += f", {w.sector[sector]}" if aero else f" {w.to_sector[sector]}"
    feet = _num(f, "altitude_ft")
    if feet is not None:
        if aero:
            out += f", {spell_feet(feet, w)} {w.feet}"
        else:
            rounded = math.floor(feet / 100 + 0.5) * 100
            out += w.report_where_altitude.format(feet=number(rounded, w, decimals=0))
    return out


def _report(f: Mapping[str, object], w: Words, aero: bool) -> str:
    """The periodic report: light left, forecast wind against the limit, visible traffic."""
    light_minutes = _int(f, "light_minutes")
    light_event = f.get("light_event")
    wind = _num(f, "wind_ms")
    gusts = _num(f, "gusts_ms")
    limit = _num(f, "limit_ms")
    count = _int(f, "traffic_count")
    nearest = _num(f, "nearest_km")
    frequency = _num(f, "frequency_mhz")
    fmt = (lambda v: spell_number(v, w)) if aero else (lambda v: number(v, w))
    text = ""
    if light_event in ("sunset", "civil_dusk") and light_minutes is not None:
        if aero:
            text += w.a_report_light.format(minutes=spell_digits(str(light_minutes), w))
        else:
            text += w.report_light[str(light_event)].format(duration=_duration(light_minutes, w))
    elif light_event == "dark":
        text += w.report_light_gone
    if wind is not None:
        text += (w.a_report_wind if aero else w.report_wind).format(wind=fmt(wind), ms=w.ms)
        if gusts is not None:
            text += (w.a_report_gusts if aero else w.report_wind_gusts).format(gusts=fmt(gusts))
        if limit is not None:
            text += (w.a_report_limit if aero else w.report_limit).format(limit=fmt(limit))
        text += "."
    if count is None:
        text += w.a_report_traffic_unknown if aero else w.report_traffic_unknown
    elif count == 0:
        text += w.a_report_traffic_none if aero else w.report_traffic_none
    elif aero:
        text += w.a_report_traffic.format(count=spell_digits(str(count), w))
        if nearest is not None:
            text += w.a_report_nearest.format(
                distance=spell_number(nearest, w), where=_where(f, w, aero=True)
            )
        text += "."
    elif count == 1:
        text += w.report_traffic_one.format(
            craft=_craft(f, w),
            distance=number(nearest or 0.0, w),
            km=w.km,
            where=_where(f, w, aero=False),
        )
    else:
        text += w.report_traffic_many.format(
            count=count,
            distance=number(nearest or 0.0, w),
            km=w.km,
            where=_where(f, w, aero=False),
        )
    if frequency is not None:
        if aero:
            text += w.a_frequency.format(frequency=spell_number(frequency, w, decimals=3))
        else:
            text += w.report_frequency.format(frequency=number(frequency, w, decimals=3))
    return text.strip()


def crew_text(facts: Mapping[str, object]) -> str:
    """The custom call's text as it is said: whitespace folded, nothing else touched.

    The API already refused anything over 80 characters and stripped control
    characters on the way in; this only makes «para  \n ya» one line for the voice.
    """
    text = facts.get("text")
    return re.sub(r"\s+", " ", text).strip() if isinstance(text, str) else ""


def _crew(reason: str, f: Mapping[str, object], w: Words, aero: bool) -> str:
    kind = reason.removeprefix("crew.")
    role = f.get("crew_role")
    role = role if isinstance(role, str) and role in CREW_ROLES else "crew"
    who = (w.a_crew_who if aero else w.crew_who)[role]
    where = ""
    sector = f.get("sector")
    if kind == "traffic" and isinstance(sector, str) and sector in SECTORS:
        where = f", {w.sector[sector]}" if aero else f" {w.to_sector[sector]}"
    template = (w.a_crew_say if aero else w.crew_say)[kind]
    return template.format(who=who, where=where, text=crew_text(f) if kind == "custom" else "")


def crew_sentence(reason: str, facts: Mapping[str, object], locale: str) -> str:
    """A crew call as a SCREEN prints it: natural, no opening, no pronunciation pass.

    It is the `message` the API serves beside the call (`routes/live_channel.py`), the
    twin of `written()` in `packages/live-core/announcer.ts` for the same reasons.
    """
    if not reason.startswith("crew.") or reason not in COMPOSABLE:
        raise ValueError(f"not a crew reason {reason!r}")
    return _first_upper(_crew(reason, facts, WORDS.get(locale, ES), False))


def intent_of(reason: str, facts: Mapping[str, object]) -> str:
    """How this alert SOUNDS (`voice_intents.INTENTS`), from its reason and facts.

    The owner's order: traffic, and the wind over a limit NOW, are critical; a NOTAM,
    the light at ten minutes, the wind of the next hour and a Kp storm are caution;
    the light at thirty minutes and old data are information; losing a source is the
    system speaking. The light's step comes from `threshold_min` (the engine's) and,
    without it, from `minutes`.
    """
    if reason.startswith("crew."):
        # A person calling STOP, LAND, traffic or people is the voice of the field
        # and commands like traffic does; HOLD, the battery and free text warn.
        return (
            "critical"
            if reason in ("crew.stop", "crew.land", "crew.traffic", "crew.people")
            else "caution"
        )
    if reason.startswith("live.traffic.") or reason == "live.wind.now":
        return "critical"
    if reason.startswith("live.notam.") or reason in ("live.wind.next_hour", "live.kp.storm"):
        return "caution"
    if reason.startswith("live.light."):
        step = _int(facts, "threshold_min")
        if step is None:
            step = _int(facts, "minutes")
        return "caution" if step is not None and step <= 10 else "info"
    if reason == "live.data.stale":
        return "info"
    if reason.startswith("live.data."):
        return "data"
    return "report"


def _opening(reason: str, intent: str, facts: Mapping[str, object], w: Words, aero: bool) -> str:
    if reason.startswith("crew."):
        return w.a_open_crew if aero else w.open_crew
    if intent == "critical":
        if reason.startswith("live.wind."):
            return w.a_open_wind if aero else w.open_wind
        return w.a_open_traffic if aero else w.open_traffic
    if intent == "caution":
        return w.a_open_caution if aero else w.open_caution
    if intent == "info":
        return w.a_open_info if aero else w.open_info
    if intent == "data":
        return w.a_open_data if aero else w.open_data
    clock = facts.get("clock")
    if isinstance(clock, str) and re.fullmatch(r"[0-9]{2}:[0-9]{2}", clock):
        if aero:
            return w.a_open_report_at.format(clock=spell_clock(clock, w))
        return w.open_report_at.format(clock=clock)
    return w.a_open_report if aero else w.open_report


@dataclass(frozen=True)
class Announcement:
    """What the announcer says, in its three parts.

    `text` is what EVERY voice says and what any screen may print. The premium voice
    adds its audio tags around `opening` and `phrase` (`voice_intents.for_synthesis`);
    nothing else ever sees a tag.
    """

    intent: str
    opening: str
    phrase: str

    @property
    def text(self) -> str:
        return f"{self.opening} {self.phrase}".strip()


def announce(
    reason: str, facts: Mapping[str, object], locale: str, style: str = DEFAULT_STYLE
) -> Announcement:
    """The phrase for one alert (or the periodic report), with its intent and opening.

    An unknown reason raises `ValueError`: the API turns it into a 422 and the web
    never sends one it did not get from the server. An unknown locale or style falls
    back to Spanish / natural — a voice that goes silent over a word is the worse
    failure.
    """
    if reason not in COMPOSABLE:
        raise ValueError(f"unknown reason {reason!r}")
    w = WORDS.get(locale, ES)
    aero = style == "aeronautical"
    if reason.startswith("crew."):
        body = _crew(reason, facts, w, aero)
    elif reason.startswith("live.traffic."):
        body = _traffic(reason, facts, w, aero)
    elif reason.startswith("live.wind."):
        body = _wind(reason, facts, w, aero)
    elif reason.startswith("live.notam."):
        body = _notam(reason, facts, w, aero)
    elif reason.startswith("live.light."):
        body = _light(reason, facts, w, aero)
    elif reason == "live.kp.storm":
        body = _kp(facts, w, aero)
    elif reason.startswith("live.data."):
        body = _data(reason, facts, w, aero)
    else:
        body = _report(facts, w, aero)
    intent = intent_of(reason, facts)
    return Announcement(
        intent=intent,
        opening=_opening(reason, intent, facts, w, aero),
        phrase=_first_upper(normalise(body, w, aero)),
    )


def compose(
    reason: str, facts: Mapping[str, object], locale: str, style: str = DEFAULT_STYLE
) -> str:
    """The words every voice says for this alert: the opening and the phrase."""
    return announce(reason, facts, locale, style).text
