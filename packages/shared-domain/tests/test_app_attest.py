# SPDX-License-Identifier: AGPL-3.0-or-later
"""Apple's seven checks, one test each, in both directions.

Carril **C1** of `docs/decisiones/acceso-movil-dossier.md`. A check that only
ever sees good input is not a check: every case here has its twin that must be
refused, and the refusal is asserted by its `reason` so that «wrong nonce» and
«untrusted chain» cannot quietly become the same branch.

The chain is SYNTHETIC and `attest_fixtures.py` says at length why and what that
leaves untested. The one thing worth repeating here: a green run of this file
does not say Apple's root is the right bytes.
"""

from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime, timedelta

import cbor2
import pytest
from attest_fixtures import (
    APP_ID,
    Chain,
    assertion,
    attestation,
    attested_public_key_der,
    key_identifier_of,
)
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_der_public_key,
)

from aerset_domain.app_attest import (
    AAGUID_DEVELOPMENT,
    APPLE_APP_ATTEST_ROOT_PEM,
    Asserted,
    AttestationEnvironment,
    AttestationPlatform,
    AttestationRefused,
    app_id_of,
    counter_floor_of,
    verify_assertion,
    verify_attestation,
)

CHALLENGE = "llq_6c0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b"


@pytest.fixture(scope="module")
def chain() -> Chain:
    """One chain for the whole module: three EC keygens are not free."""
    return Chain()


def _verify(chain: Chain, attestation_bytes: bytes, **overrides: object):
    arguments: dict[str, object] = {
        "attestation": attestation_bytes,
        "key_id": chain.key_id,
        "challenge": CHALLENGE,
        "app_id": APP_ID,
        "allow_development": False,
        "roots": chain.roots,
    }
    arguments.update(overrides)
    return verify_attestation(**arguments)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


def _refusal(chain: Chain, attestation_bytes: bytes, **overrides: object) -> str:
    with pytest.raises(AttestationRefused) as raised:
        _verify(chain, attestation_bytes, **overrides)
    return raised.value.reason


# ─────────────────────────────────────────────────────────────────────────────
# The good case, and what it leaves behind
# ─────────────────────────────────────────────────────────────────────────────


def test_a_well_formed_attestation_verifies(chain: Chain) -> None:
    attested = _verify(chain, attestation(chain, challenge=CHALLENGE))
    assert attested.platform is AttestationPlatform.APPLE_APP_ATTEST
    assert attested.environment is AttestationEnvironment.PRODUCTION
    assert attested.key_id == base64.b64encode(chain.key_id).decode()
    assert attested.counter == 0
    assert attested.app_id == APP_ID


def test_the_stored_document_round_trips_the_attested_key(chain: Chain) -> None:
    """The key is kept because carril **C2** cannot exist without it.

    Assertions per request verify against the key the attestation established;
    recovering it later would mean re-verifying an attestation nobody kept. It
    is the only field of `Attested` that C1 itself never reads.
    """
    attested = _verify(chain, attestation(chain, challenge=CHALLENGE))
    key = load_der_public_key(base64.b64decode(attested.public_key_der))
    assert isinstance(key, ec.EllipticCurvePublicKey)
    assert key_identifier_of(key) == chain.key_id


def test_the_receipt_is_stored_and_never_checked(chain: Chain) -> None:
    """Apple's receipt is kept verbatim so the fraud metric can be asked for
    later, offline. Nothing in this module looks at it — see the header.
    """
    attested = _verify(chain, attestation(chain, challenge=CHALLENGE, receipt=b"whatever"))
    assert base64.b64decode(attested.receipt) == b"whatever"
    assert _verify(chain, attestation(chain, challenge=CHALLENGE, receipt=b"")).receipt == ""


# ─────────────────────────────────────────────────────────────────────────────
# 1 · The chain
# ─────────────────────────────────────────────────────────────────────────────


def test_a_chain_that_ends_nowhere_we_trust_is_refused(chain: Chain) -> None:
    other = Chain()
    assert (
        _refusal(chain, attestation(chain, challenge=CHALLENGE), roots=other.roots) == "untrusted"
    )


