# SPDX-License-Identifier: AGPL-3.0-or-later
"""Occurrence reports: the one surface where a colleague sees LESS than the studio.

Issue **#239**, phase F1, migration **0109**. The reasoning is in
`docs/decisiones/incidencias-376-dossier.md`; the vocabulary, the Annex VI list
and the two column sets are in
`packages/shared-domain/src/aerset_domain/occurrences.py`. What is here is the
wire and the projection.

## THIS FILE NEVER SAYS WHETHER SOMETHING HAD TO BE REPORTED

Not in a field, not in a sentence, not in a computed flag. The duty is switched on
by the RESULT of the occurrence — article 3(2) of Regulation (EU) 376/2014, and
the dossier's §1.2 corrects the issue's own premise about it — so any verdict of
ours would be a reading of somebody else's facts. `injuries_*` and
`other_aircraft_involved` are stored because they are the two switches that
article names; nothing here concludes from them, and
`packages/shared-domain/tests/test_no_promises.py` carries the shapes that may
never appear in this product's copy about them (#223).

## The projection is the WHOLE of this file, and it is not enforced by the database

Decision 1 of #239 (option A, ratified 2026-09-08): the **author** and the
**designated handler** of article 6(1) see the row entire; everybody else in the
studio sees it **de-identified**. That second half is why the RLS `SELECT` policy
of 0109 is the plain tenant one and not the author `OR` of `agent_sessions`:
article 16(2) does not only keep personal data away from the rest of the staff, it
also says «la información sin identificación se divulgará dentro de la
organización según proceda» — a policy that hid the row entire would break the
second sentence to honour the first.

**And PostgreSQL has no column-level RLS**, so what carries the de-identification
is `PUBLIC_COLUMNS` / `PRIVATE_COLUMNS`, written once in the domain, applied once
in `_project` below. The migration's header records the three exits that were
measured and why this one was taken. What makes it checkable rather than hopeful:

- `_project` is the ONLY place a row of this table becomes a response, and it
  takes the viewer as an argument, so «forgetting to de-identify» means not
  calling the function that builds the object at all;
- every statement here names its columns — there is no `SELECT *` and no
  `select(Occurrence)` on this path, and `test_occurrences.py` sweeps this file
  for both, because that is the shape in which the projection would be bypassed
  by accident;
- `test_occurrences.py` drives two studios and **three people inside one of them**
  — author, handler, and a third member — and asserts that the third receives
  neither `narrative_private`, nor `created_by`, nor `pilot_name`.

## The linked flight is a leak unless it is projected too

`flights.pilot_name` is readable by the whole studio. Publishing `flight_id` on a
de-identified report would put the pilot's name one click away on the screen next
door, which undoes everything above. Decision 2 of #239 is option (ii): the rest
of the team gets `flight_date` and `flight_place`, computed here, and never the
identifier they could follow. That is why `flight_id` lives in `PRIVATE_COLUMNS`
even though it is not personal data itself.

## Who can (issue #186 audit)

**Any member** writes a report and reads the de-identified list. That is the whole
point: a surface only the boss can reach is a surface nobody notifies on, which is
the failure mode the issue itself describes.

**Editing and deleting are the AUTHOR's and the HANDLER's**, and that half IS in
the database — 0109's `occurrences_write` and `occurrences_delete` are row
policies, so a third member's `PATCH` matches no row rather than being refused by
a check somebody could forget to write. An admin is not enough and neither is the
owner unless they are the handler: article 6(1) asks for the notifications to be
managed «de manera independiente», and `has_at_least(ADMIN)` would have folded
that into the studio's hierarchy in silence — the same call `routes/replay.py`
made when it refused to let an admin see the pilot's own trace.

**Naming the studio's handler is the OWNER's**, and it is the one act here with a
role gate. It decides who reads every report the studio will ever write, so it
cannot be an ordinary member's; and it is not the handler's own either, because a
handler who can name their successor can also name themselves.

**No plan gate anywhere.** This is safety data about somebody's own operation, on
the surface where a paywall would mean «no lo notifiques». `entitlements.py`'s
header already draws that line for the flight log.

## No `SECURITY DEFINER` reaches `occurrences`, and one deliberately does not

Article 15(2) confines occurrence data to safety purposes, so the table has no
platform path at all and the back office sees zero rows without an error (0109's
header says so, loudly, so that nobody «fixes» it). The one definer this file
calls — `app_notify_occurrence_handler()` — does not name the table in any line:
it is handed a title, a body, a link and a dedupe key already composed, and all it
knows is WHO to send them to.
"""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, File, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.occurrence_paper import OccurrencePaper, PaperAttachment, compose_report
from aerset_api.refusals import InvalidOccurrence
from aerset_domain.djilog import decode_replay
from aerset_domain.enums import MemberRole
from aerset_domain.errors import ForbiddenError, NotFoundError
from aerset_domain.geotrack import decode_polyline
from aerset_domain.language import resolve
from aerset_domain.messages import occurrence_messages, refusal
from aerset_domain.occurrences import (
    ANNEX_VI,
    ANNEX_VI_BY_CODE,
    ANNEX_VI_FULL_COUNT,
    ANNEX_VI_REMARK_2,
    ANNEX_VI_REVIEWED_AT,
    ANNEX_VI_SOURCE_URL,
    ANNEX_VI_VINTAGE,
    ATTACHMENT_MAX_BYTES,
    ATTACHMENT_TYPES,
    CSV_COLUMNS,
    PRUNED_COUNT,
    PRUNED_SUBSECTION,
    PRUNED_SUBSECTION_LABEL,
    SECTION_LABEL,
    SUBSECTION_LABEL,
    SUGGESTED_CODE_BY_EVENT,
    TRANSITIONS,
    AircraftDamage,
    FlightArea,
    FlightPhase,
    OccurrenceAct,
    OccurrenceClass,
    OccurrenceSection,
    OccurrenceStatus,
    OperationCategory,
    ProbableCause,
    ReportedToAuthority,
    VlosMode,
    acts_from,
    label_in,
    phase_from_flight_mode,
    phases_for,
    vocabularies_in,
)
from aerset_domain.persistence.storage import KIND_DOCUMENTS, build_key, get_storage

log = structlog.get_logger()

router = APIRouter(tags=["occurrences"])


# ---------------------------------------------------------------------------
# What travels
# ---------------------------------------------------------------------------


class OccurrenceIn(BaseModel):
    """What a person writes. **`created_by` is NOT here and cannot be.**

    It comes out of the session context and the `WITH CHECK` of 0109 enforces it
    (`created_by = app_current_user()`), the shape `agent_sessions_alta` and
    `spots_alta` already have: a report cannot be born in somebody else's name.
    """

    occurred_at: datetime
    place: str = Field(max_length=200)
    title: str = Field(max_length=200)
    section: OccurrenceSection
    #: The exact Annex VI heading. Optional because 74 values are not a dropdown —
    #: the section is what is demanded and this is what a searcher fills in.
    occurrence_code: str | None = Field(default=None, max_length=12)
    occurrence_class: OccurrenceClass = OccurrenceClass.NOT_DETERMINED
    flight_phase: FlightPhase | None = None
    narrative_private: str
    #: What the rest of the studio reads. Left empty they read no narrative at
    #: all, which is the correct outcome and not a gap: nothing derives one of
    #: these from the other, because stripping names out of free text
    #: automatically is the promise this repository does not make.
    narrative_public: str | None = None
    follow_up: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    probable_cause: ProbableCause | None = None
    flight_area: FlightArea | None = None
    vlos: VlosMode | None = None
    operation_category: OperationCategory | None = None
    weather_relevant: bool | None = None
    weather_notes: str | None = Field(default=None, max_length=200)
    airspace_class: str | None = Field(default=None, max_length=4)
    uspace_sector: str | None = Field(default=None, max_length=80)
    injuries_fatal: int = Field(default=0, ge=0)
    injuries_serious: int = Field(default=0, ge=0)
    injuries_minor: int = Field(default=0, ge=0)
    other_aircraft_involved: bool = False
    aircraft_damage: AircraftDamage | None = None
    status: OccurrenceStatus = OccurrenceStatus.DRAFT
    reported_to_authority: ReportedToAuthority = ReportedToAuthority.NOT_REPORTED
    reported_at: datetime | None = None
    flight_id: uuid.UUID | None = None
    equipment_id: uuid.UUID | None = None


#: The patchable columns that are NOT NULL in 0109: a `null` for one of them
#: means «leave it» (see `update_occurrence`). `test_occurrence_patch_nulls.py`
#: crosses this set with the table.
REQUIRED_ON_A_REPORT = frozenset(
    {
        "occurred_at",
        "place",
        "title",
        "section",
        "occurrence_class",
        "narrative_private",
        "status",
        "reported_to_authority",
        "other_aircraft_involved",
        "injuries_fatal",
        "injuries_serious",
        "injuries_minor",
    }
)


class OccurrencePatch(BaseModel):
    """Every field optional. Absent means «leave it», never «blank it».

    `flight_id` and `equipment_id` are deliberately NOT here: unlinking a report
    from its flight is how a report stops being findable, and re-linking it to a
    different one rewrites what it is about. Both are decided when the report is
    written, exactly like `FlightLogRef` on a flight.
    """

    occurred_at: datetime | None = None
    place: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    section: OccurrenceSection | None = None
    occurrence_code: str | None = Field(default=None, max_length=12)
    occurrence_class: OccurrenceClass | None = None
    flight_phase: FlightPhase | None = None
    narrative_private: str | None = None
    narrative_public: str | None = None
    follow_up: str | None = None
    probable_cause: ProbableCause | None = None
    flight_area: FlightArea | None = None
    vlos: VlosMode | None = None
    operation_category: OperationCategory | None = None
    weather_relevant: bool | None = None
    weather_notes: str | None = Field(default=None, max_length=200)
    airspace_class: str | None = Field(default=None, max_length=4)
    uspace_sector: str | None = Field(default=None, max_length=80)
    injuries_fatal: int | None = Field(default=None, ge=0)
    injuries_serious: int | None = Field(default=None, ge=0)
    injuries_minor: int | None = Field(default=None, ge=0)
    other_aircraft_involved: bool | None = None
    aircraft_damage: AircraftDamage | None = None
    status: OccurrenceStatus | None = None
    reported_to_authority: ReportedToAuthority | None = None
    reported_at: datetime | None = None


class HandlerIn(BaseModel):
    """`None` gives the report back to whoever the studio's handler is."""

    handler_user_id: str | None = None


