# SPDX-License-Identifier: AGPL-3.0-or-later
"""One advisory state per shoot, composed from signals the product already computes (#278).

The shoot's page used to answer «what needs attention before this flight?» in six
places at once: the paperwork in Operaciones, the UAS zones and the NOTAM on the
same screen, the protected areas behind the location, the weather panel and the
planetary Kp inside it — and since #288 a seventh, the navigation satellites. This
module reads the seven answers side by side and says, per layer and overall, which
of five things our sources say. **It computes none of the seven itself**: every
input is a result another part of the product already fetched through its own door
(`routes/geo.py`, the permit engine, NOAA's cache, the CelesTrak orbits),
and this is pure arithmetic over them — no I/O, no clock, no network, like
`notam.py` and the permit engine.

## The vocabulary, and why it has no «viable» in it

Five states, worst first (`SEVERITY`):

- `BLOCKED_BY_SOURCES` — one of our sources marks an impediment: a catalogue rule
  that is an impediment and not a procedure, a procedure recorded as refused, or a
  zone ENAIRE publishes as `PROHIBITED` that reaches the planned height.
- `PAPERWORK_PENDING` — a procedure the catalogue asks for is not filed, or filed
  and not answered.
- `CONDITIONS` — something applies and has to be reviewed: a zone that reaches the
  flight, a protected space, a NOTAM in the window, a forecast past a generic
  threshold, a storm on NOAA's own scale.
- `UNKNOWN` — a layer could not be consulted, or cannot speak for the shoot's date
  yet. Said out loud, never folded into a clean result.
- `NOTHING_FLAGGED` — every layer was consulted and none of them flagged anything.
  It is a statement about OUR SOURCES AT A DATE, and the payload always carries
  the nine sources and their dates with it. It is never «viable», «legal» or «all
  clear»: the product advises and never grants permission (#223).

**The overall state is the most severe layer state**, in that order. An
unavailable layer is `UNKNOWN` by construction (`LayerVerdict.__post_init__`
refuses anything else), so `NOTHING_FLAGGED` is impossible while any layer could
not be consulted — fail closed, the rule `geo.py` writes for the protected-area
lookup, applied to the composition.

**`UNKNOWN` ranks BELOW `CONDITIONS` and `PAPERWORK_PENDING`, and that is a
decision.** The overall state names the most serious thing our sources DID say,
and what they could not say is never hidden: it travels in `unknown_layers` next to
the state and each layer's row says it. Ranking it higher would make every shoot
more than a day away read «no hemos podido comprobarlo todo» on top of a pending
filing — the Kp is only ever a reading of NOW — and bury the one thing the pilot
can act on today.

## Two layers more since #286, and the one that NEVER asks

- **`infrastructure`** — the zones of RD 517/2024 arts. 38-39 that ENAIRE
  publishes in `ZGUAS_Infraestructuras`: one ArcGIS call of ~0,15 s, cached in
  process (`aerset_api.enaire_infrastructure`). #278 wrote «not one new
  third-party call»; this is the one, and the reason it is allowed is the same
  host, the same order of cost as the zone lookup already here and a cache.
- **`a3_areas`** — A3's 150 m, estimated from the Catastro's use codes. **The
  viability route never asks the Catastro**: a 100 m box over a town centre is
  5,7-8,0 s and the shoot's page awaits this answer before painting, so it reads
  only what the buildings page left in `aerset_api.cadastre`'s cache, and a miss
  is `UNKNOWN` «sin consultar» with the way to that page.

## A reason is a KEY, never a sentence

The shape `notam.py` and `flight_context.py` settled on (#226): this module answers
with a state, the key of the reason and the FACTS that reason needs (names, a
count, a figure, a date). `viability_notes.py` composes the words in the reader's
language. This file is in `test_i18n_frontier.py::NORMATIVE_SURFACES`, so it cannot
import a message catalogue — a state that changed with the reader's language would
be a verdict about a country nobody chose.

## What each layer can and cannot say

- **The weather thresholds are GENERIC and OPERATIONAL** (`flight_conditions.py`),
  so a forecast past one is `CONDITIONS` and never an impediment: nothing in our
  sources makes a windy day illegal.
- **The Kp is planetary and it is NOW.** NOAA publishes the current three-hour
  index; there is no threshold of ours (`geomagnetic.py`: «we have not measured
  it»), so the only thing read is NOAA's own storm scale, and only on the day of
  the shoot. Any other day the layer is `UNKNOWN` with a reason that says why.
- **The GNSS layer's threshold is OURS** (`gnss.PDOP_CONDITIONS_ABOVE`, a round
  PDOP of 6, and fewer than four satellites): not a norm, not a drone maker's
  figure, so at worst it is `CONDITIONS`. Missing or old orbits are `UNKNOWN`,
  never an open sky; and a sky worked out WITHOUT the terrain (the elevation
  model did not answer) says so in its own reason instead of passing for the
  masked one.
- **An unreachable lead time is still `PAPERWORK_PENDING`, not an impediment.**
  The catalogue's lead times count back to when an answer can still be expected
  (see CLAUDE.md, «Mental model», for how each one was checked against the BOE);
  none of them is a rule against filing later. What the reason says is that the
  lead time the catalogue carries no longer fits before the date — which is the
  fact, and the only one this module can stand behind.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from aerset_domain.gnss import PDOP_CONDITIONS_ABOVE

#: The wire contract of the answer, in the shape `flight_context.v1` and
#: `location_assessment.v1` already use.
VIABILITY_CONTRACT = "shoot_viability.v1"


class ViabilityState(StrEnum):
    BLOCKED_BY_SOURCES = "BLOCKED_BY_SOURCES"
    PAPERWORK_PENDING = "PAPERWORK_PENDING"
    CONDITIONS = "CONDITIONS"
    UNKNOWN = "UNKNOWN"
    NOTHING_FLAGGED = "NOTHING_FLAGGED"


#: Worst first. The overall state is the first of these any layer carries, and a
#: test pins every pair of the order so a reshuffle is a red line, not a diff.
SEVERITY: tuple[ViabilityState, ...] = (
    ViabilityState.BLOCKED_BY_SOURCES,
    ViabilityState.PAPERWORK_PENDING,
    ViabilityState.CONDITIONS,
    ViabilityState.UNKNOWN,
    ViabilityState.NOTHING_FLAGGED,
)


class Layer(StrEnum):
    PAPERWORK = "paperwork"
    AIRSPACE = "airspace"
    #: RD 517/2024 arts. 38-39, as far as ENAIRE publishes them (#286).
    INFRASTRUCTURE = "infrastructure"
    PROTECTED_AREAS = "protected_areas"
    #: UAS.OPEN.040 point 2, estimated from the Catastro's use codes (#286).
    A3_AREAS = "a3_areas"
    NOTAM = "notam"
    WEATHER = "weather"
    GEOMAGNETIC = "geomagnetic"
    GNSS = "gnss"


#: The order the rows are read in: what the pilot can act on first, then the
#: sky over the point, then the day itself — the Kp and, right after it, the
#: satellites it degrades (issue #288).
LAYERS: tuple[Layer, ...] = (
    Layer.PAPERWORK,
    Layer.AIRSPACE,
    Layer.INFRASTRUCTURE,
    Layer.PROTECTED_AREAS,
    Layer.A3_AREAS,
    Layer.NOTAM,
    Layer.WEATHER,
    Layer.GEOMAGNETIC,
    Layer.GNSS,
)


class Source(StrEnum):
    """Where each layer's answer comes from. A KEY: the name is composed at the edge."""

    CATALOGUE = "aerset_catalogue"
    ENAIRE_ZONES = "enaire_zones"
    MITECO = "miteco_iepnb"
    ENAIRE_NOTAM = "enaire_notam"
    OPEN_METEO = "open_meteo"
    NOAA = "noaa_swpc"
    CELESTRAK = "celestrak"
    ENAIRE_INFRASTRUCTURE = "enaire_infrastructure"
    CATASTRO = "catastro_inspire"


