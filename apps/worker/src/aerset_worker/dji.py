# SPDX-License-Identifier: AGPL-3.0-or-later
"""Running `dji-log`, and telling its four ways of failing apart (#242, #243).

This module is the FRONTIER with a third-party binary, and it is the whole of
it: nothing else in the product runs a subprocess, and nothing else knows that
`dji-log` exists. What comes out of here is either JSON plus JPEGs, or an
`InvalidDjiLog` carrying a key from the catalogue.

## Why a subprocess and not a binding

`dji-log-parser` is a Rust crate (MIT, 0.5.7). The three ways of using it were
weighed against the runners this repository actually has:

- **A Python binding (PyO3/maturin)** would put a Rust toolchain in the worker's
  image and a compilation step in a release that today is `uv sync --frozen`
  over wheels. Multi-arch (the VM is amd64, the Mac is arm64), so twice.
- **A service of its own** is a fourth deployment, its own HTTPRoute, its own
  probes and its own secret, for a program that runs for two seconds a handful
  of times a day.
- **The CLI, pinned by version and verified by sha256**, is one `curl` in a
  `Dockerfile` and no build step at all. See `apps/worker/Dockerfile`, where
  the licence and the arithmetic are written down.

The price is written where it is paid: a subprocess communicates by exit code
and by prose on stderr, so the classification below is TEXTUAL and can go stale
if the upstream messages change. That is why `is_a_dji_outage` matches on
several independent forms rather than one sentence, and why an unrecognised
failure comes out as `dji.unreadable_output` and never as «your file is bad».

## THE CLI RUNS TWICE, and that costs two keychain requests

Measured against `dji-log-cli/src/main.rs` at v0.5.7: the JSON exporter emits
EITHER the normalized frames OR the raw records (`--raw`), never both, and the
run fetches a keychain before it can read a byte. Everything the summary needs
is in the frames; what only the raw records carry is the PILOT's position
(`RCGPS`/`AppGPS`, which `records_to_frames` drops), the flight controller's
firmware, and the severity of the app warnings — the frames merge `AppWarn` and
`AppSeriousWarn` into one string.

So: two runs, two keychains. The alternative — deriving the frames ourselves out
of the raw records — is re-implementing the library's normalisation in Python
and letting it drift from the parser that produced the file. **The second run is
therefore OPTIONAL and its failure is not fatal**: a record that decrypted must
not be lost over the second half of the reading, and `parse_dji_log` already
names the three things that go missing.

## What travels to DJI, and what does not

Nothing of the flight. The CLI uploads the ALREADY-ENCRYPTED key material the
log carries in its own header and gets AES keys back; the decryption happens on
this machine (issue #242, measured over 34 real imports). That is why ADR-026's
«the file is not stored anywhere» survives intact, and it is what the consent
sentence on the screen is allowed to say.
"""

from __future__ import annotations

import asyncio
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path

import structlog

from aerset_domain.djilog import InvalidDjiLog
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal

log = structlog.get_logger(__name__)

#: How long one record may take. Measured by the owner: 0,88 s of network for the
#: keychain plus a parse of a 4 MB file. Ninety seconds is two orders of
#: magnitude of headroom, and it exists so a hung subprocess cannot stall the
#: whole worker — the scheduler is a singleton and this job runs on its loop.
TIMEOUT_S = 90

#: The version byte of the log's own prefix, at offset 10 of a 12-byte header
#: (`layout/prefix.rs`: `u64` offset, `u16` length, `u8` version). It is NOT
#: encrypted — measured over the owner's thirty-five records, all of them v14 —
#: so it can be read without a keychain, which is what lets an unsupported
#: format be NAMED instead of reported as a generic failure.
_PREFIX = struct.Struct("<QHB")

#: The first version whose records travel encrypted. Below it there is no
#: keychain request and therefore nothing that can be revoked.
FIRST_ENCRYPTED_VERSION = 13


