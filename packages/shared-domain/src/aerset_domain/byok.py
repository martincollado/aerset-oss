# SPDX-License-Identifier: AGPL-3.0-or-later
"""A studio's own provider key (BYOK), the closed list of models it may pay for, and how it is kept.

Issue #612 (F2 of the open core, decisions D5-D7 of #609). The studio pastes a Gemini
or an OpenAI key in Ajustes → IA and the assistant calls the provider DIRECTLY with
it: LiteLLM serves only OUR credits (D6).

## What this module is and is not

Pure: no database, no HTTP framework, no logging of a secret. It holds

- `PROVIDERS` and `BANKED_MODELS`, the closed list: a key pays for these models and
  for no others, so a studio cannot point the agent at an arbitrary model name;
- `ProviderKey`, a string whose `repr`/`str`/format never show the secret, so a log
  line, a span attribute or a traceback that carries one prints `…x7Qp`;
- `mask`, the only thing the panel ever shows;
- the ENVELOPE (`seal`/`open_sealed`): a fresh data key per stored key, wrapped by a
  key-encryption key that lives behind the `KeyWrapper` interface. The instance
  wrapper reads `BYOK_KEK`; Cloud plugs a KMS wrapper in through the same
  interface (F1's extension points) and no call site changes;
- `validate`, one cheap call that says whether the provider accepts the key.

## Why the AAD is `tenant:provider`

A ciphertext copied from one row to another (a SQL slip, a hostile restore) must not
open under the other row: tenant and provider are bound as additional authenticated
data, so a swap fails the tag instead of handing studio B the key of studio A.

## Why the validation never puts the key in a URL

Google accepts `?key=…`, and an HTTP client's error message carries the URL — which is
how a key ends up in an exception, then in a log. The key goes in a HEADER, and the
failure paths here log the exception CLASS and never its text.
"""

from __future__ import annotations

import base64
import os
import struct
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final, Literal, Protocol

import httpx2 as httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROVIDER_GEMINI: Final = "gemini"
PROVIDER_OPENAI: Final = "openai"
PROVIDERS: Final = (PROVIDER_GEMINI, PROVIDER_OPENAI)

#: The closed list of models a studio's own key may pay for. A model is added here
#: when it is in `MODEL_PRICES` and has been measured; the list is not a free text
#: field (D5, «lista cerrada de modelos bancados»). Gemini serves every surface,
#: OpenAI only the assistant (`model_eligibility.SURFACES_A_PROVIDER_CAN_SERVE`).
BANKED_MODELS: Final[dict[str, tuple[str, ...]]] = {
    PROVIDER_GEMINI: ("gemini-3.6-flash",),
    PROVIDER_OPENAI: ("gpt-5.6-terra",),
}

STATUS_VALID: Final = "valid"
STATUS_INVALID: Final = "invalid"
#: The provider could not be asked (network, 5xx): saved, and says so.
STATUS_UNCHECKED: Final = "unchecked"
STATUSES: Final = (STATUS_VALID, STATUS_INVALID, STATUS_UNCHECKED)

#: Longest key a provider issues, with room. A paste of a whole file is refused.
MAX_KEY_LENGTH: Final = 512
MIN_KEY_LENGTH: Final = 20

#: How many characters of the key the panel shows.
VISIBLE_TAIL: Final = 4

ENVELOPE_VERSION: Final = 1


class ProviderKey(str):
    """The plaintext of a provider key that refuses to print itself.

    A `str` subclass so it passes to an SDK as the string it is, and so `==` and
    hashing behave; what changes is every way a human or a logger would render it.
    `reveal()` is the one explicit door, and a grep for it lists every place a
    secret is read as plaintext.
    """

    __slots__ = ()

    def reveal(self) -> str:
        return str.__str__(self)

    def __repr__(self) -> str:
        return f"ProviderKey({mask(self.reveal())})"

    def __str__(self) -> str:
        return mask(self.reveal())

    def __format__(self, spec: str) -> str:
        return format(mask(self.reveal()), spec)

    def __reduce__(self) -> tuple[type, tuple[str]]:  # pickling must not leak it either
        return (ProviderKey, ("",))


def mask(plaintext: str) -> str:
    """`…x7Qp`: the last characters and nothing of the front, which names the issuer."""
    tail = str.__str__(plaintext)[-VISIBLE_TAIL:] if plaintext else ""
    return f"…{tail}" if tail else "…"


def last4(plaintext: str) -> str:
    return str.__str__(plaintext)[-VISIBLE_TAIL:]