def test_apples_own_root_refuses_a_synthetic_chain(chain: Chain) -> None:
    """The default roots are Apple's, and they must not accept our fixture.

    This is the closest this file gets to exercising the pinned constant: it
    cannot say the bytes are right, but it can say they are NOT ours.
    """
    with pytest.raises(AttestationRefused) as raised:
        verify_attestation(
            attestation=attestation(chain, challenge=CHALLENGE),
            key_id=chain.key_id,
            challenge=CHALLENGE,
            app_id=APP_ID,
            allow_development=False,
        )
    assert raised.value.reason == "untrusted"


def test_the_pinned_root_is_apples_app_attest_root(chain: Chain) -> None:
    root = x509.load_pem_x509_certificate(APPLE_APP_ATTEST_ROOT_PEM)
    digest = hashlib.sha256(root.public_bytes(Encoding.DER)).hexdigest()
    assert digest == "1cb9823ba28ba6ad2d33a006941de2ae4f513ef1d4e831b9f7e0fa7b6242c932"
    assert "Apple App Attestation Root CA" in root.subject.rfc4514_string()


def test_a_broken_signature_in_the_chain_is_refused(chain: Chain) -> None:
    """The intermediate is swapped for one from another chain: the leaf still
    names it as issuer by subject, and the signature no longer verifies.
    """
    other = Chain()
    envelope = cbor2.loads(attestation(chain, challenge=CHALLENGE))
    envelope["attStmt"]["x5c"][1] = other.intermediate.public_bytes(Encoding.DER)
    assert _refusal(chain, cbor2.dumps(envelope)) in {"chain", "untrusted"}


def test_an_empty_x5c_is_refused(chain: Chain) -> None:
    envelope = cbor2.loads(attestation(chain, challenge=CHALLENGE))
    envelope["attStmt"]["x5c"] = []
    assert _refusal(chain, cbor2.dumps(envelope)) == "chain"


def test_a_chain_that_already_carries_the_root_still_verifies(chain: Chain) -> None:
    """Apple sends leaf + intermediate, but a client that also sends the root is
    not presenting a broken object. Accepting it costs nothing and refusing it
    would be a shape check dressed as a security check.
    """
    assert _verify(chain, attestation(chain, challenge=CHALLENGE, include_root=True))


# ─────────────────────────────────────────────────────────────────────────────
# 2-3 · The nonce, i.e. the challenge
# ─────────────────────────────────────────────────────────────────────────────


def test_an_attestation_made_for_another_challenge_is_refused(chain: Chain) -> None:
    """The object is internally perfect and was made for a different nonce.

    This is the replay the challenge exists to stop, and the only way to build
    it is to sign for another string — corrupting a byte would fail the chain
    instead, which is a different check passing for the wrong reason.
    """
    made_for_somebody_else = attestation(
        chain, challenge=CHALLENGE, nonce_challenge="llq_someone-elses-challenge"
    )
    assert _refusal(chain, made_for_somebody_else) == "nonce"


def test_a_leaf_with_no_nonce_extension_is_refused(chain: Chain) -> None:
    data = cbor2.loads(attestation(chain, challenge=CHALLENGE))["authData"]
    leaf = chain.leaf(b"\x00" * 32, omit_nonce=True)
    envelope = {
        "fmt": "apple-appattest",
        "attStmt": {
            "x5c": [leaf.public_bytes(Encoding.DER), chain.intermediate.public_bytes(Encoding.DER)],
            "receipt": b"r",
        },
        "authData": data,
    }
    assert _refusal(chain, cbor2.dumps(envelope)) == "nonce"


def test_the_client_does_not_get_to_choose_the_client_data_hash(chain: Chain) -> None:
    """`client_data_hash` is not a parameter, and this is what that means.

    The expected hash is derived from OUR challenge; there is no way for the
    caller to hand in the value the nonce is compared against. Asserted by
    signature, because the absence of a field is the whole property.
    """
    import inspect

    assert "client_data_hash" not in inspect.signature(verify_attestation).parameters


# ─────────────────────────────────────────────────────────────────────────────
# 4 and 8 · The key id, from the certificate and from authData
# ─────────────────────────────────────────────────────────────────────────────


