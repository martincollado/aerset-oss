# SPDX-License-Identifier: AGPL-3.0-or-later
"""Apple App Attest: what a phone has to prove before it is handed a credential.

Carril **C1** of `docs/decisiones/acceso-movil-dossier.md` (issue #261). Carriles
A and B made the credential short-lived, rotating and revocable; none of that
answers the one question the dossier keeps returning to — **is the thing asking
for a credential our app, on a real device?** §2.10 measured that anybody who can
reach the API can present a link code, and §5.2 is why the answer is not a second
factor asked of the pilot: «el segundo factor correcto es la atestación del
dispositivo, que no le pide nada al piloto».

This module is the verifier, and it is **pure**: bytes in, a dataclass or a
refusal out. No database, no settings, no clock of its own — `now` arrives as an
argument for the same reason the persistence layer never reads `datetime.now()`
inside a query. `apps/api/routes/link.py` is the cable; this is the check.

## What Apple's flow actually is, in four moves

1. The app calls `DCAppAttestService.generateKey()` and gets a **key id**. The
   private key never leaves the Secure Enclave.
2. The server issues a **challenge** — a nonce it will not accept twice.
3. The app calls `attestKey(keyId, clientDataHash: SHA256(challenge))` and Apple
   returns a CBOR **attestation object**: a certificate chain rooted at Apple's
   App Attest root, plus `authData`.
4. The server verifies the object *against the challenge it issued*, and from
   then on the key id is the device's name.

`@expo/app-integrity` fixes move 3's hash for us: its Swift module does
`Data(SHA256.hash(data: Data(challenge.utf8)))`, which is why
`client_data_hash` is **not a field of the request** — see `_client_data_hash`.

## The seven checks, from Apple «Validating apps that connect to your server»

In Apple's own order, and every one of them is a `raise` below:

1. the `x5c` chain validates to the **App Attest root**, and every certificate in
   it is inside its validity window at `now`;
2. `clientDataHash = SHA256(challenge)`, `nonce = SHA256(authData ‖ clientDataHash)`;
3. that nonce equals the single octet string in the leaf's `1.2.840.113635.100.8.2`
   extension;
4. the **key identifier** — `SHA256` of the leaf's uncompressed P-256 public
   point — equals the `key_id` the client sent;
5. `authData.rpIdHash == SHA256(<teamId>.<bundleId>)`;
6. the counter is **zero** (an attestation is the first use of a fresh key);
7. the `aaguid` is `appattest` (a store or TestFlight build) or
   `appattestdevelop` (one built and signed locally) — and **which of the two is
   allowed is the caller's decision**, not this module's.

Check 8 in Apple's list —«the credential id equals the key id»— is folded into 4:
`authData`'s credential id IS the key id, so comparing both against the same
`key_id` argument is the same assertion twice and is written once, out loud.

## What this module deliberately does NOT do

- **It does not talk to Apple.** The `receipt` in `attStmt` is the thing you POST
  to `https://data.appattest.apple.com/v1/attestationData` for a fraud metric and
  a risk score, and doing that would make linking a phone depend on an outbound
  call to a third party at the exact moment somebody is standing in a field. The
  receipt is **stored verbatim** so the question can be asked later, offline, by
  whoever wants the number. Same discipline as ADR-055's rule about `enaire.es`:
  a dependency on somebody else's uptime is a decision, not a detail.
- **It does not sign every request.** Per-request signatures are the DPoP shape
  the dossier calls C2 in full, and they are still not here: what this module
  gained on 2026-09-12 is `verify_assertion`, the SECOND moment worth a
  signature — the ROTATION. Apple's own guidance is that an assertion belongs on
  the requests that matter and not on all of them, so «every call» was never the
  target; see `verify_assertion` for where the line was drawn and what the
  remaining option costs.
- **It knows nothing about Android.** Play Integrity is out of C1 — there is no
  Google account for this product yet — and the seam it leaves is
  `AttestationPlatform`: an `attestation` document records which platform vouched
  for the device, so the day a Play Integrity verdict is verified it becomes a
  second `verify_*` function and a second value here, and nothing that reads the
  column has to learn a new shape.

## Why hand-rolled and not `pyattest`

Measured on 2026-09-11. `pyattest` 1.0.5 (MIT, released 2026-07-14) does exactly
this and Play Integrity too, and it was **rejected on its dependency list**:
`cbor2`, `pyhanko_certvalidator`, `pyjwt`, `python-jose[cryptography]` and
`cryptography` — five direct dependencies, five ceilings to keep and five licence
decisions under `tests/test_dependency_licences.py`, one of them `python-jose`,
whose whole job here would be nothing (App Attest carries no JWT). What is
actually needed is a CBOR decoder and ECDSA verification: `cbor2` is new, and
`cryptography` was already in the resolution at 50.0.0 as a transitive of
`google-auth`. So the cost is **one** new package, and the checks above are in a
file somebody can read, which is the point of a security check.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Final

import cbor2
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256, HashAlgorithm
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_der_public_key,
)

#: Apple's App Attest root, fetched from
#: https://www.apple.com/certificateauthority/Apple_App_Attestation_Root_CA.pem
#: on **2026-09-11**. `CN=Apple App Attestation Root CA, O=Apple Inc.`, valid
#: 2020-03-18 → **2045-03-15**, SHA-256 fingerprint
#: `1C:B9:82:3B:A2:8B:A6:AD:2D:33:A0:06:94:1D:E2:AE:4F:51:3E:F1:D4:E8:31:B9:F7:E0:FA:7B:62:42:C9:32`.
#:
#: **It is pinned in the source and not fetched**, and that is the decision: a
#: root downloaded at startup is a root somebody else can change, and a root
#: downloaded per request makes linking a phone depend on `apple.com` answering.
#: Twenty-five years of validity means this constant outlives every other number
#: in this repository; the fingerprint is written above so a future reader can
#: check that what is here is what Apple publishes without trusting this comment.
APPLE_APP_ATTEST_ROOT_PEM: Final = b"""-----BEGIN CERTIFICATE-----
MIICITCCAaegAwIBAgIQC/O+DvHN0uD7jG5yH2IXmDAKBggqhkjOPQQDAzBSMSYw
JAYDVQQDDB1BcHBsZSBBcHAgQXR0ZXN0YXRpb24gUm9vdCBDQTETMBEGA1UECgwK
QXBwbGUgSW5jLjETMBEGA1UECAwKQ2FsaWZvcm5pYTAeFw0yMDAzMTgxODMyNTNa
Fw00NTAzMTUwMDAwMDBaMFIxJjAkBgNVBAMMHUFwcGxlIEFwcCBBdHRlc3RhdGlv
biBSb290IENBMRMwEQYDVQQKDApBcHBsZSBJbmMuMRMwEQYDVQQIDApDYWxpZm9y
bmlhMHYwEAYHKoZIzj0CAQYFK4EEACIDYgAERTHhmLW07ATaFQIEVwTtT4dyctdh
NbJhFs/Ii2FdCgAHGbpphY3+d8qjuDngIN3WVhQUBHAoMeQ/cLiP1sOUtgjqK9au
Yen1mMEvRq9Sk3Jm5X8U62H+xTD3FE9TgS41o0IwQDAPBgNVHRMBAf8EBTADAQH/
MB0GA1UdDgQWBBSskRBTM72+aEH/pwyp5frq5eWKoTAOBgNVHQ8BAf8EBAMCAQYw
CgYIKoZIzj0EAwMDaAAwZQIwQgFGnByvsiVbpTKwSga0kP0e8EeDS4+sQmTvb7vn
53O5+FRXgeLhpJ06ysC5PrOyAjEAp5U4xDgEgllF7En3VcE3iexZZtKeYnpqtijV
oyFraWVIyd/dganmrduC1bmTBGwD
-----END CERTIFICATE-----
"""

#: The OID of the leaf extension that carries the nonce. Apple's own number; it
#: is not registered anywhere a reader can look it up, which is why the name says
#: what it is for.
NONCE_EXTENSION_OID: Final = x509.ObjectIdentifier("1.2.840.113635.100.8.2")

#: The `aaguid` of a build signed for the App Store or TestFlight — nine bytes of
#: ASCII and seven of padding, which is Apple's encoding and not ours.
AAGUID_PRODUCTION: Final = b"appattest\x00\x00\x00\x00\x00\x00\x00"
#: The `aaguid` of a build run from Xcode or installed from a development
#: profile. **It is a different device story, not a different format**: the key
#: is still in the Secure Enclave and Apple still signed the chain; what it does
#: not prove is that the binary came from the store.
AAGUID_DEVELOPMENT: Final = b"appattestdevelop"

#: `authData` is fixed-width up to the credential id. Named rather than sliced
#: inline because the offsets are the kind of thing that gets a `+1` in a hurry.
_RP_ID_HASH = slice(0, 32)
_FLAGS = 32
_COUNTER = slice(33, 37)
_AAGUID = slice(37, 53)
_CRED_ID_LENGTH = slice(53, 55)
_CRED_ID_START = 55
#: The shortest `authData` that can carry a 32-byte key id.
_MIN_AUTH_DATA = _CRED_ID_START + 32


class AttestationPlatform(StrEnum):
    """Who vouched for the device.

    One value today and the enum exists anyway: it is the **seam** carril C1
    leaves for Play Integrity. What goes into `extension_tokens.attestation` is a
    document that names its platform, so adding Android is adding a value and a
    verifier — and nothing that reads the column has to learn a new shape or
    guess from the presence of a field.
    """

    APPLE_APP_ATTEST = "apple-app-attest"
    #: Not implemented. Written down so that the day it is, it is not spelt
    #: `play_integrity` in one file and `google` in another.
    PLAY_INTEGRITY = "play-integrity"


class AttestationEnvironment(StrEnum):
    """Which App Attest environment the device's `aaguid` claims."""

    PRODUCTION = "production"
    DEVELOPMENT = "development"


