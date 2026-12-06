# SPDX-License-Identifier: AGPL-3.0-or-later
"""The media library's pure half (ADR-060, epic #383): keys, types, the container
header, the byte wording and the plan numbers.

What is pinned here is what the routes and the worker take on trust:

- a key names its tenant first and its segment second, so the reconciliation can
  add a studio's bytes up from the bucket listing alone and the account deletion
  can send each key to the bucket it lives in;
- a file's first bytes PROVE a type, and the proof is of the declared KIND or
  the upload is refused;
- a video's duration and codec are read from the `moov` with RANGED reads,
  wherever the camera put it, without touching the picture;
- the migration's vocabulary is the domain's (a migration cannot import it);
- the plan numbers are the owner's of 2026-10-02 and the ladder is monotonic.
"""

from __future__ import annotations

import ast
import asyncio
import itertools
import struct
from pathlib import Path

import pytest

from aerset_domain import media
from aerset_domain.entitlements import (
    GB,
    MB,
    MEDIA_FILE_LIMITS,
    PLAN_INFO,
    STORAGE_ADDON_BLOCK_BYTES,
    STORAGE_ADDON_PLANS,
    limits_for,
    media_file_max,
    storage_addon_cents,
    storage_capacity,
)
from aerset_domain.enums import Plan

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0161_the_studio_keeps_its_media_by_plan.py"


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def _mvhd(timescale: int, duration: int) -> bytes:
    # version 0: version/flags, creation, modification, timescale, duration, rest
    return _box(b"mvhd", struct.pack(">IIIII", 0, 0, 0, timescale, duration) + b"\0" * 80)


def _tkhd(width: int, height: int) -> bytes:
    body = struct.pack(">IIIII", 0, 0, 0, 1, 0) + b"\0" * 4  # ver/flags … duration, reserved
    body += b"\0" * 8 + b"\0" * 8 + b"\0" * 36  # reserved, layer/alt/volume/res, matrix
    body += struct.pack(">II", width << 16, height << 16)
    assert len(body) == 84
    return _box(b"tkhd", body)


def _video_trak(codec: bytes, width: int, height: int) -> bytes:
    hdlr = _box(b"hdlr", b"\0" * 8 + b"vide" + b"\0" * 12)
    entry = struct.pack(">I", 16) + codec + b"\0" * 8
    stsd = _box(b"stsd", struct.pack(">II", 0, 1) + entry)
    minf = _box(b"minf", _box(b"stbl", stsd))
    return _box(b"trak", _tkhd(width, height) + _box(b"mdia", hdlr + minf))


def _audio_trak() -> bytes:
    hdlr = _box(b"hdlr", b"\0" * 8 + b"soun" + b"\0" * 12)
    return _box(b"trak", _box(b"mdia", hdlr))


def _mp4(*, moov_at_end: bool = True, codec: bytes = b"hvc1") -> bytes:
    ftyp = _box(b"ftyp", b"isom" + b"\0\0\x02\0" + b"isommp41")
    moov = _box(b"moov", _mvhd(1000, 183_400) + _audio_trak() + _video_trak(codec, 3840, 2160))
    mdat = _box(b"mdat", b"\x00" * 4096)
    return ftyp + (mdat + moov if moov_at_end else moov + mdat)