SOURCE_OF: dict[Layer, Source] = {
    Layer.PAPERWORK: Source.CATALOGUE,
    Layer.AIRSPACE: Source.ENAIRE_ZONES,
    Layer.INFRASTRUCTURE: Source.ENAIRE_INFRASTRUCTURE,
    Layer.PROTECTED_AREAS: Source.MITECO,
    Layer.A3_AREAS: Source.CATASTRO,
    Layer.NOTAM: Source.ENAIRE_NOTAM,
    Layer.WEATHER: Source.OPEN_METEO,
    Layer.GEOMAGNETIC: Source.NOAA,
    Layer.GNSS: Source.CELESTRAK,
}


class ViabilityReason(StrEnum):
    """WHY a layer is in its state — the key, never the sentence.

    Dotted and prefixed like `ContextReason` and `ConcernNote`, so a bare key in a
    log line still names the surface it came from.
    """

    # Paperwork (the permit engine over the catalogue, and the pilot's own record).
    PAPERWORK_IMPEDIMENT = "viability.paperwork.impediment"
    PAPERWORK_REFUSED = "viability.paperwork.refused"
    PAPERWORK_LATE = "viability.paperwork.late"
    PAPERWORK_PENDING = "viability.paperwork.pending"
    PAPERWORK_PENDING_UNDATED = "viability.paperwork.pending_undated"
    PAPERWORK_AWAITING = "viability.paperwork.awaiting"
    PAPERWORK_NO_AIRCRAFT = "viability.paperwork.no_aircraft"
    PAPERWORK_UNVERIFIED = "viability.paperwork.unverified"
    PAPERWORK_ON_RECORD = "viability.paperwork.on_record"
    PAPERWORK_NONE = "viability.paperwork.none"
    # Airspace (ENAIRE's UAS zones at the point, and over the location's areas).
    AIRSPACE_NO_POINT = "viability.airspace.no_point"
    AIRSPACE_UNAVAILABLE = "viability.airspace.unavailable"
    AIRSPACE_AREAS_UNAVAILABLE = "viability.airspace.areas_unavailable"
    AIRSPACE_PROHIBITED = "viability.airspace.prohibited"
    AIRSPACE_ZONES = "viability.airspace.zones"
    AIRSPACE_ABOVE_HEIGHT = "viability.airspace.above_height"
    AIRSPACE_NONE = "viability.airspace.none"
    # Infrastructure (ENAIRE's `ZGUAS_Infraestructuras`, RD 517/2024 arts. 38-39).
    INFRASTRUCTURE_NO_POINT = "viability.infrastructure.no_point"
    INFRASTRUCTURE_UNAVAILABLE = "viability.infrastructure.unavailable"
    INFRASTRUCTURE_INSIDE = "viability.infrastructure.inside"
    INFRASTRUCTURE_NEARBY = "viability.infrastructure.nearby"
    INFRASTRUCTURE_NONE_PUBLISHED = "viability.infrastructure.none_published"
    # A3's 150 m (UAS.OPEN.040 point 2), from the Catastro's use codes.
    A3_NOT_A3 = "viability.a3.not_a3"
    A3_NO_POINT = "viability.a3.no_point"
    A3_NO_AIRCRAFT = "viability.a3.no_aircraft"
    A3_NOT_CONSULTED = "viability.a3.not_consulted"
    A3_NO_COVERAGE = "viability.a3.no_coverage"
    A3_UNAVAILABLE = "viability.a3.unavailable"
    A3_AREAS = "viability.a3.areas"
    A3_INCOMPLETE = "viability.a3.incomplete"
    A3_UNPUBLISHED_USE = "viability.a3.unpublished_use"
    A3_NONE = "viability.a3.none"
    # Protected areas (MITECO, our own copy).
    PROTECTED_NO_POINT = "viability.protected.no_point"
    PROTECTED_UNAVAILABLE = "viability.protected.unavailable"
    PROTECTED_INSIDE = "viability.protected.inside"
    PROTECTED_NONE = "viability.protected.none"
    # NOTAM (ENAIRE, judged against the shoot's own window by `notam.py`).
    NOTAM_NO_POINT = "viability.notam.no_point"
    NOTAM_UNAVAILABLE = "viability.notam.unavailable"
    NOTAM_APPLYING = "viability.notam.applying"
    NOTAM_SET_ASIDE = "viability.notam.set_aside"
    NOTAM_NONE = "viability.notam.none"
    # Weather (Open-Meteo, judged by `flight_conditions.py` over the window).
    WEATHER_NO_POINT = "viability.weather.no_point"
    WEATHER_UNAVAILABLE = "viability.weather.unavailable"
    WEATHER_RATE_LIMITED = "viability.weather.rate_limited"
    WEATHER_PAST = "viability.weather.past"
    WEATHER_NOT_PUBLISHED = "viability.weather.not_published"
    WEATHER_CONCERNS = "viability.weather.concerns"
    WEATHER_AFTER_SUNSET = "viability.weather.after_sunset"
    WEATHER_PARTIAL = "viability.weather.partial"
    WEATHER_NONE = "viability.weather.none"
    # Planetary Kp (NOAA SWPC, read now).
    KP_UNAVAILABLE = "viability.kp.unavailable"
    KP_NOT_THE_DAY = "viability.kp.not_the_day"
    KP_STORM = "viability.kp.storm"
    KP_NO_STORM = "viability.kp.no_storm"
    # GNSS satellites and DOP (CelesTrak elements propagated by `gnss.py`, #288).
    GNSS_NO_POINT = "viability.gnss.no_point"
    GNSS_PAST = "viability.gnss.past"
    GNSS_NO_ELEMENTS = "viability.gnss.no_elements"
    GNSS_STALE = "viability.gnss.stale"
    GNSS_NOT_YET = "viability.gnss.not_yet"
    GNSS_NO_ZONE = "viability.gnss.no_zone"
    GNSS_NO_FIX = "viability.gnss.no_fix"
    GNSS_HIGH_PDOP = "viability.gnss.high_pdop"
    GNSS_NONE = "viability.gnss.none"
    GNSS_NONE_OPEN_SKY = "viability.gnss.none_open_sky"


