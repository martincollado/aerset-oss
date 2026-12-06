# SPDX-License-Identifier: AGPL-3.0-or-later
"""The media library's routes through the real ASGI stack, the app role and a real
Postgres (ADR-060, epic #383, F2). The LOCAL store stands in for GCS: the same
routes, and the development door that emulates GCS's resumable protocol.

What is measured here and nowhere else:

- **the switch is the door**: off, every route is a 404;
- **the quota answers BEFORE a byte moves**: a type the library does not take is a
  422, a file larger than the plan a 402 that says whether a plan above takes it,
  and a session reserves its bytes;
- **the finish call proves the object**: a size that contradicts the announcement or
  first bytes of the wrong kind are refused AND the object deleted; a video's `moov`
  gives its duration and codec; the poster is kept;
- **the ledger moves with the row**, and a delete gives the bytes back;
- **a download is counted, and refused at the cap with a 402**;
- **another studio sees nothing and reaches nothing** (404, never 403);
- **the development door does not exist outside `ENVIRONMENT=local`**.
"""

from __future__ import annotations

import io
import struct
import uuid

import pytest
import pytest_asyncio
from black_box import as_
from PIL import Image
from sqlalchemy import text

from aerset_api.config import get_settings

pytestmark = pytest.mark.asyncio


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def a_video(seconds: float = 12.5) -> bytes:
    mvhd = _box(b"mvhd", struct.pack(">IIIII", 0, 0, 0, 1000, int(seconds * 1000)) + b"\0" * 80)
    hdlr = _box(b"hdlr", b"\0" * 8 + b"vide" + b"\0" * 12)
    stsd = _box(b"stsd", struct.pack(">II", 0, 1) + struct.pack(">I", 16) + b"avc1" + b"\0" * 8)
    tkhd = _box(
        b"tkhd",
        struct.pack(">IIIII", 0, 0, 0, 1, 0)
        + b"\0" * 56
        + struct.pack(">II", 1920 << 16, 1080 << 16),
    )
    trak = _box(b"trak", tkhd + _box(b"mdia", hdlr + _box(b"minf", _box(b"stbl", stsd))))
    return (
        _box(b"ftyp", b"isom\0\0\x02\0isommp41")
        + _box(b"mdat", b"\x00" * 2048)
        + _box(b"moov", mvhd + trak)
    )


def a_photo() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (120, 140, 90)).save(out, "JPEG", quality=80)
    return out.getvalue()


def a_poster() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (160, 90), (20, 30, 40)).save(out, "WEBP", quality=70)
    return out.getvalue()


@pytest_asyncio.fixture
async def library(tmp_path, monkeypatch, black_box_studios):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_library_enabled", True)
    monkeypatch.setattr(settings, "storage_backend", "local")
    monkeypatch.setattr(settings, "media_local_dir", str(tmp_path / "media"))
    monkeypatch.setattr(settings, "environment", "local")
    tenant, other = black_box_studios["tenants"]
    user, stranger, _ = black_box_studios["users"]
    return {
        "tenant": tenant,
        "other": other,
        "user": user,
        "stranger": stranger,
        "root": tmp_path / "media",
    }


async def _upload(http, data: bytes, *, content_type: str, name: str, chunk: int | None = None):
    """Open, send (in chunks through the dev door), and return the open answer."""
    opened = await http.post(
        "/media/uploads",
        json={"filename": name, "content_type": content_type, "size_bytes": len(data)},
    )
    assert opened.status_code == 201, opened.text
    body = opened.json()
    step = chunk or len(data)
    for start in range(0, len(data), step):
        part = data[start : start + step]
        res = await http.put(
            f"/media/uploads/{body['upload_id']}/local",
            content=part,
            headers={"Content-Range": f"bytes {start}-{start + len(part) - 1}/{len(data)}"},
        )
        expected = 200 if start + len(part) >= len(data) else 308
        assert res.status_code == expected, res.text
    return body


async def _ledger(engine, tenant):
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        return (
            await conn.execute(
                text("SELECT media_bytes, media_items FROM tenant_storage WHERE tenant_id = :t"),
                {"t": tenant},
            )
        ).first()


class TestTheSwitchIsTheDoor:
    async def test_off_every_route_is_a_404(self, black_box_engine, library, monkeypatch):
        monkeypatch.setattr(get_settings(), "media_library_enabled", False)
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            assert (await http.get("/media")).status_code == 404
            r = await http.post(
                "/media/uploads",
                json={"filename": "a.jpg", "content_type": "image/jpeg", "size_bytes": 5},
            )
            assert r.status_code == 404