def test_an_attestation_of_somebody_elses_key_is_refused(chain: Chain) -> None:
    stranger = ec.generate_private_key(ec.SECP256R1())
    valid_for_the_stranger = attestation(chain, challenge=CHALLENGE, device_key=stranger)
    assert _refusal(chain, valid_for_the_stranger) == "key"


def test_auth_data_naming_another_credential_is_refused(chain: Chain) -> None:
    """Apple's eighth check, which is the fourth against the other half."""
    mismatched = attestation(chain, challenge=CHALLENGE, credential_id=b"\x11" * 32)
    assert _refusal(chain, mismatched) == "key"


def test_auth_data_too_short_to_hold_a_credential_is_refused(chain: Chain) -> None:
    envelope = cbor2.loads(attestation(chain, challenge=CHALLENGE))
    envelope["authData"] = envelope["authData"][:40]
    assert _refusal(chain, cbor2.dumps(envelope)) in {"format", "nonce"}


# ─────────────────────────────────────────────────────────────────────────────
# 5 · The app
# ─────────────────────────────────────────────────────────────────────────────


def test_an_attestation_from_another_app_is_refused(chain: Chain) -> None:
    """A valid attestation from a different app is a VALID attestation."""
    someone_else = attestation(chain, challenge=CHALLENGE, app_id="ZZZZZZZZZZ.com.example.other")
    assert _refusal(chain, someone_else) == "app"


def test_the_app_id_is_the_team_and_the_bundle(chain: Chain) -> None:
    assert app_id_of("APPLETEAM0", "studio.lowlevel.app") == APP_ID


# ─────────────────────────────────────────────────────────────────────────────
# 6 · The counter
# ─────────────────────────────────────────────────────────────────────────────


def test_a_nonzero_counter_is_refused(chain: Chain) -> None:
    """An attestation is a fresh key's first use; anything else is an assertion
    being passed off as one.
    """
    assert _refusal(chain, attestation(chain, challenge=CHALLENGE, counter=1)) == "counter"


# ─────────────────────────────────────────────────────────────────────────────
# 7 · The environment
# ─────────────────────────────────────────────────────────────────────────────


def test_a_development_build_is_refused_where_production_is_required(chain: Chain) -> None:
    development = attestation(chain, challenge=CHALLENGE, aaguid=AAGUID_DEVELOPMENT)
    assert _refusal(chain, development) == "aaguid"


def test_a_development_build_verifies_where_it_is_allowed(chain: Chain) -> None:
    development = attestation(chain, challenge=CHALLENGE, aaguid=AAGUID_DEVELOPMENT)
    attested = _verify(chain, development, allow_development=True)
    assert attested.environment is AttestationEnvironment.DEVELOPMENT


def test_a_production_build_verifies_where_development_is_allowed_too(chain: Chain) -> None:
    """Allowing development must WIDEN, never replace."""
    attested = _verify(chain, attestation(chain, challenge=CHALLENGE), allow_development=True)
    assert attested.environment is AttestationEnvironment.PRODUCTION


def test_an_unknown_aaguid_is_refused(chain: Chain) -> None:
    made_up = attestation(chain, challenge=CHALLENGE, aaguid=b"notanaaguid00000")
    assert _refusal(chain, made_up, allow_development=True) == "aaguid"


# ─────────────────────────────────────────────────────────────────────────────
# Dates
# ─────────────────────────────────────────────────────────────────────────────


def test_an_expired_leaf_is_refused_as_EXPIRED_and_not_as_a_broken_chain(chain: Chain) -> None:
    """The most likely honest failure here: an attestation that sat in a retry
    queue. It must not be reported as an untrusted chain.
    """
    past = datetime.now(tz=UTC) - timedelta(hours=1)
    stale = attestation(chain, challenge=CHALLENGE, leaf_not_after=past)
    assert _refusal(chain, stale) == "expired"


def test_now_is_an_argument_and_not_a_clock_of_its_own(chain: Chain) -> None:
    past = datetime.now(tz=UTC) - timedelta(hours=1)
    stale = attestation(chain, challenge=CHALLENGE, leaf_not_after=past)
    assert _verify(chain, stale, now=past - timedelta(minutes=1))