@dataclass(frozen=True)
class LayerVerdict:
    """One layer's answer: its state, the key of why, and the facts the key needs.

    `checked_at` is when WE asked; `published` is the source's own date for what
    it answered (ENAIRE's edit date, MITECO's vintage, NOAA's interval, the newest
    review of the catalogue rules that fired). A source without its date is an
    assertion, so both travel.
    """

    layer: Layer
    state: ViabilityState
    reason: ViabilityReason
    available: bool
    checked_at: datetime | None = None
    published: str | None = None
    #: Facts for the sentence. Which ones a reason reads is `viability_notes.py`'s
    #: business; unused ones stay at their empty value.
    names: tuple[str, ...] = ()
    count: int | None = None
    total: int | None = None
    figure: str | None = None
    value: float | None = None
    on: date | None = None

    def __post_init__(self) -> None:
        # The fail-closed rule, enforced where the verdict is BUILT rather than
        # where it is read: a layer that could not be consulted can only ever say
        # that it could not. Anything else would let a broken query reach the
        # overall state dressed as a clean one.
        if not self.available and self.state is not ViabilityState.UNKNOWN:
            raise ValueError(
                f"{self.layer}: an unavailable layer must be UNKNOWN, got {self.state}"
            )

    @property
    def source(self) -> Source:
        return SOURCE_OF[self.layer]


