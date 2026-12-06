# SPDX-License-Identifier: AGPL-3.0-or-later
"""Draw the storyboard bench with two generators, and report what it cost.

    uv run python scripts/eval_sketch.py --estimate
    uv run python scripts/eval_sketch.py --models gemini-3.1-flash-lite-image,gpt-image-2 --output informe.md

Issue #274. The bench is `apps/api/evals/sketch-bench.toml`: seven real frame
prompts of the owner's local studio, exactly as `build_sketch_prompt` composed
them. This file is the half that spends money and leaves images on disk.

## There is NO code judge here, on purpose

A storyboard frame is looked at, and whether a sketch reads as the shot the
description asked for is a judgement no `contains` can make. So the bench
measures what CAN be measured — tokens, euros, latency, bytes, pixel size,
whether an image came back at all — and writes every frame to
`.sketch-bench/<model>/<case>.jpg` for a person to compare side by side. The
report says where they are. Anything that pretended to score composition would
be the vacuity of #196 wearing a number.

## It drives the PRODUCT's generator on the Gemini side

`aerset_domain.imagegen.draw`, with the product's prompt and the product's
model (`DEFAULT_IMAGE_MODEL`). On the OpenAI side `openai_bench.sketch_with_openai`
sends the SAME prompt through the Images API at the landscape size and the
`low` quality that play the Lite's role. The watermark is composed at serve
time and does not enter here.

## The money is estimated BEFORE it is spent, and then measured

`--estimate` prices a pass with `costs.py`: on Gemini with the product's own
measured frame (117 in, 1.484 out); on OpenAI with the output tokens this
bench MEASURED on 2026-09-19 per model (`MEASURED_OPENAI_IMAGE_TOKENS`), and a
pessimistic figure for a model it has not drawn with yet. The ceiling cuts
before the first call; afterwards every frame is priced from the tokens the
provider reported.

## Run it FROM THE REPO ROOT

`GEMINI_API_KEY` from `.env` through pydantic-settings; `OPENAI_API_KEY` the
same way, into the environment and never onto argv.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import statistics
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

import structlog

sys.path.insert(0, str(Path(__file__).resolve().parent))
from openai_bench import (
    ensure_openai_key,
    is_openai_model,
    openai_client,
    sketch_with_openai,
)

from aerset_api.config import get_settings
from aerset_domain.costs import (
    DEFAULT_IMAGE_MODEL,
    NANO,
    TokenUsage,
    cost_nanoeuros,
    format_eur,
)
from aerset_domain.imagegen import draw
from aerset_domain.model_eligibility import BENCH_ONLY_MODELS, eligible_models

log = structlog.get_logger()

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BENCH = ROOT / "apps" / "api" / "evals" / "sketch-bench.toml"
OUT_DIR = ROOT / ".sketch-bench"
DEFAULT_CEILING_EUR = 1.50

#: The product's frame as measured on 2026-08-05 (`costs.py`): ~117 input tokens
#: and 1.484 output tokens for a 1376x768 sketch on the Lite.
GEMINI_FRAME = TokenUsage(input_tokens=117, output_tokens=1484)
#: What an OpenAI frame COSTS in output tokens at 1536x1024 and `low`, measured
#: on 2026-09-19 over the seven scripts of `sketch-bench.toml` (`bocetos-1.md`):
#: constant per model, whatever the prompt.
MEASURED_OPENAI_IMAGE_TOKENS = {
    "gpt-image-2": 158,
    "gpt-image-2.5-flare": 158,
    "gpt-image-1-mini": 400,
}
#: A model this bench has not drawn with yet is estimated at the vendor's older
#: `medium` figure for gpt-image-1 (1.056) — the pessimistic side, and the
#: ceiling is what keeps it safe. Its own first pass replaces it.
PESSIMISTIC_OPENAI_IMAGE_TOKENS = 1056
#: The prompt side measured 55-139 tokens over the same seven scripts.
OPENAI_PROMPT_TOKENS = 97


@dataclass(frozen=True)
class Case:
    id: str
    description: str
    prompt: str


@dataclass
class Frame:
    case: Case
    model: str
    ok: bool
    usage: TokenUsage
    seconds: float
    bytes: int
    size: str
    path: str
    error: str = ""

    @property
    def cost(self) -> int:
        return cost_nanoeuros(self.model, self.usage)


def load(path: Path) -> list[Case]:
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    return [Case(c["id"], c["description"], c["prompt"]) for c in doc["case"]]


def _dimensions(data: bytes) -> str:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            return f"{im.width}x{im.height}"
    except Exception:
        return "—"


def _store(model: str, case: Case, data: bytes, content_type: str) -> Path:
    folder = OUT_DIR / model
    folder.mkdir(parents=True, exist_ok=True)
    ext = ".png" if content_type == "image/png" else ".jpg"
    path = folder / f"{case.id}{ext}"
    path.write_bytes(data)
    return path


async def draw_with_gemini(case: Case, model: str, api_key: str) -> Frame:
    started = time.perf_counter()
    sketch = await draw(case.prompt, api_key=api_key, model=model)
    seconds = time.perf_counter() - started
    if not sketch.ok:
        return Frame(
            case,
            sketch.model or model,
            False,
            sketch.usage or TokenUsage(),
            seconds,
            0,
            "—",
            "",
            sketch.error or "",
        )
    path = _store(model, case, sketch.image, sketch.content_type or "image/jpeg")
    return Frame(
        case,
        sketch.model or model,
        True,
        sketch.usage or TokenUsage(),
        seconds,
        len(sketch.image),
        _dimensions(sketch.image),
        str(path.relative_to(ROOT)),
    )


async def draw_with_openai(case: Case, model: str, client, *, size: str, quality: str) -> Frame:
    started = time.perf_counter()
    try:
        answer = await sketch_with_openai(client, model, case.prompt, size=size, quality=quality)
    except Exception as exc:
        return Frame(
            case,
            model,
            False,
            TokenUsage(),
            time.perf_counter() - started,
            0,
            "—",
            "",
            str(exc)[:200],
        )
    seconds = time.perf_counter() - started
    path = _store(model, case, answer.image, answer.content_type)
    return Frame(
        case,
        model,
        True,
        answer.usage,
        seconds,
        len(answer.image),
        _dimensions(answer.image),
        str(path.relative_to(ROOT)),
    )


def estimate_nanoeuros(cases: int, model: str) -> int:
    if is_openai_model(model):
        image_tokens = MEASURED_OPENAI_IMAGE_TOKENS.get(model, PESSIMISTIC_OPENAI_IMAGE_TOKENS)
        one = cost_nanoeuros(
            model,
            TokenUsage(input_tokens=OPENAI_PROMPT_TOKENS, output_tokens=image_tokens),
        )
    else:
        one = cost_nanoeuros(model, GEMINI_FRAME)
    return cases * one


def report(
    frames_by_model: dict[str, list[Frame]], cases: list[Case], size: str, quality: str
) -> str:
    parts = [
        "# Banco de bocetos — informe",
        "",
        f"{len(cases)} guiones x {len(frames_by_model)} generador(es). Sin juez de código: las imágenes están en "
        f"`.sketch-bench/<modelo>/` y las compara una persona. OpenAI a `{size}` y calidad `{quality}`.",
        "",
        "## Comparativa",
        "",
        "| modelo | viñetas con imagen | entrada media | salida media | €/viñeta | p50 s | bytes medios | tamaño |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for model, frames in frames_by_model.items():
        ok = [f for f in frames if f.ok]
        mean_in = statistics.mean(f.usage.input_tokens for f in ok) if ok else 0
        mean_out = statistics.mean(f.usage.billed_output for f in ok) if ok else 0
        mean_cost = statistics.mean(f.cost for f in ok) if ok else 0
        p50 = statistics.median(f.seconds for f in frames) if frames else 0
        mean_bytes = statistics.mean(f.bytes for f in ok) if ok else 0
        sizes = sorted({f.size for f in ok})
        parts.append(
            f"| `{model}` | {len(ok)}/{len(frames)} | {mean_in:,.0f} | {mean_out:,.0f} | {format_eur(int(mean_cost))} "
            f"| {p50:.1f} | {mean_bytes:,.0f} | {', '.join(sizes) or '—'} |"
        )
    for model, frames in frames_by_model.items():
        parts += [
            "",
            f"## `{model}`",
            "",
            "| caso | descripción | imagen | entrada | salida | € | s | bytes | tamaño | fichero | error |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for f in frames:
            parts.append(
                f"| {f.case.id} | {f.case.description[:60]} | {'✓' if f.ok else '✗'} | {f.usage.input_tokens} | {f.usage.billed_output} "
                f"| {format_eur(f.cost)} | {f.seconds:.1f} | {f.bytes:,} | {f.size} | `{f.path}` | {f.error} |"
            )
    total = sum(f.cost for fs in frames_by_model.values() for f in fs)
    parts += ["", f"**Coste medido de la tanda: {format_eur(total)}.**", ""]
    return "\n".join(parts)


async def main() -> int:
    parser = argparse.ArgumentParser(
        description="Banco de bocetos del storyboard: Gemini contra OpenAI"
    )
    parser.add_argument("--bench", default=str(DEFAULT_BENCH))
    parser.add_argument(
        "--models",
        default=DEFAULT_IMAGE_MODEL,
        help=(
            f"coma-separados; elegibles: {', '.join(eligible_models('storyboard'))}; "
            f"solo banco: {', '.join(sorted(m for m in BENCH_ONLY_MODELS if m.startswith('gpt-image')))}"
        ),
    )
    parser.add_argument("--cases", default="")
    parser.add_argument("--size", default="1536x1024")
    parser.add_argument("--quality", default="low", choices=["low", "medium", "high", "auto"])
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--ceiling", type=float, default=DEFAULT_CEILING_EUR)
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    cases = load(Path(args.bench))
    if args.cases:
        wanted = {c.strip() for c in args.cases.split(",")}
        cases = [c for c in cases if c.id in wanted]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    allowed = set(eligible_models("storyboard")) | {
        m for m in BENCH_ONLY_MODELS if m.startswith("gpt-image")
    }
    bad = [m for m in models if m not in allowed]
    if bad:
        log.error("model_not_eligible", models=bad, allowed=sorted(allowed))
        return 1

    estimates = {m: estimate_nanoeuros(len(cases), m) for m in models}
    total = sum(estimates.values())
    print(f"# Coste ESTIMADO — {len(cases)} viñetas")
    for model, nano in estimates.items():
        if is_openai_model(model):
            measured = model in MEASURED_OPENAI_IMAGE_TOKENS
            note = "  (medido 2026-09-19)" if measured else "  (SUPUESTO, sin medir)"
        else:
            note = ""
        print(f"  {model:<26} {format_eur(nano)}{note}")
    print(f"  {'TOTAL':<26} {format_eur(total)}  (techo {args.ceiling:.2f} €)")
    if args.estimate:
        return 0
    if total / NANO > args.ceiling:
        log.error(
            "above_the_ceiling", estimated_eur=round(total / NANO, 4), ceiling_eur=args.ceiling
        )
        return 1

    settings = get_settings()
    if any(not is_openai_model(m) for m in models) and not settings.gemini_api_key:
        log.error("no_key", note="GEMINI_API_KEY vacía: corre esto DESDE LA RAÍZ del repo")
        return 1
    client = None
    if any(is_openai_model(m) for m in models):
        if not ensure_openai_key():
            log.error("no_openai_key", note="OPENAI_API_KEY vacía: ponla en `.env` o expórtala")
            return 1
        client = openai_client()

    frames_by_model: dict[str, list[Frame]] = {}
    for model in models:
        frames: list[Frame] = []
        for case in cases:
            if is_openai_model(model):
                frame = await draw_with_openai(
                    case, model, client, size=args.size, quality=args.quality
                )
            else:
                frame = await draw_with_gemini(case, model, settings.gemini_api_key)
            frames.append(frame)
            log.info(
                "frame",
                model=model,
                case=case.id,
                ok=frame.ok,
                input_tokens=frame.usage.input_tokens,
                output_tokens=frame.usage.billed_output,
                cost=format_eur(frame.cost),
                seconds=round(frame.seconds, 1),
                bytes=frame.bytes,
                size=frame.size,
                error=frame.error,
            )
        frames_by_model[model] = frames

    text = report(frames_by_model, cases, args.size, args.quality)
    if args.output:
        await asyncio.to_thread(Path(args.output).write_text, text, encoding="utf-8")
        print(f"informe escrito en {args.output}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