# ─────────────────────────────────────────────────────────────────────────────
# Shape
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "payload",
    [b"", b"not cbor at all", cbor2.dumps("a string"), cbor2.dumps([1, 2, 3])],
)
def test_something_that_is_not_an_attestation_object_is_refused(
    chain: Chain, payload: bytes
) -> None:
    assert _refusal(chain, payload) == "format"


def test_a_foreign_attestation_format_is_refused(chain: Chain) -> None:
    assert _refusal(chain, attestation(chain, challenge=CHALLENGE, fmt="packed")) == "format"


def test_a_missing_attstmt_is_refused(chain: Chain) -> None:
    envelope = cbor2.loads(attestation(chain, challenge=CHALLENGE))
    del envelope["attStmt"]
    assert _refusal(chain, cbor2.dumps(envelope)) == "format"


def test_an_x5c_that_is_not_a_list_of_certificates_is_refused(chain: Chain) -> None:
    envelope = cbor2.loads(attestation(chain, challenge=CHALLENGE))
    envelope["attStmt"]["x5c"] = ["not bytes"]
    assert _refusal(chain, cbor2.dumps(envelope)) == "format"


def test_certificate_bytes_that_are_not_der_are_refused(chain: Chain) -> None:
    envelope = cbor2.loads(attestation(chain, challenge=CHALLENGE))
    envelope["attStmt"]["x5c"] = [b"\x30\x00garbage"]
    assert _refusal(chain, cbor2.dumps(envelope)) == "chain"


# ─────────────────────────────────────────────────────────────────────────────
# The document that goes into `extension_tokens.attestation`
# ─────────────────────────────────────────────────────────────────────────────


def test_the_document_names_its_platform_so_android_can_be_added(chain: Chain) -> None:
    """Play Integrity is OUT of C1 and this is the seam it leaves: a row says
    WHO vouched for the device, so adding Android adds a value and a verifier
    and nothing that reads the column learns a new shape.
    """
    document = _verify(chain, attestation(chain, challenge=CHALLENGE)).as_document()
    assert document["platform"] == "apple-app-attest"
    assert set(document) == {
        "platform",
        "environment",
        "key_id",
        "public_key_der",
        "receipt",
        "counter",
        "app_id",
        "verified_at",
    }


def test_the_document_carries_no_secret(chain: Chain) -> None:
    """Nothing in here is a credential: the private key never left the Secure
    Enclave, and the public key, the receipt and the key id are all things the
    device already published.
    """
    document = _verify(chain, attestation(chain, challenge=CHALLENGE)).as_document()
    rendered = " ".join(str(value) for value in document.values())
    assert CHALLENGE not in rendered


# ─────────────────────────────────────────────────────────────────────────────
# Carril C2 · the assertion, and the four ways it must not hold
#
# Same discipline as the seven above: every check has its good case and its twin,
# and the twin is asserted by its `reason` so that «somebody else's device» and
# «a replayed signature» cannot quietly become one branch. The replay is built by
# signing for ANOTHER client data rather than by corrupting a byte — a corrupted
# signature fails the same check for the wrong reason and would leave the real
# case untested.
# ─────────────────────────────────────────────────────────────────────────────

#: What a rotation signs: the refresh token the phone is spending. It is a
#: 256-bit server secret the API minted one rotation earlier, which is the whole
#: argument for there being no second nonce — see `routes/link.py`.
REFRESH = "aer_2f1e0d9c8b7a6059483726150413f2e1"


def _assert(chain: Chain, assertion_bytes: bytes, **overrides: object):
    arguments: dict[str, object] = {
        "assertion": assertion_bytes,
        "client_data": REFRESH,
        "public_key_der": attested_public_key_der(chain),
        "app_id": APP_ID,
        "counter_floor": 0,
    }
    arguments.update(overrides)
    return verify_assertion(**arguments)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


