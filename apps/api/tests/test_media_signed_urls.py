# SPDX-License-Identifier: AGPL-3.0-or-later
"""The download URL of an original lives `media.DOWNLOAD_URL_TTL_S` and no longer.

ADR-060: an original never crosses a pod, so what the API hands out IS the access —
a V4 signed URL for GCS, a token of the development door on a laptop. Both are
measured here without a bucket:

- **GCS**: the signature is asked for with `version="v4"`, `method="GET"` and an
  `expiration` of exactly the TTL the route passes; with Workload Identity (no
  private key) it goes through IAM's `signBlob` on the account's own name, which is
  what `aersetMediaApi` + `serviceAccountTokenCreator` on itself allow; and the
  original's name rides in the `Content-Disposition` in both ASCII and UTF-8.
- **local**: the token carries its own expiry and an HMAC over key + expiry, so an
  old token, a token for another key or a forged one opens nothing.
"""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

from aerset_api import media_store
from aerset_domain import media


class _Blob:
    def __init__(self, calls: list):
        self.calls = calls

    def generate_signed_url(self, **kwargs):
        self.calls.append(kwargs)
        return "https://storage.googleapis.com/signed"


def _store_with(creds) -> tuple[media_store.GcsMediaStore, list]:
    calls: list = []
    store = media_store.GcsMediaStore.__new__(media_store.GcsMediaStore)
    store._client = SimpleNamespace(_credentials=creds)
    store._bucket = SimpleNamespace(blob=lambda key: _Blob(calls))
    return store, calls


def test_the_gcs_signature_is_v4_get_and_lives_exactly_the_ttl():
    creds = SimpleNamespace(
        valid=True,
        service_account_email="aerset-api@YOUR_PROJECT.iam.gserviceaccount.com",
        token="ya29.token",
    )
    store, calls = _store_with(creds)
    url = asyncio.run(
        store.signed_url(
            "t/media/x.mp4",
            ttl_s=media.DOWNLOAD_URL_TTL_S,
            filename="Santander bahía.mov",
            inline=False,
            content_type="video/quicktime",
        )
    )
    assert url.startswith("https://")
    [kw] = calls
    assert kw["version"] == "v4"
    assert kw["method"] == "GET"
    assert kw["expiration"] == timedelta(seconds=media.DOWNLOAD_URL_TTL_S)
    assert media.DOWNLOAD_URL_TTL_S <= 15 * 60, "a download link is minutes, not hours"
    # Workload Identity: no private key, so IAM signs on the account's own name.
    assert kw["service_account_email"].startswith("aerset-api@")
    assert kw["access_token"] == "ya29.token"
    assert kw["response_type"] == "video/quicktime"
    assert kw["response_disposition"].startswith('attachment; filename="Santander baha.mov"')
    assert "filename*=UTF-8''Santander%20bah%C3%ADa.mov" in kw["response_disposition"]


def test_the_local_token_expires_and_is_bound_to_its_key():
    now = int(time.time())
    good = media_store.local_token("t/media/a.jpg", now + 60)
    assert media_store.local_token_ok("t/media/a.jpg", good)
    assert not media_store.local_token_ok("t/media/b.jpg", good), "another key"
    old = media_store.local_token("t/media/a.jpg", now - 1)
    assert not media_store.local_token_ok("t/media/a.jpg", old), "expired"
    forged = f"{now + 3600}.{'0' * 32}"
    assert not media_store.local_token_ok("t/media/a.jpg", forged), "forged"
    assert not media_store.local_token_ok("t/media/a.jpg", "garbage")


@pytest.mark.parametrize("inline", [True, False])
def test_the_local_url_carries_its_mode_and_an_expiring_token(inline, tmp_path):
    store = media_store.LocalMediaStore(str(tmp_path))
    url = asyncio.run(
        store.signed_url(
            "t/media/a.jpg", ttl_s=30, filename="a.jpg", inline=inline, content_type="image/jpeg"
        )
    )
    assert url.startswith("/studio/api/medios/local/fichero?k=")
    assert f"m={'inline' if inline else 'attachment'}" in url
    token = url.split("&t=")[1].split("&")[0]
    expires = int(token.split(".")[0])
    assert time.time() < expires <= time.time() + 31
