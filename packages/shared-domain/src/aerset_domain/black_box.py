# SPDX-License-Identifier: AGPL-3.0-or-later
"""The words the black box is counted in, so the panel cannot rename them.

Issue **#250**. Everything here is VOCABULARY: the six states an import can be
in, the failure keys the worker writes, and the readable name of each. It lives
in the domain and not in `apps/backoffice-api` for the reason `costs.py` already
carries: a label written next to the screen drifts from the value written next to
the database, and the day they disagree the panel is confidently wrong.

## What is NOT here, and the absence is the issue's first paragraph

No column of `flight_telemetry`, no photo key, no file name, no serial number and
no message. The panel counts; it does not read. The refusal SENTENCES —the ones a
pilot gets— live in `aerset_domain.messages` and stay there: #250 asks for the
CODES «sin el mensaje», because a table of a hundred failures repeating four
paragraphs is a table nobody reads, and because those sentences are addressed to
the person whose import failed and not to whoever is watching the platform.

## The failure keys are the worker's, and this list is a MIRROR

`apps/worker/src/aerset_worker/dji.py` raises them and
`flight_import_jobs.error_code` stores them. A key that turns up in the column
and is missing here is painted with its raw key and counted all the same —
`failure_label` never invents a name and never drops a row. That is deliberate:
the panel exists to notice a new failure, and a screen that hid the one code it
did not recognise would hide exactly the day something changed at DJI.
"""

from __future__ import annotations

#: The six states of `flight_import_jobs.status`, in the order a job walks them.
#: The check constraint `ck_flight_import_jobs_status` (migration 0105) is the
#: authority; this tuple is the reading order, which a `CHECK` does not carry.
IMPORT_STATES: tuple[str, ...] = (
    "queued",
    "running",
    "done",
    "confirmed",
    "duplicate",
    "failed",
)

#: `done` is NOT the end of the road and the label says so: the log parsed and
#: the proposal is waiting for a person to confirm it (ADR-026 — the importer
#: proposes, a person creates the row). Calling it «hecho» would report as
#: finished the work the sweep is going to throw away in N days.
_STATE_LABELS: dict[str, str] = {
    "queued": "en cola",
    "running": "en curso",
    "done": "propuesta sin confirmar",
    "confirmed": "confirmada",
    "duplicate": "duplicada",
    "failed": "fallida",
}

#: The failure keys, with the SHORT name of what happened and, more importantly,
#: **whose side it is on**. That second half is the one the panel is for: three
#: of these five are ours or DJI's, and only one is about the pilot's file.
_FAILURE_LABELS: dict[str, str] = {
    "dji.unavailable": "DJI no dio el llavero",
    "dji.unsupported_version": "versión de registro que no leemos",
    "dji.unreadable_output": "descifrado que no supimos interpretar",
    "dji.storage_unavailable": "nuestro almacén no dio el fichero",
    "flight_log.too_large": "registro por encima del límite",
    "flight_log.empty": "registro sin puntos",
}

#: Who is on the hook for each key. `nuestro` and `dji` are the two that matter:
#: a week where `dji` climbs is the early sign of a revocation (risk 1 of the
#: epic), and a week where `nuestro` climbs is a deploy of ours.
_FAILURE_BLAME: dict[str, str] = {
    "dji.unavailable": "dji",
    "dji.unsupported_version": "formato",
    "dji.unreadable_output": "nuestro",
    "dji.storage_unavailable": "nuestro",
    "flight_log.too_large": "fichero",
    "flight_log.empty": "fichero",
}

#: What the three sides are called on screen. Kept apart from the mapping so a
#: new key only has to name a side that already has a word.
BLAME_LABELS: dict[str, str] = {
    "dji": "DJI",
    "nuestro": "nuestro",
    "formato": "formato",
    "fichero": "fichero del piloto",
    "sin clasificar": "sin clasificar",
}


def state_label(state: str) -> str:
    """The readable name of an import state, or the raw key if it is new.

    A key with no label is shown as it comes rather than as «otro»: the panel
    exists to notice a state nobody expected, and a bucket called «otro» is where
    that notice goes to die.
    """
    return _STATE_LABELS.get(state, state)


def failure_label(code: str) -> str:
    """The short name of a failure key, or the key itself."""
    return _FAILURE_LABELS.get(code, code)


def failure_blame(code: str) -> str:
    """Whose side the failure is on: `dji`, `nuestro`, `formato`, `fichero`.

    An unknown key answers `sin clasificar` and NOT `nuestro`. Guessing towards
    ourselves sounds prudent and is not: it would quietly inflate the one figure
    that is supposed to trigger a deploy review.
    """
    return _FAILURE_BLAME.get(code, "sin clasificar")


#: The states that mean the job is still holding parked telemetry the sweep will
#: remove: a proposal nobody confirmed. `failed` is not one of them — the finish
#: definer clears the blobs on failure (migration 0105).
PARKED_STATES: tuple[str, ...] = ("done",)

#: The failure keys where **DJI was never reached**, so a spike in them says
#: nothing about the dependency. Measured against the worker rather than guessed:
#: `app_platform_dedupe_flight_import` runs «before the download, before the CLI»
#: (migration 0106), and `dji.storage_unavailable` is our own bucket answering
#: 403. Counting either of them as a DJI failure is how a deploy of ours gets
#: reported as a revocation.
FAILURES_THAT_NEVER_REACHED_DJI: tuple[str, ...] = ("dji.storage_unavailable",)
