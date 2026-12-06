# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE 3D MODEL OF A CATALOGUE AIRCRAFT: what the panel accepts, what the worker
makes of it, and the doorbell between the two (issue #273).

Three processes touch one row of `equipment_models`, and each owns one third:

- **The back office** takes the file the owner downloaded — a glTF binary as the
  author exported it, uncompressed textures and all — puts it in the catalogue
  bucket under `catalog/{model_id}/model/source-{uuid}.glb`, writes the three
  CREDIT fields, sets `model_status = 'queued'` and rings `NOTIFY_CHANNEL`.
- **The worker** answers the doorbell (and sweeps every `CATALOG_MODEL_SWEEP_S` as the safety
  net, the shape of `dji_import`), runs the optimisation that was measured by hand
  on 2026-09-18 — meshopt geometry, WebP textures at 2k, 12,7 MB → 1,67 MB with
  the same vertices — uploads the derivative next to the source and sets `ready`.
  A failure is `failed` with its reason in `model_error`, never a row left
  `queued` for ever.
- **The API** serves the DERIVATIVE only (`GET /v1/equipment-models/{id}/model`)
  and publishes the credit; the source never leaves the bucket.

## The credit is the licence's, and OWN WORK has none (amended 2026-09-19)

The first version required the three credit fields at upload. The owner's
objection was exact: «si yo modelo en Blender un dron no tengo por qué atribuir
a nadie». So the credit is OPTIONAL — a row with none is the owner's own work
and the screens print no author under it — and what stays mechanical is the
obligation itself: an ATTRIBUTION licence (`CC BY…`) names an author, or the
upload is refused. Migration 0135 writes that as a CHECK. A model with a credit
is somebody else's work under a licence that demands the author be named
wherever the work is shown, the PNOA discipline; the API publishes the fields
beside `has_model` and a screen prints them when they are there.

## The yaw is CHOSEN or DETECTED, and the row tells the two apart

`model_yaw_deg` is what a person chose in the panel by looking at the viewer,
NULL when nobody did. `model_yaw_auto_deg` is what the worker measured on the
file (`aerset_worker.glb_nose`): the underslung mass — camera, gimbal — sits
forward and the battery sits high and aft, so the vector from the top band's
centroid to the bottom band's points at the nose. The API serves the chosen
one, else the detected one, else 0 (`effective_yaw`). Editing any of this
never re-optimises: the derivative does not depend on the credit or the yaw.

## `model_status` is a SMALL state machine, and NULL is «no model»

`queued` → `ready` | `failed`. NULL means the row has no model at all, which is
the normal state of the catalogue. `model_path` is non-null exactly when `ready`,
and the CHECK of migration 0134 says so, so a screen can trust `ready` alone.
"""

from __future__ import annotations

#: The doorbell the panel rings after the `INSERT`/`UPDATE` commits and the worker
#: `LISTEN`s on. A channel of its own — not `flight_import`'s — so that a mass
#: import of flights never wakes the optimiser and the other way round.
NOTIFY_CHANNEL = "catalog_model"

#: The safety net when the doorbell is missed (a worker restarting as the owner
#: uploads). Sixty seconds, like the two flight queues.
CATALOG_MODEL_SWEEP_S = 60

STATUS_QUEUED = "queued"
STATUS_READY = "ready"
STATUS_FAILED = "failed"
STATUSES = (STATUS_QUEUED, STATUS_READY, STATUS_FAILED)

#: What the panel accepts. A `.glb` is one file and is what Sketchfab and Blender
#: export; a `.gltf` with side-car buffers is several files and is refused with
#: the sentence that says so, rather than stored half.
ALLOWED_TYPES = {"model/gltf-binary": ".glb"}
#: The first source measured was 12,7 MB; the author's own export of a detailed
#: airframe with 4k textures can be four times that. 64 MB is the ceiling and
#: it is a frontier, not a quota: nothing counts it.
MAX_SOURCE_BYTES = 64 * 1024 * 1024

#: The four glTF magic bytes. Checked on the server because a browser's
#: `content_type` is what the client claims (`.glb` often arrives as
#: `application/octet-stream`).
GLB_MAGIC = b"glTF"

#: The yaw a file may need so its nose points to +Z. Chosen in the panel by
#: looking at the viewer, or detected by the worker; a quarter turn is what a
#: modeller's axis convention ever costs.
YAW_CHOICES = (0, 90, 180, 270)

#: The licences that demand the author be named wherever the work is shown, by
#: the prefix of the label the panel stores (`CC BY 4.0`, `CC BY-SA 4.0`,
#: `CC BY-NC 4.0`). CC0 and «own work» do not.
ATTRIBUTION_LICENCE_PREFIX = "CC BY"


def credit_problem(author: str | None, licence: str | None, source_url: str | None) -> str | None:
    """Why a credit cannot be stored, in the panel's words — or `None`.

    Three fields, each optional, and one rule between them: an attribution
    licence without an author is a credit that cannot be printed, and a source
    link has to be a page (https). Everything empty is own work and is fine.
    """
    if licence and licence.upper().startswith(ATTRIBUTION_LICENCE_PREFIX) and not author:
        return (
            f"La licencia «{licence}» exige nombrar al autor donde se enseña el modelo: "
            "pon el autor, o deja la licencia vacía si el modelo es tuyo."
        )
    if source_url and not source_url.startswith("https://"):
        return "El enlace a la obra tiene que ser https://"
    return None


def effective_yaw(chosen: int | None, detected: int | None) -> int:
    """The quarter turn the viewer applies: the person's choice wins, then what
    the worker measured, then nothing."""
    if chosen is not None:
        return chosen
    if detected is not None:
        return detected
    return 0


#: What the worker asks of `gltf-transform optimize`, measured on the Mini 3 Pro
#: (2026-09-18): meshopt kept every vertex and shaved 12,7 MB to 1,67 MB with 2k
#: WebP textures; Draco made 1,17 MB but needs a 300 KB decoder served beside the
#: page, meshopt's is 30 KB inside three.js. `--texture-size` caps a 4k source.
#:
#: The default `--join` stays ON (2026-09-21): it welds every mesh sharing a
#: material into a few draw calls (three meshes for the Mini 3 Pro, 1,67 MB
#: against 2,75 un-joined). For one day it was off, so that the viewer could
#: find the propellers and spin them; the owner retired that feature — the
#: guessed rig «rompía por completo el modelo» — and the file is shown as it
#: is, so the smaller derivative wins back.
OPTIMIZE_ARGS = ("--compress", "meshopt", "--texture-compress", "webp", "--texture-size", "2048")


def source_key(model_id: str, token: str) -> str:
    """Where the author's file goes: under the model, so a purge of the model's
    folder takes both, and with a token so a re-upload never overwrites the
    object a worker may be reading."""
    return f"catalog/{model_id}/model/source-{token}.glb"


def derived_key(model_id: str, token: str) -> str:
    """Where the served derivative goes, beside its source.

    The worker passes the SOURCE's token plus a fresh suffix per pass (never
    the source's token alone): a key that repeats is an overwrite, and in GCS
    an overwrite needs `storage.objects.delete`, which the worker's catalogue
    role does not hold — measured as a 403 in stg the first time a row was
    re-queued (2026-09-20)."""
    return f"catalog/{model_id}/model/web-{token}.glb"


def is_glb(data: bytes) -> bool:
    """Whether the bytes open like a glTF binary. The first four bytes; nothing
    more is parsed here — the worker's optimiser is the one that reads it."""
    return data[:4] == GLB_MAGIC