def looks_like_a_key(provider: str, plaintext: str) -> bool:
    """Shape only: printable, no spaces, plausible length. The provider decides the rest."""
    s = str.__str__(plaintext)
    if provider not in PROVIDERS or not (MIN_KEY_LENGTH <= len(s) <= MAX_KEY_LENGTH):
        return False
    return s.isascii() and s.isprintable() and not any(c.isspace() for c in s)


def banked_models(provider: str) -> tuple[str, ...]:
    return BANKED_MODELS.get(provider, ())


def is_banked(model: str, provider: str | None = None) -> bool:
    """Whether a studio's key may pay for `model` (on `provider`, when given)."""
    if provider is not None:
        return model in banked_models(provider)
    return any(model in models for models in BANKED_MODELS.values())


# --- The envelope ----------------------------------------------------------------


class KeyWrapper(Protocol):
    """Wraps and unwraps a data key. `version` is stored beside the ciphertext so a
    rotation can tell which key-encryption key sealed which row."""

    @property
    def version(self) -> int: ...

    def wrap(self, data_key: bytes, aad: bytes) -> bytes: ...

    def unwrap(self, wrapped: bytes, aad: bytes) -> bytes: ...


class SealError(Exception):
    """The stored key could not be opened. Carries NO payload: not the blob, not the AAD."""


class NotConfigured(Exception):
    """No key-encryption key is configured. The route turns it into a 503, never a stored key."""


@dataclass(frozen=True)
class InstanceKeyWrapper:
    """The self-hosted wrapper: AES-256-GCM under the instance's own key (`BYOK_KEK`).

    Cloud replaces it with a KMS-backed wrapper behind the same two methods.
    """

    kek: bytes
    version: int = 1

    def __post_init__(self) -> None:
        if len(self.kek) != 32:
            raise NotConfigured("the instance key-encryption key must be 32 bytes")

    def wrap(self, data_key: bytes, aad: bytes) -> bytes:
        nonce = os.urandom(12)
        return nonce + AESGCM(self.kek).encrypt(nonce, data_key, aad)

    def unwrap(self, wrapped: bytes, aad: bytes) -> bytes:
        try:
            return AESGCM(self.kek).decrypt(wrapped[:12], wrapped[12:], aad)
        except InvalidTag as exc:
            raise SealError("the data key did not open") from exc


def instance_wrapper(encoded_kek: str, version: int = 1) -> InstanceKeyWrapper:
    """From the base64 of 32 random bytes (`openssl rand -base64 32`)."""
    if not encoded_kek:
        raise NotConfigured("BYOK_KEK is empty")
    try:
        raw = base64.b64decode(encoded_kek, validate=True)
    except ValueError as exc:
        raise NotConfigured("BYOK_KEK is not base64") from exc
    return InstanceKeyWrapper(kek=raw, version=version)


def _aad(tenant_id: str, provider: str) -> bytes:
    return f"aerset:byok:{ENVELOPE_VERSION}:{tenant_id}:{provider}".encode()


def seal(plaintext: str, *, tenant_id: str, provider: str, wrapper: KeyWrapper) -> bytes:
    """`plaintext` → one opaque blob: version, wrapped data key, nonce, ciphertext."""
    aad = _aad(tenant_id, provider)
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    body = AESGCM(data_key).encrypt(nonce, str.__str__(plaintext).encode(), aad)
    wrapped = wrapper.wrap(data_key, aad)
    return (
        struct.pack(">BBH", ENVELOPE_VERSION, wrapper.version, len(wrapped))
        + wrapped
        + nonce
        + body
    )


def sealed_wrapper_version(blob: bytes) -> int:
    """Which key-encryption key sealed this blob (for a rotation sweep)."""
    return struct.unpack(">BBH", blob[:4])[1]


def open_sealed(blob: bytes, *, tenant_id: str, provider: str, wrapper: KeyWrapper) -> ProviderKey:
    """The inverse of `seal`. Any failure is a `SealError` with no detail."""
    try:
        version, _wv, wlen = struct.unpack(">BBH", blob[:4])
        if version != ENVELOPE_VERSION:
            raise SealError("unknown envelope version")
        wrapped = blob[4 : 4 + wlen]
        nonce = blob[4 + wlen : 16 + wlen]
        body = blob[16 + wlen :]
        aad = _aad(tenant_id, provider)
        data_key = wrapper.unwrap(wrapped, aad)
        return ProviderKey(AESGCM(data_key).decrypt(nonce, body, aad).decode())
    except SealError:
        raise
    except Exception as exc:
        raise SealError("the stored key did not open") from exc


# --- Validation ------------------------------------------------------------------

Verdict = Literal["valid", "invalid", "unchecked"]

_PROBES = {
    # The cheapest authenticated reads each provider has: a model list, no tokens, no cost.
    PROVIDER_GEMINI: (
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
        "x-goog-api-key",
        "",
    ),
    PROVIDER_OPENAI: ("https://api.openai.com/v1/models?limit=1", "Authorization", "Bearer "),
}