@dataclass(frozen=True)
class Viability:
    state: ViabilityState
    layers: tuple[LayerVerdict, ...]
    #: The layers in `UNKNOWN`, in reading order. Travels beside the state so an
    #: overall `CONDITIONS` can never hide that the airspace was not consulted.
    unknown_layers: tuple[Layer, ...] = field(default=())


def worst(states: list[ViabilityState] | tuple[ViabilityState, ...]) -> ViabilityState:
    """The most severe state of the list. An EMPTY list is `UNKNOWN`, never clean."""
    if not states:
        return ViabilityState.UNKNOWN
    return min(states, key=SEVERITY.index)


def compose(layers: list[LayerVerdict] | tuple[LayerVerdict, ...]) -> Viability:
    """The overall state over the nine layers.

    **Every layer of `LAYERS` has to be there**, and a missing one is not skipped:
    a composition over five layers that came out `NOTHING_FLAGGED` would be the
    exact completeness claim this module exists not to make. It raises instead,
    because a missing layer is a bug in the caller and not a state of the world.
    """
    by_layer = {verdict.layer: verdict for verdict in layers}
    missing = [layer for layer in LAYERS if layer not in by_layer]
    if missing:
        raise ValueError(f"the composition needs every layer, missing {missing}")
    ordered = tuple(by_layer[layer] for layer in LAYERS)
    return Viability(
        state=worst([verdict.state for verdict in ordered]),
        layers=ordered,
        unknown_layers=tuple(v.layer for v in ordered if v.state is ViabilityState.UNKNOWN),
    )


# ---------------------------------------------------------------------------
# The inputs: the results other doors already fetched, reduced to what is read
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ZoneFact:
    """One published zone, in the words ENAIRE used.

    `applies` is `applies_at_height`: `False` means checked and ruled out at the
    planned height; `None` means undecidable (an AMSL floor with no terrain
    figure) and COUNTS — undecidable is shown as «check», never as «clear».
    """

    name: str | None
    kind: str | None
    applies: bool | None = True


#: ENAIRE's ED-318 type for a zone where UAS flight is not allowed. Matched
#: exactly and case-insensitively on `extendedProperties`, the field `geo.py`
#: serves as `kind`: the other published types (`REQ_AUTHORIZATION`,
#: `REQ_NOTIFICATION`, `INFORMATION`, …) are conditions to review, and an
#: unrecognised one is too — the safe side is «review», never «clear».
PROHIBITED_KIND = "PROHIBITED"


@dataclass(frozen=True)
class AirspaceFacts:
    #: `False` when the shoot's location has no coordinates to ask about.
    located: bool
    #: ENAIRE's point lookup answered (`AirspaceLookup.available`).
    available: bool
    zones: tuple[ZoneFact, ...] = ()
    #: `None` when the location has no areas drawn (the point is all there is);
    #: `False` when it has areas and they could not be crossed.
    areas_available: bool | None = None
    area_zones: tuple[ZoneFact, ...] = ()
    checked_at: datetime | None = None
    published: str | None = None


@dataclass(frozen=True)
class ProtectedFacts:
    located: bool
    available: bool
    names: tuple[str, ...] = ()
    checked_at: datetime | None = None
    published: str | None = None


@dataclass(frozen=True)
class InfrastructureFacts:
    """What ENAIRE's infrastructure layer answered around the point (#286).

    The zones ENAIRE draws ALREADY carry the article's 25 m / 10 m, so a zone that
    contains the point is the one the operation is inside; one within the radius
    and not containing it is one a flight around the point can walk into.
    """

    located: bool
    available: bool
    #: Name (or holder) of every published zone that contains the point.
    containing: tuple[str, ...] = ()
    #: How many published zones are within the radius without containing it.
    nearby: int = 0
    #: Metres to the nearest of those, whole.
    nearest_m: int | None = None
    checked_at: datetime | None = None
    #: The newest of ENAIRE's own edit dates among what came back.
    published: str | None = None


@dataclass(frozen=True)
class A3Facts:
    """What the Catastro's buildings say about A3's 150 m, READ FROM THE CACHE (#286).

    The shoot's page must not wait 5-20 s for the Catastro, so this layer never
    asks: it reads what `/studio/rodajes/<id>/edificios` already asked and
    `aerset_api.cadastre` kept. Nothing kept is `consulted=False`, said out loud
    as «sin consultar» with the way to the page that asks.
    """

    located: bool
    #: `True` when some aircraft of the shoot may fly A3 here (weight, CONFIRMED
    #: marking and annotated environment); `False` when none can; `None` when
    #: there is no aircraft with a weight to tell.
    reaches: bool | None
    consulted: bool = False
    #: The Catastro covers the point (not a foral cadastre).
    covered: bool = True
    #: PostGIS measured the footprints.
    measured: bool = True
    #: `buildings.A3Evidence.settled`.
    settled: bool = False
    #: `buildings.AreaUse` values of the COUNTED buildings found within 150 m.
    counted_uses: tuple[str, ...] = ()
    #: Metres to the nearest counted building, whole.
    nearest_m: int | None = None
    #: Buildings within the searched radius whose use the Catastro does not publish.
    unpublished: int = 0
    checked_at: datetime | None = None


