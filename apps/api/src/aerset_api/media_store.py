# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MEDIA bucket, from the API's side (ADR-060, issue #383).

**No byte of a photo or a video crosses this process.** What the API does against
the bucket is: open a RESUMABLE upload session the browser then uploads to
directly, read an object's metadata and the first bytes of its header (to prove
what it is and to read a video's `moov`), sign a short-lived V4 URL the browser
downloads from directly, write a client-drawn POSTER (a thumbnail, ≤256 KiB) and
delete. Those are the five verbs `aersetMediaApi` grants in
`infra/gcp/storage.sh`, plus `signBlob` in pro, where Workload Identity leaves no
private key in the pod.

## The upload session and its length

The session is opened with the JSON API's resumable upload carrying
`X-Upload-Content-Length` = the declared size, which GCS ENFORCES: an upload that
sends more bytes than announced is refused by the bucket itself, before any
finish call. It is the same frontier `x-goog-content-length-range` draws on a
signed policy, pinned to one exact length instead of a range — and the declared
size has just passed the plan's per-file maximum and the studio's free room
(`tenancy.enforce_media_upload`). The finish call still reads the REAL size from
the object and refuses a mismatch: a promise and its proof are two checks.

The session URL is itself the credential (an `upload_id`), valid for a week on
GCS's side; the reservation that backs it in our database lives
`media.RESERVATION_TTL`.

## Local development

With `STORAGE_BACKEND=local` the files live under `media_local_dir`, and the
"session URL" and the "signed URL" point at two development-only routes of this
API (`routes/media.py::_local_*`) reached through the web's BFF. They refuse
outside `ENVIRONMENT=local`: in a cluster, bytes through a pod is exactly what
ADR-060 forbids.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import structlog

from aerset_api.config import get_settings

log = structlog.get_logger()


@dataclass(frozen=True)
class ObjectStat:
    size: int
    content_type: str | None


class MediaStore(Protocol):
    async def open_upload(self, key: str, content_type: str, size: int, origin: str) -> str: ...

    async def stat(self, key: str) -> ObjectStat | None: ...

    async def read_range(self, key: str, start: int, end: int) -> bytes: ...

    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    async def signed_url(
        self, key: str, *, ttl_s: int, filename: str, inline: bool, content_type: str
    ) -> str: ...

    async def delete(self, key: str) -> None: ...


def _disposition(filename: str, inline: bool) -> str:
    kind = "inline" if inline else "attachment"
    ascii_name = filename.encode("ascii", "ignore").decode() or "archivo"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


class GcsMediaStore:
    """Google Cloud Storage. The client is synchronous: every call off the loop."""

    def __init__(self, bucket: str) -> None:
        from google.cloud import storage

        self._client = storage.Client()
        self._bucket = self._client.bucket(bucket)

    async def open_upload(self, key: str, content_type: str, size: int, origin: str) -> str:
        blob = self._bucket.blob(key)
        return await asyncio.to_thread(
            lambda: blob.create_resumable_upload_session(
                content_type=content_type, size=size, origin=origin
            )
        )

    async def stat(self, key: str) -> ObjectStat | None:
        blob = self._bucket.get_blob  # bound, so the lambda stays cheap

        found = await asyncio.to_thread(lambda: blob(key))
        if found is None:
            return None
        return ObjectStat(size=int(found.size or 0), content_type=found.content_type)

    async def read_range(self, key: str, start: int, end: int) -> bytes:
        b = self._bucket.blob(key)
        return await asyncio.to_thread(lambda: b.download_as_bytes(start=start, end=end))

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        b = self._bucket.blob(key)
        await asyncio.to_thread(lambda: b.upload_from_string(data, content_type))

    async def signed_url(
        self, key: str, *, ttl_s: int, filename: str, inline: bool, content_type: str
    ) -> str:
        def _sign() -> str:
            from google.auth.transport.requests import Request
            from google.oauth2 import service_account

            blob = self._bucket.blob(key)
            creds: Any = self._client._credentials
            kwargs: dict = {}
            if not isinstance(creds, service_account.Credentials):
                # Workload Identity: no private key in the pod, so the signature is
                # asked of IAM (`signBlob`) on the account's own name.
                if not creds.valid:
                    creds.refresh(Request())
                kwargs = {
                    "service_account_email": creds.service_account_email,
                    "access_token": creds.token,
                }
            return blob.generate_signed_url(
                version="v4",
                expiration=timedelta(seconds=ttl_s),
                method="GET",
                response_disposition=_disposition(filename, inline),
                response_type=content_type,
                **kwargs,
            )

        return await asyncio.to_thread(_sign)

    async def delete(self, key: str) -> None:
        from google.api_core import exceptions as gcs_errors

        b = self._bucket.blob(key)
        try:
            await asyncio.to_thread(b.delete)
        except gcs_errors.NotFound:
            return


#: The development-only door's token lifetime and key. Local only, so the key is
#: derived from a constant: there is nothing to protect on a laptop beyond not
#: letting one studio's link open another studio's file by guessing an id.
_LOCAL_SECRET = b"aerset-local-media"


def local_token(key: str, expires: int) -> str:
    mac = hmac.new(_LOCAL_SECRET, f"{key}|{expires}".encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{mac[:32]}"


def local_token_ok(key: str, token: str) -> bool:
    try:
        expires_s, _ = token.split(".", 1)
        expires = int(expires_s)
    except ValueError:
        return False
    return expires > time.time() and hmac.compare_digest(local_token(key, expires), token)


class LocalMediaStore:
    """Files under a directory, for a laptop. The URLs go through the dev door."""

    def __init__(self, root: str) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        p = (self._root / key).resolve()
        if not str(p).startswith(str(self._root.resolve())):
            raise ValueError("clave de media fuera de la raíz")
        return p

    async def open_upload(self, key: str, content_type: str, size: int, origin: str) -> str:
        item = key.rsplit("/", 1)[-1].split(".", 1)[0]
        return f"/studio/api/medios/local/subida/{item}"

    async def stat(self, key: str) -> ObjectStat | None:
        p = self.path(key)
        if not p.is_file():
            return None
        return ObjectStat(size=p.stat().st_size, content_type=None)

    async def read_range(self, key: str, start: int, end: int) -> bytes:
        with self.path(key).open("rb") as f:
            f.seek(start)
            return f.read(end - start + 1)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    async def signed_url(
        self, key: str, *, ttl_s: int, filename: str, inline: bool, content_type: str
    ) -> str:
        token = local_token(key, int(time.time()) + ttl_s)
        mode = "inline" if inline else "attachment"
        return f"/studio/api/medios/local/fichero?k={quote(key)}&t={token}&m={mode}"

    async def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)


def get_media_store() -> MediaStore:
    """The store for this environment, or a `RuntimeError` naming what is missing."""
    settings = get_settings()
    if settings.storage_backend == "gcs":
        if not settings.media_bucket:
            raise RuntimeError("STORAGE_BACKEND=gcs necesita MEDIA_BUCKET para la biblioteca")
        return GcsMediaStore(settings.media_bucket)
    return LocalMediaStore(settings.media_local_dir)