@dataclass(frozen=True)
class DjiCliOutput:
    """What one record produced. `raw` is empty when the second run failed."""

    frames: bytes
    raw: bytes = b""
    #: `(slot, bytes)`, slot starting at 1, in the order the CLI wrote them.
    photos: list[tuple[int, bytes]] = field(default_factory=list)
    #: How many keychain requests this cost. It is what the job counts against
    #: the rate limit, so it is measured rather than assumed to be two.
    keychain_calls: int = 0


def read_format_version(data: bytes) -> int | None:
    """The format version of a DJI record, from its own unencrypted prefix.

    `None` when the file is too short or the byte is not a plausible version —
    reading garbage as a version would produce a refusal that names a number
    nobody wrote.
    """
    if len(data) < _PREFIX.size:
        return None
    _, _, version = _PREFIX.unpack_from(data, 0)
    return version if 1 <= version <= 99 else None


#: The shapes of «DJI did not hand over the keys». Several independent ones on
#: purpose: `error.rs` at 0.5.7 turns a 403 into `ApiKeyError` («Invalid Api
#: Key»), any other status into `NetworkRequestStatus(u16)` and anything else
#: into `NetworkConnection`, plus `ApiError(msg)` for a non-zero result code —
#: and the day upstream rewords one of them, matching a single sentence would
#: start calling an outage a corrupt file.
_OUTAGE_FORMS = (
    "unable to fetch keychain",
    "invalid api key",
    "network connection error",
    "request request status error",
    "dji api error",
    "missing keychain data",
)

#: The shapes of «this file is not a format we read». `Unable to parse file`
#: comes from `DJILog::from_bytes`, the other two from records/frames.
_UNSUPPORTED_FORMS = (
    "unable to parse file",
    "unable to parse records",
    "unable to parse frames",
    "keychain is required",
    "missing auxilliary data",
)


def is_a_dji_outage(stderr: str) -> bool:
    return any(form in stderr.lower() for form in _OUTAGE_FORMS)


def is_an_unsupported_format(stderr: str) -> bool:
    return any(form in stderr.lower() for form in _UNSUPPORTED_FORMS)


async def _run(binary: str, args: list[str], cwd: Path) -> tuple[int, str]:
    """The subprocess, and NOTHING of its stdout is kept.

    The CLI writes its JSON to a file (`-o`) rather than to stdout on purpose:
    a 1,6 MB payload through a pipe is a buffer to size and a second copy of a
    person's flight in this process's memory. What is read here is the exit code
    and stderr, which is where the panic goes.
    """
    process = await asyncio.create_subprocess_exec(
        binary,
        *args,
        cwd=str(cwd),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=TIMEOUT_S)
    except TimeoutError:
        process.kill()
        await process.wait()
        return -1, "timeout"
    return process.returncode or 0, (stderr or b"").decode("utf-8", "replace")


def _refuse(stderr: str, version: int | None, locale: Locale) -> None:
    """One of three keys, and the third is the honest one.

    The order matters: DJI not answering is checked FIRST, because an outage
    that got classified as a bad format would tell a pilot their record is
    unreadable when the only thing that happened is that a third party had a bad
    minute — and that sentence is not recoverable, they would stop trying.

    **It RAISES rather than returning the exception**, which reads worse and is
    the right shape: `test_error_codes.py` and `test_refusal_catalogue.py` walk
    `raise` nodes looking for a literal `code=`, so a refusal built here and
    thrown by the caller is a keyed refusal no sweep can see — and one nobody
    would miss the day it lost its key. Same shape as `_raise_the_clash` in
    `routes/clients.py`, whose own docstring makes the argument.
    """
    if is_a_dji_outage(stderr):
        raise InvalidDjiLog(refusal("dji.unavailable", locale), code="dji.unavailable")
    if is_an_unsupported_format(stderr):
        raise InvalidDjiLog(
            refusal("dji.unsupported_version", locale, version=version if version else "?"),
            code="dji.unsupported_version",
        )
    # Neither theirs nor the pilot's: ours. Saying so is the whole point of the
    # third key — blaming either of the other two would send somebody to fix
    # something that is not broken.
    raise InvalidDjiLog(refusal("dji.unreadable_output", locale), code="dji.unreadable_output")