def test_an_assertion_over_the_refresh_token_verifies_and_hands_back_its_counter(
    chain: Chain,
) -> None:
    """The good case, and the counter is the only thing it is asked for.

    A signature says «the key that linked this phone is here»; the counter is what
    makes THIS signature worth nothing the second time, which is why the verifier
    answers a number and not `True`.
    """
    asserted = _assert(chain, assertion(chain, client_data=REFRESH, counter=1))
    assert asserted.counter == 1
    assert asserted.verified_at.endswith("+00:00")


def test_the_first_assertion_after_an_attestation_has_to_carry_ONE(chain: Chain) -> None:
    """Apple's step 5: «greater than `0` on the first assertion».

    The floor a fresh family starts at is the attestation's own counter, which
    check 6 of the attestation forced to zero. So `counter = 0` on an assertion is
    not a first use, it is an assertion pretending to be the attestation.
    """
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH, counter=0))
    assert refused.value.reason == "counter"


def test_a_counter_that_does_not_advance_is_a_REPLAY_and_is_refused(chain: Chain) -> None:
    """The property this whole carril exists for, and it is `>` and never `>=`.

    The same signed bytes coming back is the copy showing itself, exactly as a
    spent refresh token coming back is (carril B3). There is no honest phone in
    this state: the Secure Enclave counts every assertion it makes.
    """
    replayed = assertion(chain, client_data=REFRESH, counter=7)
    assert _assert(chain, replayed, counter_floor=6).counter == 7
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, replayed, counter_floor=7)
    assert refused.value.reason == "counter"


def test_a_counter_that_GOES_BACKWARDS_is_refused_too(chain: Chain) -> None:
    """A reinstalled app is the honest cause and it is still refused here.

    Apple: the Secure Enclave key «doesn't survive app reinstallation, device
    migration, or restoration of a device from a backup», so a phone in that state
    has no key and cannot sign at all — it never reaches this branch. What DOES
    reach it is a counter from before the one we recorded, i.e. a captured older
    assertion. The way out of both is a new key, which for this product is a new
    link.
    """
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH, counter=3), counter_floor=9)
    assert refused.value.reason == "counter"


def test_an_assertion_signed_by_ANOTHER_DEVICES_key_is_refused(chain: Chain) -> None:
    """The check that makes a copied refresh token useless.

    A well-formed assertion from a real Secure Enclave on a real iPhone — just not
    the one this credential was minted for. The key it is verified against is the
    one C1 stored on the row, which is the reason C1 stored it.
    """
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH, device_key=other))
    assert refused.value.reason == "signature"


def test_an_assertion_made_for_ANOTHER_REQUEST_is_refused(chain: Chain) -> None:
    """Signed perfectly, for somebody else's refresh token.

    This is the replay the client data binding exists to refuse, and it is built by
    signing for a different string rather than by corrupting the signature —
    corruption fails the same check for the wrong reason.
    """
    with pytest.raises(AttestationRefused) as refused:
        _assert(
            chain,
            assertion(chain, client_data=REFRESH, signed_client_data="aer_somebody-elses-token"),
        )
    assert refused.value.reason == "signature"


def test_an_assertion_from_ANOTHER_APP_is_refused(chain: Chain) -> None:
    """Apple's step 4. A valid assertion is a valid assertion; this door is ours."""
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH, app_id="ZZZZZZZZZZ.com.example.other"))
    assert refused.value.reason == "app"


def test_the_app_check_is_the_HASH_and_not_the_string(chain: Chain) -> None:
    """`rpIdHash` is 32 bytes of digest, so a wrong App ID cannot be read off it."""
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH, rp_id_hash=b"\x11" * 32))
    assert refused.value.reason == "app"


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"not cbor at all", "format"),
        (cbor2.dumps([1, 2, 3]), "format"),
        (cbor2.dumps({"signature": b"\x01"}), "format"),
        (cbor2.dumps({"authenticatorData": b"\x01" * 37}), "format"),
        (cbor2.dumps({"signature": "not bytes", "authenticatorData": b"\x01" * 37}), "format"),
    ],
)
def test_a_body_that_is_not_an_assertion_is_a_REFUSAL_and_never_a_crash(
    chain: Chain, body: bytes, reason: str
) -> None:
    """Everything here is attacker-controlled input into a CBOR decoder.

    A `TypeError` escaping the verifier would be a 500 on a route that answers with
    no credential at all, i.e. a way to tell live refresh tokens from dead ones by
    the shape of the failure.
    """
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, body)
    assert refused.value.reason == reason


