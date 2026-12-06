# SPDX-License-Identifier: AGPL-3.0-or-later
"""The BYOK envelope, the mask and the validation, without a database (issue #612)."""

from __future__ import annotations

import base64
import logging
import os
import pickle

import httpx2 as httpx
import pytest

from aerset_domain import byok

CANARY = "AIzaSyCANARY-do-not-leak-0000000x7Qp"


def wrapper(version: int = 1) -> byok.InstanceKeyWrapper:
    return byok.InstanceKeyWrapper(kek=os.urandom(32), version=version)


def test_the_key_never_prints_itself():
    k = byok.ProviderKey(CANARY)
    for rendered in (repr(k), str(k), f"{k}", f"{k:>20}", "%s" % k, "%r" % k):  # noqa: UP031
        assert "CANARY" not in rendered and CANARY not in rendered
    assert repr(k) == "ProviderKey(…x7Qp)"
    assert k.reveal() == CANARY
    assert CANARY not in repr([k]) and CANARY not in repr({"key": k})
    assert CANARY.encode() not in pickle.dumps(k)


def test_a_key_in_a_log_record_is_masked(caplog):
    k = byok.ProviderKey(CANARY)
    with caplog.at_level(logging.INFO):
        logging.getLogger("t").info("saving %s", k)
        logging.getLogger("t").info("saving %r", k)
    assert CANARY not in caplog.text


def test_mask_shows_only_the_tail():
    assert byok.mask(CANARY) == "…x7Qp"
    assert byok.mask("") == "…"


@pytest.mark.parametrize("provider", byok.PROVIDERS)
def test_seal_open_roundtrip_hides_the_plaintext(provider):
    w = wrapper()
    blob = byok.seal(CANARY, tenant_id="org-a", provider=provider, wrapper=w)
    assert CANARY.encode() not in blob
    opened = byok.open_sealed(blob, tenant_id="org-a", provider=provider, wrapper=w)
    assert opened.reveal() == CANARY
    assert byok.sealed_wrapper_version(blob) == 1


def test_two_seals_of_the_same_key_differ():
    w = wrapper()
    a = byok.seal(CANARY, tenant_id="org-a", provider="gemini", wrapper=w)
    b = byok.seal(CANARY, tenant_id="org-a", provider="gemini", wrapper=w)
    assert a != b


def test_a_blob_copied_to_another_studio_or_provider_does_not_open():
    w = wrapper()
    blob = byok.seal(CANARY, tenant_id="org-a", provider="gemini", wrapper=w)
    with pytest.raises(byok.SealError):
        byok.open_sealed(blob, tenant_id="org-b", provider="gemini", wrapper=w)
    with pytest.raises(byok.SealError):
        byok.open_sealed(blob, tenant_id="org-a", provider="openai", wrapper=w)


def test_a_tampered_or_foreign_key_blob_does_not_open_and_says_nothing():
    w = wrapper()
    blob = bytearray(byok.seal(CANARY, tenant_id="o", provider="gemini", wrapper=w))
    blob[-1] ^= 1
    with pytest.raises(byok.SealError) as err:
        byok.open_sealed(bytes(blob), tenant_id="o", provider="gemini", wrapper=w)
    assert CANARY not in str(err.value) and "CANARY" not in repr(err.value)
    good = byok.seal(CANARY, tenant_id="o", provider="gemini", wrapper=w)
    with pytest.raises(byok.SealError):
        byok.open_sealed(good, tenant_id="o", provider="gemini", wrapper=wrapper())
    with pytest.raises(byok.SealError):
        byok.open_sealed(b"junk", tenant_id="o", provider="gemini", wrapper=w)


def test_instance_wrapper_demands_a_real_key():
    with pytest.raises(byok.NotConfigured):
        byok.instance_wrapper("")
    with pytest.raises(byok.NotConfigured):
        byok.instance_wrapper("not base64 !!")
    with pytest.raises(byok.NotConfigured):
        byok.instance_wrapper(base64.b64encode(b"short").decode())
    assert byok.instance_wrapper(base64.b64encode(os.urandom(32)).decode()).version == 1