class TestTheQuotaAnswersBeforeAByteMoves:
    async def test_a_type_the_library_does_not_take(self, black_box_engine, library):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            r = await http.post(
                "/media/uploads",
                json={"filename": "a.pdf", "content_type": "application/pdf", "size_bytes": 5},
            )
        assert r.status_code == 422 and r.json()["code"] == "media.type_not_supported"

    async def test_a_file_larger_than_the_plan_is_a_402_with_the_way_up(
        self, black_box_engine, library
    ):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            r = await http.post(
                "/media/uploads",
                json={"filename": "v.mp4", "content_type": "video/mp4", "size_bytes": 600_000_000},
            )
        assert r.status_code == 402, r.text
        assert r.json()["code"] == "storage.video_too_big"
        assert r.json()["upgradable"] is True

    async def test_a_session_reserves_its_bytes(self, black_box_engine, library):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            r = await http.post(
                "/media/uploads",
                json={"filename": "v.mp4", "content_type": "video/mp4", "size_bytes": 300_000_000},
            )
            assert r.status_code == 201
            assert r.json()["session_url"].startswith("/studio/api/medios/local/subida/")
            lib = (await http.get("/media")).json()
        assert lib["storage"]["reserved_bytes"] == 300_000_000
        assert lib["storage"]["used_bytes"] == 300_000_000

    async def test_abandoning_a_session_gives_its_bytes_back(self, black_box_engine, library):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await http.post(
                "/media/uploads",
                json={"filename": "v.mp4", "content_type": "video/mp4", "size_bytes": 200_000_000},
            )
            assert opened.status_code == 201
            gone = await http.delete(f"/media/uploads/{opened.json()['upload_id']}")
            assert gone.status_code == 204
            lib = (await http.get("/media")).json()
            again = await http.delete(f"/media/uploads/{opened.json()['upload_id']}")
        assert lib["storage"]["reserved_bytes"] == 0
        # Idempotent: cancelling twice (a double click, a retry) is not an error.
        assert again.status_code == 204


class TestTheFinishProvesTheObject:
    async def test_a_photo_with_its_poster_moves_the_ledger(
        self, black_box_admin_engine, black_box_engine, library
    ):
        photo = a_photo()
        poster = a_poster()
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await _upload(
                http, photo, content_type="image/jpeg", name="toma.jpg", chunk=300
            )
            done = await http.post(
                f"/media/uploads/{opened['upload_id']}/complete",
                files={"poster": ("poster.webp", poster, "image/webp")},
            )
            assert done.status_code == 201, done.text
            item = done.json()
            lib = (await http.get("/media")).json()
        assert item["kind"] == "photo" and item["size_bytes"] == len(photo)
        assert item["poster_url"] and item["poster_url"].startswith(
            "/studio/api/medios/local/fichero"
        )
        assert tuple(await _ledger(black_box_admin_engine, library["tenant"])) == (
            len(photo) + len(poster),
            1,
        )
        assert lib["storage"]["reserved_bytes"] == 0
        assert [i["id"] for i in lib["items"]] == [item["id"]]

    async def test_a_video_gives_its_duration_and_codec(self, black_box_engine, library):
        video = a_video(12.5)
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await _upload(
                http, video, content_type="video/mp4", name="toma.mp4", chunk=1024
            )
            item = (await http.post(f"/media/uploads/{opened['upload_id']}/complete")).json()
        assert item["duration_ms"] == 12_500
        assert item["codec"] == "avc1"
        assert (item["width"], item["height"]) == (1920, 1080)
        assert item["playback_hint"].startswith('video/mp4; codecs="avc1')

    async def test_an_unfinished_upload_is_not_finished(self, black_box_engine, library):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await http.post(
                "/media/uploads",
                json={"filename": "a.jpg", "content_type": "image/jpeg", "size_bytes": 1000},
            )
            r = await http.post(f"/media/uploads/{opened.json()['upload_id']}/complete")
        assert r.status_code == 422 and r.json()["code"] == "media.upload_incomplete"

    async def test_a_size_that_contradicts_the_announcement_is_refused_and_deleted(
        self, black_box_engine, library
    ):
        photo = a_photo()
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = (
                await http.post(
                    "/media/uploads",
                    json={
                        "filename": "a.jpg",
                        "content_type": "image/jpeg",
                        "size_bytes": len(photo) + 100,
                    },
                )
            ).json()
            await http.put(
                f"/media/uploads/{opened['upload_id']}/local",
                content=photo,
                headers={"Content-Range": f"bytes 0-{len(photo) - 1}/{len(photo) + 100}"},
            )
            r = await http.post(f"/media/uploads/{opened['upload_id']}/complete")
            again = await http.post(f"/media/uploads/{opened['upload_id']}/complete")
        assert r.status_code == 422 and r.json()["code"] == "media.size_mismatch"
        assert again.json()["code"] == "media.upload_expired"  # the reservation is gone too
        assert not list(library["root"].rglob("*.jpg")), "the refused object was left behind"

    async def test_bytes_of_the_wrong_kind_are_refused_and_deleted(self, black_box_engine, library):
        photo = a_photo()
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await _upload(http, photo, content_type="video/mp4", name="falso.mp4")
            r = await http.post(f"/media/uploads/{opened['upload_id']}/complete")
        assert r.status_code == 422 and r.json()["code"] == "media.not_what_it_says"
        assert not list(library["root"].rglob("*.mp4"))