class OccurrenceTransitionOut(BaseModel):
    """One act on one report: who, when, and between which two states.

    **Who and when, and no narrative.** There is no free-text column here and
    there must not be one: the sentence a handler writes when they close a report
    is the conclusion, it lives in `follow_up`, and `follow_up` is in
    `PRIVATE_COLUMNS` for a reason that a second copy inside a timeline would
    undo. A history that repeats what the report already says is a second place
    for the same words to be edited apart.

    `actor_name` is a courtesy for painting and `actor` is the fact: an account
    deleted since leaves the id NULL (the FK is `ON DELETE SET NULL`) and the
    timeline still says the act happened, which is the point of a history.
    """

    id: uuid.UUID
    act: str
    from_status: str
    to_status: str
    actor: str | None = None
    actor_name: str | None = None
    at: datetime


class OccurrenceOut(BaseModel):
    """ONE shape for two audiences, and `identified` says which one you got.

    Two response models would have been the obvious alternative and they are the
    wrong shape twice: FastAPI picks a `response_model` per ROUTE and not per row,
    so a list holding some reports a person authored and some they did not could
    not be served at all; and a client would have had to branch on which schema
    arrived rather than on one boolean.

    **`identified: False` leaks nothing.** That reports have a private half is
    public knowledge — it is the whole design and it is on the screen — and
    knowing you are not seeing it is what lets the screen say so instead of
    painting empty fields that read as «nadie escribió nada».
    """

    id: uuid.UUID
    identified: bool

    # --- the de-identified half: everybody in the studio ---------------------
    occurred_at: datetime
    place: str
    section: str
    #: The annex's own heading for that section. Served for the same reason
    #: `occurrence_code_text` is: a screen that shipped its own copy of eight
    #: normative headings is a second transcription to keep in step.
    section_label: str
    occurrence_code: str | None
    #: The official sentence of that heading, out of the transcribed annex. It is
    #: served rather than left to the client because a screen that shipped its own
    #: copy of 74 normative sentences is a second transcription to keep in step —
    #: the `/modelos` lesson, and the reason `test_wire_field_names.py` exists.
    occurrence_code_text: str | None
    occurrence_class: str
    flight_phase: str | None
    flight_area: str | None
    probable_cause: str | None
    aircraft_damage: str | None
    weather_relevant: bool | None
    vlos: str | None
    operation_category: str | None
    status: str
    narrative_public: str | None
    #: The linked flight WITHOUT its ficha (decision (ii)). Date and place travel
    #: to the whole studio; `pilot_name`, the aircraft and the id itself do not.
    flight_date: date | None
    flight_place: str | None
    created_at: datetime
    updated_at: datetime
    #: **What THIS reader may do to it right now**, out of `TRANSITIONS`. It is
    #: computed here rather than read off the status by the screen, and that is
    #: the `/modelos` rule applied to a state machine: a second reading of the
    #: table in TypeScript is a button that 422s, and a button that 422s on this
    #: surface is somebody being told «no» about their own report.
    #:
    #: Empty for a colleague who is neither the author nor the handler, and empty
    #: for a closed report. That is not a permission answer dressed as a list —
    #: the acts are refused by the route too — it is what lets the screen paint
    #: nothing instead of painting three buttons that all refuse.
    available_acts: list[str] = []
    #: Who moved this report and when (migration 0117). **Only the DETAIL route
    #: fills it**: the list would need one query per row for a timeline no list
    #: paints. Empty is also what a colleague reads, because the policy of
    #: `occurrence_transitions` is the projection of `occurrence_attachments`
    #: (0116) — see that migration's header for why the frontier of the report is
    #: the frontier of everything that hangs off it.
    transitions: list[OccurrenceTransitionOut] = []

    # --- the identifying half: `None` for everybody else ---------------------
    title: str | None = None
    created_by: str | None = None
    handler_user_id: str | None = None
    narrative_private: str | None = None
    follow_up: str | None = None
    flight_id: uuid.UUID | None = None
    equipment_id: uuid.UUID | None = None
    pilot_name: str | None = None
    lat: float | None = None
    lon: float | None = None
    weather_notes: str | None = None
    airspace_class: str | None = None
    uspace_sector: str | None = None
    injuries_fatal: int | None = None
    injuries_serious: int | None = None
    injuries_minor: int | None = None
    other_aircraft_involved: bool | None = None
    reported_to_authority: str | None = None
    reported_at: datetime | None = None


class AnnexEntryOut(BaseModel):
    code: str
    section: str
    subsection: str | None
    subsection_label: str | None
    text: str
    #: The phases this heading suggests. Plural because §1.2 and §1.3 are headed
    #: «Despegue y aterrizaje», one heading over two phases.
    phases: list[str]


class AnnexOut(BaseModel):
    """The list, WITH its provenance. The two never travel apart.

    A screen that painted 74 official sentences without saying which regulation
    they are from, when it was read, and that four were removed, would be this
    product presenting a pruned official list as the official list. Same rule
    migration 0064 and `volmet.py` already carry.
    """

    source_url: str
    vintage: str
    reviewed_at: str
    #: Observation 2 of the annex, verbatim. **It is the sentence that says this
    #: list does not reach our customers**, and it travels so the screen can say
    #: so rather than implying the opposite by showing the list at all.
    remark_2: str
    count: int
    full_count: int
    pruned_subsection: str
    pruned_subsection_label: str
    pruned_count: int
    entries: list[AnnexEntryOut]


class DraftOut(BaseModel):
    """A PRE-FILLED FORM and never a row. Nothing here is stored by this call.

    Every field is a suggestion a person then corrects, which is why
    `suggested_code` is separate from anything mandatory and why it is usually
    `None`: see `SUGGESTED_CODE_BY_EVENT`, which has one entry and says what was
    left out of it and why.
    """

    occurred_at: datetime
    place: str | None
    lat: float | None
    lon: float | None
    flight_phase: str
    flight_id: uuid.UUID
    #: The Annex VI heading this event suggests, or `None`. **Suggested, never
    #: fixed**: the record says a link was lost, not that it was §2.1.4 — a person
    #: decides that, and a code written for them is a normative label they did not
    #: choose and may not re-read.
    suggested_code: str | None
    suggested_code_text: str | None
    #: What the black box said at that instant, so the person can see what they are
    #: writing a report about.
    event_kind: str
    event_code: str
    #: The flight mode the aircraft was in, which is where `flight_phase` came
    #: from. Served so the suggestion can be argued with.
    flight_mode: str | None


# ---------------------------------------------------------------------------
# The projection
# ---------------------------------------------------------------------------

#: The columns of `occurrences` this file reads, named one by one. **There is no
#: `SELECT *` and no `select(Occurrence)` on this path**, and that is not style:
#: a `SELECT *` would hand `_project` a row whose private half is present whether
#: or not anybody thought about it, so the day a migration adds a column the
#: default would be «it travels». `test_occurrences.py` sweeps this file for both
#: shapes.
_COLUMNS = (
    "o.id",
    "o.created_by",
    "o.handler_user_id",
    "o.occurred_at",
    "o.place",
    "o.lat",
    "o.lon",
    "o.title",
    "o.section",
    "o.occurrence_code",
    "o.occurrence_class",
    "o.flight_phase",
    "o.probable_cause",
    "o.flight_area",
    "o.vlos",
    "o.operation_category",
    "o.weather_relevant",
    "o.weather_notes",
    "o.airspace_class",
    "o.uspace_sector",
    "o.narrative_private",
    "o.narrative_public",
    "o.follow_up",
    "o.injuries_fatal",
    "o.injuries_serious",
    "o.injuries_minor",
    "o.other_aircraft_involved",
    "o.aircraft_damage",
    "o.status",
    "o.reported_to_authority",
    "o.reported_at",
    "o.flight_id",
    "o.equipment_id",
    "o.created_at",
    "o.updated_at",
    # The linked flight, three columns and no more. `f.pilot_name` is read so the
    # AUTHOR and the HANDLER can be shown it; `_project` is what decides it does
    # not travel to anybody else. Reading it here and dropping it there —rather
    # than running two different queries— means there is ONE query to audit.
    "f.flown_on AS flight_date",
    "f.place AS flight_place",
    "f.pilot_name",
    # Who the studio's handler is TODAY, resolved by the database in the same
    # statement. `app_occurrence_handler()` is the one place that answers it, so
    # the route and the RLS policy of 0109 cannot disagree about who the handler
    # is — which is the failure `agent_sessions` avoided by writing `_SESION_
    # VISIBLE` once.
    "public.app_occurrence_handler() AS studio_handler",
)

_FROM = (
    f"SELECT {', '.join(_COLUMNS)} FROM occurrences o "
    "LEFT JOIN flights f ON f.id = o.flight_id AND f.tenant_id = o.tenant_id "
)


#: The timeline of one report (migration 0117). No `WHERE` on the reader: the
#: policy `occurrence_transitions_read` is what draws the line —the author, the
#: report's handler and the studio's— and a second, weaker copy of it here would
#: be the shape this repository has paid for before. `tenant_id` is still in the
#: `WHERE` beside the id, because the code filters and RLS is the backstop.
#:
#: The name is a `LEFT JOIN` on purpose: `actor` is `ON DELETE SET NULL`, so a
#: report handled by somebody who has since deleted their account still has its
#: acts, without a name on them.
_TIMELINE = """
SELECT t.id, t.act, t.from_status, t.to_status, t.actor, u.name AS actor_name, t.at
  FROM occurrence_transitions t
  LEFT JOIN "user" u ON u.id = t.actor
 WHERE t.occurrence_id = :id AND t.tenant_id = :t
 ORDER BY t.at, t.id
"""

#: One row per act, written in the SAME transaction as the `UPDATE` of
#: `occurrences.status`. A history written afterwards —or by a trigger nobody can
#: see from the route— is a history that disagrees with the row the first time a
#: transaction rolls back. `from_status` is read off the row the route already
#: loaded, so it is the state the act actually moved from and not a re-read.
_RECORD_TRANSITION = """
INSERT INTO occurrence_transitions
    (tenant_id, occurrence_id, act, from_status, to_status, actor)
VALUES (:t, :id, :act, :from_status, :to_status, :actor)
"""


async def _timeline(session, tenant_id: str, occurrence_id) -> list[OccurrenceTransitionOut]:
    rows = (
        await session.execute(text(_TIMELINE), {"id": occurrence_id, "t": tenant_id})
    ).mappings()
    return [OccurrenceTransitionOut(**row) for row in rows]


