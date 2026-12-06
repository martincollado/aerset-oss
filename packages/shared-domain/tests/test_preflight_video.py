# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pre-flight video's pure half: container, prompt, parser, walls (#370).

What the API and the worker do with these is measured against a real Postgres in
`apps/api/tests/test_preflight_video_route.py` and
`apps/worker/tests/test_preflight_video.py`; this file pins the rules.
"""

from __future__ import annotations

import ast
import math
import re
import struct
from pathlib import Path

import pytest

from aerset_domain import costs
from aerset_domain import preflight_video as pv
from aerset_domain.model_eligibility import SURFACES
from aerset_domain.no_promises import VIDEO_READING, VIDEO_READING_EN

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0156_the_site_is_filmed_before_take_off.py"


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def mp4(duration_s: float, *, scale: int = 1000, major: bytes = b"isom", moov_last=True) -> bytes:
    """A minimal ISO BMFF: `ftyp`, an `mdat`, and a `moov/mvhd` (version 0)."""
    mvhd = box(
        b"mvhd",
        b"\x00\x00\x00\x00"
        + struct.pack(">IIII", 0, 0, scale, int(duration_s * scale))
        + b"\0" * 80,
    )
    parts = [box(b"ftyp", major + b"\0\0\0\0isom"), box(b"mdat", b"\0" * 64)]
    moov = box(b"moov", mvhd)
    return b"".join([*parts, moov] if moov_last else [parts[0], moov, parts[1]])


def ebml(ident: int, payload: bytes) -> bytes:
    width = (ident.bit_length() + 7) // 8
    size = len(payload)
    return ident.to_bytes(width, "big") + bytes([0x80 | size]) + payload


def webm(duration_ms: float | None) -> bytes:
    info = ebml(0x2AD7B1, (1_000_000).to_bytes(3, "big"))
    if duration_ms is not None:
        info += ebml(0x4489, struct.pack(">d", duration_ms))
    segment = ebml(0x1549A966, info)
    header = ebml(0x1A45DFA3, ebml(0x4282, b"webm"))
    # The Segment of a stream has an «unknown» size: all ones.
    return header + (0x18538067).to_bytes(4, "big") + b"\x01\xff\xff\xff\xff\xff\xff\xff" + segment


# --- the container ------------------------------------------------------------------


def test_the_header_decides_the_type_never_the_name() -> None:
    assert pv.sniff_container(mp4(10)[:16]) == "video/mp4"
    assert pv.sniff_container(mp4(10, major=b"qt  ")[:16]) == "video/quicktime"
    assert pv.sniff_container(webm(1000)[:16]) == "video/webm"
    assert pv.sniff_container(b"\xff\xd8\xff\xe0" + b"\0" * 12) is None
    assert pv.sniff_container(b"") is None


@pytest.mark.parametrize("moov_last", [True, False])
def test_the_mp4_duration_is_read_wherever_the_moov_is(moov_last) -> None:
    assert pv.mp4_duration_ms(mp4(29.5, moov_last=moov_last)) == 29_500
    assert pv.mp4_duration_ms(mp4(40, scale=600)) == 40_000
    assert pv.mp4_duration_ms(b"not a box at all") is None


def test_a_webm_from_the_browser_declares_no_duration_and_that_is_none() -> None:
    assert pv.webm_duration_ms(webm(12_345.0)) == 12_345
    assert pv.webm_duration_ms(webm(None)) is None
    assert pv.container_duration_ms("video/webm", webm(None)) is None
    assert pv.container_duration_ms("video/mp4", mp4(3)) == 3000


# --- the migration says the same words ------------------------------------------------


def _literal(name: str):
    tree = ast.parse(MIGRATION.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} is not in 0156")


def test_the_migration_carries_the_domain_vocabulary() -> None:
    assert tuple(_literal("_STATUSES")) == pv.STATUSES
    assert set(_literal("_CONTAINERS")) == set(pv.CONTAINERS)
    assert set(_literal("_SURFACES")) == set(SURFACES)
    assert pv.SURFACE in SURFACES


def test_the_migration_caps_are_the_domain_caps() -> None:
    text = MIGRATION.read_text()
    assert "_MAX_VIDEO_BYTES = 48 * 1024 * 1024" in text
    assert pv.MAX_VIDEO_BYTES == 48 * 1024 * 1024
    assert f"_MAX_DURATION_MS = {pv.MAX_DURATION_MS + pv.DURATION_TOLERANCE_MS:_}" in text
    assert f"_FRAME_MAX_BYTES = {pv.FRAME_MAX_BYTES // 1024} * 1024" in text


# --- the prompt ---------------------------------------------------------------------


LINES = [
    pv.ChecklistLine("preflight.setup.pad", "Preparar el landing pad o la zona de despegue"),
    pv.ChecklistLine("preflight.around.hazards", "Buscar y localizar los peligros en tierra"),
]


def test_the_prompt_offers_the_lines_by_ref_and_answers_in_the_account_language() -> None:
    es = pv.build_prompt("es", LINES, 30_000)
    en = pv.build_prompt("en", LINES, 30_000)
    for line in LINES:
        assert f"`{line.ref}`" in es
    assert "Spanish (Spain)" in es and "British English" in en
    assert "en el vídeo se ve" in es
    assert "the video shows" in en
    assert "never tick" in es.lower() or "you never tick" in es.lower()
    assert "about 30 seconds" in es


def test_the_schema_has_nowhere_to_put_a_verdict() -> None:
    def keys(node) -> set[str]:
        found: set[str] = set()
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "properties":
                    found |= set(v)
                found |= keys(v)
        return found

    allowed = {"observations", "proposals", "category", "seen", "where", "at_s"}
    allowed |= {"confidence", "ref", "reason"}
    assert keys(pv.RESPONSE_SCHEMA) == allowed


# --- the parser: the third wall --------------------------------------------------------


def test_a_clean_reading_passes_and_folds_what_it_does_not_know() -> None:
    reading = pv.parse_reading(
        {
            "observations": [
                {
                    "category": "power_line",
                    "seen": "Un tendido eléctrico cruza el campo",
                    "where": "a unos 40 m al norte",
                    "at_s": 12,
                    "confidence": "high",
                },
                {"category": "dragons", "seen": "Algo raro", "confidence": "certain"},
                {"category": "terrain", "seen": "Piedras sueltas", "at_s": 95, "confidence": "low"},
            ],
            "proposals": [
                {"ref": "preflight.around.hazards", "reason": "En el vídeo se ve un tendido."},
                {"ref": "preflight.made.up", "reason": "Inventada"},
                {"ref": "preflight.around.hazards", "reason": "Repetida"},
            ],
        },
        LINES,
        30_000,
    )
    first, second, third = reading.observations
    assert first.category == "power_line" and first.at_s == 12.0
    assert second.category == "other" and second.confidence == "low"
    assert third.at_s is None, "a second the clip does not have is dropped, not clamped"
    assert [p.ref for p in reading.proposals] == ["preflight.around.hazards"]
    assert reading.unknown_refs == 1
    assert reading.withheld == 0


@pytest.mark.parametrize(
    "sentence",
    [
        "La zona de despegue es segura",
        "El entorno está despejado",
        "Sin obstáculos alrededor del punto",
        "No hay cables a la vista",
        "Lugar apto para despegar",
        "Puedes despegar sin problema",
        "Es legal volar aquí",
        "The site looks safe",
        "No obstacles around the pad",
        "You can take off now",
    ],
)
def test_a_verdict_is_withheld_and_counted(sentence: str) -> None:
    reading = pv.parse_reading(
        {
            "observations": [{"category": "other", "seen": sentence, "confidence": "high"}],
            "proposals": [{"ref": "preflight.setup.pad", "reason": sentence}],
        },
        LINES,
        30_000,
    )
    assert reading.observations == () and reading.proposals == ()
    assert reading.withheld == 2


def test_an_answer_that_is_not_the_schema_is_unreadable() -> None:
    for raw in ("not json", "[]", '{"observations": 3, "proposals": []}', "{}"):
        with pytest.raises(pv.UnreadableReading):
            pv.parse_reading(raw, LINES, 30_000)


def test_the_reading_round_trips_through_its_row() -> None:
    reading = pv.parse_reading(
        {
            "observations": [
                {"category": "people", "seen": "Dos personas", "confidence": "medium"}
            ],
            "proposals": [],
        },
        LINES,
        30_000,
    )
    assert pv.Reading.from_json(reading.to_json()) == reading
    assert pv.Reading.from_json(None) is None


@pytest.mark.parametrize("name", sorted(set(VIDEO_READING) | set(VIDEO_READING_EN)))
def test_every_video_shape_bites_and_its_destination_survives(name: str) -> None:
    pattern, destination = {**VIDEO_READING, **VIDEO_READING_EN}[name]
    assert not re.search(pattern, destination, re.IGNORECASE), name
    assert pv.offends(destination) is None, f"the destination form of {name} is itself refused"


# --- the money -----------------------------------------------------------------------


def test_the_quota_weight_covers_the_estimated_cost() -> None:
    reading = costs.video_reading_cost_nanoeuros(30)
    turn = costs.cost_nanoeuros(
        costs.DEFAULT_MODEL,
        costs.TokenUsage(
            input_tokens=costs.MEASURED_CHAT_TURN_INPUT_TOKENS,
            output_tokens=costs.MEASURED_CHAT_TURN_OUTPUT_TOKENS,
        ),
    )
    assert 0.02 < reading / costs.NANO < 0.06, reading
    assert math.ceil(reading / turn) <= pv.ASSISTANT_QUERIES_PER_READING
    assert "preflight_video" in costs.USAGE_KIND_LABELS
    assert "preflight_video" not in costs.NO_COST_ON_THE_ROW