class AttestationRefused(Exception):
    """The attestation does not hold.

    One class for every failed check, and the **reason travels on `reason`** —
    which is the same split `auth.py::_refuse_bearer` makes and the same
    argument: the operator's log is allowed to know whether a chain was
    untrusted, a nonce wrong or an `aaguid` a development one; the phone is told
    one sentence. §1.2 of the dossier is not negotiable, and a verifier that
    returns a taxonomy to the caller is how it gets leaked by accident.
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Attested:
    """What a verified attestation leaves behind, ready to be stored as `jsonb`.

    **The public key is kept and it is the one thing here with a future.** C1
    does not use it — nothing asks this device to sign anything yet — but C2
    (assertions per request) cannot exist without the key the attestation
    established, and recovering it later means re-verifying an attestation
    nobody kept. Storing it costs 120 characters per credential.
    """

    key_id: str
    """Base64 of the key identifier, exactly as the app sent it."""
    platform: AttestationPlatform
    environment: AttestationEnvironment
    public_key_der: str
    """Base64 DER of the SubjectPublicKeyInfo. What C2 will verify against."""
    receipt: str
    """Base64 of Apple's receipt. **Never checked here** — see the header."""
    counter: int
    app_id: str
    """The `<teamId>.<bundleId>` this was verified against, so a row says which."""
    verified_at: str
    """ISO-8601 UTC. The row's `created_at` is the redemption, not the check."""

    def as_document(self) -> dict[str, Any]:
        """The `jsonb` that goes into `extension_tokens.attestation`."""
        return {
            "platform": str(self.platform),
            "environment": str(self.environment),
            "key_id": self.key_id,
            "public_key_der": self.public_key_der,
            "receipt": self.receipt,
            "counter": self.counter,
            "app_id": self.app_id,
            "verified_at": self.verified_at,
        }


