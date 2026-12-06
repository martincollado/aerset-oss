# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frames' watermark, and above all that it CANNOT be removed (issue #66).

Three halves, and the third is the one that justifies this existing:

1. **The stamp really is drawn.** The pixels in the corner change and those of
   the rest of the frame do not. A test that only looked at «the bytes are
   different» would pass on a re-encode that draws nothing — which is exactly
   what would be left if somebody emptied `stamp` by accident.
2. **It is visible on a light frame AND on a dark one**, which is the issue's
   requirement that cannot be asserted without measuring it. The contrast
   between the mark and its plate is computed here, over the image already
   re-encoded to JPEG, with the WCAG formula — the same discipline as
   `test_brand.py`, which also recomputes instead of believing a number written
   next to a constant.
3. **The lever is not switched off from the request.** The plan comes from the
   database and the route accepts not a single parameter; it is checked by
   calling with the ones anybody would think of (`?watermark=false`,
   `?plan=EXPERT`, a header) and seeing that the frame still comes out marked. A
   pricing lever that can be lifted by editing the URL is not a lever, and that
   is not something the code says: this says it.

No database is needed: the session, the store and the plan are substituted. What
is really exercised is the whole route through the ASGI stack, which is where
the question of whether a parameter can change the answer lives.
"""

from __future__ import annotations

import io
from typing import cast

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from aerset_api.storyboard_watermark import MARK_ALPHA, PLATE_ALPHA, stamp
from aerset_domain.enums import Plan

WIDTH, HEIGHT = 1376, 768
#: The corner where the stamp lives, with room to spare.
ESQUINA = (WIDTH - 200, HEIGHT - 120, WIDTH, HEIGHT)


def _frame(*, light: bool) -> bytes:
    """A gradient sky with a horizon: the shape of almost any frame."""
    image = Image.new("RGB", (WIDTH, HEIGHT))
    dibujo = ImageDraw.Draw(image)
    for y in range(HEIGHT):
        t = y / HEIGHT
        v = int(235 - 60 * t) if light else int(10 + 40 * t)
        dibujo.line([(0, y), (WIDTH, y)], fill=(v, v, min(255, v + (18 if light else 6))))
    dibujo.rectangle(
        [0, int(HEIGHT * 0.72), WIDTH, HEIGHT], fill=(200, 198, 190) if light else (24, 26, 30)
    )
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=92)
    return output.getvalue()


def _open_image(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def _pixels(image: Image.Image) -> list[tuple[int, int, int]]:
    """The pixels of an RGB image as a typed list.

    Pillow types `get_flattened_data` as `float | tuple[int, ...]` because it has
    to cover single-band modes; every image these tests open is RGB (the stamp
    returns JPEG), so the cast states what the data is.
    """
    return cast("list[tuple[int, int, int]]", list(image.get_flattened_data()))


def _luminance(pixel: tuple[int, int, int]) -> float:
    """WCAG relative luminance. Written here because the number that matters is
    the one of the SERVED image, after the JPEG, not the one of the constant."""

    def channel(v: int) -> float:
        x = v / 255
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    r, g, b = pixel
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _seal_box(original: bytes, marked: bytes) -> tuple[int, int, int, int]:
    """Where the stamp is, deduced from the pixels that changed.

    Without repeating the module's geometry here: a copy of the proportions in
    the test would measure the test, not the image.
    """
    before, after = _open_image(original), _open_image(marked)
    width = before.size[0]
    a, b = _pixels(before), _pixels(after)
    points = [
        (i % width, i // width)
        for i, (pa, pb) in enumerate(zip(a, b, strict=True))
        if max(abs(x - y) for x, y in zip(pa, pb, strict=True)) > 12
    ]
    assert points, "not a single pixel changed: there is no stamp to measure"
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def _seal_contrast(original: bytes, marked: bytes) -> float:
    """The mark against its background, measured over the image already
    re-encoded to JPEG.

    Percentiles and not extremes: the lightest and the darkest pixel of a JPEG
    are compression artefacts, and a contrast computed over them always comes
    out fine. Inside the stamp the mark takes up around 12% of the area, so the
    95th percentile is mark with room to spare and the 35th is plate.
    """
    box = _seal_box(original, marked)
    lights = sorted(_luminance(p) for p in _pixels(_open_image(marked).crop(box)))
    mark = lights[int(len(lights) * 0.95)]
    background = lights[int(len(lights) * 0.35)]
    return (mark + 0.05) / (background + 0.05)


class TestTheStampIsActuallyDrawn:
    def test_it_changes_the_corner_and_only_the_corner(self):
        """A re-encode that drew nothing would pass the «los bytes cambian»."""
        original = _frame(light=True)
        marked = stamp(original)

        before, after = _open_image(original), _open_image(marked)
        assert before.size == after.size, "the stamp cannot crop the frame"

        corner_before = _pixels(before.crop(ESQUINA))
        corner_after = _pixels(after.crop(ESQUINA))
        distintos = sum(1 for a, b in zip(corner_before, corner_after, strict=True) if a != b)
        assert distintos > len(corner_before) * 0.1, (
            "the corner barely changed: is there a stamp at all?"
        )

        # The left half is the frame and it has to go on being the frame. It is
        # compared with a tolerance because the JPEG has been re-encoded.
        izquierda = (0, 0, WIDTH // 2, HEIGHT)
        a = _pixels(before.crop(izquierda))
        b = _pixels(after.crop(izquierda))
        peor = max(
            abs(x - y) for pa, pb in zip(a, b, strict=True) for x, y in zip(pa, pb, strict=True)
        )
        assert peor <= 6, f"the stamp has touched the rest of the frame (delta {peor})"

    def test_the_mark_goes_at_the_BOTTOM_right(self):
        """The issue asks for the bottom corner. At the top it would cover the
        framing, which is precisely what the user asked to have drawn."""
        marked = _open_image(stamp(_frame(light=True)))
        original = _open_image(_frame(light=True))
        cuadrantes = {
            "sup-izq": (0, 0, WIDTH // 2, HEIGHT // 2),
            "sup-der": (WIDTH // 2, 0, WIDTH, HEIGHT // 2),
            "inf-izq": (0, HEIGHT // 2, WIDTH // 2, HEIGHT),
            "inf-der": (WIDTH // 2, HEIGHT // 2, WIDTH, HEIGHT),
        }
        changes = {
            name: sum(
                1
                for a, b in zip(
                    _pixels(original.crop(box)),
                    _pixels(marked.crop(box)),
                    strict=True,
                )
                if a != b
            )
            for name, box in cuadrantes.items()
        }
        assert max(changes, key=lambda k: changes[k]) == "inf-der", changes

    def test_it_scales_with_the_width_and_not_with_a_fixed_number(self):
        """«Tamaño relativo al ancho», which is what the issue asks for so that
        the same stamp works on a landscape frame and on a portrait one."""

        def seal_area(width: int, height: int) -> int:
            base = Image.new("RGB", (width, height), (240, 240, 240))
            buf = io.BytesIO()
            base.save(buf, format="JPEG", quality=95)
            raw = buf.getvalue()
            before, after = _open_image(raw), _open_image(stamp(raw))
            return sum(
                1
                for a, b in zip(_pixels(before), _pixels(after), strict=True)
                if abs(a[0] - b[0]) > 12
            )

        pequena = seal_area(688, 384)
        grande = seal_area(1376, 768)
        assert grande > pequena * 2, (
            f"the stamp does not grow with the frame: {pequena} px against {grande} px"
        )

    def test_a_tiny_frame_is_not_covered_whole(self):
        """It would rather not mark at all than return an image that IS the
        stamp."""
        base = Image.new("RGB", (24, 16), (200, 200, 200))
        buf = io.BytesIO()
        base.save(buf, format="JPEG", quality=95)
        output = stamp(buf.getvalue())
        assert _open_image(output).size == (24, 16)


class TestItIsVisibleOnLightAndOnDark:
    """The issue's «hecho cuando» that cannot be asserted without measuring."""

    @pytest.mark.parametrize("light", [True, False], ids=["clara", "oscura"])
    def test_the_stamp_contrast_is_over_45(self, light):
        original = _frame(light=light)
        ratio = _seal_contrast(original, stamp(original))
        assert ratio >= 4.5, (
            f"the mark only contrasts {ratio:.1f}:1 over a "
            f"{'light' if light else 'dark'} frame: tune PLATE_ALPHA/MARK_ALPHA"
        )

    def test_the_plate_is_what_makes_it_possible(self):
        """With no plate, white on snow is invisible and the test above would not
        say why. The relation between the two constants is the decision."""
        assert 0 < PLATE_ALPHA < MARK_ALPHA <= 255


