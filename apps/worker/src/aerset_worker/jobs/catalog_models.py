# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE CATALOGUE'S 3D MODELS: the worker turns what the owner uploaded into
what the product serves (issue #273).

The panel puts the author's glTF binary in the catalogue bucket and leaves the
row `queued`; this pass takes each queued row, runs `gltf-transform optimize`
on it — meshopt geometry, WebP textures capped at 2k, the recipe measured by
hand on 2026-09-18 (12,7 MB → 1,67 MB, every vertex kept) — uploads the
derivative beside the source and sets `ready`. Anything else is `failed` with
the tool's own words in `model_error`, never a row left `queued` for ever.

## Why here and not in the panel

The optimisation is CPU-bound Node work (the encoder is WebAssembly, the
textures go through `sharp`): a couple of seconds on a laptop, twenty under
the panel pod's CPU reservation — and it is the panel that faces the internet.
The worker already runs a subprocess for the DJI records and is the process
built to wait. The price is the `gltf` stage of its Dockerfile: Node and the
CLI inside a Python image.

## The optimiser is INJECTED

`optimize(src, dst)` is a parameter so the test drives the whole pass — claim,
store, row, failure — without Node on the machine. The real one is
`run_gltf_transform`, a subprocess with a timeout, and it is the ONLY thing in
this module that knows the tool's name.

## The nose is MEASURED on the source, beside the optimisation

`glb_nose.detect_nose_yaw` reads the uncompressed source — the derivative is
meshopt-compressed and unreadable to a stdlib parser — and the pass writes the
quarter turn it proposes into `model_yaw_auto_deg`. A file that says nothing
(too little lean, a Draco source) leaves it NULL and the row is `ready` all
the same: the proposal is a convenience, the derivative is the product. A
detector that RAISES is logged and treated as «nothing», never as a failed
row, for the same reason.

## A re-upload while a pass is running

The row's `model_source_path` is the guard: the `UPDATE` that marks `ready`
carries `AND model_source_path = :src`, so a source replaced under a running
pass is not overwritten by a derivative of the old one — the new source is
still `queued` and the next pass takes it.
"""

from __future__ import annotations

import asyncio
import secrets
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.catalog_models3d import (
    OPTIMIZE_ARGS,
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_READY,
    derived_key,
    is_glb,
)
from aerset_domain.persistence.storage import get_storage
from aerset_worker.glb_nose import NoseReading, detect_nose_yaw
from aerset_worker.settings import get_settings

log = structlog.get_logger()

Optimizer = Callable[[Path, Path], Awaitable[None]]
NoseDetector = Callable[[bytes], NoseReading | None]

#: A 60 MB source with 4k textures takes tens of seconds; five minutes is an
#: order of magnitude of headroom so a hung encoder cannot stall the queue.
TIMEOUT_S = 300
#: Rows per pass. The queue is one owner uploading by hand, so this is a belt.
MAX_PER_RUN = 8

_CLAIM = text(
    "SELECT CAST(id AS text) AS id, model_source_path FROM equipment_models "
    "WHERE model_status = :queued AND model_source_path IS NOT NULL "
    "ORDER BY id LIMIT 1"
)
_READY = text(
    "UPDATE equipment_models SET model_path = :k, model_status = :ready, model_error = NULL, "
    "model_yaw_auto_deg = :auto "
    "WHERE id = CAST(:id AS uuid) AND model_source_path = :src"
)
_FAILED = text(
    "UPDATE equipment_models SET model_status = :failed, model_error = :e "
    "WHERE id = CAST(:id AS uuid) AND model_source_path = :src"
)


async def run_gltf_transform(src: Path, dst: Path) -> None:
    """`gltf-transform optimize src dst …`, the recipe of `OPTIMIZE_ARGS`."""
    binary = get_settings().gltf_transform_binary
    if not binary:
        raise RuntimeError("no glTF optimiser configured (GLTF_TRANSFORM_BINARY is empty)")
    process = await asyncio.create_subprocess_exec(
        binary,
        "optimize",
        str(src),
        str(dst),
        *OPTIMIZE_ARGS,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=TIMEOUT_S)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError(f"gltf-transform: sin respuesta en {TIMEOUT_S} s") from None
    if process.returncode:
        tail = (stderr or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RuntimeError(f"gltf-transform salió con {process.returncode}: {' | '.join(tail)}")
    head = await asyncio.to_thread(_first_bytes, dst)
    if head is None or not is_glb(head):
        raise RuntimeError("gltf-transform no dejó un .glb")


def _nose_of(data: bytes, detect: NoseDetector, model_id: str) -> int | None:
    """The proposed quarter turn, or `None` — and a detector that blows up is a
    line in the log, not a failed row."""
    try:
        reading = detect(data)
    except Exception:
        log.exception("catalog_model_nose_unreadable", model_id=model_id)
        return None
    if reading is None:
        log.info("catalog_model_nose_unreadable", model_id=model_id, reason="not parsed")
        return None
    log.info(
        "catalog_model_nose",
        model_id=model_id,
        yaw_deg=reading.yaw_deg,
        lean=reading.lean,
        low_lean=reading.low_lean,
        high_lean=reading.high_lean,
        angle_deg=reading.angle_deg,
    )
    return reading.yaw_deg


def _first_bytes(path: Path) -> bytes | None:
    """The magic of the file the optimiser left, or `None` when it left none.
    A plain function so the async runner does not touch the disk itself."""
    if not path.exists():
        return None
    with path.open("rb") as fh:
        return fh.read(4)


async def optimize_catalog_models(
    *,
    factory: async_sessionmaker,
    optimize: Optimizer | None = None,
    detect: NoseDetector | None = None,
) -> dict:
    """One pass over the queue. Returns what it did, for `job_runs.detail`."""
    optimize = optimize or run_gltf_transform
    detect = detect or detect_nose_yaw
    settings = get_settings()
    # The store is built HERE, in the function that uses it, and the bucket is
    # passed as the bare setting: `test_storage_identities.py` attributes every
    # `storage.get`/`storage.put` below to the catalogue family by reading this
    # call's keyword VALUE, and an `or None` around it is a `BoolOp` the reader
    # refuses to guess through (rightly — a reader that guessed would be the one
    # that attributed the wrong bucket). `get_storage` already treats an empty
    # bucket as an error under `gcs` and ignores it under `local`.
    storage = get_storage(
        settings.storage_backend,
        local_dir=settings.catalog_local_dir,
        gcs_bucket=settings.catalog_bucket,
    )
    ready = failed = 0
    seen: set[str] = set()
    for _ in range(MAX_PER_RUN):
        async with factory() as session:
            row = (await session.execute(_CLAIM, {"queued": STATUS_QUEUED})).first()
        if row is None or row.id in seen:
            break
        seen.add(row.id)
        try:
            data = await storage.get(row.model_source_path)
            with tempfile.TemporaryDirectory() as folder:
                src = Path(folder) / "source.glb"
                dst = Path(folder) / "web.glb"
                src.write_bytes(data)
                await optimize(src, dst)
                out = dst.read_bytes()
            # The derivative's token is the source's PLUS a fresh suffix per
            # pass, never the source's alone. Measured in stg on 2026-09-20,
            # re-queuing a row to rebuild it with a new recipe: writing
            # `web-<token>.glb` over the object already there is an OVERWRITE,
            # and in GCS an overwrite needs `storage.objects.delete`, which
            # `aersetCatalogModelBuilder` does not hold on purpose (#273:
            # the worker creates and never deletes in the catalogue) — a 403
            # and the row `failed`. On a laptop the store is a directory and
            # simply overwrote, which is why it was not seen. The previous
            # derivative stays behind as an orphan the sweep denounces and
            # the panel can delete from `/almacen`.
            source_token = row.model_source_path.rsplit("source-", 1)[-1].removesuffix(".glb")
            key = derived_key(row.id, f"{source_token}-{secrets.token_hex(4)}")
            await storage.put(key, out, "model/gltf-binary")
            auto_yaw = _nose_of(data, detect, row.id)
            async with factory() as session:
                result = await session.execute(
                    _READY,
                    {
                        "k": key,
                        "ready": STATUS_READY,
                        "auto": auto_yaw,
                        "id": row.id,
                        "src": row.model_source_path,
                    },
                )
                await session.commit()
            if result.rowcount == 0:
                # The source moved under us: the derivative we just made is of a
                # file nobody points at any more. Leave it; the sweep reports it.
                log.warning("catalog_model_superseded", model_id=row.id, key=key)
                continue
            ready += 1
            log.info(
                "catalog_model_ready",
                model_id=row.id,
                key=key,
                bytes_in=len(data),
                bytes_out=len(out),
                yaw_auto_deg=auto_yaw,
            )
        except Exception as exc:
            failed += 1
            log.exception("catalog_model_failed", model_id=row.id)
            async with factory() as session:
                await session.execute(
                    _FAILED,
                    {
                        "failed": STATUS_FAILED,
                        "e": str(exc)[:500],
                        "id": row.id,
                        "src": row.model_source_path,
                    },
                )
                await session.commit()
    return {"ready": ready, "failed": failed}
