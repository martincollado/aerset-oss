# SPDX-License-Identifier: AGPL-3.0-or-later
"""OpenAI adapters FOR THE BENCH and for nothing else (issue #274).

The product's OCR (`aerset_api.documents.extract`) and sketch
(`aerset_domain.imagegen`) paths call `google-genai` directly and stay that
way until a measurement says otherwise. This module is that measurement's
other half: the same prompt, the same cropped pages, the same JSON contract —
sent to OpenAI — so `eval_ocr.py` and `eval_sketch.py` compare like with like.

It lives in `scripts/` and not in any app for the reason `eval_agent.py` gives:
a harness that reaches both sides of a boundary lives in neither. `openai` is
importable here because the workspace shares one virtualenv and `apps/agent`
declares it; nothing under `apps/api` or `packages/` imports this file.

## Two APIs, and why

- **OCR goes through the Responses API** with `input_file` — a PDF as a
  `data:application/pdf;base64,…` string — which the vendor bills as the
  extracted text PLUS one image per page (guide «PDF files», read 2026-09-19).
  A photographed certificate goes as `input_image` at `detail: high`. Chat
  Completions has no file input.
- **Sketches go through the Images API** (`images.generate`), whose response
  carries `usage.input_tokens` / `usage.output_tokens` and whose output image is
  billed by TOKENS (`$30/M` for `gpt-image-2`, read the same day), so
  `costs.MODEL_PRICES` prices it with no special case — the argument the Nano
  Banana rows already make.

## The key never touches argv

`OPENAI_API_KEY` is read from the environment, and from `.env` into the
environment when the shell did not export it — `eval_agent.py`'s reader, for
the same reason it has one. It is bench-only: no pod, no overlay.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from pathlib import Path

from aerset_domain.costs import TokenUsage
from aerset_domain.model_eligibility import PROVIDER_OPENAI, provider_of

#: Retries and timeout for a bench, not a pod: a 429 from an organisation still
#: climbing tiers is what the assistant bench met on its first pass.
MAX_RETRIES = 6
TIMEOUT_S = 180.0


def openai_key_from_env_file() -> str:
    """`OPENAI_API_KEY` as `.env` holds it, or «»."""
    from dotenv import dotenv_values

    return (
        dotenv_values(Path(__file__).resolve().parents[1] / ".env").get("OPENAI_API_KEY") or ""
    ).strip()


def ensure_openai_key() -> bool:
    """Puts the key in the process environment if `.env` has it. Never prints it."""
    if not os.environ.get("OPENAI_API_KEY"):
        from_file = openai_key_from_env_file()
        if from_file:
            os.environ["OPENAI_API_KEY"] = from_file
    return bool(os.environ.get("OPENAI_API_KEY"))


def is_openai_model(name: str) -> bool:
    return provider_of(name) == PROVIDER_OPENAI


def usage_from_openai(usage) -> TokenUsage:
    """Read an OpenAI `usage` (Responses or Images) into our own shape.

    Defensive like `usage_from_gemini`: a field the SDK moves must read as zero,
    never raise after the money is spent. Reasoning lives under
    `output_tokens_details.reasoning_tokens` on the Responses API and is billed
    as output, exactly as Gemini's thoughts; the Images API has no reasoning and
    the same reader returns zero for it.
    """
    if usage is None:
        return TokenUsage()

    def n(obj, name: str) -> int:
        value = getattr(obj, name, None)
        return int(value) if isinstance(value, int) else 0

    return TokenUsage(
        input_tokens=n(usage, "input_tokens"),
        output_tokens=n(usage, "output_tokens")
        - n(getattr(usage, "output_tokens_details", None), "reasoning_tokens"),
        reasoning_tokens=n(getattr(usage, "output_tokens_details", None), "reasoning_tokens"),
        cached_tokens=n(getattr(usage, "input_tokens_details", None), "cached_tokens"),
    )


def openai_client():
    from openai import AsyncOpenAI

    return AsyncOpenAI(max_retries=MAX_RETRIES, timeout=TIMEOUT_S)


@dataclass(frozen=True)
class OcrAnswer:
    text: str
    usage: TokenUsage


async def ocr_with_openai(
    client, model: str, payload: bytes, content_type: str, prompt: str
) -> OcrAnswer:
    """The product's OCR prompt over the product's cropped pages, on OpenAI."""
    encoded = base64.b64encode(payload).decode("ascii")
    if content_type == "application/pdf":
        part = {
            "type": "input_file",
            "filename": "documento.pdf",
            "file_data": f"data:application/pdf;base64,{encoded}",
        }
    else:
        part = {
            "type": "input_image",
            "image_url": f"data:{content_type};base64,{encoded}",
            "detail": "high",
        }
    response = await client.responses.create(
        model=model,
        input=[{"role": "user", "content": [part, {"type": "input_text", "text": prompt}]}],
    )
    return OcrAnswer(text=response.output_text or "", usage=usage_from_openai(response.usage))


@dataclass(frozen=True)
class SketchAnswer:
    image: bytes
    content_type: str
    usage: TokenUsage


async def sketch_with_openai(
    client, model: str, prompt: str, *, size: str = "1536x1024", quality: str = "low"
) -> SketchAnswer:
    """One frame from the Images API. `1536x1024` is the landscape the product
    draws (a 16:9-ish storyboard frame); `low` is the working-material quality
    the Lite plays on the Gemini side."""
    response = await client.images.generate(
        model=model,
        prompt=prompt,
        n=1,
        size=size,
        quality=quality,
        output_format="jpeg",
    )
    data = base64.b64decode(response.data[0].b64_json)
    return SketchAnswer(
        image=data, content_type="image/jpeg", usage=usage_from_openai(response.usage)
    )
