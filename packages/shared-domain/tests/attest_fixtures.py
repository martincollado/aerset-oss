# SPDX-License-Identifier: AGPL-3.0-or-later
"""A SYNTHETIC App Attest chain, because a real one needs a real device.

There is no way to obtain an Apple-signed attestation object without an iPhone:
the private key lives in the Secure Enclave and Apple signs the chain. So the
suite builds the whole structure —a root, an intermediate, a leaf carrying the
nonce extension, and the `authData` beside it— under a root of its own, and
passes that root to `verify_attestation(roots=…)`.

**What that tests and what it cannot.** It exercises every one of the seven
checks, in both directions, because each one is about the RELATION between two
parts of the object and none of them cares who signed the top. What it does NOT
test is that `APPLE_APP_ATTEST_ROOT_PEM` holds the bytes Apple publishes; that
is checked by the SHA-256 fingerprint written beside the constant and by the
first phone that ever links. Said out loud here rather than discovered by
somebody who reads the green suite as «App Attest works».

**Since 2026-09-12 it also builds ASSERTIONS** (carril C2), and there the
synthetic chain stops mattering at all: an assertion carries no certificates, so
what is being exercised is the relation between a signature, an
`authenticatorData` and a stored public key — exactly what a real device produces,
with nothing left out. The honest limit moves rather than disappearing: it is that
the device key is `ec.generate_private_key` and not a Secure Enclave, which is the
one fact no test on any machine can assert.

This module is a builder and not a test. It lives beside the tests so the route
tests can use it too without importing from a `test_` module.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import cbor2
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.x509.oid import NameOID

from aerset_domain.app_attest import AAGUID_PRODUCTION, NONCE_EXTENSION_OID

#: The App ID of this product, as `verify_attestation` composes it.
TEAM_ID = "APPLETEAM0"
BUNDLE_ID = "studio.lowlevel.app"
APP_ID = f"{TEAM_ID}.{BUNDLE_ID}"


def _name(common: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common)])


def _nonce_extension(nonce: bytes) -> bytes:
    """`SEQUENCE { [1] EXPLICIT { OCTET STRING nonce } }`, by hand.

    Thirty-eight bytes with a 32-byte digest inside, which is the shape
    `app_attest._nonce_of` walks. Written out because `cryptography` has no
    builder for it and because the reader of that parser needs to see the DER it
    is against.
    """
    octet = b"\x04\x20" + nonce
    explicit = b"\xa1" + bytes([len(octet)]) + octet
    return b"\x30" + bytes([len(explicit)]) + explicit


def _self_signed(
    key: ec.EllipticCurvePrivateKey, common: str, *, not_before: datetime, not_after: datetime
) -> x509.Certificate:
    return (
        x509.CertificateBuilder()
        .subject_name(_name(common))
        .issuer_name(_name(common))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, SHA256())
    )


def key_identifier_of(key: ec.EllipticCurvePublicKey) -> bytes:
    """Apple's key id: `SHA256` of the uncompressed P-256 point."""
    return hashlib.sha256(key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)).digest()


def auth_data(
    *,
    app_id: str = APP_ID,
    counter: int = 0,
    aaguid: bytes = AAGUID_PRODUCTION,
    credential_id: bytes,
    rp_id_hash: bytes | None = None,
) -> bytes:
    """The 55-byte header plus the credential id, exactly as Apple lays it out."""
    return b"".join(
        (
            rp_id_hash if rp_id_hash is not None else hashlib.sha256(app_id.encode()).digest(),
            b"\x40",  # flags; App Attest does not use them and neither do we
            counter.to_bytes(4, "big"),
            aaguid,
            len(credential_id).to_bytes(2, "big"),
            credential_id,
        )
    )