async def run_dji_log(
    record: Path,
    *,
    api_key: str,
    version: int | None = None,
    binary: str = "dji-log",
    workdir: Path | None = None,
    locale: Locale = DEFAULT_LOCALE,
) -> DjiCliOutput:
    """Decrypt and read one record. Raises `InvalidDjiLog` and nothing else.

    `api_key` is read from the environment by the caller and **is never logged,
    never written to a file and never passed anywhere but this argument**. It
    travels on the command line because that is the only interface the CLI
    offers; the process list of the worker's own container is the exposure, and
    it is the same one every `--api-key` flag in the world has.

    `version` comes from the CALLER, which already has the bytes in memory
    (`read_format_version`). Re-reading the file here to get one byte would be a
    blocking read inside the scheduler's loop for a datum the caller measured
    two lines earlier.
    """
    work = workdir or record.parent

    if version is not None and version >= FIRST_ENCRYPTED_VERSION and not api_key:
        # No key, so nothing can be decrypted and nothing was attempted. It is
        # OUR configuration and not DJI's outage, and the log says so — but what
        # the pilot reads is the same sentence, because from where they stand
        # the two are indistinguishable and the advice is the same.
        log.error("dji_api_key_missing", version=version)
        raise InvalidDjiLog(refusal("dji.unavailable", locale), code="dji.unavailable")

    frames = work / "frames.json"
    raw = work / "raw.json"
    photo_pattern = work / "photo%d.jpeg"

    # Run 1: the frames, plus the embedded JPEGs in the same pass. The image
    # exporter reads the RECORDS, which this run has already decrypted, so the
    # photos cost nothing extra — asking for them in the `--raw` run instead
    # would work just as well and would put them behind the run that is allowed
    # to fail.
    code, stderr = await _run(
        binary,
        [
            "--api-key",
            api_key,
            "--output",
            str(frames),
            "--images",
            str(photo_pattern),
            str(record),
        ],
        work,
    )
    if code != 0 or not frames.exists():
        log.error("dji_log_failed", stage="frames", code=code, stderr=stderr[-400:])
        _refuse(stderr, version, locale)

    # Run 2: the raw records. **Its failure is not fatal** — see the module's
    # header for the three things that go missing and nothing else.
    code, stderr = await _run(
        binary, ["--api-key", api_key, "--raw", "--output", str(raw), str(record)], work
    )
    keychain_calls = 2
    raw_bytes = b""
    if code == 0 and raw.exists():
        raw_bytes = await asyncio.to_thread(raw.read_bytes)
    else:
        log.warning("dji_log_raw_failed", code=code, stderr=stderr[-400:])

    photos = await asyncio.to_thread(_collect_photos, work)
    frames_bytes = await asyncio.to_thread(frames.read_bytes)

    return DjiCliOutput(
        frames=frames_bytes,
        raw=raw_bytes,
        photos=photos,
        keychain_calls=keychain_calls,
    )


def _collect_photos(work: Path) -> list[tuple[int, bytes]]:
    """The JPEGs the CLI wrote, in slot order. Sync on purpose: it is called
    through `to_thread`, because reading four files off a disk inside the
    scheduler's loop is exactly the kind of stall a singleton worker cannot
    afford."""
    out: list[tuple[int, bytes]] = []
    for slot in range(1, 5):
        candidate = work / f"photo{slot}.jpeg"
        if candidate.exists():
            out.append((slot, candidate.read_bytes()))
    return out


def binary_is_available(binary: str = "dji-log") -> bool:
    """Is the CLI in this image at all?

    Used by the test suite to skip rather than fail, and by the job to say so
    ONCE at ERROR instead of failing every queued import with a message that
    names DJI for something DJI did not do.
    """
    if os.sep in binary:
        return Path(binary).exists()
    from shutil import which

    return which(binary) is not None
