# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure the OCR of documents across providers, and report what it cost.

    uv run python scripts/eval_ocr.py --estimate
    uv run python scripts/eval_ocr.py --models gemini-3.6-flash,gpt-5.4-mini --passes 3 --output informe.md

Issue #274. The bench is a PRIVATE folder — `.ocr-bench/` with a `truth.toml`
of the shape of `apps/api/evals/ocr-bench.example.toml` — because what goes in
it are real certificates with real names. This file is the half that spends
money; the judge is the truth a person wrote by hand for each file.

## It drives the PRODUCT's reading, not a double

On the Gemini side it calls `aerset_api.documents.extract.extract_document`
itself: the same prompt, the same crop to `OCR_MAX_PAGES`, the same JSON
contract, the same `kind` re-check. On the OpenAI side (`openai_bench.py`) it
sends the SAME cropped bytes and the SAME prompt through the Responses API and
runs the answer through the same `_parse_json` and `_proposed_kind`. Anything
that differs between the two columns is the model.

## What the judge is, and what decides

Two facts per case, both written by a person: the expiry date and the
`DocumentKind`. A read scores the DATE when it returns exactly that date (or
null when the paper does not expire) and the KIND when it proposes exactly
that kind. **The column that decides is the kind** (#82): a wrong date is seen
on the screen, a wrong kind changes what paperwork somebody is required to
hold. The declared confidence is reported beside it because the product only
writes a kind on its own at `HIGH`.

## The money is estimated BEFORE it is spent, and then measured

`--estimate` prices a pass with `costs.py` — on Gemini with the product's own
measured per-page tokens, on OpenAI with what the SMOKE pass of 2026-09-19
measured over placeholder pages (`SMOKE_OPENAI_INPUT_TOKENS`) — and calls
nobody. The ceiling cuts before the first call. Afterwards every read is priced
from the tokens the provider reported, which is the number that matters.

## What it will NOT do

Write `usage_events`, touch the database, or store any crop: it reads files
from a folder and prints a report. Judge with a model. Send a document to any
provider the owner did not name on `--models`.

## Run it FROM THE REPO ROOT

`GEMINI_API_KEY` comes from `.env` through pydantic-settings; `OPENAI_API_KEY`
the same way, into the environment and never onto argv.
"""

from __future__ import annotations

import argparse
import asyncio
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
    ocr_with_openai,
    openai_client,
)

from aerset_api.config import get_settings
from aerset_api.documents.extract import (
    OCR_MAX_PAGES,
    PROMPT,
    _first_pages,
    _parse_json,
    _proposed_kind,
    extract_document,
)
from aerset_domain.costs import (
    DEFAULT_OCR_MODEL,
    NANO,
    OCR_BILLED_OUTPUT_TOKENS,
    TokenUsage,
    cost_nanoeuros,
    format_eur,
    ocr_cost_nanoeuros,
)
from aerset_domain.enums import DocumentKind
from aerset_domain.model_eligibility import PROVIDER_OPENAI, eligible_models, provider_of

log = structlog.get_logger()

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BENCH = ROOT / ".ocr-bench" / "truth.toml"
DEFAULT_CEILING_EUR = 1.00

#: What an OpenAI read cost in the SMOKE pass of 2026-09-19 (`ocr-humo.md`):
#: 741-790 input tokens per read for one- and two-page PLACEHOLDER PDFs across
#: `gpt-5.4-mini`, `gpt-5.6-terra` and `gpt-5.6-luna` (Gemini: 1.265-1.797 for
#: the same files). The vendor bills a PDF page as its text plus a page image,
#: and a placeholder page has almost no text and a blank image, so a scanned
#: certificate WILL weigh more — the ceiling is what keeps that safe until the
#: real bench replaces this number with one measured over real papers.
SMOKE_OPENAI_INPUT_TOKENS = 790
#: Output measured 52-144 tokens (no reasoning on the three); the product's
#: Gemini figure is kept as the pessimistic side of the estimate.
SMOKE_OPENAI_OUTPUT_TOKENS = OCR_BILLED_OUTPUT_TOKENS


@dataclass(frozen=True)
class Case:
    id: str
    file: Path
    content_type: str
    kind: str
    expires_on: str | None
    note: str


@dataclass
class Read:
    case: Case
    model: str
    pass_number: int
    status: str
    expires_on: str | None
    kind: str | None
    confidence: str | None
    usage: TokenUsage
    seconds: float
    pages_total: int | None
    pages_sent: int | None
    error: str = ""

    @property
    def date_ok(self) -> bool:
        return self.status == "DONE" and (self.expires_on or None) == self.case.expires_on

    @property
    def kind_ok(self) -> bool:
        return self.status == "DONE" and self.kind == self.case.kind

    @property
    def cost(self) -> int:
        return cost_nanoeuros(self.model, self.usage)


def load(path: Path) -> list[Case]:
    if not path.exists():
        raise SystemExit(
            f"no existe {path}: copia apps/api/evals/ocr-bench.example.toml a .ocr-bench/truth.toml "
            "y rellénalo con los documentos reales (ver su cabecera)"
        )
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    for raw in doc.get("case", []):
        kind = raw["kind"]
        DocumentKind(kind)  # a typo in the truth is a bench that cannot be right
        file = path.parent / raw["file"]
        if not file.exists():
            raise SystemExit(f"caso {raw['id']}: no existe {file}")
        cases.append(
            Case(
                id=raw["id"],
                file=file,
                content_type=raw["content_type"],
                kind=kind,
                expires_on=(raw.get("expires_on") or "").strip() or None,
                note=raw.get("note", ""),
            )
        )
    if not cases:
        raise SystemExit(f"{path} no tiene ningún [[case]]")
    return cases


async def read_with_gemini(case: Case, model: str, api_key: str, pass_number: int) -> Read:
    data = case.file.read_bytes()
    started = time.perf_counter()
    extraction = await extract_document(data, case.content_type, api_key=api_key, model=model)
    seconds = time.perf_counter() - started
    return Read(
        case=case,
        model=extraction.model or model,
        pass_number=pass_number,
        status=extraction.status,
        expires_on=extraction.data.get("expires_on"),
        kind=extraction.data.get("kind"),
        confidence=extraction.data.get("kind_confidence"),
        usage=extraction.usage,
        seconds=seconds,
        pages_total=extraction.pages_total,
        pages_sent=extraction.pages_sent,
        error=str(extraction.data.get("reason") or "") if extraction.status != "DONE" else "",
    )


async def read_with_openai(case: Case, model: str, client, pass_number: int) -> Read:
    data = case.file.read_bytes()
    payload, pages_total, pages_sent = data, None, None
    if case.content_type == "application/pdf":
        payload, pages_total, pages_sent = _first_pages(data)
    started = time.perf_counter()
    try:
        answer = await ocr_with_openai(client, model, payload, case.content_type, PROMPT)
        parsed = _parse_json(answer.text)
    except Exception as exc:
        return Read(
            case=case,
            model=model,
            pass_number=pass_number,
            status="FAILED",
            expires_on=None,
            kind=None,
            confidence=None,
            usage=TokenUsage(),
            seconds=time.perf_counter() - started,
            pages_total=pages_total,
            pages_sent=pages_sent,
            error=str(exc)[:200],
        )
    seconds = time.perf_counter() - started
    kind, confidence = _proposed_kind(parsed)
    return Read(
        case=case,
        model=model,
        pass_number=pass_number,
        status="DONE",
        expires_on=parsed.get("expires_on"),
        kind=kind,
        confidence=confidence,
        usage=answer.usage,
        seconds=seconds,
        pages_total=pages_total,
        pages_sent=pages_sent,
    )


def estimate_nanoeuros(cases: int, passes: int, model: str) -> int:
    if is_openai_model(model):
        one = cost_nanoeuros(
            model,
            TokenUsage(
                input_tokens=SMOKE_OPENAI_INPUT_TOKENS,
                output_tokens=SMOKE_OPENAI_OUTPUT_TOKENS,
            ),
        )
    else:
        one = ocr_cost_nanoeuros(OCR_MAX_PAGES, model)
    return cases * passes * one


def _pct(n: int, d: int) -> str:
    return f"{n}/{d}"


def report(reads_by_model: dict[str, list[Read]], cases: list[Case], passes: int) -> str:
    parts = [
        "# Banco de OCR — informe",
        "",
        f"{len(cases)} documentos x {passes} pasada(s) x {len(reads_by_model)} modelo(s). "
        "Juez: la fecha y el tipo escritos a mano por una persona. La columna que decide es el TIPO (#82).",
        "",
        "## Comparativa",
        "",
        "| modelo | fecha (por pasada) | tipo (por pasada) | tipo con HIGH | entrada media | salida media (visible+razonamiento) | €/lectura | p50 s | fallos |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for model, reads in reads_by_model.items():
        by_pass = {p: [r for r in reads if r.pass_number == p] for p in range(1, passes + 1)}
        dates = " · ".join(_pct(sum(r.date_ok for r in rs), len(rs)) for rs in by_pass.values())
        kinds = " · ".join(_pct(sum(r.kind_ok for r in rs), len(rs)) for rs in by_pass.values())
        high = sum(r.kind_ok and r.confidence == "HIGH" for r in reads)
        done = [r for r in reads if r.status == "DONE"]
        mean_in = statistics.mean(r.usage.input_tokens for r in done) if done else 0
        mean_out = statistics.mean(r.usage.billed_output for r in done) if done else 0
        mean_cost = statistics.mean(r.cost for r in done) if done else 0
        p50 = statistics.median(r.seconds for r in reads) if reads else 0
        failed = sum(r.status != "DONE" for r in reads)
        parts.append(
            f"| `{model}` | {dates} | {kinds} | {high}/{len(reads)} | {mean_in:,.0f} | {mean_out:,.0f} "
            f"| {format_eur(int(mean_cost))} | {p50:.1f} | {failed} |"
        )
    for model, reads in reads_by_model.items():
        parts += [
            "",
            f"## `{model}`",
            "",
            "| caso | pasada | fecha leída | fecha real | tipo leído | confianza | tipo real | páginas | entrada | salida | € | s | error |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in reads:
            date_mark = "✓" if r.date_ok else "✗"
            kind_mark = "✓" if r.kind_ok else "✗"
            pages = f"{r.pages_sent}/{r.pages_total}" if r.pages_total is not None else "—"
            parts.append(
                f"| {r.case.id} | {r.pass_number} | {date_mark} {r.expires_on or 'null'} | {r.case.expires_on or 'null'} "
                f"| {kind_mark} {r.kind or 'null'} | {r.confidence or '—'} | {r.case.kind} | {pages} "
                f"| {r.usage.input_tokens} | {r.usage.billed_output} | {format_eur(r.cost)} | {r.seconds:.1f} | {r.error} |"
            )
    total = sum(r.cost for rs in reads_by_model.values() for r in rs)
    parts += ["", f"**Coste medido de la tanda: {format_eur(total)}.**", ""]
    return "\n".join(parts)


async def main() -> int:
    parser = argparse.ArgumentParser(description="Banco de OCR de documentos: Gemini contra OpenAI")
    parser.add_argument("--bench", default=str(DEFAULT_BENCH))
    parser.add_argument(
        "--models",
        default=DEFAULT_OCR_MODEL,
        help=(
            f"coma-separados; elegibles: {', '.join(eligible_models('ocr'))}; "
            "y los `gpt-*` del asistente (OPENAI_API_KEY en el entorno), que el OCR no "
            "puede servir todavía y este banco mide igual"
        ),
    )
    parser.add_argument("--passes", type=int, default=1)
    parser.add_argument("--cases", default="", help="ids separados por comas")
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--ceiling", type=float, default=DEFAULT_CEILING_EUR)
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    cases = load(Path(args.bench))
    if args.cases:
        wanted = {c.strip() for c in args.cases.split(",")}
        cases = [c for c in cases if c.id in wanted]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    # The OCR surface cannot SERVE OpenAI (no seam: `documents/extract.py` speaks
    # google-genai), which is exactly why this bench exists — it measures what
    # the product cannot do yet through its own adapter. So the gate is the
    # OCR's own list plus the assistant's OpenAI rows, the ones the product
    # already prices and serves elsewhere.
    allowed = set(eligible_models("ocr")) | {
        m for m in eligible_models("asistente") if provider_of(m) == PROVIDER_OPENAI
    }
    bad = [m for m in models if m not in allowed]
    if bad:
        log.error("model_not_eligible", models=bad, allowed=sorted(allowed))
        return 1

    estimates = {m: estimate_nanoeuros(len(cases), args.passes, m) for m in models}
    total = sum(estimates.values())
    print(f"# Coste ESTIMADO — {len(cases)} documentos x {args.passes} pasada(s)")
    for model, nano in estimates.items():
        note = "  (medido sobre HUMO, 2026-09-19)" if is_openai_model(model) else ""
        print(f"  {model:<24} {format_eur(nano)}{note}")
    print(f"  {'TOTAL':<24} {format_eur(total)}  (techo {args.ceiling:.2f} €)")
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

    reads_by_model: dict[str, list[Read]] = {}
    for model in models:
        reads: list[Read] = []
        for pass_number in range(1, args.passes + 1):
            for case in cases:
                if is_openai_model(model):
                    read = await read_with_openai(case, model, client, pass_number)
                else:
                    read = await read_with_gemini(case, model, settings.gemini_api_key, pass_number)
                reads.append(read)
                log.info(
                    "read",
                    model=model,
                    case=case.id,
                    pass_number=pass_number,
                    status=read.status,
                    date_ok=read.date_ok,
                    kind_ok=read.kind_ok,
                    confidence=read.confidence,
                    input_tokens=read.usage.input_tokens,
                    output_tokens=read.usage.billed_output,
                    cost=format_eur(read.cost),
                    seconds=round(read.seconds, 1),
                    error=read.error,
                )
        reads_by_model[model] = reads

    text = report(reads_by_model, cases, args.passes)
    if args.output:
        await asyncio.to_thread(Path(args.output).write_text, text, encoding="utf-8")
        print(f"informe escrito en {args.output}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
