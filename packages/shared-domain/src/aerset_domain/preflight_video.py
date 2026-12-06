# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pre-flight video of «Rodando»: a 30-second turn around the take-off point,
read by a model, that PROPOSES checklist lines the pilot ticks (issue #370).

The owner's idea, verbatim: «antes del vuelo subir un vídeo de x seg Max como un
panorama que se vea el dron antes de despegar. Eso ayudaría a checklists si
conseguimos ver la situación y la consciencia situacional de todo, por ejemplo
vemos árboles tendido eléctrico landing pad el estado del dron, tiempo, sol,
piedras o tipo de terreno».

PURE: limits, vocabularies, the prompt, the shape the model must answer in, and
the parser that turns that answer into what the product is allowed to show. No
I/O, no clock. The rows live in `preflight_videos` + `preflight_video_frames`
(migration 0156), the upload in `apps/api/.../routes/preflight_video.py`, the
reading in `apps/worker/.../jobs/preflight_video.py`.

## The product ADVISES (#223), and here the model is the one writing

Every other surface of «Rodando» composes its words from a catalogue; this one
cannot, because what a video shows is open-ended. So three walls stand between
the model and the screen, in this order:

1. **The prompt** asks for what is SEEN, where and when in the clip, with a
   confidence — never a verdict on the place — and gives the destination forms:
   «en el vídeo se ve…», «no vemos X en el vídeo, lo que no significa que no
   exista».
2. **The schema** has no field where a verdict could go: no «safe», no «score»,
   no «ok to fly». A list of observations and a list of PROPOSED checklist lines.
3. **The parser** (`parse_reading`) withholds any sentence that matches
   `no_promises.VIDEO_READING_CONSTRUCTIONS` — the whole #223 catalogue in both
   languages plus this surface's own («sin obstáculos», «zona segura», «apto
   para volar»). A withheld sentence is COUNTED and the screen says how many.

**The model never ticks anything.** A proposal names a checklist line by the
reference we gave it (`ChecklistLine.ref`); a reference we did not give is
dropped. The pilot confirms with a tap, which records an ordinary checklist mark
through the session's existing route — the same door as every other tick.

## The retention, and why 30 days

