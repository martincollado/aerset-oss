# SPDX-License-Identifier: AGPL-3.0-or-later
"""Embedding backends.

Several backends behind one interface, so the ingestion pipeline never cares
which is in use.

**The self-hosted-only rule was dropped on 2026-08-01, deliberately.** The ADR
said only *generation* would use Gemini and the vectors would stay in-house.
That was the better design and it had one fatal property: it needed a bge-m3
server the cluster could reach, that server was never stood up, and meanwhile
the corpus sat unloaded and the assistant answered nothing at all in stg or in
production. A vector store nobody can fill is worth less than one filled by an
API call. `gemini` is now the shipping backend; the self-hosted ones stay, and
moving back to them costs one re-embed (~0,12 €) and no schema change.

  dev     deterministic, no model, no downloads. Exercises the whole pipeline
          in tests and local dev but is NOT semantically meaningful — similar
          texts do not get similar vectors. Never use it to serve real answers.
  bge-m3  fastembed in process (opt-in `embeddings` extra, ~2 GB model). The
          batch-ingestion backend; runs on CPU.
  ollama  bge-m3 served by a local/in-cluster Ollama (`ollama pull bge-m3`),
          over its /api/embed endpoint. Same model and dimension as bge-m3, but
          the model lives in a runtime you already operate instead of in the
          worker image; worker (batch) and API (per-query) both call it.
  tei     an external HuggingFace Text Embeddings Inference server. The
          production shape, where the model is served on a GPU and both the
          worker (batch) and the API (per-query) call it over HTTP.

All backends must produce vectors of exactly EMBEDDING_DIM (1024, bge-m3). The
dev backend pads/truncates to match, so a corpus embedded in dev can be swapped
for a real model later only by re-embedding — which is inherent to any vector
store, not a quirk here.
"""

import asyncio
import hashlib
import struct
from typing import Protocol

import httpx2
import structlog

from aerset_domain.costs import DEFAULT_EMBEDDING_MODEL, TokenUsage
from aerset_domain.persistence.models import EMBEDDING_DIM

log = structlog.get_logger()


class Embedder(Protocol):
    """Turn texts into unit-norm vectors of length EMBEDDING_DIM."""

    name: str

    #: **What this call is priced with, or `None` if it is priced with nothing.**
    #:
    #: It exists because the backend is configurable and only one of them costs
    #: money: `dev` is a hash, `bge-m3` runs in the process and `ollama`/`tei`
    #: are our own servers. None of those has a per-token price, so whoever
    #: records the usage has to be able to say «this cost nothing» instead of
    #: inventing a rate — a false cost dirties the margin just as much as a
    #: missing one, and is harder to find on top, because it adds up.
    #:
    #: The name is the one `costs.MODEL_PRICES` understands, not a slug of ours:
    #: whoever reads it passes it straight to `price_for`.
    billed_model: str | None

    #: What the LAST call to `embed` consumed, according to the PROVIDER.
    #:
    #: Same pattern as `agent/generation.py::Generator.last_usage` and for the
    #: same reason: `embed` returns vectors because that is what its caller
    #: wants, and hanging the tokens off the return value would force a change
    #: to the corpus ingestion, which does not look at them. An embedder is
    #: built per call (see `get_embedder` in `retrieval.py`), so this attribute
    #: is not shared between requests.
    #:
    #: An embedding returns a vector, not text, so there is only input:
    #: `output_tokens` stays at zero and that is not an oversight.
    last_usage: TokenUsage

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


#: Characters per token used to estimate when the provider does NOT report.
#:
#: Deliberately LOW, that is, pessimistic: fewer characters per token = more
#: tokens = more cost. Measured on 2026-08-11 over four real questions in
#: Spanish against `gemini-embedding-2` (55/16 = 3,4 · 40/9 = 4,4 ·
#: 105/25 = 4,2 · 6/1 = 6,0), so 3 is below the worst case seen.
#:
#: The alternative was recording zero, and it is exactly the one this module
#: exists not to take: a cost of zero is indistinguishable from a free feature,
#: which is exactly the leak being plugged. Same decision as `FALLBACK_PRICE`.
_PESSIMISTIC_CHARS_PER_TOKEN = 3