@dataclass(frozen=True)
class NotamFacts:
    located: bool
    #: The NOTAM list comes in the same ENAIRE answer as the zones.
    available: bool
    applying: int = 0
    total: int = 0
    checked_at: datetime | None = None


@dataclass(frozen=True)
class WeatherFacts:
    located: bool
    available: bool
    rate_limited: bool = False
    #: The forecast reached the shoot's date and the window was judged.
    window_judged: bool = False
    #: `Factor` keys of every concern the window raised (`WIND`, `GUSTS`, …).
    concern_factors: tuple[str, ...] = ()
    after_sunset: bool = False
    sunset: str | None = None
    #: `Factor` keys the forecast did not carry for the window, so the window
    #: could not be judged on them (issue #287, `WindowAssessment.unjudged`).
    #: Never read as calm: with nothing else raised the layer is `UNKNOWN`.
    unjudged_factors: tuple[str, ...] = ()
    #: How many days ahead the provider publishes, for the «not yet» sentence.
    horizon_days: int | None = None
    checked_at: datetime | None = None


@dataclass(frozen=True)
class KpFacts:
    available: bool
    kp: float | None = None
    #: NOAA's own G rung, or `None` below where that scale starts.
    scale: str | None = None
    observed_at: str | None = None
    checked_at: datetime | None = None


class GnssOutcome(StrEnum):
    """Whether the satellites could be worked out for the shoot's hours at all."""

    COMPUTED = "computed"
    #: No element set stored for some constellation (the worker has not run yet).
    NO_ELEMENTS = "no_elements"
    #: The newest download is older than `gnss.STALE_AFTER_HOURS`.
    STALE = "stale"
    #: The date is further than `gnss.HORIZON_DAYS` from the orbits' epochs.
    BEYOND_HORIZON = "beyond_horizon"
    #: The point cannot be placed in a civil time, so its hours are unknown.
    NO_ZONE = "no_zone"


@dataclass(frozen=True)
class GnssFacts:
    """What `GET /v1/geo/gnss` worked out for the shoot's hours, reduced to what is read.

    `worst_pdop` is the worst PDOP over the hours that HAD a fix and `worst_time`
    when; `no_fix_time` is the first hour with fewer than four satellites (or a
    degenerate geometry), which is worse than any PDOP. `terrain_applied` says
    whether the relief hid its part of the sky or the answer is open-sky
    geometry — the sentence says which, never silently.
    """

    located: bool
    outcome: GnssOutcome = GnssOutcome.COMPUTED
    worst_pdop: float | None = None
    worst_time: str | None = None
    no_fix_time: str | None = None
    fewest: int | None = None
    terrain_applied: bool = False
    #: The PDOP above which the layer says «conditions». Ours; see `gnss.py`.
    threshold: float = PDOP_CONDITIONS_ABOVE
    horizon_days: int | None = None
    checked_at: datetime | None = None
    #: The median epoch of the orbits, ISO date — the source's own date.
    published: str | None = None


class ProcedureStatus(StrEnum):
    """Where the pilot's record says a procedure is. `MISSING` = the engine asks
    for it today and there is no tracking row that says anything about it."""

    MISSING = "MISSING"
    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REFUSED = "REFUSED"


@dataclass(frozen=True)
class Procedure:
    code: str
    title: str
    status: ProcedureStatus
    deadline: date | None = None
    #: The catalogue marks the rule as an impediment, not a procedure.
    blocking: bool = False


@dataclass(frozen=True)
class PaperworkFacts:
    procedures: tuple[Procedure, ...] = ()
    has_aircraft: bool = True
    #: Aircraft facts the engine read that we did not verify (`unverified_facts`).
    unverified: tuple[str, ...] = ()
    checked_at: datetime | None = None
    #: The newest `reviewed_at` of the rules that fired, ISO.
    published: str | None = None


# ---------------------------------------------------------------------------
# The nine judgements
# ---------------------------------------------------------------------------

_NOT_FILED = (ProcedureStatus.MISSING, ProcedureStatus.PENDING)