The VIDEO is a recording of a place and, by accident, of whoever walked through
it: a person, a number plate, a house. It earns its keep for the day of the
shoot and for the days after it when somebody asks «how was the site?». A month
covers the review of a shoot and the logbook written from it; past that the
reading and the keyframes are the record, and the video is a liability with no
use. `VIDEO_RETENTION_DAYS` is that month; the worker's sweep
(`jobs/preflight_video.py::sweep_expired_videos`) deletes the object and blanks
the key on the row, every day. The keyframes (four small JPEGs) and the reading
stay with the session and the flight as long as they live.
"""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass, field
from typing import Any

from aerset_domain.language import Locale
from aerset_domain.no_promises import VIDEO_READING_CONSTRUCTIONS

#: The doorbell the API rings inside the transaction that writes the row.
CHANNEL = "preflight_video"
#: The model-choice surface (`model_eligibility.SURFACES`, `entitlements.PLAN_MODELS`).
SURFACE = "preflight_video"
#: The `usage_events.kind` of one reading.
USAGE_KIND = "preflight_video"

#: The four states of a row (the `CHECK` of 0156).
STATUSES: tuple[str, ...] = ("queued", "running", "done", "failed")

#: The owner's decision: thirty seconds at most. The client stops recording there;
#: the server refuses a container that says longer, with a second and a half of
#: slack for an encoder that rounds the last frame up.
MAX_DURATION_MS = 30_000
DURATION_TOLERANCE_MS = 1_500

#: The size cap, MEASURED rather than guessed (2026-10-01, `docs/decisiones/
#: preflight-video.md`): Apple publishes 40 MB per minute for 720p30 H.264 on the
#: native camera app, i.e. ~20 MB for 30 s, and Android camera apps record 720p at
#: 6-12 Mbit/s, i.e. 22-45 MB. Our own capture paths ask for less (the web records
#: at 2,5 Mbit/s ≈ 9,4 MB, the phone at 6 Mbit/s ≈ 22,5 MB). 48 MiB is the native
#: Android worst case with margin, and still refuses a 1080p or 4K file — which is
#: the point: a 4K clip costs the same reading and ten times the storage.
MAX_VIDEO_BYTES = 48 * 1024 * 1024

#: How long the video object lives (see the header). The keyframes and the reading
#: are not on this clock.
VIDEO_RETENTION_DAYS = 30

#: Keyframes the CLIENT extracts and uploads beside the video (the browser draws
#: them on a canvas, the phone with `expo-video-thumbnails`): small JPEG/WebP,
#: what the session log and the flight manual print.
MAX_FRAMES = 4
FRAME_MAX_BYTES = 160 * 1024
FRAME_MAX_PX = 960

#: A crew records the site again when the first take was bad; three is room for
#: that and not a gallery.
MAX_VIDEOS_PER_SESSION = 3

#: Containers we accept, by what their header says (never the file name).
CONTAINERS: dict[str, str] = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}

#: What an observation may be about — the owner's list, in the order he said it.
CATEGORIES: tuple[str, ...] = (
    "obstacle_tree",
    "power_line",
    "takeoff_surface",
    "terrain",
    "sun_glare",
    "people",
    "vehicles",
    "aircraft_condition",
    "weather_visible",
    "other",
)
CONFIDENCES: tuple[str, ...] = ("low", "medium", "high")

#: Ceilings on what one reading may carry. A model that writes forty observations
#: is not reading a 30-second clip more carefully; it is padding.
MAX_OBSERVATIONS = 16
MAX_PROPOSALS = 8
MAX_TEXT = 280

#: How many ASSISTANT queries one reading consumes from the studio's monthly
#: quota. No new plan column (owner's decision): the reading is priced against
#: what it costs. **ESTIMATED, NOT MEASURED** (2026-10-01: no working Gemini key
#: on the laptop — the `.env` one answers `API_KEY_INVALID`): a 30-second clip at
#: `MEDIA_RESOLUTION_HIGH` is 30 frames x 280 tokens plus ~1.300 of prompt and
#: schema, and the answer ~1.400 visible tokens plus ~1.500 of reasoning —
#: `costs.video_reading_cost_nanoeuros` gives ≈ 0,033 € with `gemini-3.6-flash`,
#: against the MEASURED assistant turn of ≈ 0,040 € (`costs.MEASURED_CHAT_TURN_*`).
#: One turn would cover the estimate; it counts TWO because the estimate's error
#: is all on the reasoning side (a model that thinks more over a busy clip can
#: double it) and a quota must never subsidise the dearer action. Re-measure from
#: `usage_events` (`kind = preflight_video`, real tokens per row) after the first
#: readings in stg and move this number with that sample.
ASSISTANT_QUERIES_PER_READING = 2

#: How long the reservation of a clip's reading counts while the worker has not got to
#: it (issue #543). Longer than any queue the worker has measured; past it the worker
#: re-reserves at read time, which is the quota check the issue asked for.
RESERVATION_TTL_S = 2 * 60 * 60

#: Why a reading failed — a KEY of the catalogue (`refusal("preflight_video.<…>")`),
#: never free text from the vendor.
ERROR_CODES: tuple[str, ...] = (
    "preflight_video.reading_failed",
    "preflight_video.unreadable_answer",
    "preflight_video.video_gone",
    "preflight_video.not_configured",
    "preflight_video.quota_exhausted",
)


# --- the container -----------------------------------------------------------------


def sniff_container(head: bytes) -> str | None:
    """The media type the HEADER says, or `None`. Never the file name.

    ISO BMFF (`mp4`, `mov`): an `ftyp` box first, its major brand tells QuickTime
    (`qt  `) from the rest. WebM: the EBML magic `1A 45 DF A3`.
    """
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "video/quicktime" if head[8:12] == b"qt  " else "video/mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm"
    return None


def _boxes(data: bytes, start: int, end: int):
    i = start
    while i + 8 <= end:
        size, kind = struct.unpack(">I4s", data[i : i + 8])
        header = 8
        if size == 1:
            if i + 16 > end:
                return
            size = struct.unpack(">Q", data[i + 8 : i + 16])[0]
            header = 16
        elif size == 0:
            size = end - i
        if size < header or i + size > end:
            return
        yield kind, i + header, i + size
        i += size


def mp4_duration_ms(data: bytes) -> int | None:
    """`moov/mvhd` duration in ms, or `None` when the box cannot be read.

    Wherever the `moov` is — phones write it at the END unless the file is
    «fast-started» — because the whole upload is in memory anyway (≤ 48 MiB).
    """
    for kind, body, end in _boxes(data, 0, len(data)):
        if kind != b"moov":
            continue
        for inner, ibody, iend in _boxes(data, body, end):
            if inner != b"mvhd" or iend - ibody < 20:
                continue
            version = data[ibody]
            if version == 1 and iend - ibody >= 32:
                scale, duration = struct.unpack(">IQ", data[ibody + 20 : ibody + 32])
            else:
                scale, duration = struct.unpack(">II", data[ibody + 12 : ibody + 20])
            if not scale:
                return None
            return int(duration * 1000 / scale)
    return None


def _ebml_vint(data: bytes, i: int, *, keep_marker: bool) -> tuple[int, int] | None:
    if i >= len(data):
        return None
    first = data[i]
    width = 1
    mask = 0x80
    while width <= 8 and not first & mask:
        mask >>= 1
        width += 1
    if width > 8 or i + width > len(data):
        return None
    value = first if keep_marker else first & (mask - 1)
    for b in data[i + 1 : i + width]:
        value = (value << 8) | b
    return value, width


def webm_duration_ms(data: bytes) -> int | None:
    """`Segment/Info/Duration` scaled by `TimecodeScale`, or `None`.

    Chrome's `MediaRecorder` writes NO duration (it streams), so `None` is the
    normal answer for a clip recorded in the browser — the caller then relies on
    the declared duration and the size cap, and says so.
    """
    segment, info, scale_id, duration_id = 0x18538067, 0x1549A966, 0x2AD7B1, 0x4489
    cluster = 0x1F43B675
    i = 0
    scale = 1_000_000
    duration: float | None = None
    limit = min(len(data), 1 << 20)
    while i < limit:
        got = _ebml_vint(data, i, keep_marker=True)
        size_got = _ebml_vint(data, i + got[1], keep_marker=False) if got else None
        if got is None or size_got is None:
            return None
        ident, width = got
        size, size_width = size_got
        body = i + width + size_width
        if ident == cluster:
            break  # the frames: everything Info could say is behind us
        if ident in (segment, info):
            i = body  # descend: a container, possibly of «unknown» size
            continue
        if ident == scale_id:
            scale = int.from_bytes(data[body : body + size], "big") or scale
        elif ident == duration_id and size in (4, 8):
            duration = struct.unpack(">f" if size == 4 else ">d", data[body : body + size])[0]
        i = body + size
    if duration is None:
        return None
    return int(duration * scale / 1_000_000)


def container_duration_ms(media_type: str, data: bytes) -> int | None:
    """The duration the container declares, or `None` if it declares none."""
    if media_type in ("video/mp4", "video/quicktime"):
        return mp4_duration_ms(data)
    if media_type == "video/webm":
        return webm_duration_ms(data)
    return None


# --- the checklist lines the model may propose -----------------------------------


@dataclass(frozen=True)
class ChecklistLine:
    """One line of the shoot's operational checklist, as the model sees it.

    `ref` is what the model answers with: the line's `item_key` when it has one
    (a house line or a tenant's own), its id otherwise. Never its state: whether a
    line is ticked is the pilot's, and a model told «this one is done» would read
    it as permission to skip it.
    """

    ref: str
    label: str


# --- the prompt ------------------------------------------------------------------

_LANGUAGE = {"es": "Spanish (Spain)", "en": "British English"}

_DESTINATION = {
    "es": (
        "«en el vídeo se ve …» para lo que aparece, y «no vemos … en el vídeo, lo que "
        "no significa que no exista» cuando algo que buscabas no aparece"
    ),
    "en": (
        "«the video shows …» for what appears, and «we do not see … in the video, "
        "which does not mean it is not there» when something you looked for does not"
    ),
}


def build_prompt(locale: Locale, lines: list[ChecklistLine], duration_ms: int | None) -> str:
    """The instruction sent beside the video. English, answering in `locale`."""
    language = _LANGUAGE.get(locale, _LANGUAGE["es"])
    listed = "\n".join(f"- ref `{line.ref}`: {line.label}" for line in lines) or "- (none)"
    seconds = f"about {round(duration_ms / 1000)} seconds" if duration_ms else "a short clip"
    return f"""You help a professional drone pilot BEFORE take-off. The attached video
({seconds}) was recorded by the crew turning around the take-off point, so the
surroundings, the take-off surface and the aircraft itself may appear.

Describe ONLY what is visible. Look for, in this order: trees and branches near the
take-off point or along likely flight paths; power lines, cables, pylons and poles
(they are thin — look against the sky); the take-off surface (landing pad, grass,
gravel, sand, stones, slope); the terrain around; the sun's position and glare;
people; vehicles; the visible condition of the aircraft (propellers fitted and
intact, arms unfolded, gimbal guard removed, visible damage); visible weather
(cloud, rain, mist, wind signs such as moving branches).

For each thing you see, write one observation with: its category; what is seen;
where it is relative to the take-off point or the camera (direction, rough
distance, rough height when it matters); the second of the clip where it is best
seen; and how sure you are (low, medium, high). Use "other" for anything else that
matters for a take-off. If the video is too dark, shaky or short to tell something,
say so as an observation with low confidence.

You do NOT judge the place. Never write a verdict about it: not that it is fit,
clear, free of hazards, without risk, or that the flight may go ahead. A 30-second
video from one point misses things, and the pilot decides. Write in the shape:
{_DESTINATION.get(locale, _DESTINATION["es"])}.

Then PROPOSE checklist lines that what you saw could help the pilot check — only
from this list, by its ref, each with one sentence on what in the video relates to
it. You never tick anything; the pilot confirms each line by hand. Propose nothing
when the video gives nothing relevant to a line.

Checklist lines:
{listed}

Write every text field in {language}. Answer with the JSON object of the schema and
nothing else."""


#: The response schema, as JSON Schema (Gemini's `response_json_schema`). There is
#: no field where a verdict could live — that absence is the second wall.
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "observations": {
            "type": "array",
            "maxItems": MAX_OBSERVATIONS,
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": list(CATEGORIES)},
                    "seen": {"type": "string"},
                    "where": {"type": "string"},
                    "at_s": {"type": "number"},
                    "confidence": {"type": "string", "enum": list(CONFIDENCES)},
                },
                "required": ["category", "seen", "confidence"],
            },
        },
        "proposals": {
            "type": "array",
            "maxItems": MAX_PROPOSALS,
            "items": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["ref", "reason"],
            },
        },
    },
    "required": ["observations", "proposals"],
}


# --- the parser: what the product is allowed to show ------------------------------


@dataclass(frozen=True)
class Observation:
    category: str
    seen: str
    where: str | None
    at_s: float | None
    confidence: str


@dataclass(frozen=True)
class Proposal:
    ref: str
    reason: str


@dataclass(frozen=True)
class Reading:
    observations: tuple[Observation, ...] = ()
    proposals: tuple[Proposal, ...] = ()
    #: Sentences the model wrote and the product refused to show (#223), counted.
    withheld: int = 0
    #: Proposals naming a line we never offered, dropped and counted.
    unknown_refs: int = 0

    def to_json(self) -> dict[str, Any]:
        return {
            "observations": [o.__dict__ for o in self.observations],
            "proposals": [p.__dict__ for p in self.proposals],
            "withheld": self.withheld,
            "unknown_refs": self.unknown_refs,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any] | None) -> Reading | None:
        if not raw:
            return None
        return cls(
            observations=tuple(Observation(**o) for o in raw.get("observations", [])),
            proposals=tuple(Proposal(**p) for p in raw.get("proposals", [])),
            withheld=int(raw.get("withheld", 0)),
            unknown_refs=int(raw.get("unknown_refs", 0)),
        )


class UnreadableReading(ValueError):
    """The model's answer is not the object of the schema."""


def offends(text: str) -> str | None:
    """The name of the forbidden construction `text` matches, or `None`."""
    for name, (pattern, _form) in VIDEO_READING_CONSTRUCTIONS.items():
        if re.search(pattern, text, re.IGNORECASE):
            return name
    return None


def _clean(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    return text[: MAX_TEXT - 1] + "…" if len(text) > MAX_TEXT else text


@dataclass
class _Tally:
    withheld: int = 0
    unknown: int = 0
    seen_refs: set[str] = field(default_factory=set)


def parse_reading(
    raw: str | dict[str, Any], lines: list[ChecklistLine], duration_ms: int | None
) -> Reading:
    """The model's answer → what may be shown. Raises `UnreadableReading`.

    Unknown categories fold into `other`, unknown confidences into `low`, seconds
    outside the clip are dropped (not clamped: a time the clip does not have is not
    «the end of the clip»). Any free text matching the forbidden shapes withholds
    the WHOLE observation or proposal it is in — half a sentence of a verdict is
    still a verdict.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise UnreadableReading(str(exc)) from exc
    if not isinstance(raw, dict):
        raise UnreadableReading("not an object")
    observations_in = raw.get("observations")
    proposals_in = raw.get("proposals")
    if not isinstance(observations_in, list) or not isinstance(proposals_in, list):
        raise UnreadableReading("observations/proposals missing")

    tally = _Tally()
    limit_s = (duration_ms + DURATION_TOLERANCE_MS) / 1000 if duration_ms else None
    observations: list[Observation] = []
    for item in observations_in[: MAX_OBSERVATIONS * 2]:
        if not isinstance(item, dict):
            continue
        seen = _clean(item.get("seen"))
        if seen is None:
            continue
        where = _clean(item.get("where"))
        if offends(seen) or (where and offends(where)):
            tally.withheld += 1
            continue
        category = item.get("category")
        if category not in CATEGORIES:
            category = "other"
        confidence = item.get("confidence")
        if confidence not in CONFIDENCES:
            confidence = "low"
        at_s = item.get("at_s")
        if (
            not isinstance(at_s, int | float)
            or isinstance(at_s, bool)
            or at_s < 0
            or (limit_s is not None and at_s > limit_s)
        ):
            at_s = None
        else:
            at_s = round(float(at_s), 1)
        if len(observations) < MAX_OBSERVATIONS:
            observations.append(Observation(category, seen, where, at_s, confidence))

    offered = {line.ref for line in lines}
    proposals: list[Proposal] = []
    for item in proposals_in[: MAX_PROPOSALS * 2]:
        if not isinstance(item, dict):
            continue
        ref = item.get("ref")
        reason = _clean(item.get("reason"))
        if not isinstance(ref, str) or ref not in offered:
            tally.unknown += 1
            continue
        if reason is None or ref in tally.seen_refs:
            continue
        if offends(reason):
            tally.withheld += 1
            continue
        tally.seen_refs.add(ref)
        if len(proposals) < MAX_PROPOSALS:
            proposals.append(Proposal(ref, reason))

    return Reading(
        observations=tuple(observations),
        proposals=tuple(proposals),
        withheld=tally.withheld,
        unknown_refs=tally.unknown,
    )