def _is_identified(row, user_id: str) -> bool:
    """Whether THIS person sees the identifying half of THIS report.

    The author, the handler this report was assigned to, and the studio's current
    handler. Three conditions in ONE function precisely so they are one `OR` in
    one place rather than three that can be relaxed one at a time — the rule
    `may_see_the_pilot_series` already carries in `routes/replay.py`, and the same
    `OR` that 0109's `occurrences_write` policy holds for writing.
    """
    return user_id in {
        v for v in (row["created_by"], row["handler_user_id"], row["studio_handler"]) if v
    }


def _is_the_handler(row, user_id: str) -> bool:
    """Is THIS person the one who manages this report?

    The report's own handler if it has been assigned one, and otherwise the
    studio's — which is what `PUT …/handler` freezes and `app_occurrence_handler()`
    answers. Written apart from `_is_identified` although it is a subset of it,
    because the two questions are different: that one asks who may READ the
    identifying half (the author included), and this one asks who may MOVE the
    report — which article 6(1) puts outside the author's hands on purpose.
    """
    return user_id in {v for v in (row["handler_user_id"], row["studio_handler"]) if v}


def _acts_for(row, user_id: str) -> tuple[OccurrenceAct, ...]:
    """The moves available to THIS person on THIS report. One place, one answer.

    `acts_from` says which moves the STATE allows and this narrows them to the
    person: the handler may do all of them, the author only `SUBMIT`. Anybody
    else gets an empty tuple, which is what lets the screen paint no buttons
    rather than three that refuse.

    **The route re-checks all of it.** This is what a screen paints; the refusal
    is `_transition_or_refuse`, and neither leans on the other — the same
    doubling `create_occurrence` writes down for `created_by`.
    """
    handler = _is_the_handler(row, user_id)
    author = row["created_by"] == user_id
    return tuple(
        act
        for act in acts_from(row["status"])
        if handler or (author and TRANSITIONS[act].author_may)
    )


