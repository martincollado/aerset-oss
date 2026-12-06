# SPDX-License-Identifier: AGPL-3.0-or-later
"""The AI gateway (LiteLLM): one virtual key per organization (aerset#610, #603).

With `AI_BACKEND=litellm` every model call of a studio goes to the team's LiteLLM proxy
with THAT studio's virtual key, so LiteLLM itself bounds and counts what one organization
spends and reports the real cost. Nothing here talks to a model; this module is the pure
half: what a route is, how a key is named and sealed, how the proxy's cost header is read
and how spend is reconciled. The impure half (mint, store, revoke) is `ai_gateway_keys`.

Facts measured on stg (2026-12-04, LiteLLM 1.112) that shape it:

- Keys are minted with `key_type: "llm_api"` (otherwise a tenant key could mint keys), by an
  issuer user with `max_budget 0`. Aliases are unique across the proxy: `<prefix>:org:<uuid>`.
  The body never carries a field named `workspace_id`; the studio goes in `metadata.as_org`.
- `/key/*` lives on the BACKEND service (:4001); the gateway (:4000) answers 404 there.
- The native Gemini route `/v1beta/models/<m>:generateContent` takes `x-litellm-api-key`, and
  the OpenAI routes take `Authorization: Bearer`. Both answer `x-litellm-response-cost`.
- Streaming answers carry NO cost header, and a cache hit says 0: an absent header and a zero
  are different facts (`GatewayCost.usd is None` vs `0.0`).
- Embeddings: `/v1/embeddings` with `dimensions: 1024` is identical (cosine 1.0) to Google's
  own `batchEmbedContents`; the native batch route does not exist on the proxy (404).
- An unknown model answers 400, not 404: the retirement fallback (404) does not fire for it.
- `/spend/logs/v2` through a tenant key lists only that key; the read key lists every key and
  ignores `api_key_alias`, so reconciliation filters by the alias prefix itself.

The key never reaches a log or a trace: `GatewayRoute.key` is `repr=False` and every message
that mentions a failure carries the status only, never a response body (a body could echo it).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

#: The two backends. `direct` is what runs today: provider keys of the operator.
BACKEND_DIRECT = "direct"
BACKEND_LITELLM = "litellm"

COST_HEADER = "x-litellm-response-cost"
CALL_ID_HEADER = "x-litellm-call-id"
#: LiteLLM's own header for a virtual key on the native routes; never forwarded upstream.
NATIVE_KEY_HEADER = "x-litellm-api-key"
#: Header the API sends to the agent service with the organization's key for ONE turn. A
#: header and not a body field: bodies end up in dumps and traces, headers do not.
AGENT_KEY_HEADER = "x-aerset-ai-key"

#: Where a studio's metadata says whose key this is (never `workspace_id`: LiteLLM refuses it).
METADATA_ORG = "as_org"


def alias_for(prefix: str, tenant_id: str) -> str:
    return f"{prefix}:org:{tenant_id}"


def tenant_of_alias(prefix: str, alias: str) -> str | None:
    """The organization an alias belongs to, or None when it is not one of ours."""
    head = f"{prefix}:org:"
    return alias[len(head) :] if alias.startswith(head) and len(alias) > len(head) else None


@dataclass(frozen=True)
class GatewayRoute:
    """Where and as whom a call goes. Built per organization, never stored."""

    base_url: str
    key: str = field(repr=False)
    #: Aerset's model name -> the proxy's `model_name`, for names the proxy registers
    #: differently (identity for the rest).
    model_map: Mapping[str, str] = field(default_factory=dict)

    def model(self, name: str) -> str:
        return self.model_map.get(name, name)

    @property
    def root(self) -> str:
        return self.base_url.rstrip("/")

    @property
    def openai_base(self) -> str:
        return f"{self.root}/v1"

    def bearer(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}

    def native_headers(self) -> dict[str, str]:
        return {NATIVE_KEY_HEADER: f"Bearer {self.key}"}


def parse_model_map(raw: str) -> dict[str, str]:
    """`LITELLM_MODEL_MAP`: a JSON object, `{}` when empty or malformed (identity names)."""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str) and v}


# ── The cost the proxy states ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GatewayCost:
    """What the proxy said one call cost. `usd is None` means no header (streaming, or a
    proxy older than the feature): the caller prices by tokens and says so on the row."""

    usd: float | None
    call_id: str = ""

    @property
    def known(self) -> bool:
        return self.usd is not None


def cost_from_headers(headers: Mapping[str, str] | None) -> GatewayCost:
    if not headers:
        return GatewayCost(None)
    lowered = {str(k).lower(): v for k, v in headers.items()}
    call_id = str(lowered.get(CALL_ID_HEADER, ""))
    raw = lowered.get(COST_HEADER)
    if raw is None:
        return GatewayCost(None, call_id)
    try:
        usd = float(raw)
    except TypeError, ValueError:
        return GatewayCost(None, call_id)
    return GatewayCost(usd if usd >= 0 else None, call_id)


def cost_of_sdk_response(response: object) -> GatewayCost:
    """The cost the proxy stated for a non-streaming `google-genai` call, read from
    `response.sdk_http_response.headers`. Absent (direct backend, streaming): `known` is False."""
    http = getattr(response, "sdk_http_response", None)
    return cost_from_headers(getattr(http, "headers", None))


# ── Sealing the token at rest ──────────────────────────────────────────────────────────


class UndecryptableKey(Exception):
    """The stored token no longer opens (the secret changed, or the row is not that
    organization's). The caller mints a new key; it never serves a guess."""


def _aead(secret: str) -> AESGCM:
    return AESGCM(hashlib.sha256(secret.encode()).digest())


def encrypt_token(secret: str, tenant_id: str, token: str) -> str:
    """AES-256-GCM, the organization bound as associated data: a row copied to another
    studio does not open there."""
    nonce = os.urandom(12)
    sealed = _aead(secret).encrypt(nonce, token.encode(), tenant_id.encode())
    return base64.urlsafe_b64encode(nonce + sealed).decode()


def decrypt_token(secret: str, tenant_id: str, ciphertext: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(ciphertext.encode())
        return _aead(secret).decrypt(raw[:12], raw[12:], tenant_id.encode()).decode()
    except (InvalidTag, ValueError) as exc:
        raise UndecryptableKey from exc


# ── Reconciliation (pure) ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class OrgReconciliation:
    tenant_id: str
    gateway_usd: Decimal
    ledger_usd: Decimal

    @property
    def drift_usd(self) -> Decimal:
        return self.ledger_usd - self.gateway_usd

    def outside(self, tolerance: Decimal) -> bool:
        """Drift past the tolerance, both ways: a ledger that records less than the proxy
        charged loses money; one that records more shows a customer a price we did not pay."""
        return abs(self.drift_usd) > tolerance


def reconcile(
    gateway_usd: Mapping[str, Decimal], ledger_usd: Mapping[str, Decimal]
) -> list[OrgReconciliation]:
    """One row per organization present on either side, sorted by tenant."""
    zero = Decimal(0)
    return [
        OrgReconciliation(t, gateway_usd.get(t, zero), ledger_usd.get(t, zero))
        for t in sorted(set(gateway_usd) | set(ledger_usd))
    ]


def spend_by_tenant(rows: Sequence[Mapping[str, object]], prefix: str) -> dict[str, Decimal]:
    """Sums `/spend/logs/v2` rows (USD) per organization, by the key alias in each row's
    metadata. Rows of other aliases (other apps on the proxy, probes) are not ours and are
    skipped. `Decimal(str(x))` so float noise does not accumulate."""
    totals: dict[str, Decimal] = {}
    for row in rows:
        meta = row.get("metadata")
        alias = meta.get("user_api_key_alias") if isinstance(meta, Mapping) else None
        tenant = tenant_of_alias(prefix, alias) if isinstance(alias, str) else None
        if tenant is None:
            continue
        try:
            spend = Decimal(str(row.get("spend") or 0))
        except ArithmeticError:
            continue
        totals[tenant] = totals.get(tenant, Decimal(0)) + spend
    return totals