class _Reader:
    """A ranged reader over bytes that COUNTS what it was asked for."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.asked = 0

    async def __call__(self, start: int, end: int) -> bytes:
        chunk = self.data[start : end + 1]
        self.asked += len(chunk)
        return chunk


# --- the container header ------------------------------------------------------


@pytest.mark.parametrize("at_end", [True, False])
def test_the_moov_is_found_wherever_the_camera_put_it(at_end):
    data = _mp4(moov_at_end=at_end)
    reader = _Reader(data)
    facts = asyncio.run(media.read_video_facts(reader, len(data)))
    assert facts == media.VideoFacts(duration_ms=183_400, codec="hvc1", width=3840, height=2160)
    # It never read the picture: the 4 KiB `mdat` is not in what was asked.
    assert reader.asked < len(data) - 4000


def test_the_first_VIDEO_track_decides_the_codec_not_the_first_track():
    facts = media.parse_moov(_mvhd(600, 600) + _audio_trak() + _video_trak(b"avc1", 1920, 1080))
    assert facts.codec == "avc1" and facts.duration_ms == 1000
    assert (facts.width, facts.height) == (1920, 1080)


def test_a_file_that_is_not_a_box_stream_gives_no_facts():
    junk = b"\x00\x00\x00\x02junk" * 10
    assert asyncio.run(media.read_video_facts(_Reader(junk), len(junk))) is None


def test_a_moov_larger_than_the_ceiling_is_not_read(monkeypatch):
    monkeypatch.setattr(media, "MAX_MOOV_BYTES", 16)
    data = _mp4()
    reader = _Reader(data)
    assert asyncio.run(media.read_video_facts(reader, len(data))) is None


def test_the_playback_hint_is_known_only_for_the_codecs_a_browser_can_be_asked():
    assert media.playback_hint("hvc1").startswith('video/mp4; codecs="hvc1')
    assert media.playback_hint("avc1").startswith('video/mp4; codecs="avc1')
    assert media.playback_hint("apcn") is None  # ProRes: «descárgalo»
    assert media.playback_hint(None) is None


# --- what the bytes say they are ---------------------------------------------------


@pytest.mark.parametrize(
    ("head", "proven"),
    [
        (b"\xff\xd8\xff\xe0" + b"\0" * 8, "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 4, "image/png"),
        (b"RIFF\0\0\0\0WEBPVP8 ", "image/webp"),
        (b"II*\x00" + b"\0" * 8, "image/x-adobe-dng"),
        (b"\0\0\0\x18ftypheic" + b"\0" * 4, "image/heic"),
        (b"\0\0\0\x14ftypqt  " + b"\0" * 4, "video/quicktime"),
        (b"\0\0\0\x18ftypisom" + b"\0" * 4, "video/mp4"),
        (b"MZ\x90\x00" + b"\0" * 8, None),
    ],
)
def test_the_first_bytes_prove_a_type(head, proven):
    assert media.sniff(head) == proven


def test_a_renamed_executable_is_not_a_video_by_being_said_to_be_one():
    assert not media.sniff_matches("video/mp4", media.sniff(b"MZ\x90\x00" + b"\0" * 8))
    assert not media.sniff_matches("video/mp4", "image/jpeg")
    assert media.sniff_matches("video/quicktime", "video/mp4")
    assert media.sniff_matches("image/heif", "image/heic")


# --- keys -----------------------------------------------------------------------


def test_a_media_key_names_its_tenant_first_and_its_segment_second():
    key = media.media_key("t-1", "abc", "video/quicktime")
    assert key == "t-1/media/abc.mov"
    assert media.is_media_key(key) and media.tenant_of_key(key) == "t-1"
    poster = media.poster_key("t-1", "abc", "image/jpeg")
    assert poster == "t-1/media-poster/abc.jpg" and media.is_media_key(poster)
    # A document key is NOT media: the account deletion sends it to the other bucket.
    assert not media.is_media_key("t-1/documentos/x.pdf")
    assert media.tenant_of_key("t-1/documentos/x.pdf") is None


def test_the_kinds_and_their_types():
    assert media.kind_of("image/jpeg") is media.MediaKind.PHOTO
    assert media.kind_of("VIDEO/MP4; codecs=x") is media.MediaKind.VIDEO
    assert media.kind_of("application/pdf") is None


def test_a_filename_cannot_break_a_header():
    assert media.safe_filename('a"b\r\nc/d.mp4') == "abcd.mp4"
    assert media.safe_filename("") == "archivo"
    assert len(media.safe_filename("x" * 500)) == 200


@pytest.mark.parametrize(
    ("n", "es", "en"),
    [
        (1_500_000_000, "1,5 GB", "1.5 GB"),
        (500 * MB, "500 MB", "500 MB"),
        (25 * GB, "25 GB", "25 GB"),
        (999, "999 B", "999 B"),
    ],
)
def test_bytes_are_worded_in_decimal_units_in_each_language(n, es, en):
    assert media.human_bytes(n, "es") == es
    assert media.human_bytes(n, "en") == en


# --- the migration speaks the domain's words ------------------------------------------


def _migration_constant(name: str):
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} is not in the migration")


def test_the_migrations_types_are_the_domains():
    assert set(_migration_constant("_TYPES")) == set(media.PHOTO_TYPES) | set(media.VIDEO_TYPES)
    assert set(_migration_constant("_KINDS")) == {k.value for k in media.MediaKind}
    assert _migration_constant("_POSTER_MAX_BYTES") == media.POSTER_MAX_BYTES
    biggest = max(max(v.photo_max_bytes, v.video_max_bytes) for v in MEDIA_FILE_LIMITS.values())
    assert _migration_constant("_MAX_FILE_BYTES") == biggest


# --- the plan numbers (the owner's decisions of 2026-10-02) --------------------------


def test_the_owners_numbers():
    assert [limits_for(p).media_storage_bytes for p in Plan] == [
        1 * GB,
        25 * GB,
        150 * GB,
        250 * GB,
    ]
    assert [limits_for(p).media_download_bytes_per_month for p in Plan] == [
        500 * MB,
        10 * GB,
        30 * GB,
        40 * GB,
    ]
    assert MEDIA_FILE_LIMITS[Plan.FREE].video_max_bytes == 500 * MB
    assert all(MEDIA_FILE_LIMITS[p].video_max_bytes == 4 * GB for p in Plan if p != Plan.FREE)
    assert MEDIA_FILE_LIMITS[Plan.FREE].photo_max_bytes == 100 * MB
    assert all(MEDIA_FILE_LIMITS[p].photo_max_bytes == 200 * MB for p in Plan if p != Plan.FREE)


def test_the_ladder_is_monotonic():
    ladder = sorted(Plan, key=lambda p: int(PLAN_INFO[p]["order"]))
    for low, high in itertools.pairwise(ladder):
        assert limits_for(high).media_storage_bytes >= limits_for(low).media_storage_bytes
        assert (
            limits_for(high).media_download_bytes_per_month
            >= limits_for(low).media_download_bytes_per_month
        )
        for kind in ("photo", "video"):
            assert media_file_max(high, kind) >= media_file_max(low, kind)


def test_a_kind_that_is_not_one_raises():
    with pytest.raises(ValueError):
        media_file_max(Plan.PRO, "audio")


def test_the_addon_adds_capacity_in_blocks_of_50_gb_with_volume_pricing():
    assert STORAGE_ADDON_BLOCK_BYTES == 50 * GB
    assert Plan.FREE not in STORAGE_ADDON_PLANS  # decision D10
    # +50 GB 2 €, +200 GB 7 €, +1 TB 25 € — and the year is ten months.
    assert storage_addon_cents(1) == 200
    assert storage_addon_cents(4) == 700
    assert storage_addon_cents(20) == 2500
    assert storage_addon_cents(1, "year") == 2000
    assert storage_addon_cents(4, "year") == 7000
    assert storage_addon_cents(20, "year") == 25000
    assert storage_addon_cents(0) == 0
    assert storage_capacity(Plan.BASIC, 2 * STORAGE_ADDON_BLOCK_BYTES) == 125 * GB
    # A negative extra never shrinks the plan's own capacity.
    assert storage_capacity(Plan.BASIC, -5) == 25 * GB