def app_id_of(team_id: str, bundle_id: str) -> str:
    """Apple's App ID: the team, a dot, the bundle. `rpIdHash` is its SHA-256."""
    return f"{team_id}.{bundle_id}"


def _client_data_hash(challenge: str) -> bytes:
    """`SHA256(utf8(challenge))`, and **the client never gets to choose it**.

    Apple's API takes a `clientDataHash` and Expo's module computes it from a
    plain string: `Data(SHA256.hash(data: Data(challenge.utf8)))`
    (`expo-app-integrity/ios/IntegrityModule.swift`, read at tag `sdk-57` on
    2026-09-11). So the server can derive the very same hash from the challenge
    it issued, and **that is why `client_data_hash` is not a request field**.

    Accepting it from the phone would be accepting the verifier's own expected
    value from the thing being verified: the nonce check becomes «does this
    attestation match the hash whoever sent it says it matches», which is no
    check at all. The challenge is ours, stored against the link code, used once.
    """
    return hashlib.sha256(challenge.encode()).digest()


def _hash_for(certificate: x509.Certificate) -> HashAlgorithm:
    algorithm = certificate.signature_hash_algorithm
    if algorithm is None:  # pragma: no cover - Apple's chain is ECDSA/SHA-2
        raise AttestationRefused("chain", "a certificate in the chain is not signed with a hash")
    return algorithm