def judge_paperwork(facts: PaperworkFacts, *, today: date) -> LayerVerdict:
    """The catalogue's procedures against the pilot's own record of them.

    The order of the checks IS the severity: an impediment or a refusal first,
    then what is not filed (late before on time), then what is filed and not
    answered, then the two caveats that make the computation itself uncertain.
    """

    def verdict(state: ViabilityState, reason: ViabilityReason, **facts_) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.PAPERWORK,
            state=state,
            reason=reason,
            available=True,
            checked_at=facts.checked_at,
            published=facts.published,
            **facts_,
        )

    procedures = facts.procedures
    blocking = [p for p in procedures if p.blocking]
    if blocking:
        return verdict(
            ViabilityState.BLOCKED_BY_SOURCES,
            ViabilityReason.PAPERWORK_IMPEDIMENT,
            names=tuple(p.title for p in blocking),
        )
    refused = [p for p in procedures if p.status is ProcedureStatus.REFUSED]
    if refused:
        return verdict(
            ViabilityState.BLOCKED_BY_SOURCES,
            ViabilityReason.PAPERWORK_REFUSED,
            names=tuple(p.title for p in refused),
        )

    not_filed = [p for p in procedures if p.status in _NOT_FILED]
    late = [p for p in not_filed if p.deadline is not None and p.deadline < today]
    if late:
        return verdict(
            ViabilityState.PAPERWORK_PENDING,
            ViabilityReason.PAPERWORK_LATE,
            names=tuple(p.title for p in late),
            count=len(not_filed),
        )
    if not_filed:
        dated = sorted(p.deadline for p in not_filed if p.deadline is not None)
        return verdict(
            ViabilityState.PAPERWORK_PENDING,
            (
                ViabilityReason.PAPERWORK_PENDING
                if dated
                else ViabilityReason.PAPERWORK_PENDING_UNDATED
            ),
            names=tuple(p.title for p in not_filed),
            count=len(not_filed),
            on=dated[0] if dated else None,
        )
    awaiting = [p for p in procedures if p.status is ProcedureStatus.SUBMITTED]
    if awaiting:
        return verdict(
            ViabilityState.PAPERWORK_PENDING,
            ViabilityReason.PAPERWORK_AWAITING,
            names=tuple(p.title for p in awaiting),
        )

    if not facts.has_aircraft:
        return verdict(ViabilityState.CONDITIONS, ViabilityReason.PAPERWORK_NO_AIRCRAFT)
    if facts.unverified:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.PAPERWORK_UNVERIFIED,
            names=facts.unverified,
        )
    if procedures:
        return verdict(
            ViabilityState.NOTHING_FLAGGED,
            ViabilityReason.PAPERWORK_ON_RECORD,
            count=len(procedures),
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.PAPERWORK_NONE)


def _applying(zones: tuple[ZoneFact, ...]) -> list[ZoneFact]:
    return [z for z in zones if z.applies is not False]


def _zone_names(zones: list[ZoneFact]) -> tuple[str, ...]:
    """Distinct published names, in the order ENAIRE returned them."""
    seen: list[str] = []
    for zone in zones:
        name = (zone.name or "").strip()
        if name and name not in seen:
            seen.append(name)
    return tuple(seen)


def judge_airspace(facts: AirspaceFacts) -> LayerVerdict:
    """ENAIRE's UAS zones — CTR, ATZ and aerodrome zones included — at the planned height.

    The zones at the POINT and the zones over the location's drawn AREAS are read
    together: the page of the shoot lists both, and a layer that said «nothing»
    about the point three centimetres above a list of zones crossing the areas
    would be the completeness claim #223 removed.
    """

    def verdict(state: ViabilityState, reason: ViabilityReason, **facts_) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.AIRSPACE,
            state=state,
            reason=reason,
            available=state is not ViabilityState.UNKNOWN,
            checked_at=facts.checked_at,
            published=facts.published,
            **facts_,
        )

    if not facts.located:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.AIRSPACE_NO_POINT)
    if not facts.available:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.AIRSPACE_UNAVAILABLE)

    reaching = _applying(facts.zones) + list(facts.area_zones)
    prohibited = [z for z in reaching if (z.kind or "").strip().upper() == PROHIBITED_KIND]
    if prohibited:
        return verdict(
            ViabilityState.BLOCKED_BY_SOURCES,
            ViabilityReason.AIRSPACE_PROHIBITED,
            names=_zone_names(prohibited),
        )
    # An area crossing that failed outranks the zones that DID answer only when
    # nothing worse is known: it means some part of the operation was not looked
    # at, and «conditions» would read as if all of it had been.
    if facts.areas_available is False:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.AIRSPACE_AREAS_UNAVAILABLE)
    if reaching:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.AIRSPACE_ZONES,
            names=_zone_names(reaching),
            count=len(reaching),
        )
    if facts.zones:
        # Published over the point, every one of them ruled out at the height.
        return verdict(
            ViabilityState.NOTHING_FLAGGED,
            ViabilityReason.AIRSPACE_ABOVE_HEIGHT,
            count=len(facts.zones),
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.AIRSPACE_NONE)


def judge_protected(facts: ProtectedFacts) -> LayerVerdict:
    """MITECO's protected spaces over the point and the areas. Asking the manager is
    a procedure somebody else decides, so the layer never goes past `CONDITIONS`."""

    def verdict(state: ViabilityState, reason: ViabilityReason, **facts_) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.PROTECTED_AREAS,
            state=state,
            reason=reason,
            available=state is not ViabilityState.UNKNOWN,
            checked_at=facts.checked_at,
            published=facts.published,
            **facts_,
        )

    if not facts.located:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.PROTECTED_NO_POINT)
    if not facts.available:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.PROTECTED_UNAVAILABLE)
    if facts.names:
        return verdict(
            ViabilityState.CONDITIONS, ViabilityReason.PROTECTED_INSIDE, names=facts.names
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.PROTECTED_NONE)