class TestDownloadAndDelete:
    async def test_a_download_is_counted_and_refused_at_the_cap(
        self, black_box_engine, library, monkeypatch
    ):
        photo = a_photo()
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await _upload(http, photo, content_type="image/jpeg", name="toma.jpg")
            item = (await http.post(f"/media/uploads/{opened['upload_id']}/complete")).json()
            first = await http.get(f"/media/{item['id']}/download")
            assert first.status_code == 200, first.text
            assert first.json()["url"].startswith("/studio/api/medios/local/fichero")
            lib = (await http.get("/media")).json()
            assert lib["downloads"]["used_bytes"] == len(photo)
            # Push the month to the cap with a row of the same kind the route writes.
            from aerset_api import tenancy

            monkeypatch.setattr(
                tenancy, "media_downloads_used", _always(500_000_000 - len(photo) + 1)
            )
            refused = await http.get(f"/media/{item['id']}/download")
        assert refused.status_code == 402
        assert refused.json()["code"] == "storage.downloads_exhausted"

    async def test_delete_gives_the_bytes_back_and_removes_the_objects(
        self, black_box_admin_engine, black_box_engine, library
    ):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await _upload(http, a_photo(), content_type="image/jpeg", name="toma.jpg")
            item = (
                await http.post(
                    f"/media/uploads/{opened['upload_id']}/complete",
                    files={"poster": ("p.webp", a_poster(), "image/webp")},
                )
            ).json()
            assert (await http.delete(f"/media/{item['id']}")).status_code == 204
            assert (await http.get("/media")).json()["items"] == []
        assert tuple(await _ledger(black_box_admin_engine, library["tenant"])) == (0, 0)
        assert not [p for p in library["root"].rglob("*") if p.is_file()]


class TestAnotherStudio:
    async def test_sees_nothing_and_reaches_nothing(self, black_box_engine, library):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = await _upload(http, a_photo(), content_type="image/jpeg", name="toma.jpg")
            item = (await http.post(f"/media/uploads/{opened['upload_id']}/complete")).json()
            url = (await http.get(f"/media/{item['id']}/download")).json()["url"]
        async with as_(black_box_engine, library["other"], library["stranger"]) as http:
            assert (await http.get("/media")).json()["items"] == []
            assert (await http.get(f"/media/{item['id']}/download")).status_code == 404
            assert (await http.delete(f"/media/{item['id']}")).status_code == 404
            assert (await http.post(f"/media/uploads/{uuid.uuid4()}/complete")).json()[
                "code"
            ] == "media.upload_expired"
            # The other studio's local "signed URL" does not open it either.
            query = url.split("?", 1)[1]
            assert (await http.get(f"/media/local/file?{query}")).status_code == 404


class TestTheDevelopmentDoor:
    async def test_it_does_not_exist_outside_local(self, black_box_engine, library, monkeypatch):
        async with as_(black_box_engine, library["tenant"], library["user"]) as http:
            opened = (
                await http.post(
                    "/media/uploads",
                    json={"filename": "a.jpg", "content_type": "image/jpeg", "size_bytes": 10},
                )
            ).json()
            monkeypatch.setattr(get_settings(), "environment", "stg")
            r = await http.put(f"/media/uploads/{opened['upload_id']}/local", content=b"x" * 10)
        assert r.status_code == 404


def _always(value: int):
    async def _used(*_args, **_kwargs) -> int:
        return value

    return _used