def _verify_signed_by(child: x509.Certificate, parent: x509.Certificate) -> None:
    """`parent` signed `child`, and it is an EC key that did it.

    Written by hand rather than with `x509.verification.PolicyBuilder` because
    that API is built for **server** certificates: it wants a subject name to
    match against, and an App Attest leaf has none — its identity is the nonce
    extension and the key id. What is actually needed is three facts (issuer,
    signature, dates) and they fit in a screen.
    """
    key = parent.public_key()
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise AttestationRefused("chain", "a CA in the chain is not an EC key")
    if child.issuer != parent.subject:
        raise AttestationRefused("chain", "the chain does not link issuer to subject")
    try:
        key.verify(child.signature, child.tbs_certificate_bytes, ec.ECDSA(_hash_for(child)))
    except Exception as failure:
        raise AttestationRefused("chain", "a signature in the chain does not verify") from failure


def _verify_chain(
    x5c: list[bytes], roots: tuple[x509.Certificate, ...], now: datetime
) -> x509.Certificate:
    """The `x5c`, up to a trusted root. Returns the leaf.

    Apple sends leaf + intermediate and **not** the root, so the root is appended
    from the constant above. Every certificate is checked against `now` first:
    an expired leaf is the single most likely honest failure here (a phone whose
    clock is fine and whose attestation sat in a retry queue), and it must not be
    reported as a broken chain.
    """
    if not x5c:
        raise AttestationRefused("chain", "the attestation carries no certificates")
    try:
        chain = [x509.load_der_x509_certificate(der) for der in x5c]
    except Exception as failure:
        raise AttestationRefused("chain", "a certificate in x5c is not DER") from failure

    for certificate in chain:
        if not certificate.not_valid_before_utc <= now <= certificate.not_valid_after_utc:
            raise AttestationRefused("expired", "a certificate in the chain is outside its window")

    anchor = next((r for r in roots if r.subject == chain[-1].issuer), None)
    if anchor is None:
        raise AttestationRefused("untrusted", "the chain does not end at a trusted root")
    for child, parent in zip(chain, [*chain[1:], anchor], strict=True):
        _verify_signed_by(child, parent)
    return chain[0]


def _nonce_of(leaf: x509.Certificate) -> bytes:
    """The octet string inside `1.2.840.113635.100.8.2`.

    The extension's value is `SEQUENCE { [1] EXPLICIT { OCTET STRING nonce } }`
    and `cryptography` has no parser for it, so the DER is walked by hand. The
    nonce is a SHA-256 digest, so it is **32 bytes and the last 32 bytes** of the
    structure — asserting the length is what makes the shortcut safe rather than
    lucky, because a value that is not this shape cannot end in a 32-byte octet
    string preceded by `04 20`.
    """
    try:
        extension = leaf.extensions.get_extension_for_oid(NONCE_EXTENSION_OID)
    except x509.ExtensionNotFound as failure:
        raise AttestationRefused("nonce", "the leaf carries no App Attest nonce") from failure
    value = extension.value
    der = value.value if isinstance(value, x509.UnrecognizedExtension) else b""
    if len(der) < 34 or der[-34:-32] != b"\x04\x20":
        raise AttestationRefused("nonce", "the nonce extension is not an octet string of 32 bytes")
    return der[-32:]


