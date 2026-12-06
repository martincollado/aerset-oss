# SPDX-License-Identifier: AGPL-3.0-or-later
"""How long an MP3 lasts, read from its frames (#341, wave D).

The premium voice quota is counted in SECONDS of audio (`usage_events.audio_ms`),
and ElevenLabs answers a synthesis with the MP3 and nothing else about its length.
Estimating from the byte count assumes a constant bitrate and an exact header size;
counting the frames is exact for any MPEG audio Layer III stream and costs a walk over
a few hundred four-byte headers.

PURE: bytes in, milliseconds out, no I/O. Measured on 2026-10-01 against `ffprobe` on
three real ElevenLabs clips (`mp3_44100_64`): 3.018 / 3.440 / 3.520 s, matched to the
millisecond by `test_mp3.py`.
"""

from __future__ import annotations

# Bitrates in kbps by [version is MPEG1][index]; Layer III only.
_BITRATES_V1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_BITRATES_V2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_SAMPLE_RATES = {
    3: (44100, 48000, 32000),  # MPEG1
    2: (22050, 24000, 16000),  # MPEG2
    0: (11025, 12000, 8000),  # MPEG2.5
}


def _skip_id3(data: bytes) -> int:
    """The offset after an ID3v2 tag, or 0. Its size is four 7-bit «syncsafe» bytes."""
    if len(data) >= 10 and data[:3] == b"ID3":
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        footer = 10 if data[5] & 0x10 else 0
        return 10 + size + footer
    return 0


def duration_ms(data: bytes) -> int:
    """The duration of an MP3 in milliseconds; 0 when no Layer III frame is found."""
    pos = _skip_id3(data)
    samples = 0
    rate = 0
    end = len(data)
    first = True
    trim = 0
    while pos + 4 <= end:
        b1, b2 = data[pos + 1], data[pos + 2]
        if data[pos] != 0xFF or (b1 & 0xE0) != 0xE0:
            pos += 1
            continue
        version = (b1 >> 3) & 0x03  # 3 = MPEG1, 2 = MPEG2, 0 = MPEG2.5, 1 reserved
        layer = (b1 >> 1) & 0x03  # 1 = Layer III
        bitrate_index = (b2 >> 4) & 0x0F
        rate_index = (b2 >> 2) & 0x03
        if version == 1 or layer != 1 or bitrate_index in (0, 15) or rate_index == 3:
            pos += 1
            continue
        padding = (b2 >> 1) & 0x01
        rate = _SAMPLE_RATES[version][rate_index]
        if version == 3:
            bitrate = _BITRATES_V1[bitrate_index] * 1000
            length = 144 * bitrate // rate + padding
            samples += 1152
        else:
            bitrate = _BITRATES_V2[bitrate_index] * 1000
            length = 72 * bitrate // rate + padding
            samples += 576
        if first:
            first = False
            # An encoder writes an «Info»/«Xing» frame first: it carries no audio,
            # and its LAME-style tag 120 bytes later says how many samples of
            # encoder delay and padding the real frames carry. `ffprobe` subtracts
            # both, and so does this (measured: 3,500 → 3,440 s on a v4 clip).
            frame = data[pos : pos + max(length, 1)]
            tag = max(frame.find(b"Xing"), frame.find(b"Info"))
            if tag >= 0:
                samples -= 1152 if version == 3 else 576
                encoder = pos + tag + 120
                if encoder + 24 <= end and data[encoder : encoder + 4].isalnum():
                    d = data[encoder + 21 : encoder + 24]
                    trim = ((d[0] << 4) | (d[1] >> 4)) + (((d[1] & 0x0F) << 8) | d[2])
        pos += max(length, 1)
    if not rate:
        return 0
    return max(0, round((samples - trim) * 1000 / rate))