def _tokens_estimados(texts: list[str]) -> int:
    total = sum(len(t) for t in texts)
    return max(1, -(-total // _PESSIMISTIC_CHARS_PER_TOKEN))  # ceil without importing math


def _l2_normalise(vec: list[float]) -> list[float]:
    norm = sum(x * x for x in vec) ** 0.5
    if norm == 0:
        return vec
    return [x / norm for x in vec]


class DevEmbedder:
    """Deterministic pseudo-embeddings from a hash. No model, no network.

    Good enough to prove the pipeline (chunk → embed → store → cosine query)
    end to end; useless for actual retrieval quality. Cosine of two dev vectors
    is meaningless, which is the point of keeping this clearly separate.
    """

    name = "dev"
    #: It costs nothing, so it is priced with nothing. See `Embedder`.
    billed_model = None
    last_usage = TokenUsage()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            # Expand a SHA-256 digest into EMBEDDING_DIM floats deterministically.
            floats: list[float] = []
            counter = 0
            while len(floats) < EMBEDDING_DIM:
                digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
                for i in range(0, len(digest), 4):
                    if len(floats) >= EMBEDDING_DIM:
                        break
                    (value,) = struct.unpack("<I", digest[i : i + 4])
                    floats.append((value / 0xFFFFFFFF) * 2 - 1)  # [-1, 1]
                counter += 1
            out.append(_l2_normalise(floats))
        return out


class TEIEmbedder:
    """HuggingFace Text Embeddings Inference over HTTP. The production backend.

    TEI serves bge-m3 on a GPU and exposes a simple `/embed` endpoint. The
    worker uses it for batch ingestion and the API uses the same server to
    embed a single query at request time.
    """

    name = "tei"
    #: The model is served on our own infrastructure: there is no per-token rate
    #: to apply. Its cost is the server, and that one goes in
    #: `INFRASTRUCTURE_EUR_MONTH`.
    billed_model = None
    last_usage = TokenUsage()

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        async with httpx2.AsyncClient(timeout=120.0) as client:
            resp = await client.post(f"{self._base_url}/embed", json={"inputs": texts})
            resp.raise_for_status()
            vectors = resp.json()
        for v in vectors:
            if len(v) != EMBEDDING_DIM:
                raise ValueError(
                    f"TEI returned dim {len(v)}, expected {EMBEDDING_DIM}. "
                    "The served model does not match the schema."
                )
        return [_l2_normalise(v) for v in vectors]


class OllamaEmbedder:
    """bge-m3 via Ollama's /api/embed. Same model and 1024-dim as `bge-m3`.

    Ollama runs the model in a runtime you already operate (local `ollama serve`
    in dev, a pod in RKE), so the worker image stays slim and the API embeds
    queries against the same server. `ollama pull bge-m3` must have been run.
    """

    name = "ollama"
    #: Same as `tei`: our own model, no per-token rate.
    billed_model = None
    last_usage = TokenUsage()

    def __init__(self, base_url: str, model: str = "bge-m3") -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        async with httpx2.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{self._base_url}/api/embed",
                json={"model": self._model, "input": texts},
            )
            resp.raise_for_status()
            vectors = resp.json().get("embeddings", [])
        if len(vectors) != len(texts):
            raise ValueError(
                f"Ollama returned {len(vectors)} vectors for {len(texts)} inputs. "
                f"Is the model '{self._model}' pulled?"
            )
        for v in vectors:
            if len(v) != EMBEDDING_DIM:
                raise ValueError(
                    f"Ollama model '{self._model}' returned dim {len(v)}, expected "
                    f"{EMBEDDING_DIM}. It does not match the schema — use bge-m3."
                )
        return [_l2_normalise(v) for v in vectors]


class FastEmbedEmbedder:
    """bge-m3 in process via fastembed. Opt-in — needs the `embeddings` extra."""

    name = "bge-m3"
    #: It runs inside the process: there is no provider to pay a token to.
    billed_model = None
    last_usage = TokenUsage()

    def __init__(self) -> None:
        try:
            from fastembed import (  # pyright: ignore[reportMissingImports]  # ty: ignore[unresolved-import]
                TextEmbedding,
            )
        except ImportError as exc:  # pragma: no cover - opt-in dependency
            raise RuntimeError(
                "EMBEDDINGS_BACKEND=bge-m3 needs the 'embeddings' extra (uv sync --extra embeddings), "
                "and on Python 3.15 that extra is empty until onnxruntime ships a cp315 wheel "
                "(issue #509)"
            ) from exc
        self._model = TextEmbedding(model_name="BAAI/bge-m3")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # fastembed is synchronous; the model is CPU-bound and this runs in the
        # batch ingestion path, so a plain call is fine.
        vectors = [list(map(float, v)) for v in self._model.embed(texts)]
        for v in vectors:
            if len(v) != EMBEDDING_DIM:  # pragma: no cover - guards a model swap
                raise ValueError(f"bge-m3 returned dim {len(v)}, expected {EMBEDDING_DIM}")
        return [_l2_normalise(v) for v in vectors]


class GeminiEmbedder:
    """`gemini-embedding-2` over the public API, truncated to EMBEDDING_DIM.

    The one backend that needs no infrastructure. bge-m3 is the better fit on
    paper — self-hosted, no per-token cost, no vendor — but it needs a model
    server the cluster can reach, and while that endpoint did not exist the
    corpus sat unloaded for weeks and the assistant answered nothing. A vector
    store nobody can fill is worth less than one filled by an API call.

    Measured before choosing it (2026-08-01):

    - **1024 dimensions, already unit-norm** (L2 = 1.0000), so it drops into the
      schema migration 0003 fixed with no migration. `gemini-embedding-001` also
      does 1024 but returns UNNORMALISED vectors there (L2 = 0.62) — harmless
      under `<=>`, which divides by the norms, and a trap for whoever later
      switches the index to L2 or inner product.
    - **The whole corpus costs about 0,12 €.** 2.016 chunks, ~649k tokens.
    - **`taskType` changes nothing.** DOCUMENT and QUERY embeddings of the same
      text come back byte-identical (cosine 1.0000), so the usual asymmetric
      document/query machinery would be ceremony that looks meaningful. Not
      built. If Google ever starts honouring it, that is a re-embed of the
      corpus, not a patch — write it down here when it happens.

    Switching backend means re-embedding everything: the corpus records which
    embedder produced it in `attributes.embedder`, and mixing two is how you get
    an index that returns confident nonsense.
    """

    name = "gemini"

    #: The API's own ceiling — 101 is a 400, not a truncation. At ~1,4 s per full
    #: batch the whole corpus is around 30 seconds.
    BATCH = 100

    def __init__(self, api_key: str, model: str = DEFAULT_EMBEDDING_MODEL) -> None:
        if not api_key:
            raise ValueError("EMBEDDINGS_BACKEND=gemini needs GEMINI_API_KEY")
        self._key = api_key
        self._model = model
        #: The ONLY backend with a bill. See `Embedder.billed_model`.
        self.billed_model: str | None = model
        self.last_usage = TokenUsage()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:batchEmbedContents?key={self._key}"
        )
        out: list[list[float]] = []
        tokens = 0
        async with httpx2.AsyncClient(timeout=180.0) as client:
            for start in range(0, len(texts), self.BATCH):
                batch = texts[start : start + self.BATCH]
                payload = {
                    "requests": [
                        {
                            "model": f"models/{self._model}",
                            "content": {"parts": [{"text": t}]},
                            "outputDimensionality": EMBEDDING_DIM,
                        }
                        for t in batch
                    ]
                }
                data = await self._post_with_retry(client, url, payload)
                tokens += self._tokens_facturados(data, batch)
                vectors = [e.get("values", []) for e in data.get("embeddings", [])]
                if len(vectors) != len(batch):
                    raise ValueError(
                        f"Gemini returned {len(vectors)} vectors for {len(batch)} inputs"
                    )
                for v in vectors:
                    if len(v) != EMBEDDING_DIM:
                        raise ValueError(
                            f"Gemini model '{self._model}' returned dim {len(v)}, expected "
                            f"{EMBEDDING_DIM}. outputDimensionality was ignored or the model "
                            "changed; the corpus and the schema would disagree."
                        )
                out.extend(_l2_normalise(v) for v in vectors)
        # Assigned at the end and in one go: if an intermediate batch blows up,
        # the whole call raises and there is no half figure somebody could
        # record believing it is the one for the complete call.
        self.last_usage = TokenUsage(input_tokens=tokens)
        return out

    def _tokens_facturados(self, data: dict, batch: list[str]) -> int:
        """The tokens the PROVIDER states, not the ones we estimate.

        `batchEmbedContents` returns `usageMetadata.promptTokenCount` alongside
        the vectors — checked against the API on 2026-08-11 — so the cost of an
        embedding is worked out the same way as the assistant's and the OCR's:
        with what the provider says it counted, never with a rule of three over
        the length of the text.

        If it ever stops coming, it is ESTIMATED and warned about. Returning
        zero would be worse than overestimating: a zero reads as «this feature
        is free» and is indistinguishable from it not being called at all.
        """
        meta = data.get("usageMetadata") or {}
        contados = meta.get("promptTokenCount")
        if isinstance(contados, int) and contados > 0:
            return contados
        estimados = _tokens_estimados(batch)
        log.warning(
            "embedding_usage_ausente",
            model=self._model,
            textos=len(batch),
            tokens_estimados=estimados,
        )
        return estimados

    async def _post_with_retry(
        self, client: httpx2.AsyncClient, url: str, payload: dict, attempts: int = 5
    ) -> dict:
        """Retry on rate limits and transient server errors, backing off.

        Ingestion is thousands of chunks in a burst — exactly the shape that
        trips a quota. Without this a 429 two thirds of the way through leaves
        the corpus half loaded, and half a corpus is worse than none: retrieval
        finds the fraction that made it and cites it as though it were the whole
        picture. 4xx that are not 429 are our bug and fail immediately.
        """
        delay = 2.0
        for attempt in range(attempts):
            resp = await client.post(url, json=payload)
            if resp.status_code < 400:
                return resp.json()
            if resp.status_code != 429 and resp.status_code < 500:
                resp.raise_for_status()
            if attempt == attempts - 1:
                resp.raise_for_status()
            await asyncio.sleep(delay)
            delay *= 2
        raise RuntimeError("unreachable")  # pragma: no cover