class Chain:
    """A root, an intermediate and the device key, reusable across cases.

    Every chain gets a DISTINCT common name. Two chains sharing one would be
    anchored to each other by subject and then fail on the signature, so «this
    root is not one we trust» would arrive dressed as «this chain is broken» —
    two refusals that the caller counts separately and that a test must not be
    able to confuse.
    """

    def __init__(self, *, now: datetime | None = None) -> None:
        moment = now or datetime.now(tz=UTC)
        label = secrets.token_hex(4)
        self.root_key = ec.generate_private_key(ec.SECP256R1())
        self.root = _self_signed(
            self.root_key,
            f"Synthetic App Attest Root {label}",
            not_before=moment - timedelta(days=1),
            not_after=moment + timedelta(days=365),
        )
        self.intermediate_key = ec.generate_private_key(ec.SECP256R1())
        self.intermediate = (
            x509.CertificateBuilder()
            .subject_name(_name(f"Synthetic App Attest CA {label}"))
            .issuer_name(self.root.subject)
            .public_key(self.intermediate_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(moment - timedelta(days=1))
            .not_valid_after(moment + timedelta(days=180))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(self.root_key, SHA256())
        )
        self.device_key = ec.generate_private_key(ec.SECP256R1())

    @property
    def roots(self) -> tuple[x509.Certificate, ...]:
        return (self.root,)

    @property
    def key_id(self) -> bytes:
        return key_identifier_of(self.device_key.public_key())

    def leaf(
        self,
        nonce: bytes,
        *,
        not_before: datetime | None = None,
        not_after: datetime | None = None,
        omit_nonce: bool = False,
        device_key: ec.EllipticCurvePrivateKey | None = None,
    ) -> x509.Certificate:
        moment = datetime.now(tz=UTC)
        # A leaf asked for an expiry IN THE PAST needs a start before it, or
        # `CertificateBuilder` refuses to build the very case the expiry check
        # exists for.
        opens = not_before or min(
            moment - timedelta(minutes=5), (not_after or moment) - timedelta(minutes=5)
        )
        builder = (
            x509.CertificateBuilder()
            .subject_name(_name("Synthetic App Attest Leaf"))
            .issuer_name(self.intermediate.subject)
            .public_key((device_key or self.device_key).public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(opens)
            .not_valid_after(not_after or moment + timedelta(days=1))
        )
        if not omit_nonce:
            builder = builder.add_extension(
                x509.UnrecognizedExtension(NONCE_EXTENSION_OID, _nonce_extension(nonce)),
                critical=False,
            )
        return builder.sign(self.intermediate_key, SHA256())


def attestation(
    chain: Chain,
    *,
    challenge: str,
    app_id: str = APP_ID,
    counter: int = 0,
    aaguid: bytes = AAGUID_PRODUCTION,
    credential_id: bytes | None = None,
    rp_id_hash: bytes | None = None,
    nonce_challenge: str | None = None,
    receipt: bytes = b"synthetic-receipt",
    fmt: str = "apple-appattest",
    leaf_not_after: datetime | None = None,
    include_root: bool = False,
    device_key: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """A complete CBOR attestation object. Every knob is one of the seven checks.

    `nonce_challenge` is the one knob that is not a field of the object: it is
    what the leaf's nonce was computed FOR, so passing a different string than
    `challenge` produces an attestation that is internally consistent and was
    made for somebody else's challenge — which is the replay this check exists
    to refuse, and it cannot be built by corrupting a byte.
    """
    key = device_key or chain.device_key
    identifier = credential_id if credential_id is not None else key_identifier_of(key.public_key())
    data = auth_data(
        app_id=app_id,
        counter=counter,
        aaguid=aaguid,
        credential_id=identifier,
        rp_id_hash=rp_id_hash,
    )
    signed_for = nonce_challenge if nonce_challenge is not None else challenge
    nonce = hashlib.sha256(data + hashlib.sha256(signed_for.encode()).digest()).digest()
    leaf = chain.leaf(nonce, not_after=leaf_not_after, device_key=device_key)
    x5c = [leaf.public_bytes(Encoding.DER), chain.intermediate.public_bytes(Encoding.DER)]
    if include_root:
        x5c.append(chain.root.public_bytes(Encoding.DER))
    return cbor2.dumps({"fmt": fmt, "attStmt": {"x5c": x5c, "receipt": receipt}, "authData": data})


# ─────────────────────────────────────────────────────────────────────────────
# Carril C2 · the assertion, which is the SAME builder with most of it removed
# ─────────────────────────────────────────────────────────────────────────────


def assertion_auth_data(
    *, app_id: str = APP_ID, counter: int = 1, rp_id_hash: bytes | None = None
) -> bytes:
    """An assertion's `authenticatorData`: thirty-seven bytes and nothing else.

    Apple's own words for the shape — «a simplified authenticator data instance
    in the assertion object, similar to the one in the attestation object, but
    containing only the first few fields, including `RP ID` and `counter`». So no
    `aaguid` and no credential id: the key is not being introduced here, it is
    being USED. The `extensions` dictionary Apple's steps 7-8 talk about is not
    built either, and `app_attest.verify_assertion` says why it is not checked.
    """
    return b"".join(
        (
            rp_id_hash if rp_id_hash is not None else hashlib.sha256(app_id.encode()).digest(),
            b"\x40",  # flags; App Attest does not use them and neither do we
            counter.to_bytes(4, "big"),
        )
    )


def assertion(
    chain: Chain,
    *,
    client_data: str,
    app_id: str = APP_ID,
    counter: int = 1,
    rp_id_hash: bytes | None = None,
    signed_client_data: str | None = None,
    device_key: ec.EllipticCurvePrivateKey | None = None,
    auth_data_override: bytes | None = None,
) -> bytes:
    """A CBOR assertion object. Every knob is one of the checks.

    `signed_client_data` is the knob that is NOT a field of the object, exactly
    like `nonce_challenge` one function up: it is what the signature was actually
    made over, so passing a different string than `client_data` produces an
    assertion that is internally perfect and was made for somebody else's request.
    That is the replay, and it cannot be built by corrupting a byte — a corrupted
    signature fails the same check for the wrong reason.

    `device_key` is the other device: a well-formed assertion signed by a key that
    is not the one the attestation established.
    """
    key = device_key or chain.device_key
    data = (
        auth_data_override
        if auth_data_override is not None
        else assertion_auth_data(app_id=app_id, counter=counter, rp_id_hash=rp_id_hash)
    )
    signed_for = signed_client_data if signed_client_data is not None else client_data
    nonce = hashlib.sha256(data + hashlib.sha256(signed_for.encode()).digest()).digest()
    signature = key.sign(nonce, ec.ECDSA(SHA256()))
    return cbor2.dumps({"signature": signature, "authenticatorData": data})


def attested_public_key_der(
    chain: Chain, *, device_key: ec.EllipticCurvePrivateKey | None = None
) -> bytes:
    """The DER a verified attestation stored, as `verify_assertion` wants it."""
    key = (device_key or chain.device_key).public_key()
    return key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