def judge_infrastructure(facts: InfrastructureFacts) -> LayerVerdict:
    """The infrastructure zones ENAIRE publishes (RD 517/2024 arts. 38-39) around the point.

    **Never past `CONDITIONS`**: inside one of these zones article 39.3 asks for
    the holder's prior and express permission, a procedure somebody else decides
    — the argument `judge_protected` writes. **And an empty answer is
    `NOTHING_FLAGGED` with a sentence that names the gap**: ENAIRE is the entity
    the norm designates to publish the zones (art. 36.6), so «ENAIRE publishes
    none here» is the complete answer of that source; what the sentence adds is
    that roads, lines, hospitals and every infrastructure of article 38 are not
    in any source of ours.
    """

    def verdict(state: ViabilityState, reason: ViabilityReason, **facts_) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.INFRASTRUCTURE,
            state=state,
            reason=reason,
            available=state is not ViabilityState.UNKNOWN,
            checked_at=facts.checked_at,
            published=facts.published,
            **facts_,
        )

    if not facts.located:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.INFRASTRUCTURE_NO_POINT)
    if not facts.available:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.INFRASTRUCTURE_UNAVAILABLE)
    if facts.containing:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.INFRASTRUCTURE_INSIDE,
            names=tuple(dict.fromkeys(facts.containing)),
        )
    if facts.nearby:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.INFRASTRUCTURE_NEARBY,
            count=facts.nearby,
            figure=str(facts.nearest_m) if facts.nearest_m is not None else None,
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.INFRASTRUCTURE_NONE_PUBLISHED)


def judge_a3(facts: A3Facts) -> LayerVerdict:
    """A3's 150 m from residential, commercial, industrial or recreational areas.

    **At most `CONDITIONS`**: the Catastro's use codes ESTIMATE the norm's four
    kinds of area (`buildings.py`, section 5), and an estimate is never an
    impediment. **An open question is `UNKNOWN`**: not consulted yet, a foral
    cadastre, a measurement that failed, or a wider search that came back at the
    service's cap without a counted building.
    """

    def verdict(
        state: ViabilityState, reason: ViabilityReason, *, available: bool | None = None, **facts_
    ) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.A3_AREAS,
            state=state,
            reason=reason,
            available=(state is not ViabilityState.UNKNOWN) if available is None else available,
            checked_at=facts.checked_at,
            **facts_,
        )

    if facts.reaches is False:
        # Not this shoot's regime, whatever is built around the point.
        return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.A3_NOT_A3)
    if not facts.located:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.A3_NO_POINT)
    if facts.reaches is None:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.A3_NO_AIRCRAFT, available=True)
    if not facts.consulted:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.A3_NOT_CONSULTED)
    if not facts.covered:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.A3_NO_COVERAGE, available=True)
    if not facts.measured:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.A3_UNAVAILABLE)
    if facts.counted_uses:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.A3_AREAS,
            names=tuple(dict.fromkeys(facts.counted_uses)),
            figure=str(facts.nearest_m) if facts.nearest_m is not None else None,
        )
    if not facts.settled:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.A3_INCOMPLETE, available=True)
    if facts.unpublished:
        return verdict(
            ViabilityState.CONDITIONS, ViabilityReason.A3_UNPUBLISHED_USE, count=facts.unpublished
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.A3_NONE)


def judge_notam(facts: NotamFacts) -> LayerVerdict:
    """The NOTAM `notam.py` could not set aside for the shoot's window and height."""

    def verdict(state: ViabilityState, reason: ViabilityReason, **facts_) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.NOTAM,
            state=state,
            reason=reason,
            available=state is not ViabilityState.UNKNOWN,
            checked_at=facts.checked_at,
            **facts_,
        )

    if not facts.located:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.NOTAM_NO_POINT)
    if not facts.available:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.NOTAM_UNAVAILABLE)
    if facts.applying:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.NOTAM_APPLYING,
            count=facts.applying,
            total=facts.total,
        )
    if facts.total:
        return verdict(
            ViabilityState.NOTHING_FLAGGED, ViabilityReason.NOTAM_SET_ASIDE, total=facts.total
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.NOTAM_NONE)


def judge_weather(facts: WeatherFacts, *, shoot_date: date, today: date) -> LayerVerdict:
    """The forecast over the shoot's own hours, as `flight_conditions.assess` judged it."""

    def verdict(
        state: ViabilityState, reason: ViabilityReason, *, available: bool | None = None, **facts_
    ) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.WEATHER,
            state=state,
            reason=reason,
            available=(state is not ViabilityState.UNKNOWN) if available is None else available,
            checked_at=facts.checked_at,
            **facts_,
        )

    if not facts.located:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.WEATHER_NO_POINT)
    if shoot_date < today:
        # A past date has no forecast to consult. The provider answered nothing
        # wrong, so the layer is available; what it cannot do is speak for the day.
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.WEATHER_PAST, available=True)
    if facts.rate_limited:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.WEATHER_RATE_LIMITED)
    if not facts.available:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.WEATHER_UNAVAILABLE)
    if not facts.window_judged:
        return verdict(
            ViabilityState.UNKNOWN,
            ViabilityReason.WEATHER_NOT_PUBLISHED,
            available=True,
            count=facts.horizon_days,
        )
    if facts.concern_factors:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.WEATHER_CONCERNS,
            names=tuple(dict.fromkeys(facts.concern_factors)),
            figure=facts.sunset if facts.after_sunset else None,
        )
    if facts.after_sunset:
        return verdict(
            ViabilityState.CONDITIONS, ViabilityReason.WEATHER_AFTER_SUNSET, figure=facts.sunset
        )
    if facts.unjudged_factors:
        # A column the forecast did not carry is not a calm column (#287). With
        # nothing raised on the rest, the honest state is «not known», and the
        # sentence names what is missing.
        return verdict(
            ViabilityState.UNKNOWN,
            ViabilityReason.WEATHER_PARTIAL,
            available=True,
            names=tuple(dict.fromkeys(facts.unjudged_factors)),
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.WEATHER_NONE)