def test_an_authenticator_data_too_short_to_hold_a_counter_is_refused(chain: Chain) -> None:
    """Thirty-seven bytes is the floor, and the slice is a read and not a guess."""
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH, auth_data_override=b"\x00" * 36))
    assert refused.value.reason == "format"


def test_a_stored_key_that_is_not_a_key_is_refused_and_not_a_crash(chain: Chain) -> None:
    """The document comes out of `jsonb`, so it is not typed by anything.

    A row somebody edited by hand, or one written by a future verifier with another
    shape, must refuse the rotation rather than take the route down.
    """
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH), public_key_der=b"nonsense")
    assert refused.value.reason == "key"


def test_an_RSA_key_in_the_document_is_refused_as_a_KEY_and_not_as_a_signature(
    chain: Chain,
) -> None:
    """Told apart on purpose: `reason` is what the operator's line carries."""
    rsa_der = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .public_key()
        .public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    )
    with pytest.raises(AttestationRefused) as refused:
        _assert(chain, assertion(chain, client_data=REFRESH), public_key_der=rsa_der)
    assert refused.value.reason == "key"


def test_the_public_key_the_ATTESTATION_stored_is_the_one_that_verifies(chain: Chain) -> None:
    """The join between C1 and C2, asserted rather than assumed.

    `Attested.public_key_der` is base64 DER of the SubjectPublicKeyInfo, and this
    is the test that says the bytes C1 wrote are the bytes C2 reads — the one thing
    that, if it were wrong, would refuse every phone with `signature` and look like
    a broken device.
    """
    attested = _verify(chain, attestation(chain, challenge=CHALLENGE))
    stored = base64.b64decode(attested.public_key_der)
    asserted = _assert(
        chain, assertion(chain, client_data=REFRESH, counter=1), public_key_der=stored
    )
    assert asserted.counter == 1


# ─────────────────────────────────────────────────────────────────────────────
# The floor, read off a stored document
# ─────────────────────────────────────────────────────────────────────────────


def test_the_floor_of_a_C1_only_document_is_the_attestations_own_counter(chain: Chain) -> None:
    document = _verify(chain, attestation(chain, challenge=CHALLENGE)).as_document()
    assert counter_floor_of(document) == 0


def test_the_floor_of_an_advanced_document_is_the_last_assertion(chain: Chain) -> None:
    document = _verify(chain, attestation(chain, challenge=CHALLENGE)).as_document()
    document["assertion"] = Asserted(
        counter=12, verified_at="2026-09-12T00:00:00+00:00"
    ).as_document()
    assert counter_floor_of(document) == 12


@pytest.mark.parametrize(
    "document",
    [None, {}, {"counter": "seven"}, {"counter": -3}, {"assertion": "no"}, {"assertion": {}}],
)
def test_a_document_that_cannot_be_read_floors_at_zero_and_never_raises(document) -> None:
    """The safe direction, and it is worth saying which one that is.

    Floored at zero, the worst a broken document can do is demand a counter of at
    least 1 — which is what a correct one demands anyway. The dangerous direction
    is accepting a LOWER counter than the one recorded, and there is no input that
    reaches it.
    """
    assert counter_floor_of(document) == 0


def test_a_TRUE_counter_is_not_a_counter_of_one(chain: Chain) -> None:
    """`isinstance(True, int)` is `True` in Python, which is the trap here."""
    assert counter_floor_of({"assertion": {"counter": True}}) == 0


def test_the_assertion_document_carries_the_counter_and_nothing_else(chain: Chain) -> None:
    """It goes into the SAME `jsonb` as the attestation and must not shadow it.

    `attestation.counter` is the mint's counter — zero by Apple's check 6 — and a
    fact somebody may want to read years from now. C2 writes a sibling and never
    over it, which is what makes this a carril without a migration.
    """
    document = Asserted(counter=4, verified_at="2026-09-12T09:00:00+00:00").as_document()
    assert set(document) == {"counter", "verified_at"}