class GatewayEmbedder:
    """`gemini-embedding-2` through the LiteLLM proxy with the organization's key (#610).

    OpenAI format (`/v1/embeddings`, `dimensions: 1024`): measured on stg to be identical to
    Google's own `batchEmbedContents` (cosine 1.0000, unit norm), which the proxy does not
    expose natively. `url` is the gateway's base URL and `api_key` the studio's virtual key,
    so `get_embedder("litellm", url, api_key=key)` is the only seam: nothing above it changes.
    Tokens come from the proxy's `usage`, and `last_cost_usd` from its cost header (None when
    it is absent, 0 on a cache hit).
    """

    name = "litellm"
    BATCH = 100

    def __init__(self, base_url: str, api_key: str, model: str = DEFAULT_EMBEDDING_MODEL) -> None:
        if not base_url or not api_key:
            raise ValueError("EMBEDDINGS_BACKEND=litellm needs the gateway URL and a key")
        self._url = base_url.rstrip("/") + "/v1/embeddings"
        self._key = api_key
        self._model = model
        self.billed_model: str | None = model
        self.last_usage = TokenUsage()
        self.last_cost_usd: float | None = None

    async def embed(self, texts: list[str]) -> list[list[float]]:
        from aerset_domain.ai_gateway import cost_from_headers

        out: list[list[float]] = []
        tokens = 0
        cost: float | None = 0.0
        async with httpx2.AsyncClient(timeout=180.0) as client:
            for start in range(0, len(texts), self.BATCH):
                batch = texts[start : start + self.BATCH]
                resp = await client.post(
                    self._url,
                    json={"model": self._model, "input": batch, "dimensions": EMBEDDING_DIM},
                    headers={"Authorization": f"Bearer {self._key}"},
                )
                resp.raise_for_status()
                data = resp.json()
                vectors = [d.get("embedding", []) for d in data.get("data", [])]
                if len(vectors) != len(batch) or any(len(v) != EMBEDDING_DIM for v in vectors):
                    raise ValueError("the gateway returned vectors that do not match the schema")
                got = cost_from_headers(dict(resp.headers))
                cost = None if (cost is None or not got.known) else cost + (got.usd or 0.0)
                tokens += int((data.get("usage") or {}).get("prompt_tokens") or 0) or (
                    _tokens_estimados(batch)
                )
                out.extend(_l2_normalise(v) for v in vectors)
        self.last_usage = TokenUsage(input_tokens=tokens)
        self.last_cost_usd = cost
        return out


def get_embedder(backend: str, url: str = "", *, api_key: str = "") -> Embedder:
    match backend:
        case "dev":
            return DevEmbedder()
        case "tei":
            if not url:
                raise ValueError("EMBEDDINGS_BACKEND=tei needs EMBEDDINGS_URL")
            return TEIEmbedder(url)
        case "ollama":
            return OllamaEmbedder(url or "http://localhost:11434")
        case "bge-m3":
            return FastEmbedEmbedder()
        case "gemini":
            return GeminiEmbedder(api_key)
        case "litellm":
            return GatewayEmbedder(url, api_key)
        case _:
            raise ValueError(f"Unknown EMBEDDINGS_BACKEND: {backend!r}")