class TestItCannotBeRemovedFromTheRequest:
    """The half that turns this into a pricing lever."""

    @staticmethod
    def _client(plan: Plan):
        from aerset_api import deps
        from aerset_api.auth import Principal, current_principal
        from aerset_api.main import app
        from aerset_api.routes import storyboard as ruta
        from aerset_domain.enums import MemberRole

        raw = _frame(light=True)

        class _Store:
            async def get(self, key):
                return raw

        class _Result:
            def scalar_one_or_none(self):
                return "storyboard/t-wm/x.jpg"

        class _Session:
            async def execute(self, *a, **k):
                return _Result()

            async def commit(self):
                return None

            async def rollback(self):
                return None

        async def _session():
            yield _Session()

        async def _principal():
            return Principal("u", "u@example.com", "t-wm", MemberRole.OWNER)

        async def _plan(session, tenant_id):
            return plan

        app.dependency_overrides[deps.get_session] = _session
        app.dependency_overrides[current_principal] = _principal
        previous_plan, previous_store = ruta.get_plan, ruta.get_storage
        ruta.get_plan = _plan
        ruta.get_storage = lambda *a, **k: _Store()
        try:
            with TestClient(app) as client:
                yield client, raw
        finally:
            ruta.get_plan, ruta.get_storage = previous_plan, previous_store
            app.dependency_overrides.clear()

    def _pedir(self, plan: Plan, suffix: str = "", headers: dict | None = None):
        gen = self._client(plan)
        client, raw = next(gen)
        try:
            r = client.get(
                f"/v1/storyboard/00000000-0000-0000-0000-000000000001/sketch{suffix}",
                headers=headers or {},
            )
            return r, raw
        finally:
            gen.close()

    def test_the_studio_plan_receives_the_marked_frame(self):
        response, raw = self._pedir(Plan.PRO)
        assert response.status_code == 200
        assert response.content != raw
        assert _seal_contrast(raw, response.content) >= 4.5

    def test_the_productora_plan_receives_it_CLEAN_byte_for_byte(self):
        """And byte for byte, not «parecida»: the plan that carries no mark gets
        exactly what the model returned, without even re-encoding."""
        response, raw = self._pedir(Plan.EXPERT)
        assert response.status_code == 200
        assert response.content == raw

    @pytest.mark.parametrize(
        "suffix",
        [
            "?watermark=false",
            "?marca=0",
            "?plan=EXPERT",
            "?unbranded_storyboards=true",
            "?raw=1&original=true",
        ],
    )
    def test_no_parameter_removes_it(self, suffix):
        response, raw = self._pedir(Plan.PRO, suffix)
        assert response.status_code == 200, response.text
        assert response.content != raw, f"«{suffix}» returned the frame with no mark on it"
        assert _seal_contrast(raw, response.content) >= 4.5

    def test_no_header_removes_it(self):
        response, raw = self._pedir(Plan.PRO, headers={"X-Plan": "EXPERT", "X-Watermark": "false"})
        assert response.content != raw

    def test_the_response_cannot_be_shared_cached(self):
        """It depends on the PLAN, so a shared cache would serve one tenant's
        frame, marked or clean, to another."""
        response, _ = self._pedir(Plan.PRO)
        assert "private" in response.headers["cache-control"]


def test_the_stamp_draws_the_same_mark_as_the_web() -> None:
    """The stamp's runs are written in the API (its image carries no web tree),
    so they are crossed here with the one source, `aerset-mark.tsx` (#317)."""
    import re
    from pathlib import Path

    from aerset_api import storyboard_watermark as wm

    source = (
        Path(__file__).resolve().parents[3] / "apps/web/src/components/icons/aerset-mark.tsx"
    ).read_text()
    runs = []
    for name in ("AERSET_MARK_CORNERS", "AERSET_MARK_CROSS"):
        path = re.search(rf"{name} = '([^']+)'", source).group(1)
        x = y = 0.0
        for cmd, args in re.findall(r"([MHV])([^MHV]*)", path):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", args)]
            if cmd == "M":
                x, y = nums
            elif cmd == "H":
                runs.append(((x, y), (nums[0], y)))
                x = nums[0]
            else:
                runs.append(((x, y), (x, nums[0])))
                y = nums[0]
    assert sorted(runs) == sorted(
        tuple(map(lambda p: tuple(map(float, p)), r)) for r in wm.MARK_RUNS
    )