def _project(row, *, user_id: str) -> OccurrenceOut:
    """One row → what this person may read of it. **The only exit of this table.**

    Built field by field rather than by `**row`: a spread would publish whatever
    the query happened to select, so the day somebody adds a column to the SELECT
    for a filter it would start travelling to the whole studio with nothing
    anywhere to say so. The private half is assembled in a second step, guarded by
    one boolean.
    """
    entry = ANNEX_VI_BY_CODE.get(row["occurrence_code"] or "")
    section = row["section"]
    out = OccurrenceOut(
        id=row["id"],
        identified=False,
        occurred_at=row["occurred_at"],
        place=row["place"],
        section=section,
        # `.get` over the enum's own value: a section stored by a newer build
        # paints as the value it was stored as rather than blowing up a list.
        section_label=SECTION_LABEL.get(OccurrenceSection(section), section)
        if section in {s.value for s in OccurrenceSection}
        else section,
        occurrence_code=row["occurrence_code"],
        occurrence_code_text=entry.text if entry else None,
        occurrence_class=row["occurrence_class"],
        flight_phase=row["flight_phase"],
        flight_area=row["flight_area"],
        probable_cause=row["probable_cause"],
        aircraft_damage=row["aircraft_damage"],
        weather_relevant=row["weather_relevant"],
        vlos=row["vlos"],
        operation_category=row["operation_category"],
        status=row["status"],
        narrative_public=row["narrative_public"],
        # Decision (ii): the flight's date and place, never its ficha and never
        # its id. See the module header.
        flight_date=row["flight_date"],
        flight_place=row["flight_place"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
    out.available_acts = [act.value for act in _acts_for(row, user_id)]
    if not _is_identified(row, user_id):
        return out
    out.identified = True
    out.title = row["title"]
    out.created_by = row["created_by"]
    out.handler_user_id = row["handler_user_id"]
    out.narrative_private = row["narrative_private"]
    out.follow_up = row["follow_up"]
    out.flight_id = row["flight_id"]
    out.equipment_id = row["equipment_id"]
    out.pilot_name = row["pilot_name"]
    out.lat = float(row["lat"]) if row["lat"] is not None else None
    out.lon = float(row["lon"]) if row["lon"] is not None else None
    out.weather_notes = row["weather_notes"]
    out.airspace_class = row["airspace_class"]
    out.uspace_sector = row["uspace_sector"]
    out.injuries_fatal = row["injuries_fatal"]
    out.injuries_serious = row["injuries_serious"]
    out.injuries_minor = row["injuries_minor"]
    out.other_aircraft_involved = row["other_aircraft_involved"]
    out.reported_to_authority = row["reported_to_authority"]
    out.reported_at = row["reported_at"]
    return out


def _check_code(code: str | None, locale) -> None:
    """An Annex VI heading that is not in the transcribed list is refused HERE.

    **And not by a `CHECK` in the database**, which is 0109's decision and the one
    worth knowing: a migration is a snapshot of a vocabulary on a date, and this
    vocabulary belongs to a regulation that gets amended — which is exactly what
    2026/1821 has just done to 2015/1018. A `CHECK` over 74 strings would one day
    reject, in production and only there, a heading somebody read in the current
    text. The route validates against the constant, and the constant moves with
    the norm.
    """
    if code and code not in ANNEX_VI_BY_CODE:
        raise InvalidOccurrence(
            refusal("occurrence.unknown_code", locale, code=code),
            code="occurrence.unknown_code",
        )


def _check_reported(reported: str | None, when: datetime | None, locale) -> None:
    """«Notificado» and its date travel together, or neither does.

    The `CHECK` of 0109 says the same thing and it is the one that decides; this
    exists so a person reads a sentence instead of a constraint name. One
    condition seen twice, which is the shape `client.duplicate_name` already has
    written down — not two conditions sharing a key.
    """
    if reported is None:
        return
    filed = reported not in ("NOT_REPORTED", "NOT_REQUIRED")
    if filed != (when is not None):
        raise InvalidOccurrence(
            refusal("occurrence.reported_without_date", locale),
            code="occurrence.reported_without_date",
        )


async def _member_or_refuse(session: DbSession, tenant_id: str, user_id: str | None, locale):
    """A handler has to be somebody of THIS studio.

    Checked against `member`, which is Better Auth's and carries no RLS, so the
    tenant goes in the `WHERE` explicitly — there is no policy behind this one to
    fall back on, which is the opposite of everything else in this file and worth
    saying at the query.
    """
    if user_id is None:
        return
    found = (
        await session.execute(
            text('SELECT 1 FROM "member" WHERE "organizationId" = :t AND "userId" = :u LIMIT 1'),
            {"t": tenant_id, "u": user_id},
        )
    ).scalar_one_or_none()
    if found is None:
        raise InvalidOccurrence(
            refusal("occurrence.handler_not_a_member", locale),
            code="occurrence.handler_not_a_member",
        )


def _refuse_unless_written(count: int, locale) -> None:
    """A write that matched no row was refused by 0109's policy. ONE raise site.

    Both writing routes end here rather than each composing the sentence, and that
    is not tidiness: `test_error_codes.py` forbids two raise sites under one key,
    and it is right — «this act is not yours» is ONE condition seen at two
    addresses, exactly like `client.duplicate_name`'s prior check and its unique
    index. Two keys would say a correction refused on `PATCH` is a different thing
    from the same correction refused on `PUT …/handler`.

    The row has already been re-read under the `SELECT` policy by the time this is
    called, so «does not exist» is a 404 that happened earlier and this can only be
    the other cause.
    """
    if count != 1:
        raise InvalidOccurrence(
            refusal("occurrence.not_yours", locale), code="occurrence.not_yours"
        )


async def _row_or_404(session: DbSession, tenant_id: str, occurrence_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(_FROM + "WHERE o.id = :id AND o.tenant_id = :t"),
                {"id": occurrence_id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Occurrence", occurrence_id)
    return row


# ---------------------------------------------------------------------------
# The vocabulary
# ---------------------------------------------------------------------------
#
# **This route is registered BEFORE `/occurrences/{occurrence_id}`**, and the
# order is not left to the file's shape: `/v1/occurrences/annex-vi` is a literal
# in the same space as a parameterised address, and the order of declaration is
# what decides route precedence in FastAPI. This repository has already eaten one
# route shadowing (#189) and it cost twelve days.


@router.get("/occurrences/annex-vi", response_model=AnnexOut)
async def annex_vi(principal: CurrentPrincipal) -> AnnexOut:
    """The 74 headings, with where they come from and what was removed.

    It needs a session for no other reason than that everything behind
    `/v1` does: the content is a constant and costs no query. It is served rather
    than shipped to the client so there is ONE transcription of a normative text
    in this system — the `/modelos` lesson, written down in `CLAUDE.md`: a type
    written by hand that copies the wire cannot check the wire.
    """
    return AnnexOut(
        source_url=ANNEX_VI_SOURCE_URL,
        vintage=ANNEX_VI_VINTAGE,
        reviewed_at=ANNEX_VI_REVIEWED_AT,
        remark_2=ANNEX_VI_REMARK_2,
        count=len(ANNEX_VI),
        full_count=ANNEX_VI_FULL_COUNT,
        pruned_subsection=PRUNED_SUBSECTION,
        pruned_subsection_label=PRUNED_SUBSECTION_LABEL,
        pruned_count=PRUNED_COUNT,
        entries=[
            AnnexEntryOut(
                code=entry.code,
                section=entry.section.value,
                subsection=entry.subsection,
                subsection_label=SUBSECTION_LABEL.get(entry.subsection or ""),
                text=entry.text,
                phases=[p.value for p in phases_for(entry.code)],
            )
            for entry in ANNEX_VI
        ],
    )


class VocabularyTermOut(BaseModel):
    value: str
    label: str


class VocabularyOut(BaseModel):
    """The nine lists a form paints, in the reader's language.

    **The web holds no table of its own.** A list of statuses written into the
    screen is a second authority on what this route accepts, and the day the two
    disagree the refusal lands on somebody writing up a bad day. Same call
    `routes/spots.py` made for the seven spot vocabularies, and the reason this is
    served rather than shipped is the `/modelos` lesson in `CLAUDE.md`.

    ## Three of these are NOT translated, and the field says so

    `section` is Annex VI's own headings and `probable_cause` / `flight_area` are
    AESA's dropdowns, which their guide asks to be pasted into its form verbatim.
    A translated one is a value their form does not have.
    `untranslated` carries the three names so the screen can say why an English
    form has three Spanish lists in it, rather than looking half-finished.
    """

    section: list[VocabularyTermOut]
    occurrence_class: list[VocabularyTermOut]
    flight_phase: list[VocabularyTermOut]
    status: list[VocabularyTermOut]
    aircraft_damage: list[VocabularyTermOut]
    vlos: list[VocabularyTermOut]
    operation_category: list[VocabularyTermOut]
    reported_to_authority: list[VocabularyTermOut]
    probable_cause: list[VocabularyTermOut]
    flight_area: list[VocabularyTermOut]
    #: The names of the lists that stay in the authority's language.
    untranslated: list[str]


#: The three lists that belong to somebody else. Written here as the wire's own
#: field names, and crossed against the domain by `test_occurrences.py`: a fourth
#: list that quietly gained a translation would otherwise be this product
#: publishing its own version of an official value list.
UNTRANSLATED_VOCABULARIES = ("section", "probable_cause", "flight_area")


@router.get("/occurrences/vocabulary", response_model=VocabularyOut)
async def vocabulary(principal: CurrentPrincipal) -> VocabularyOut:
    """The dropdowns, in the reader's language. **Registered before the parameter.**

    It costs no query — the lists are constants of `aerset_domain.occurrences`
    — and it is a route rather than a constant in the web for the reason written
    on `AnnexOut`: one transcription per vocabulary in this system.
    """
    lists = vocabularies_in(principal.locale)
    return VocabularyOut(
        **{
            field: [VocabularyTermOut(value=value, label=label) for value, label in terms.items()]
            for field, terms in lists.items()
        },
        untranslated=list(UNTRANSLATED_VOCABULARIES),
    )


# ---------------------------------------------------------------------------
# The history as a file
# ---------------------------------------------------------------------------
#
# **Also a literal, and also before `/occurrences/{occurrence_id}`.** `export.csv`
# in that space would otherwise be parsed as an identifier and answer 422 for a
# malformed UUID — which is #189's shape with a different last mile.

#: The four narrowings, as one clause, appended to the statement that walks the
#: reports. Every parameter is CAST because a `NULL` bound through asyncpg has no
#: type of its own and `:x IS NULL OR …` over an untyped parameter cannot be
#: planned — the lesson `jobs/history_export.py::_FILTERS` records.
#:
#: The dates are compared against the report's own CALENDAR DAY in UTC and not
#: against the instant, because what somebody types in a date field is a day and
#: `occurred_at >= '2026-09-01'` on a `timestamptz` compares against midnight in
#: whatever time zone the session happens to carry.
_HISTORY_FILTERS = """
   AND (CAST(:since AS date) IS NULL OR (o.occurred_at AT TIME ZONE 'UTC')::date >= CAST(:since AS date))
   AND (CAST(:until AS date) IS NULL OR (o.occurred_at AT TIME ZONE 'UTC')::date <= CAST(:until AS date))
   AND (CAST(:status AS text) IS NULL OR o.status = CAST(:status AS text))
   AND (CAST(:section AS text) IS NULL OR o.section = CAST(:section AS text))
"""

#: How many rows are read per round trip when the file is composed. The same 500
#: `routes/logbook.py::EXPORT_BATCH` measured, and it is generous here: a studio
#: writes reports in tens, not in thousands.
EXPORT_BATCH = 500


def _checked_vocabulary(status: str | None, section: str | None, locale) -> None:
    """A filter value that is not of the vocabulary is refused, not ignored.

    Silently dropping it would answer «here is your history» about a file that
    covers more than was asked for, which is the failure `flight_export.py`'s own
    filters are written against.

    **ONE raise site and its own key**, apart from `nothing_matches`: a request
    this route does not understand and a filter that caught nothing are two
    different conditions and they send a person to two different places — the
    first is a client sending a value that does not exist, the second is a
    perfectly good filter over a quiet month. `test_error_codes.py` forbids two
    conditions under one key, and it is right.
    """
    unknown = (status is not None and status not in {s.value for s in OccurrenceStatus}) or (
        section is not None and section not in {s.value for s in OccurrenceSection}
    )
    if unknown:
        raise InvalidOccurrence(
            refusal("occurrence.unknown_filter", locale), code="occurrence.unknown_filter"
        )


def _csv_row(out: OccurrenceOut) -> list[str]:
    """One projected report as a line of the file. **The projection, again.**

    It reads `OccurrenceOut` and never the database row, and that is the whole
    design of this export: `_project` is the only exit of this table, so a file
    composed from its output cannot carry a column `_project` withheld. A second
    query with its own column list would be a second frontier.

    A row this caller may not read whole leaves the identifying columns EMPTY
    rather than absent — a CSV cannot have a ragged row — and `identified` says
    which of the two a line is, so nobody reads a blank as «nadie escribió nada».
    """
    values = out.model_dump()
    line: list[str] = []
    for column in CSV_COLUMNS:
        value = values.get(column)
        if value is None:
            line.append("")
        elif isinstance(value, bool):
            # `true`/`false` and not `True`/`False`: a spreadsheet reads the
            # lower-case pair as a boolean and the Python one as text.
            line.append("true" if value else "false")
        elif isinstance(value, datetime | date):
            line.append(value.isoformat())
        else:
            line.append(str(value))
    return line


def _history_csv(rows: list[OccurrenceOut]) -> Iterator[str]:
    """The file, header first. A generator so the response streams.

    `csv.writer` over a `StringIO` that is truncated between rows, which is
    `flight_export.logbook_csv`'s shape and for its reason: the module owns the
    quoting rules —a narrative with a comma, a quote or a newline in it is the
    ordinary case here— and hand-joining them is how a report's account ends up
    splitting a spreadsheet into two columns.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    yield buffer.getvalue()
    for row in rows:
        buffer.seek(0)
        buffer.truncate(0)
        writer.writerow(_csv_row(row))
        yield buffer.getvalue()


@router.get("/occurrences/export.csv", response_class=StreamingResponse)
async def export_the_history(
    session: DbSession,
    principal: CurrentPrincipal,
    since: date | None = None,
    until: date | None = None,
    status: str | None = None,
    section: str | None = None,
) -> StreamingResponse:
    """The studio's reports as one CSV, narrowed, **projected line by line**.

    ## Why this is not a job with an expiring link

    The logbook's history is (`POST /v1/flights/history-export`, migration 0110)
    and this deliberately is not. Three measurements, and the third one is the
    one that decides:

    1. **Size.** That archive is a blob per flight — thousands of them, 40 KB
       each. This is one row per report, and a studio writes reports in tens: the
       whole file is smaller than the page that lists it.
    2. **There is no queue to write to.** `history_export_jobs` carries
       `CHECK format IN ('zip','pdf')` and no discriminator (migration 0112), so
       a report parked in it would be claimed by `jobs/history_export.py` and
       composed as a logbook. A second queue is a migration, and this wave writes
       none — the DDL is in the wave's report.
    3. **AND A COMPOSED FILE BREAKS THE PROJECTION.** This is the reason that
       stands even after the migration lands. An archive job parks an object in
       the bucket and hands the studio a link keyed by a job id; every member can
       read the tenant's job rows, so the file is the studio's. A CSV of these
       rows is not the studio's — half of every line is read by two people —
       and there is no «whose file is this» on `history_export_jobs` at all.
       Streaming it inside the request keeps the caller and the projection the
       same fact, which is what `_csv_row` leans on.

    ## No plan gate, and an empty history is refused

    «Tus datos son tuyos» has no tier, and it is worth less here than anywhere:
    this is somebody's own safety record. What it does have is a floor — a file
    with a header row and nothing under it teaches somebody the feature is
    broken, so an empty history is a 422 with a way out, and so is a filter that
    caught nothing. Two sentences, because they send a person to two places.
    """
    _checked_vocabulary(status, section, principal.locale)
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text(
                    _FROM
                    + "WHERE o.tenant_id = :t "
                    + _HISTORY_FILTERS
                    + " ORDER BY o.occurred_at DESC"
                ),
                {
                    "t": principal.tenant_id,
                    "since": since,
                    "until": until,
                    "status": status,
                    "section": section,
                },
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        asked = any((since, until, status, section))
        # Two `raise` and not one with the key in a variable: a key assembled at
        # runtime is not a key, and `test_error_codes.py` wants the literal so
        # the pair (sentence, code) can be crossed.
        if asked:
            raise InvalidOccurrence(
                refusal("occurrence.nothing_matches", principal.locale),
                code="occurrence.nothing_matches",
            )
        raise InvalidOccurrence(
            refusal("occurrence.nothing_to_export", principal.locale),
            code="occurrence.nothing_to_export",
        )

    projected = [_project(row, user_id=principal.user_id) for row in rows]
    stamp = datetime.now(tz=UTC).date().isoformat()
    log.info(
        "occurrence_history_exported",
        tenant=principal.tenant_id,
        reports=len(projected),
        identified=sum(1 for row in projected if row.identified),
    )

    async def lines() -> AsyncIterator[bytes]:
        for piece in _history_csv(projected):
            yield piece.encode()

    return StreamingResponse(
        lines(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="partes-de-suceso-{stamp}.csv"',
            "Cache-Control": "no-store",
        },
    )


# ---------------------------------------------------------------------------
# The studio's designated handler
# ---------------------------------------------------------------------------


class StudioHandlerOut(BaseModel):
    handler_user_id: str | None
    #: `True` when nobody has been named and the owner is answering for it. The
    #: screen has to be able to say «nadie nombrado» before the first report is
    #: written, which is what decision 1 arrived with.
    is_default: bool


@router.get("/occurrences/handler", response_model=StudioHandlerOut)
async def read_studio_handler(session: DbSession, principal: CurrentPrincipal) -> StudioHandlerOut:
    """Who manages this studio's reports. Readable by any member on purpose.

    Article 6(1) makes this person the one who guarantees the confidentiality of
    whoever notifies, so a member deciding whether to write a report has to be
    able to see who is going to read it. Hiding it would make the protection
    unverifiable by the person it protects.
    """
    row = (
        (
            await session.execute(
                text(
                    "SELECT s.occurrence_handler_user_id AS named, "
                    "       public.app_occurrence_handler() AS effective "
                    "FROM tenant_settings s WHERE s.tenant_id = :t"
                ),
                {"t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    # No `tenant_settings` row is a normal state — it is created lazily with FREE
    # defaults — so it is not an error, it is «nobody named».
    named = row["named"] if row else None
    effective = row["effective"] if row else None
    return StudioHandlerOut(handler_user_id=effective, is_default=named is None)


@router.put("/occurrences/handler", response_model=StudioHandlerOut)
async def set_studio_handler(
    body: HandlerIn, session: DbSession, principal: CurrentPrincipal
) -> StudioHandlerOut:
    """Name the designated person of article 6(1). **The owner's, and only theirs.**

    Not an admin's: this decides who reads every report the studio will ever
    write, and `has_at_least(ADMIN)` would fold that into the studio's ordinary
    hierarchy in silence — the call `routes/replay.py` already made about the
    pilot's own trace. Not the current handler's either: a handler who can name
    their successor can name themselves, which is the one appointment that must
    come from outside the role.

    `None` puts it back to the owner, which is what a studio that has never
    thought about this already has.
    """
    # `== OWNER` and not `has_at_least(OWNER)`, although the two are the same
    # thing at the top of the ladder: the comparison says what is meant, and
    # `has_at_least` here would read as «admin or above» to the next person to
    # widen it. It is the shape `routes/replay.py` chose for the pilot series.
    if principal.role != MemberRole.OWNER:
        raise ForbiddenError("Naming the occurrence handler is the owner's")
    await _member_or_refuse(session, principal.tenant_id, body.handler_user_id, principal.locale)
    # `INSERT ... ON CONFLICT` and not `UPDATE`: the settings row is created
    # lazily, so a studio that has never opened billing has none, and an `UPDATE`
    # would answer «0 filas» and no error — the silent shape this repository has
    # counted thirteen times.
    await session.execute(
        text(
            "INSERT INTO tenant_settings (tenant_id, occurrence_handler_user_id) "
            "VALUES (:t, :u) "
            "ON CONFLICT (tenant_id) DO UPDATE SET occurrence_handler_user_id = :u"
        ),
        {"t": principal.tenant_id, "u": body.handler_user_id},
    )
    effective = (await session.execute(text("SELECT public.app_occurrence_handler()"))).scalar_one()
    log.info(
        "occurrence_handler_named",
        tenant=principal.tenant_id,
        named=body.handler_user_id is not None,
    )
    return StudioHandlerOut(handler_user_id=effective, is_default=body.handler_user_id is None)


# ---------------------------------------------------------------------------
# The reports
# ---------------------------------------------------------------------------


@router.get("/occurrences", response_model=list[OccurrenceOut])
async def list_occurrences(
    session: DbSession,
    principal: CurrentPrincipal,
    limit: int = 100,
    offset: int = 0,
    since: date | None = None,
    until: date | None = None,
    status: str | None = None,
    section: str | None = None,
) -> list[OccurrenceOut]:
    """The studio's reports, newest first, each one projected for THIS reader.

    A list where some rows come out identified and others do not is the normal
    result and not a bug: a member sees their own reports whole and their
    colleagues' de-identified, in one list, ordered by date. That is exactly what
    article 16(2) describes — «la información sin identificación se divulgará
    dentro de la organización» — and it is why `identified` is a field of the row
    and not a property of the response.

    ## The four narrowings are the CSV's, literally

    `_HISTORY_FILTERS` is one clause used by this route and by
    `GET /occurrences/export.csv`, so «lo que veo» and «lo que me descargo» cannot
    answer differently. Two copies of a filter are two answers to one question,
    and the one nobody checks is the file.
    """
    _checked_vocabulary(status, section, principal.locale)
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text(
                    _FROM
                    + "WHERE o.tenant_id = :t "
                    + _HISTORY_FILTERS
                    + " ORDER BY o.occurred_at DESC LIMIT :limit OFFSET :offset"
                ),
                {
                    "t": principal.tenant_id,
                    "limit": min(limit, 200),
                    "offset": max(offset, 0),
                    "since": since,
                    "until": until,
                    "status": status,
                    "section": section,
                },
            )
        )
        .mappings()
        .all()
    )
    return [_project(row, user_id=principal.user_id) for row in rows]


@router.post("/occurrences", response_model=OccurrenceOut, status_code=201)
async def create_occurrence(
    body: OccurrenceIn, session: DbSession, principal: CurrentPrincipal
) -> OccurrenceOut:
    """Write a report. **Any member, and that is the whole point.**

    A surface only the boss can reach is a surface nobody notifies on, which is
    the failure the issue describes in its own words.

    The handler is told, and what the notice carries is a link and nothing else —
    see `app_notify_occurrence_handler()` and `OccurrenceMessages`: a bell line is
    read on a shared screen, so putting the title or the author in it would undo
    on the panel what this table does in the database.
    """
    _check_code(body.occurrence_code, principal.locale)
    _check_reported(body.reported_to_authority.value, body.reported_at, principal.locale)
    # `app.user_id` is what the `WITH CHECK` of 0109 compares `created_by`
    # against, and the tenancy middleware does not set it — the same line
    # `routes/agent.py` and `routes/spots.py` open with. Without it the INSERT is
    # rejected by the policy, loudly, which is the good half of an INSERT under
    # `FORCE`; but the loudness would arrive as a 500 in front of somebody who has
    # just typed a report, so it is set rather than relied upon.
    await set_user_context(session, principal.user_id)

    fields = body.model_dump(exclude_none=False)
    fields["tenant_id"] = principal.tenant_id
    # From the CONTEXT and never from the body. `OccurrenceIn` has no field for
    # it, and the policy would refuse it anyway; both, because one of the two is
    # the guard and the other is what makes the guard unnecessary to reach.
    fields["created_by"] = principal.user_id
    columns = ", ".join(fields)
    values = ", ".join(f":{name}" for name in fields)
    new_id = (
        await session.execute(
            text(f"INSERT INTO occurrences ({columns}) VALUES ({values}) RETURNING id"),
            {k: (v.value if hasattr(v, "value") else v) for k, v in fields.items()},
        )
    ).scalar_one()

    # The notice. It goes AFTER the row and inside the same transaction: a bell
    # line about a report that a rollback then took away is a handler opening a
    # 404, and the reverse order cannot be undone.
    words = occurrence_messages(principal.locale)
    await session.execute(
        text("SELECT app_notify_occurrence_handler(:title, :body, :href, :dedupe)"),
        {
            "title": words.notice_title,
            "body": words.notice_body,
            "href": f"/studio/incidencias/{new_id}",
            # One per report. The function is idempotent through the unique index
            # of 0099, so a retry writes nothing rather than ringing twice.
            "dedupe": f"occurrence:{new_id}",
        },
    )
    log.info("occurrence_written", tenant=principal.tenant_id, occurrence=str(new_id))
    return _project(
        await _row_or_404(session, principal.tenant_id, new_id), user_id=principal.user_id
    )


@router.get("/occurrences/{occurrence_id}", response_model=OccurrenceOut)
async def read_occurrence(
    occurrence_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> OccurrenceOut:
    """One report, projected, with its timeline.

    A 404 when it is not this studio's; never a 403. The timeline is read here and
    not in the list route: it is one query per report, and no list paints it.
    """
    await set_user_context(session, principal.user_id)
    out = _project(
        await _row_or_404(session, principal.tenant_id, occurrence_id), user_id=principal.user_id
    )
    out.transitions = await _timeline(session, principal.tenant_id, occurrence_id)
    return out


@router.patch("/occurrences/{occurrence_id}", response_model=OccurrenceOut)
async def update_occurrence(
    occurrence_id: uuid.UUID,
    body: OccurrencePatch,
    session: DbSession,
    principal: CurrentPrincipal,
) -> OccurrenceOut:
    """Correct a report. **The author's and the handler's, decided by the POLICY.**

    The refusal comes from a row count and not from a check written here, and that
    is deliberate: `occurrences_write` of 0109 is what decides, so a third member
    matches no row. A guard in Python would be a second frontier that can drift
    from the first — and the first is the one that also covers a caller who never
    passes through this function.

    A row count of zero has exactly two causes and they are told apart before
    answering: the report does not exist for this studio (404, established by
    re-reading it under the `SELECT` policy, which is wider) or it exists and is
    not this person's to edit (`occurrence.not_yours`). Answering one sentence for
    both would tell a stranger that a report they cannot see does exist.
    """
    await set_user_context(session, principal.user_id)
    # Read first: it is what makes the two causes distinguishable, and it costs
    # one indexed lookup on a screen that has just submitted a form.
    current = await _row_or_404(session, principal.tenant_id, occurrence_id)

    changes = body.model_dump(exclude_unset=True)
    # «Absent means leave it, never blank it» — and an explicit `null` on a
    # column the report cannot be without is the same «leave it»: sent to SQL it
    # was a NOT NULL violation, i.e. a bare 500, from a form whose list failed to
    # load or whose box somebody cleared (2026-10-02 sweep).
    for column in REQUIRED_ON_A_REPORT:
        if column in changes and changes[column] is None:
            del changes[column]
    if not changes:
        return _project(current, user_id=principal.user_id)
    if "occurrence_code" in changes:
        _check_code(changes["occurrence_code"], principal.locale)
    # Against the MERGED state and not against the patch: sending only
    # `reported_at` on a report already marked as filed is legal, and checking the
    # patch alone would refuse it.
    _check_reported(
        changes.get("reported_to_authority", current["reported_to_authority"]),
        changes.get("reported_at", current["reported_at"]),
        principal.locale,
    )

    assignments = ", ".join(f"{name} = :{name}" for name in changes)
    count = (
        await session.execute(
            text(
                f"UPDATE occurrences SET {assignments}, updated_at = now() "
                "WHERE id = :id AND tenant_id = :t"
            ),
            {
                **{k: (v.value if hasattr(v, "value") else v) for k, v in changes.items()},
                "id": occurrence_id,
                "t": principal.tenant_id,
            },
        )
    ).rowcount
    _refuse_unless_written(count, principal.locale)
    return _project(
        await _row_or_404(session, principal.tenant_id, occurrence_id), user_id=principal.user_id
    )


@router.put("/occurrences/{occurrence_id}/handler", response_model=OccurrenceOut)
async def assign_handler(
    occurrence_id: uuid.UUID,
    body: HandlerIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> OccurrenceOut:
    """Say who is handling THIS report, freezing it on the row.

    Separate from the studio-wide setting and from `PATCH` because it is a
    separate fact: the setting says who the handler is TODAY and this says who
    handled this one. A report managed last year by somebody since replaced was
    still managed by them, and a column that followed the setting would rewrite
    that every time the setting changed.

    It is its own route rather than a field of `OccurrencePatch` for the reason
    `PUT` exists: this is an assignment and not a correction, it has its own
    refusal (the person has to be of this studio) and it is the one edit whose
    effect is to change WHO CAN EDIT — folding it into a general patch would hide
    that behind a form with twenty other fields.

    Same two causes for a zero row count as `PATCH`, told apart the same way.
    """
    await set_user_context(session, principal.user_id)
    await _row_or_404(session, principal.tenant_id, occurrence_id)
    await _member_or_refuse(session, principal.tenant_id, body.handler_user_id, principal.locale)
    count = (
        await session.execute(
            text(
                "UPDATE occurrences SET handler_user_id = :u, updated_at = now() "
                "WHERE id = :id AND tenant_id = :t"
            ),
            {"u": body.handler_user_id, "id": occurrence_id, "t": principal.tenant_id},
        )
    ).rowcount
    _refuse_unless_written(count, principal.locale)
    return _project(
        await _row_or_404(session, principal.tenant_id, occurrence_id), user_id=principal.user_id
    )


# ---------------------------------------------------------------------------
# One report on paper
# ---------------------------------------------------------------------------

#: The stamp on a downloaded file's name and the clock the sheet is generated at.
#: Local time, like the logbook's and the flight manual's: a UTC date on something
#: that lands in a downloads folder makes whoever reads it do arithmetic.
MADRID = ZoneInfo("Europe/Madrid")

#: The polyline of the linked flight, and NOTHING else off `flights`. Two
#: columns, named, because this statement runs on a path whose whole subject is
#: what does not travel — reading the row wholesale here and dropping fields in
#: Python would be the shape the projection is written against.
#:
#: `track_polyline` is the geometry itself (migration 0062 stores no source file),
#: so the drawing costs no blob: `flight_telemetry` is not in this statement.
_FLIGHT_TRACK = "SELECT f.track_polyline FROM flights f WHERE f.id = :f AND f.tenant_id = :t"

#: WHOSE report this is, for the sheet's letterhead. The same three columns
#: `routes/_helpers.py` joins into one name.
_OPERATOR = (
    "SELECT op_legal_name, op_first_surname, op_second_surname "
    "FROM tenant_settings WHERE tenant_id = :t"
)


def _operator_name(row) -> str | None:
    """The account holder's legal name, or `None` when nothing has been filled in.

    The gap stays visible: inventing a name on a document shown to a third party
    is the worst thing this paper could do.
    """
    if row is None:
        return None
    parts = (row["op_legal_name"], row["op_first_surname"], row["op_second_surname"])
    return " ".join(p for p in parts if p) or None


def _stamp(when: datetime | None) -> str | None:
    """An instant as this product writes one, in local time. `None` stays `None`."""
    return when.astimezone(MADRID).strftime("%d/%m/%Y %H:%M") if when else None


def _injuries(out: OccurrenceOut) -> str | None:
    """The three counts in one sentence, or `None` when there were none.

    **It concludes nothing.** Article 3(2) names a fatal or serious injury as one
    of the two switches of the duty, and this prints the numbers a person typed
    and stops — the constraint `test_no_promises.py` measures over this file's
    copy. `None` when all three are zero, so the row prints the gap rather than
    «0 muertos», which is a sentence nobody should have to read on this paper.
    """
    counts = (
        ("mortales", out.injuries_fatal),
        ("graves", out.injuries_serious),
        ("leves", out.injuries_minor),
    )
    said = [f"{value} {word}" for word, value in counts if value]
    return " · ".join(said) if said else None


def _paper(
    out: OccurrenceOut,
    *,
    operator: str | None,
    track: tuple[tuple[float, float], ...],
    attachments: list[PaperAttachment],
    locale,
) -> OccurrencePaper:
    """A projected report → the sheet's own dataclass. **The one adapter.**

    It reads `OccurrenceOut` and nothing else, which is the whole guarantee of
    this document: `_project` withheld what this caller may not read, so a field
    that is `None` here is `None` because of the projection and not because of a
    branch somebody wrote twice. `identified` rides along so the sheet can SAY
    which of the two copies it is.

    Every value is worded HERE and never by the composition: the paper does no
    arithmetic and no lookups, the same split `history_pdf.BookFlight` makes.
    """
    entry = ANNEX_VI_BY_CODE.get(out.occurrence_code or "")
    weather = None
    if out.weather_relevant is not None:
        weather = "Sí" if out.weather_relevant else "No"
        if out.weather_notes:
            weather = f"{weather} · {out.weather_notes}"
    return OccurrencePaper(
        generated_at=datetime.now(tz=MADRID),
        identified=out.identified,
        occurred_at=_stamp(out.occurred_at) or "",
        place=out.place,
        section=out.section_label,
        status=label_in("status", out.status, locale) or out.status,
        occurrence_class=label_in("occurrence_class", out.occurrence_class, locale)
        or out.occurrence_class,
        occurrence_code=out.occurrence_code,
        occurrence_code_text=entry.text if entry else None,
        annex_source=ANNEX_VI_VINTAGE,
        annex_url=ANNEX_VI_SOURCE_URL,
        annex_reviewed_at=ANNEX_VI_REVIEWED_AT,
        flight_phase=label_in("flight_phase", out.flight_phase, locale),
        flight_area=label_in("flight_area", out.flight_area, locale),
        probable_cause=label_in("probable_cause", out.probable_cause, locale),
        aircraft_damage=label_in("aircraft_damage", out.aircraft_damage, locale),
        vlos=label_in("vlos", out.vlos, locale),
        operation_category=label_in("operation_category", out.operation_category, locale),
        weather=weather,
        narrative_public=out.narrative_public,
        operator=operator,
        flight_date=out.flight_date.strftime("%d/%m/%Y") if out.flight_date else None,
        flight_place=out.flight_place,
        track=track,
        attachments=tuple(attachments),
        title=out.title,
        narrative_private=out.narrative_private,
        follow_up=out.follow_up,
        pilot_name=out.pilot_name,
        position=(
            f"{out.lat:.5f}, {out.lon:.5f}" if out.lat is not None and out.lon is not None else None
        ),
        injuries=_injuries(out),
        other_aircraft=(
            None
            if out.other_aircraft_involved is None
            else ("Sí" if out.other_aircraft_involved else "No")
        ),
        reported_to_authority=label_in("reported_to_authority", out.reported_to_authority, locale),
        reported_at=_stamp(out.reported_at),
        airspace=" · ".join(p for p in (out.airspace_class, out.uspace_sector) if p) or None,
    )


@router.get(
    "/occurrences/{occurrence_id}/parte.pdf",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def report_on_paper(
    occurrence_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> StreamingResponse:
    """One report as a PDF. **Composed for whoever asked, inside the request.**

    ## The sheet is the projection

    A colleague who is neither the author nor the handler may download this, and
    what they get is the de-identified sheet WITH the line saying so — never a
    404 and never a silently shortened document. That is article 16(2)'s second
    sentence («la información sin identificación se divulgará dentro de la
    organización según proceda») on paper: hiding the document entirely would
    break the half of the article that asks for it to circulate.

    The composition reads `OccurrenceOut` and never a row, so «forgetting to
    de-identify the PDF» would mean not calling the function that builds it.

    ## Why it is not a job with an expiring link

    One report is one row and one polyline; the sheet composes in milliseconds,
    which is the same measurement `flight_papers.py` runs on. The three reasons
    are written on `export_the_history` and the third one is the one that stands
    after any migration: an archive job parks an object in the bucket and hands
    the STUDIO a link, and half of every line of this document is read by two
    people. There is no «whose file is this» on `history_export_jobs`.

    ## No plan gate

    `entitlements.py`'s line, and it is worth more here than on the logbook: this
    is somebody's own safety record on the surface where a paywall would read as
    «no lo escribas».
    """
    await set_user_context(session, principal.user_id)
    row = await _row_or_404(session, principal.tenant_id, occurrence_id)
    out = _project(row, user_id=principal.user_id)

    operator = _operator_name(
        (await session.execute(text(_OPERATOR), {"t": principal.tenant_id})).mappings().first()
    )

    # The track only when the flight travels to THIS reader. `out.flight_id` is
    # `None` on a de-identified copy, so the drawing follows the projection by
    # construction rather than by a second `if` about who is asking — which is
    # the shape that cannot drift from `_project`.
    track: tuple[tuple[float, float], ...] = ()
    if out.flight_id is not None:
        polyline = (
            await session.execute(
                text(_FLIGHT_TRACK), {"f": out.flight_id, "t": principal.tenant_id}
            )
        ).scalar_one_or_none()
        if polyline:
            track = tuple(decode_polyline(polyline))

    attachments: list[PaperAttachment] = []
    if await _attachments_exist(session):
        attachments = [
            PaperAttachment(
                filename=item["filename"],
                content_type=item["content_type"],
                size_bytes=item["size_bytes"],
            )
            for item in await _attachments_of(session, principal.tenant_id, occurrence_id)
        ]

    data = compose_report(
        _paper(
            out,
            operator=operator,
            track=track,
            attachments=attachments,
            locale=principal.locale,
        )
    )
    log.info(
        "occurrence_paper_composed",
        tenant=principal.tenant_id,
        occurrence=str(occurrence_id),
        identified=out.identified,
        bytes=len(data),
    )

    # The file is named for the DAY OF THE OCCURRENCE and not for today: it is
    # what somebody looks for six months later, and two downloads of the same
    # report on different days must not land in a folder as two different files.
    name = f"parte-{out.occurred_at.astimezone(MADRID).date().isoformat()}.pdf"

    async def one_piece() -> AsyncIterator[bytes]:
        # One chunk, and it is not a lapse: the bytes are in memory the moment
        # `compose_report` returned. `flight_export.py` says the same thing about
        # an archive read back from a store that does not stream.
        yield data

    return StreamingResponse(
        one_piece(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Length": str(len(data)),
            "Cache-Control": "no-store",
        },
    )


# ---------------------------------------------------------------------------
# The handler's procedure
# ---------------------------------------------------------------------------


class TransitionIn(BaseModel):
    """One move, and the sentence that has to travel with the last one."""

    act: OccurrenceAct
    #: What was concluded. Required by `CLOSE` and ignored by the other two —
    #: which is deliberate rather than lax: a person who typed something into the
    #: box and then pressed «Enviar» has not concluded anything, and storing it
    #: would put an unreviewed sentence in the field a handler signs.
    conclusion: str | None = None


def _transition_or_refuse(row, body: TransitionIn, user_id: str, locale):
    """The move this person may make, or the sentence saying why not. ONE gate.

    Three refusals and they are told apart on purpose, because they send somebody
    to three different places:

    - **the state moved** (`transition_not_available`): somebody else took or
      closed the report while this screen was open, which is the ordinary race on
      a shared surface and is fixed by reloading;
    - **the act is not this person's** (`transition_not_yours`): the author
      pressing «Cerrar», which the screen does not paint but a client can send;
    - **a close with nothing written** (`conclusion_required`).

    The order matters and it is the safe one: what the report IS comes before who
    the caller is, so a colleague probing acts on a report they cannot move learns
    only what any member already reads off the row — its status.
    """
    move = TRANSITIONS[body.act]
    if row["status"] not in {origin.value for origin in move.origins}:
        raise InvalidOccurrence(
            refusal("occurrence.transition_not_available", locale),
            code="occurrence.transition_not_available",
        )
    if body.act not in _acts_for(row, user_id):
        raise InvalidOccurrence(
            refusal("occurrence.transition_not_yours", locale),
            code="occurrence.transition_not_yours",
        )
    if move.needs_conclusion and not (body.conclusion or "").strip():
        raise InvalidOccurrence(
            refusal("occurrence.conclusion_required", locale),
            code="occurrence.conclusion_required",
        )
    return move


@router.post("/occurrences/{occurrence_id}/transition", response_model=OccurrenceOut)
async def move_the_report(
    occurrence_id: uuid.UUID,
    body: TransitionIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> OccurrenceOut:
    """Send it, take it, or close it. **The three acts, and no fourth.**

    ## Why this is not `PATCH … {"status": …}`

    `OccurrencePatch` still carries `status` and it still works, and that is not a
    hole this route was supposed to close: the annex's four states are a FIELD of
    the report, an operator corrects a mistyped one the way they correct a place.
    What a correction cannot do is what this route does — decide who may, demand a
    conclusion, assign the report, and ring a bell — and folding that into a form
    with twenty other fields is how a notification gets sent by somebody fixing a
    typo. It is the shape `PUT …/handler` already took beside the same `PATCH`.

    ## What each act WRITES, beyond the status

    - `SUBMIT` writes nothing else and **rings the handler**. The report existed
      as a draft that only its author was looking at; this is the moment somebody
      else has to know, and the notice carries a link and nothing else for the
      reason `OccurrenceMessages` gives: a bell line is read on a shared screen.
    - `TAKE` writes `handler_user_id = the caller`, which is the freeze
      `PUT …/handler` performs by hand. Taking a report IS assigning it, and two
      clicks for one act is how a report ends up `UNDER_REVIEW` with nobody's name
      on it.
    - `CLOSE` writes the conclusion into `follow_up`.

    ## The conclusion goes into `follow_up`, and that is measured

    `follow_up` is in `PRIVATE_COLUMNS`, so what a handler concludes is read by
    them and by the author and by nobody else — which is the right frontier for a
    sentence that necessarily talks about what somebody did. **And it stays the
    only place that sentence lives**: `occurrence_transitions` (migration 0117)
    records who moved the report and when, and carries no free text at all. A
    history that repeated the conclusion would be a second copy of it, behind a
    different policy, editable apart.

    ## The bell can only reach the HANDLER, and the gap is written down

    `app_notify_occurrence_handler()` is the one notifier the application role may
    execute (0109), and it chooses its recipient itself — the studio's handler,
    named by nobody. So `SUBMIT` rings correctly and **`CLOSE` rings nobody**:
    telling the author their report was closed needs a definer that takes a
    recipient, and `app_platform_notify_user` is granted to the owner alone.
    That is one `GRANT` and one narrow function, both in the wave's report. It is
    said here rather than worked around because the workaround —ringing the
    studio-wide bell— would put a line about somebody's report on a panel the
    whole team reads, which is the de-identification undone by a notice.
    """
    await set_user_context(session, principal.user_id)
    current = await _row_or_404(session, principal.tenant_id, occurrence_id)
    move = _transition_or_refuse(current, body, principal.user_id, principal.locale)

    assignments = ["status = :status", "updated_at = now()"]
    params: dict[str, object] = {
        "status": move.destination.value,
        "id": occurrence_id,
        "t": principal.tenant_id,
    }
    if move.act is OccurrenceAct.TAKE:
        assignments.append("handler_user_id = :handler")
        params["handler"] = principal.user_id
    if move.needs_conclusion:
        assignments.append("follow_up = :conclusion")
        params["conclusion"] = (body.conclusion or "").strip()

    count = (
        await session.execute(
            text(
                f"UPDATE occurrences SET {', '.join(assignments)} WHERE id = :id AND tenant_id = :t"
            ),
            params,
        )
    ).rowcount
    # The same single raise site as `PATCH` and `PUT …/handler`. A zero here means
    # 0109's `occurrences_write` matched no row — the author of a report they may
    # not move — which `_transition_or_refuse` has already refused with a better
    # sentence; this is the floor under it, not a second frontier.
    _refuse_unless_written(count, principal.locale)

    # The history, in the SAME transaction as the state it describes (migration
    # 0117), and AFTER the floor above. The insert policy of
    # `occurrence_transitions` only asks for the tenant and the actor, so it would
    # happily record an act on a report the `UPDATE` did not move — writing it
    # here is what keeps the timeline from claiming something that did not happen.
    # `from_status` comes off the row the route already read, so it is the state
    # the act moved from and not a second reading of a row that has just changed.
    await session.execute(
        text(_RECORD_TRANSITION),
        {
            "t": principal.tenant_id,
            "id": occurrence_id,
            "act": move.act.value,
            "from_status": current["status"],
            "to_status": move.destination.value,
            "actor": principal.user_id,
        },
    )

    if move.act is OccurrenceAct.SUBMIT:
        words = occurrence_messages(principal.locale)
        await session.execute(
            text("SELECT app_notify_occurrence_handler(:title, :body, :href, :dedupe)"),
            {
                "title": words.notice_title,
                "body": words.notice_body,
                "href": f"/studio/incidencias/{occurrence_id}",
                # The same key `create_occurrence` writes, on purpose: a report
                # written straight into `OPEN` and one written as a draft and then
                # submitted are the same event, and 0099's unique index makes the
                # second one write nothing rather than ring twice.
                "dedupe": f"occurrence:{occurrence_id}",
            },
        )
    if move.act is OccurrenceAct.CLOSE and current["created_by"]:
        # Whoever wrote it hears it closed — through `app_notify_member` (0116),
        # the one door the application role has to ring ONE person of its own
        # studio, and in THAT person's language: the reporter's preference is
        # read off their row, one column, the shape `dji_import.py` uses for the
        # import's bell. The line carries no conclusion: that is in the report,
        # behind the projection, and a bell is read by whoever holds the phone.
        stored = (
            await session.execute(
                text('SELECT "preferredLanguage" FROM "user" WHERE id = :u'),
                {"u": current["created_by"]},
            )
        ).scalar_one_or_none()
        words = occurrence_messages(resolve(stored, where="occurrence_closed_notice"))
        await session.execute(
            text("SELECT app_notify_member(:who, 'OCCURRENCE', :title, :body, :href, :dedupe)"),
            {
                "who": current["created_by"],
                "title": words.closed_title,
                "body": words.closed_body,
                "href": f"/studio/incidencias/{occurrence_id}",
                "dedupe": f"occurrence:{occurrence_id}:closed",
            },
        )
    log.info(
        "occurrence_moved",
        tenant=principal.tenant_id,
        occurrence=str(occurrence_id),
        act=move.act.value,
        to=move.destination.value,
    )
    moved = _project(
        await _row_or_404(session, principal.tenant_id, occurrence_id), user_id=principal.user_id
    )
    moved.transitions = await _timeline(session, principal.tenant_id, occurrence_id)
    return moved


# ---------------------------------------------------------------------------
# Attachments — the photograph and the PDF
# ---------------------------------------------------------------------------
#
# **The table is not in the tree yet.** `documents` was measured and it is the
# wrong home for three reasons, the third of which is fatal: its policy is the
# plain tenant one, so a photograph of the aircraft on a day at a place would be
# readable by the whole studio the moment it was uploaded — article 16(2) undone
# by a file. `aerset_domain.occurrences.ATTACHMENTS_SCHEMA` carries the DDL and
# the argument; this half answers «not yet» against `information_schema` until it
# lands, which is `jobs/history_export.py::_the_queue_exists`'s discipline moved
# to a route: a feature that has not shipped answers a sentence, never a 500.

_ATTACHMENTS = "occurrence_attachments"


class AttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class AttachmentsOut(BaseModel):
    """The files of one report, and whether they can exist at all.

    `available` is a FIELD and not a status code because the two states are
    different facts and the screen paints them differently: «this build cannot
    keep files yet» is a sentence under a heading, and «this report has none» is
    an empty state with a way out. A 501 for the first would make every ficha
    render an error the reader can do nothing about.
    """

    available: bool
    #: Empty for a reader who is neither the author nor the handler, always — the
    #: policy of `ATTACHMENTS_SCHEMA` says the same thing, and until it exists
    #: this route says it here.
    items: list[AttachmentOut]
    max_bytes: int
    accepted: list[str]


async def _attachments_exist(session: DbSession) -> bool:
    """Is the table there? One catalogue lookup, and never an exception.

    Cheaper than the query it guards and it cannot be got wrong the way a
    `try/except ProgrammingError` around the real statement can: that shape
    swallows a permission error and a typo'd column too, and answers «no files»
    to both.
    """
    return bool(
        (
            await session.execute(
                text(
                    "SELECT count(*) = 1 FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = :name"
                ),
                {"name": _ATTACHMENTS},
            )
        ).scalar_one()
    )


async def _attachments_of(session: DbSession, tenant_id: str, occurrence_id: uuid.UUID):
    """The rows, named column by column. **RLS is what projects them.**

    There is no `_project` here and there must not be one: the policy of
    `ATTACHMENTS_SCHEMA` is the frontier, so a colleague's `SELECT` matches no
    row rather than matching a row this file then has to remember to blank. That
    is the half `occurrences` could not have — a file has no de-identified
    version — and it is the whole reason the attachments are a table of their own.
    """
    return (
        (
            await session.execute(
                text(
                    "SELECT a.id, a.filename, a.content_type, a.size_bytes, a.created_at "
                    f"FROM {_ATTACHMENTS} a "
                    "WHERE a.tenant_id = :t AND a.occurrence_id = :o "
                    "ORDER BY a.created_at, a.id"
                ),
                {"t": tenant_id, "o": occurrence_id},
            )
        )
        .mappings()
        .all()
    )


def _envelope(rows) -> AttachmentsOut:
    return AttachmentsOut(
        available=True,
        items=[
            AttachmentOut(
                id=row["id"],
                filename=row["filename"],
                content_type=row["content_type"],
                size_bytes=row["size_bytes"],
                created_at=row["created_at"],
            )
            for row in rows
        ],
        max_bytes=ATTACHMENT_MAX_BYTES,
        accepted=list(ATTACHMENT_TYPES),
    )


_NO_TABLE = AttachmentsOut(
    available=False, items=[], max_bytes=ATTACHMENT_MAX_BYTES, accepted=list(ATTACHMENT_TYPES)
)


@router.get("/occurrences/{occurrence_id}/attachments", response_model=AttachmentsOut)
async def list_attachments(
    occurrence_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> AttachmentsOut:
    """The files of one report. A 404 first: this is a report of this studio or it
    is not, and that answer must not depend on whether attachments have shipped."""
    await set_user_context(session, principal.user_id)
    await _row_or_404(session, principal.tenant_id, occurrence_id)
    if not await _attachments_exist(session):
        return _NO_TABLE
    return _envelope(await _attachments_of(session, principal.tenant_id, occurrence_id))


@router.post(
    "/occurrences/{occurrence_id}/attachments", response_model=AttachmentsOut, status_code=201
)
async def attach_a_file(
    occurrence_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    session: DbSession,
    principal: CurrentPrincipal,
) -> AttachmentsOut:
    """A photograph or a PDF, kept with the report. **Any member, and their own.**

    Anybody may attach, because a report is written by whoever was there and the
    picture is part of what they are saying; who may READ it afterwards is the
    policy's answer and not this route's — the author, the report's handler and
    the studio's, and nobody else.

    **The object is NOT ephemeral.** It is evidence of the report and lives as
    long as the report does, which is why the key is `KIND_DOCUMENTS` and not one
    of the three kinds `is_ephemeral_key` sweeps.

    The bytes go to the bucket BEFORE the row is written, and the order is the
    only one that degrades safely: a row pointing at an object that failed to
    upload is a ghost the reader meets on a click, while an object no row names is
    what `storage_sweep` counts and reports.
    """
    await set_user_context(session, principal.user_id)
    await _row_or_404(session, principal.tenant_id, occurrence_id)
    if not await _attachments_exist(session):
        raise InvalidOccurrence(
            refusal("occurrence.attachments_unavailable", principal.locale),
            code="occurrence.attachments_unavailable",
        )
    if file.content_type not in ATTACHMENT_TYPES:
        raise InvalidOccurrence(
            refusal("occurrence.attachment_type", principal.locale),
            code="occurrence.attachment_type",
        )
    data = await file.read()
    if not data or len(data) > ATTACHMENT_MAX_BYTES:
        raise InvalidOccurrence(
            refusal(
                "occurrence.attachment_too_big",
                principal.locale,
                mb=ATTACHMENT_MAX_BYTES // (1024 * 1024),
            ),
            code="occurrence.attachment_too_big",
        )

    settings = get_settings()
    store = get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket or None,
    )
    key = build_key(principal.tenant_id, KIND_DOCUMENTS, file.filename or "adjunto")
    await store.put(key, data, file.content_type)
    await session.execute(
        text(
            f"INSERT INTO {_ATTACHMENTS} "
            "  (tenant_id, occurrence_id, created_by, storage_key, filename, "
            "   content_type, size_bytes) "
            "VALUES (:t, :o, :u, :k, :name, :type, :size)"
        ),
        {
            "t": principal.tenant_id,
            "o": occurrence_id,
            "u": principal.user_id,
            "k": key,
            "name": (file.filename or "adjunto")[:255],
            "type": file.content_type,
            "size": len(data),
        },
    )
    log.info(
        "occurrence_attachment_kept",
        tenant=principal.tenant_id,
        occurrence=str(occurrence_id),
        bytes=len(data),
    )
    return _envelope(await _attachments_of(session, principal.tenant_id, occurrence_id))


# ---------------------------------------------------------------------------
# Hanging off a flight
# ---------------------------------------------------------------------------


class DraftIn(BaseModel):
    """One instant of the black box: the millisecond, the kind and the code.

    The three are what `flight_events` holds about a row of the replay's timeline
    (migration 0105), so the screen sends back what it is already showing rather
    than an id — a `flight_events.id` would work today and would tie a draft to a
    row that a re-import legitimately rewrites.
    """

    t_ms: int = Field(ge=0)
    kind: str = Field(max_length=32)
    code: str = Field(max_length=64)


#: When a flight has no `start_time`, the offset inside the record is measured
#: from midnight. It is the honest fallback rather than «now»: the DATE is known
#: and the clock is not, so the draft carries a time the person can see is wrong
#: instead of one that looks plausible.
_MIDNIGHT = time(0, 0)


def _position_at(payload: dict, t_ms: int) -> tuple[float | None, float | None]:
    """Where the aircraft was at that instant, or `(None, None)`.

    The NEAREST located sample and not an interpolation: at 10 Hz the neighbours
    are a tenth of a second apart, so interpolating would invent a coordinate to
    gain centimetres. And a fix at exactly (0, 0) is not a position, it is the
    samples before the GPS locked — `routes/replay.py`, `flightlog.py` and
    `djilog` all skip them, and taken as good here they would put an occurrence
    report in the Gulf of Guinea.
    """
    stamps = payload.get("t_ms") or []
    lat = payload.get("lat") or []
    lon = payload.get("lon") or []
    best: tuple[int, float, float] | None = None
    for stamp, a, b in zip(stamps, lat, lon, strict=False):
        if not (a or b):
            continue
        distance = abs(stamp - t_ms)
        if best is None or distance < best[0]:
            best = (distance, a, b)
    return (best[1], best[2]) if best else (None, None)


@router.get("/flights/{flight_id}/occurrences", response_model=list[OccurrenceOut])
async def occurrences_of_a_flight(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[OccurrenceOut]:
    """The reports linked to one flight, each projected for this reader.

    **A member who is not the author still gets the de-identified rows here**, and
    that is not a widening: they already reach the same rows through
    `GET /occurrences`, and this address is the same list filtered. Hiding them on
    this screen and showing them on the other would be one frontier with two
    answers.
    """
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text(
                    _FROM + "WHERE o.tenant_id = :t AND o.flight_id = :f "
                    "ORDER BY o.occurred_at DESC"
                ),
                {"t": principal.tenant_id, "f": flight_id},
            )
        )
        .mappings()
        .all()
    )
    return [_project(row, user_id=principal.user_id) for row in rows]


@router.post("/flights/{flight_id}/occurrence-draft", response_model=DraftOut)
async def occurrence_draft(
    flight_id: uuid.UUID,
    body: DraftIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> DraftOut:
    """One instant of the black box → a PRE-FILLED report form. **Nothing is stored.**

    Issue #249's hook: a serious event of a replayed flight becomes a draft. It is
    a `POST` and it writes nothing, which is the shape a `GET` could not have —
    the instant, the kind and the code are a body and not an address, and putting
    a millisecond into a query string would make every draft a distinct URL in
    somebody's history.

    ## What is derived, and what is only SUGGESTED

    - **When and where** come off the track: the sample nearest `t_ms` that has a
      position. Derived and not suggested — it is a measurement, and the person
      can still correct it because a report is about what happened and not about
      what the aircraft logged.
    - **The phase** comes from the flight MODE at that instant, rebuilt from the
      `flight_mode` events exactly as `routes/replay.py` rebuilds it: there is no
      per-sample mode in the blob, and storing 4.323 strings to say what six
      labels and a step function say is what the columnar format exists to avoid.
    - **The Annex VI heading is SUGGESTED and usually absent.**
      `SUGGESTED_CODE_BY_EVENT` has one entry and its docstring names everything
      that was considered and left out. A suggestion that is wrong is worse than
      none: it puts an official label on somebody's report that they did not
      choose and may not re-read.

    Nothing here says the occurrence was reportable. It says what the aircraft
    recorded and offers the vocabulary of the authority to describe it.
    """
    flight = (
        (
            await session.execute(
                text(
                    "SELECT f.id, f.flown_on, f.place, f.start_time, t.blob "
                    "FROM flights f "
                    "LEFT JOIN flight_telemetry t "
                    "  ON t.flight_id = f.id AND t.tenant_id = f.tenant_id "
                    "WHERE f.id = :f AND f.tenant_id = :t"
                ),
                {"f": flight_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if flight is None:
        raise NotFoundError("Flight", flight_id)
    if flight["blob"] is None:
        # Not an error to retry: a hand-typed flight or a CSV import has no
        # telemetry and never will, so the sentence says what still works.
        raise InvalidOccurrence(
            refusal("occurrence.no_black_box", principal.locale), code="occurrence.no_black_box"
        )

    payload = decode_replay(flight["blob"])
    lat, lon = _position_at(payload, body.t_ms)
    mode = (
        (
            await session.execute(
                text(
                    "SELECT code FROM flight_events "
                    "WHERE tenant_id = :t AND flight_id = :f AND kind = 'flight_mode' "
                    "  AND t_ms <= :ms ORDER BY t_ms DESC LIMIT 1"
                ),
                {"t": principal.tenant_id, "f": flight_id, "ms": body.t_ms},
            )
        )
        .scalars()
        .first()
    )
    suggested = SUGGESTED_CODE_BY_EVENT.get(body.kind)
    entry = ANNEX_VI_BY_CODE.get(suggested or "")
    # The date is the flight's and the time is the offset inside the record. The
    # record's clock is UTC (`djilog`'s `times_are_utc` is always true when there
    # is a date), so this is a UTC instant and `occurred_at` is a `timestamptz` —
    # the one field of a report that a person must not have to convert by hand.
    occurred = datetime.combine(
        flight["flown_on"], flight["start_time"] or _MIDNIGHT, tzinfo=UTC
    ) + timedelta(milliseconds=body.t_ms)
    return DraftOut(
        occurred_at=occurred,
        place=flight["place"],
        lat=lat,
        lon=lon,
        flight_phase=phase_from_flight_mode(mode).value,
        flight_id=flight_id,
        suggested_code=suggested,
        suggested_code_text=entry.text if entry else None,
        event_kind=body.kind,
        event_code=body.code,
        flight_mode=mode,
    )