def _key_identifier(leaf: x509.Certificate) -> bytes:
    """Apple's key id: `SHA256` of the uncompressed P-256 point, `04 ‖ X ‖ Y`."""
    key = leaf.public_key()
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise AttestationRefused("key", "the attested key is not an EC key")
    point = key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return hashlib.sha256(point).digest()


def verify_attestation(
    *,
    attestation: bytes,
    key_id: bytes,
    challenge: str,
    app_id: str,
    allow_development: bool,
    now: datetime | None = None,
    roots: tuple[x509.Certificate, ...] | None = None,
) -> Attested:
    """Apple's seven checks, in Apple's order. Raises `AttestationRefused`.

    `allow_development` is the caller's and not this module's, and the asymmetry
    is deliberate: a build signed locally attests with `appattestdevelop`, which
    proves a Secure Enclave and an Apple-signed chain but **not** that the binary
    came from the store. That is exactly what stg wants (a dev client on a real
    phone is how this gets exercised at all) and exactly what pro must not have.

    `roots` exists for the tests and for nothing else. There is no way to obtain
    a real Apple-signed attestation without a real device, so the suite builds a
    **synthetic** chain under a root of its own and passes it here — which tests
    every one of the seven checks and does **not** test that Apple's root is the
    right bytes. That second fact is checked by the fingerprint written next to
    the constant and by the first phone that ever links.
    """
    moment = now or datetime.now(tz=UTC)
    trusted = roots if roots is not None else _apple_roots()

    try:
        envelope = cbor2.loads(attestation)
    except Exception as failure:
        raise AttestationRefused("format", "the attestation is not CBOR") from failure
    if not isinstance(envelope, dict) or envelope.get("fmt") != "apple-appattest":
        raise AttestationRefused("format", "the attestation is not an apple-appattest object")
    statement = envelope.get("attStmt")
    auth_data = envelope.get("authData")
    if not isinstance(statement, dict) or not isinstance(auth_data, bytes):
        raise AttestationRefused("format", "the attestation object is missing attStmt or authData")
    x5c = statement.get("x5c")
    if not isinstance(x5c, list) or not all(isinstance(der, bytes) for der in x5c):
        raise AttestationRefused("format", "x5c is not a list of certificates")

    # 1 · the chain, and its dates.
    leaf = _verify_chain(list(x5c), trusted, moment)

    # 2-3 · the nonce. This is the check the challenge exists for: it is what
    # ties THIS attestation to THIS link code and makes a replay of somebody
    # else's attestation object worth nothing.
    expected = hashlib.sha256(auth_data + _client_data_hash(challenge)).digest()
    if _nonce_of(leaf) != expected:
        raise AttestationRefused("nonce", "the attestation was not made for this challenge")

    # 4 · the key id, from the attested public key.
    if _key_identifier(leaf) != key_id:
        raise AttestationRefused("key", "the attested key is not the key id presented")

    if len(auth_data) < _MIN_AUTH_DATA:
        raise AttestationRefused("format", "authData is too short to carry a credential id")

    # 5 · the app. A valid attestation from a DIFFERENT app is a valid
    # attestation, and without this check it would open this door.
    if auth_data[_RP_ID_HASH] != hashlib.sha256(app_id.encode()).digest():
        raise AttestationRefused("app", "the attestation belongs to another application")

    # 6 · the counter. An attestation is a fresh key's first use; anything else
    # is an assertion being passed off as one.
    counter = int.from_bytes(auth_data[_COUNTER], "big")
    if counter != 0:
        raise AttestationRefused("counter", f"an attestation with counter {counter}")

    # 7 · the environment, and whether this caller accepts it.
    aaguid = auth_data[_AAGUID]
    if aaguid == AAGUID_PRODUCTION:
        environment = AttestationEnvironment.PRODUCTION
    elif aaguid == AAGUID_DEVELOPMENT:
        environment = AttestationEnvironment.DEVELOPMENT
    else:
        raise AttestationRefused("aaguid", "the attestation carries an unknown aaguid")
    if environment is AttestationEnvironment.DEVELOPMENT and not allow_development:
        raise AttestationRefused("aaguid", "a development build attested against this environment")

    # 8 · folded into 4, and written out loud: authData's credential id IS the
    # key id, so this is the same assertion against the other half of the object.
    length = int.from_bytes(auth_data[_CRED_ID_LENGTH], "big")
    credential_id = auth_data[_CRED_ID_START : _CRED_ID_START + length]
    if credential_id != key_id:
        raise AttestationRefused("key", "authData names a different credential")

    receipt = statement.get("receipt")
    return Attested(
        key_id=base64.b64encode(key_id).decode(),
        platform=AttestationPlatform.APPLE_APP_ATTEST,
        environment=environment,
        public_key_der=base64.b64encode(
            leaf.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
        ).decode(),
        receipt=base64.b64encode(receipt).decode() if isinstance(receipt, bytes) else "",
        counter=counter,
        app_id=app_id,
        verified_at=moment.isoformat(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Carril C2 · the attested key signs the ROTATION (2026-09-12)
#
# C1 proved the device once, at the mint. From then on the credential was an
# ordinary bearer again: §2.6 of the dossier says so out loud —«nada por debajo
# de una firma por petición cambia la naturaleza de un bearer»— and §2.2 is the
# hole that stays open, a credential copied off a phone looking exactly like one
# busy phone. Carril B closed half of it by making the refresh single-use, so a
# copy that ROTATES shows itself; what it could not close is the copy that
# rotates FIRST and leaves the real phone to be the one that looks like the
# thief. An assertion closes that: the rotation is signed by a key that never
# left the Secure Enclave of the handset that linked, so a copied refresh token
# on another device is a secret with nothing to sign it.
#
# **WHY THE ROTATION AND NOT EVERY REQUEST, in Apple's own words.** «Establishing
# your app's integrity» (read 2026-09-12,
# https://developer.apple.com/documentation/devicecheck/establishing-your-app-s-integrity):
# «There's no restriction on the number of assertions that you can make with a
# key. Nevertheless, you typically reserve assertions for requests made at
# sensitive moments in your app's life cycle, like when the app downloads premium
# content.» Apple does NOT use the phrase «high-value» and it does not forbid
# signing everything — it says reserve them. The rotation is this product's
# sensitive moment: it is the one request that hands out a new credential, and it
# already happens exactly once every five minutes per phone rather than once per
# tap. `apps/api/routes/link.py::_assert_or_revoke` carries the arithmetic.
#
# **AND WHY RE-LINKING IS THE ANSWER WHEN A PHONE CANNOT SIGN, also Apple's.**
# Same page, «Start over on reinstallation»: «The keys that you generate remain
# valid through regular app updates, but don't survive app reinstallation, device
# migration, or restoration of a device from a backup. In these cases, you need to
# start the process from the beginning and generate a new key.» So «this handset
# holds a credential and can no longer sign for it» is a state Apple expects, its
# prescribed cure is a NEW key — which for us is a new link — and the three ways
# into it are the same three ways a credential ends up on a device that is not the
# one it was minted for. Refusing it is not harsh; it is the only reading that
# does not also accept the copy.
# ─────────────────────────────────────────────────────────────────────────────

#: An assertion's `authenticatorData` is the attestation's, truncated: there is no
#: `aaguid` and no credential id, because the key is not being introduced — it is
#: being used. Thirty-seven bytes, and asserting the length is what makes the
#: counter slice below a read rather than a guess.
_ASSERTION_AUTH_DATA_LENGTH = 37


@dataclass(frozen=True, slots=True)
class Asserted:
    """What a verified assertion leaves behind. **The counter is the whole of it.**

    A signature proves «the key that linked this phone is here»; the counter is
    what makes a captured signature worth nothing the second time. It is stored
    and the next assertion has to beat it, which is why this dataclass exists at
    all rather than the verifier answering `True`.
    """

    counter: int
    verified_at: str
    """ISO-8601 UTC, for the same reason `Attested.verified_at` exists: the row's
    `updated_at` is the write, not the check."""

    def as_document(self) -> dict[str, Any]:
        """The `jsonb` that goes under `extension_tokens.attestation → assertion`.

        **A nested document and not a new column**, and not a new top-level key
        either: `Attested.counter` is the ATTESTATION's counter — zero, by Apple's
        check 6 — and overwriting it would destroy a recorded fact to store a
        different one. What goes in is a sibling that says what it is.
        """
        return {"counter": self.counter, "verified_at": self.verified_at}


def counter_floor_of(document: dict[str, Any] | None) -> int:
    """The counter an assertion has to beat, read off a stored attestation document.

    Two shapes and one answer. A document written by C1 alone has no `assertion`
    key, and its floor is the attestation's own counter — zero, because Apple's
    check 6 refuses anything else — so the first assertion a phone ever makes has
    to carry **1**, which is what Apple's counter does after an attestation. A
    document C2 has already advanced carries `assertion.counter`.

    It reads defensively and floors at zero rather than raising, and the direction
    is deliberate: a document whose `counter` somebody has hand-edited into a
    string must not become a 500 on the hot path of every phone. **Floored at
    zero, the worst a broken document can do is demand a counter of at least 1,
    which is what a correct one demands anyway.** The dangerous direction —
    accepting a LOWER counter than the one recorded — is unreachable from here.
    """
    if not isinstance(document, dict):
        return 0
    nested = document.get("assertion")
    if isinstance(nested, dict):
        counter = nested.get("counter")
        if isinstance(counter, int) and not isinstance(counter, bool) and counter >= 0:
            return counter
    counter = document.get("counter")
    if isinstance(counter, int) and not isinstance(counter, bool) and counter >= 0:
        return counter
    return 0


def verify_assertion(
    *,
    assertion: bytes,
    client_data: str,
    public_key_der: bytes,
    app_id: str,
    counter_floor: int,
    now: datetime | None = None,
) -> Asserted:
    """Apple's assertion checks, in Apple's order. Raises `AttestationRefused`.

    Pure, like `verify_attestation`: the stored public key and the stored counter
    arrive as arguments, and nothing here reads a database or a clock.

    ## Apple's steps, read on **2026-09-12**, and which of them are here

    «Validating apps that connect to your server» → *Verify the assertion*
    (https://developer.apple.com/documentation/devicecheck/validating-apps-that-connect-to-your-server)
    lists EIGHT. Numbered as Apple numbers them, so a reader can check this
    against the page rather than against this comment:

    1. «Compute `clientDataHash` as the SHA256 hash of `clientData`.» — done, and
       done HERE rather than taken from the request. See below.
    2. «Concatenate `authenticatorData` and `clientDataHash`, and apply a SHA256
       hash over the result to form `nonce`.»
    3. «Use the public key that you store from the attestation object to verify
       that the assertion's `signature` is valid for `nonce`.» — the key C1
       stored on the row, never one named in the request.
    4. «Compute the SHA256 hash of the client's App ID, and verify that it
       matches the `RP ID` in the authenticator data.»
    5. «Verify that the authenticator data's `counter` value is greater than the
       value from the previous assertion, or greater than `0` on the first
       assertion.» — `counter_floor`, and `>` and never `== floor + 1`: Apple
       says the field «reports the number of times your app has used the attested
       key to sign an assertion» and promises no increment size.
    6. «Verify that the embedded challenge in the client data matches the earlier
       challenge to the client.» — **structural here and not a comparison**, and
       that is the shape of this carril: the client data IS the refresh token, and
       the caller derived it from the refresh token it just matched a row by. There
       is no second value that could disagree.
    7-8. `validationCategory` and `bundleVersion` inside the `extensions` CBOR
       dictionary. **NOT implemented, deliberately.** Apple documents the two keys
       for the ATTESTATION object and not for an assertion's authenticator data, so
       implementing them here would mean guessing CBOR keys and then treating a
       guess as a security check — which is how a check stops meaning anything.
       What they would buy is already bought once, at the mint, by the `aaguid`
       (`AttestationEnvironment`): whether the binary came from the store is a
       property of the BUILD, and the build does not change between one assertion
       and the next. Written down so 78 can pick it up with a measurement instead
       of discovering the gap.

    ## `client_data` is a STRING and the hash is derived here, exactly as at the mint

    Measured, not assumed: `@expo/app-integrity`'s
    `generateAssertionAsync(keyId, challenge)` does
    `let clientDataHash = Data(SHA256.hash(data: Data(challenge.utf8)))`
    (`ios/IntegrityModule.swift`, read at 57.0.2 on 2026-09-12) — **the very same
    line as `attestKeyAsync`**. So the module takes a plain string, and the server
    derives the identical hash from a string it minted itself. At the link that
    string is the challenge; at a rotation it is the REFRESH TOKEN. `client_data`
    is therefore a `str` and not a hash on the wire, for the reason
    `_client_data_hash` gives at length: a hash arriving from the thing being
    verified is the verifier's own expected value arriving from the suspect.

    ## What a failure costs, said here because the caller cannot soften it

    A counter that does not advance is a **replay**: the same signed bytes coming
    back. A signature that does not verify is a device that is not the one that
    linked. Neither has an honest phone in it, so the caller's answer is to revoke
    the family, the live head included — the reason carril B3 already revokes it on
    a reused refresh: we cannot tell which of two holders is the phone.
    """
    moment = now or datetime.now(tz=UTC)

    try:
        envelope = cbor2.loads(assertion)
    except Exception as failure:
        raise AttestationRefused("format", "the assertion is not CBOR") from failure
    if not isinstance(envelope, dict):
        raise AttestationRefused("format", "the assertion is not a CBOR map")
    signature = envelope.get("signature")
    auth_data = envelope.get("authenticatorData")
    if not isinstance(signature, bytes) or not isinstance(auth_data, bytes):
        raise AttestationRefused(
            "format", "the assertion is missing signature or authenticatorData"
        )
    if len(auth_data) < _ASSERTION_AUTH_DATA_LENGTH:
        raise AttestationRefused("format", "the assertion's authenticatorData is too short")

    try:
        key = load_der_public_key(public_key_der)
    except Exception as failure:
        raise AttestationRefused(
            "key", "the stored attested key is not a readable public key"
        ) from failure
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise AttestationRefused("key", "the stored attested key is not an EC key")

    # 2 · the signature, over the nonce, with the key the ATTESTATION established.
    nonce = hashlib.sha256(auth_data + _client_data_hash(client_data)).digest()
    try:
        key.verify(signature, nonce, ec.ECDSA(SHA256()))
    except Exception as failure:
        raise AttestationRefused(
            "signature", "the assertion was not signed by the attested key"
        ) from failure

    # 3 · the app. A valid assertion from ANOTHER app of the same team is a valid
    # assertion, and without this check it would open this door.
    if auth_data[_RP_ID_HASH] != hashlib.sha256(app_id.encode()).digest():
        raise AttestationRefused("app", "the assertion belongs to another application")

    # 4 · the counter, STRICTLY greater. Equality is the replay.
    counter = int.from_bytes(auth_data[_COUNTER], "big")
    if counter <= counter_floor:
        raise AttestationRefused(
            "counter", f"an assertion with counter {counter} against a floor of {counter_floor}"
        )

    return Asserted(counter=counter, verified_at=moment.isoformat())


_ROOTS: tuple[x509.Certificate, ...] | None = None


def _apple_roots() -> tuple[x509.Certificate, ...]:
    """Apple's root, parsed once. A module-level cache and not a constant because
    parsing at import time would make a bad PEM an import error in every process
    that touches the domain, including the worker, which never attests anything.
    """
    global _ROOTS
    if _ROOTS is None:
        _ROOTS = (x509.load_pem_x509_certificate(APPLE_APP_ATTEST_ROOT_PEM),)
    return _ROOTS


__all__ = [
    "AAGUID_DEVELOPMENT",
    "AAGUID_PRODUCTION",
    "APPLE_APP_ATTEST_ROOT_PEM",
    "NONCE_EXTENSION_OID",
    "Asserted",
    "AttestationEnvironment",
    "AttestationPlatform",
    "AttestationRefused",
    "Attested",
    "app_id_of",
    "counter_floor_of",
    "verify_assertion",
    "verify_attestation",
]