def test_the_shape_check():
    assert byok.looks_like_a_key("gemini", CANARY)
    assert not byok.looks_like_a_key("gemini", "short")
    assert not byok.looks_like_a_key("gemini", "has a space " + "x" * 30)
    assert not byok.looks_like_a_key("gemini", "x" * 600)
    assert not byok.looks_like_a_key("other", CANARY)


def test_the_closed_list_of_models():
    assert byok.is_banked("gemini-3.6-flash", "gemini")
    assert not byok.is_banked("gemini-3.6-flash", "openai")
    assert not byok.is_banked("gpt-9-anything")


def _factory(handler):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, "valid"),
        (400, "invalid"),
        (401, "invalid"),
        (403, "invalid"),
        (429, "unchecked"),
        (503, "unchecked"),
    ],
)
@pytest.mark.parametrize("provider", byok.PROVIDERS)
async def test_validation_verdicts_and_the_key_stays_out_of_the_url(provider, status, expected):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status)

    assert await byok.validate(provider, CANARY, client_factory=_factory(handler)) == expected
    request = seen[0]
    assert CANARY not in str(request.url)
    assert CANARY in "".join(request.headers.values())


@pytest.mark.asyncio
async def test_a_network_failure_is_unchecked_and_never_raises():
    def handler(request):
        raise httpx.ConnectError("boom " + str(request.url))

    assert await byok.validate("gemini", CANARY, client_factory=_factory(handler)) == "unchecked"


class TestRouteOfATurn:
    """#612, the agent half: the opened key travels in headers and pays banked models only."""

    GEMINI = "AIzaSyCANARY00000000000000000000gem1"
    OPENAI = "sk-proj-CANARY0000000000000000000000oai1"

    def _route(self, both: bool = False):
        from aerset_domain import byok as b

        if both:
            return b.ByokRoute(
                b.PROVIDER_GEMINI,
                b.ProviderKey(self.GEMINI),
                b.PROVIDER_OPENAI,
                b.ProviderKey(self.OPENAI),
            )
        return b.ByokRoute(b.PROVIDER_GEMINI, b.ProviderKey(self.GEMINI))

    def test_headers_round_trip_and_the_reserve_exists_only_with_both_keys(self):
        from aerset_domain import byok as b

        one = b.route_from_headers(lambda n, d="": self._route().headers().get(n, d))
        assert one is not None and one.reserve_provider is None
        assert one.fallback_model == one.model == "gemini-3.6-flash"
        both = b.route_from_headers(lambda n, d="": self._route(True).headers().get(n, d))
        assert both is not None and both.reserve_provider == b.PROVIDER_OPENAI
        assert both.fallback_model == "gpt-5.6-terra"

    def test_only_banked_models_are_payable_and_never_the_other_providers_without_its_key(self):
        route = self._route()
        assert route.key_for("gemini-3.6-flash") is not None
        assert route.key_for("gpt-5.6-terra") is None  # no OpenAI key given
        assert route.key_for("gemini-3.8-flash") is None  # not banked

    def test_a_malformed_header_set_raises_instead_of_running_on_the_platforms_key(self):
        import pytest

        from aerset_domain import byok as b

        assert b.route_from_headers(lambda n, d="": d) is None
        bad = {b.BYOK_PROVIDER_HEADER: "gemini", b.BYOK_KEY_HEADER: "short"}
        with pytest.raises(b.ByokKeyMissing):
            b.route_from_headers(lambda n, d="": bad.get(n, d))

    def test_the_route_prints_no_key(self):
        text = repr(self._route(True)) + str(self._route(True)) + f"{self._route(True)}"
        assert self.GEMINI not in text and self.OPENAI not in text