def judge_kp(facts: KpFacts, *, shoot_date: date, today: date) -> LayerVerdict:
    """NOAA's planetary Kp, and only NOAA's own storm scale over it.

    There is no threshold of ours (see `geomagnetic.py`), so the only thing that
    moves the state is NOAA publishing a G rung — and only on the day of the
    shoot, because the reading is of NOW and not a forecast for any date.
    """

    def verdict(
        state: ViabilityState, reason: ViabilityReason, *, available: bool | None = None, **facts_
    ) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.GEOMAGNETIC,
            state=state,
            reason=reason,
            available=(state is not ViabilityState.UNKNOWN) if available is None else available,
            checked_at=facts.checked_at,
            published=facts.observed_at,
            **facts_,
        )

    if not facts.available or facts.kp is None:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.KP_UNAVAILABLE, available=False)
    if shoot_date != today:
        return verdict(
            ViabilityState.UNKNOWN, ViabilityReason.KP_NOT_THE_DAY, available=True, value=facts.kp
        )
    if facts.scale:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.KP_STORM,
            figure=facts.scale,
            value=facts.kp,
        )
    return verdict(ViabilityState.NOTHING_FLAGGED, ViabilityReason.KP_NO_STORM, value=facts.kp)


def judge_gnss(facts: GnssFacts, *, shoot_date: date, today: date) -> LayerVerdict:
    """The navigation satellites over the shoot's hours, and OUR PDOP threshold over them.

    Never past `CONDITIONS`: nothing in our sources forbids flying with a poor
    satellite geometry, and the threshold is a round number of ours, not a norm
    (#223). Missing or old orbits are `UNKNOWN`, never an open sky.
    """

    def verdict(
        state: ViabilityState, reason: ViabilityReason, *, available: bool | None = None, **facts_
    ) -> LayerVerdict:
        return LayerVerdict(
            layer=Layer.GNSS,
            state=state,
            reason=reason,
            available=(state is not ViabilityState.UNKNOWN) if available is None else available,
            checked_at=facts.checked_at,
            published=facts.published,
            **facts_,
        )

    if not facts.located:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.GNSS_NO_POINT)
    if shoot_date < today:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.GNSS_PAST, available=True)
    if facts.outcome is GnssOutcome.NO_ELEMENTS:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.GNSS_NO_ELEMENTS)
    if facts.outcome is GnssOutcome.STALE:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.GNSS_STALE)
    if facts.outcome is GnssOutcome.NO_ZONE:
        return verdict(ViabilityState.UNKNOWN, ViabilityReason.GNSS_NO_ZONE)
    if facts.outcome is GnssOutcome.BEYOND_HORIZON:
        return verdict(
            ViabilityState.UNKNOWN,
            ViabilityReason.GNSS_NOT_YET,
            available=True,
            count=facts.horizon_days,
        )
    if facts.no_fix_time is not None:
        return verdict(
            ViabilityState.CONDITIONS, ViabilityReason.GNSS_NO_FIX, figure=facts.no_fix_time
        )
    if facts.worst_pdop is not None and facts.worst_pdop > facts.threshold:
        return verdict(
            ViabilityState.CONDITIONS,
            ViabilityReason.GNSS_HIGH_PDOP,
            figure=facts.worst_time,
            value=facts.worst_pdop,
        )
    return verdict(
        ViabilityState.NOTHING_FLAGGED,
        ViabilityReason.GNSS_NONE if facts.terrain_applied else ViabilityReason.GNSS_NONE_OPEN_SKY,
        value=facts.worst_pdop,
        count=facts.fewest,
    )


def assess_viability(
    *,
    paperwork: PaperworkFacts,
    airspace: AirspaceFacts,
    infrastructure: InfrastructureFacts,
    protected: ProtectedFacts,
    a3: A3Facts,
    notam: NotamFacts,
    weather: WeatherFacts,
    kp: KpFacts,
    gnss: GnssFacts,
    shoot_date: date,
    today: date,
) -> Viability:
    """The nine judgements and their composition, in one call.

    `today` is a PARAMETER and never read from a clock: the route passes the date
    in Madrid, where the shoot and its pilot are, and a test passes any date it
    needs. Same discipline as the permit engine.
    """
    return compose(
        [
            judge_paperwork(paperwork, today=today),
            judge_airspace(airspace),
            judge_infrastructure(infrastructure),
            judge_protected(protected),
            judge_a3(a3),
            judge_notam(notam),
            judge_weather(weather, shoot_date=shoot_date, today=today),
            judge_kp(kp, shoot_date=shoot_date, today=today),
            judge_gnss(gnss, shoot_date=shoot_date, today=today),
        ]
    )