#: Statuses that say the KEY is wrong, as opposed to the provider being unwell.
_REJECTED = frozenset({400, 401, 403})


def verdict_for_status(status: int) -> Verdict:
    if 200 <= status < 300:
        return STATUS_VALID
    if status in _REJECTED:
        return STATUS_INVALID
    return STATUS_UNCHECKED


async def validate(
    provider: str,
    plaintext: str,
    *,
    client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> Verdict:
    """Ask the provider whether it accepts the key, with one free read.

    Never raises and never returns or logs text from the failure: a network error is
    `unchecked`, and the only thing that leaves is the verdict.
    """
    url, header, prefix = _PROBES[provider]
    make = client_factory or (lambda: httpx.AsyncClient(timeout=8.0))
    try:
        async with make() as client:
            response = await client.get(url, headers={header: prefix + str.__str__(plaintext)})
    except Exception:
        return STATUS_UNCHECKED
    return verdict_for_status(response.status_code)


# --- The route of ONE turn ------------------------------------------------------

#: How the API hands the opened key to the agent: HEADERS, never the body (bodies end up in
#: dumps and traces; the gateway key travels the same way). The agent is reachable only from
#: the API pod (NetworkPolicy), so this stays inside the cluster.
BYOK_PROVIDER_HEADER: Final = "x-aerset-byok-provider"
BYOK_KEY_HEADER: Final = "x-aerset-byok-key"
BYOK_RESERVE_PROVIDER_HEADER: Final = "x-aerset-byok-reserve-provider"
BYOK_RESERVE_KEY_HEADER: Final = "x-aerset-byok-reserve-key"


class ByokKeyMissing(RuntimeError):
    """The turn is on the studio's own key and the model asked for is not one it can pay.

    Deliberately NOT a `ProviderKeyMissing`: that one is answered with the reserve and, below
    it, with OUR key. A BYOK turn never falls back to the platform's key (D5)."""


@dataclass(frozen=True)
class ByokRoute:
    """The studio's own key(s) for one turn: the primary provider, and a second one only
    when the studio gave BOTH (the cross-provider reserve exists only then, D5).

    `repr=False` on both keys and `ProviderKey` masks itself besides: this object is carried
    in the agent's deps and must reach no dump, span or traceback.
    """

    provider: str
    key: ProviderKey = field(repr=False, compare=False)
    reserve_provider: str | None = None
    reserve_key: ProviderKey | None = field(default=None, repr=False, compare=False)

    @property
    def model(self) -> str:
        return banked_models(self.provider)[0]

    @property
    def fallback_model(self) -> str:
        """The other provider's banked model when the studio has both keys; otherwise the
        served model itself, which the agent reads as «no second rung»."""
        if self.reserve_provider is not None:
            return banked_models(self.reserve_provider)[0]
        return self.model

    def key_for(self, model: str) -> ProviderKey | None:
        """The key that pays `model`, or None. Only a banked model is ever payable."""
        for provider, key in (
            (self.provider, self.key),
            (self.reserve_provider, self.reserve_key),
        ):
            if provider is not None and key is not None and is_banked(model, provider):
                return key
        return None

    def headers(self) -> dict[str, str]:
        out = {BYOK_PROVIDER_HEADER: self.provider, BYOK_KEY_HEADER: self.key.reveal()}
        if self.reserve_provider is not None and self.reserve_key is not None:
            out[BYOK_RESERVE_PROVIDER_HEADER] = self.reserve_provider
            out[BYOK_RESERVE_KEY_HEADER] = self.reserve_key.reveal()
        return out


def route_from_headers(get: Callable[[str, str], str]) -> ByokRoute | None:
    """The inverse of `ByokRoute.headers`, with a `headers.get`-like callable.

    No BYOK header at all is no route (the platform's turn, as before). A header set that
    does not make a coherent route RAISES `ByokKeyMissing`: a studio that chose its own key
    must never end up silently paying with ours because a header was malformed."""
    provider, key = get(BYOK_PROVIDER_HEADER, ""), get(BYOK_KEY_HEADER, "")
    if not provider and not key:
        return None
    if not looks_like_a_key(provider, key):
        raise ByokKeyMissing("the studio's key arrived malformed")
    r_provider, r_key = get(BYOK_RESERVE_PROVIDER_HEADER, ""), get(BYOK_RESERVE_KEY_HEADER, "")
    if r_provider and r_key and r_provider != provider and looks_like_a_key(r_provider, r_key):
        return ByokRoute(provider, ProviderKey(key), r_provider, ProviderKey(r_key))
    return ByokRoute(provider, ProviderKey(key))
