# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's signed webhooks, the parts both sides share (#294): signature, retries, the guard."""

from __future__ import annotations

import pytest

from aerset_domain import webhooks as wh

SECRET = "whsec_test"
BODY = b'{"id":"e1","type":"shoot.updated"}'


class TestTheSignature:
    def test_the_header_has_the_documented_shape(self) -> None:
        header = wh.sign(SECRET, BODY, timestamp=1_700_000_000)
        t, v1 = header.split(",")
        assert t == "t=1700000000"
        assert v1.startswith("v1=") and len(v1) == 3 + 64

    def test_a_signature_verifies_and_is_bound_to_body_secret_and_timestamp(self) -> None:
        header = wh.sign(SECRET, BODY, timestamp=1_700_000_000)
        assert wh.verify(SECRET, header, BODY, now=1_700_000_010)
        assert not wh.verify(SECRET, header, BODY + b" ", now=1_700_000_010)
        assert not wh.verify("whsec_other", header, BODY, now=1_700_000_010)
        # A new `t` with the old MAC fails: the timestamp is inside the signed text.
        forged = header.replace("t=1700000000", "t=1700000100")
        assert not wh.verify(SECRET, forged, BODY, now=1_700_000_100)

    def test_a_stale_or_future_timestamp_is_refused(self) -> None:
        header = wh.sign(SECRET, BODY, timestamp=1_700_000_000)
        assert not wh.verify(SECRET, header, BODY, now=1_700_000_000 + wh.TIMESTAMP_TOLERANCE_S + 1)
        assert not wh.verify(SECRET, header, BODY, now=1_700_000_000 - wh.TIMESTAMP_TOLERANCE_S - 1)

    @pytest.mark.parametrize("header", ["", "garbage", "t=abc,v1=00", "v1=00", "t=1"])
    def test_malformed_headers_are_false_not_errors(self, header: str) -> None:
        assert wh.verify(SECRET, header, BODY, now=1) is False

    def test_the_serialization_is_compact_and_key_sorted(self) -> None:
        env = wh.build_envelope("e1", wh.EVENT_SHOOT_UPDATED, {"b": 1, "a": 2})
        raw = wh.serialize(env)
        assert raw == wh.serialize(dict(reversed(list(env.items()))))
        assert b" " not in raw.replace(b"T", b"")  # no padding whitespace
        assert env["api_version"] == wh.WEBHOOK_SCHEMA_VERSION

    def test_secrets_are_prefixed_and_unique(self) -> None:
        a, b = wh.new_secret(), wh.new_secret()
        assert a != b and a.startswith(wh.SECRET_PREFIX) and len(a) > 40


class TestTheRetrySchedule:
    def test_it_backs_off_and_is_exhausted_after_the_last_delay(self) -> None:
        delays = [wh.retry_delay_s(n) for n in range(1, wh.MAX_ATTEMPTS)]
        assert delays == list(wh.RETRY_DELAYS_S)
        assert delays == sorted(d for d in delays if d is not None)
        assert wh.retry_delay_s(wh.MAX_ATTEMPTS) is None
        assert wh.retry_delay_s(0) is None

    def test_one_exhausted_delivery_does_not_disable_an_endpoint_by_itself(self) -> None:
        assert wh.MAX_ATTEMPTS < wh.MAX_CONSECUTIVE_FAILURES


class TestWhatIsAPublicAddress:
    @pytest.mark.parametrize(
        "ip",
        [
            "127.0.0.1",
            "10.0.0.5",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",  # cloud metadata
            "100.64.0.1",  # shared address space
            "0.0.0.0",
            "224.0.0.1",
            "240.0.0.1",
            "::1",
            "fe80::1",
            "fc00::1",
            "::ffff:127.0.0.1",  # IPv4-mapped loopback
            "::ffff:169.254.169.254",
            "64:ff9b::a9fe:a9fe",  # NAT64 of the metadata address
            "2002:7f00:0001::",  # 6to4 of 127.0.0.1
            "2001::1",  # Teredo
            "not-an-ip",
        ],
    )
    def test_everything_internal_is_refused(self, ip: str) -> None:
        assert wh.is_public_ip(ip) is False

    @pytest.mark.parametrize("ip", ["8.8.8.8", "1.1.1.1", "93.184.216.34", "2606:4700:4700::1111"])
    def test_public_addresses_pass(self, ip: str) -> None:
        assert wh.is_public_ip(ip) is True


class TestTheUrlShape:
    @pytest.mark.parametrize(
        ("url", "reason"),
        [
            ("http://example.com/hook", "webhook.url_not_https"),
            ("ftp://example.com/hook", "webhook.url_not_https"),
            ("", "webhook.url_invalid"),
            ("https://", "webhook.url_invalid"),
            ("https://user:pw@example.com/", "webhook.url_invalid"),
            ("https://example.com/#frag", "webhook.url_invalid"),
            ("https://exa mple.com/", "webhook.url_invalid"),
            ("https://example.com:99999/", "webhook.url_invalid"),
            ("https://localhost/hook", "webhook.url_private"),
            ("https://intranet/hook", "webhook.url_private"),
            ("https://thing.internal/hook", "webhook.url_private"),
            ("https://nas.local/hook", "webhook.url_private"),
            ("https://127.0.0.1/hook", "webhook.url_private"),
            ("https://169.254.169.254/latest/meta-data", "webhook.url_private"),
            ("https://[::1]/hook", "webhook.url_private"),
            ("https://" + "a" * 2100 + ".com", "webhook.url_invalid"),
        ],
    )
    def test_refused_with_a_stable_reason(self, url: str, reason: str) -> None:
        with pytest.raises(wh.UnsafeUrl) as exc:
            wh.check_url_shape(url)
        assert exc.value.reason == reason

    def test_a_good_url_gives_host_and_port(self) -> None:
        assert wh.check_url_shape("https://Hooks.Example.com/a?b=1") == ("hooks.example.com", 443)
        assert wh.check_url_shape("https://example.com:8443/") == ("example.com", 8443)


class TestResolvingBeforeCalling:
    @staticmethod
    def resolver(table: dict[str, list[str]]):
        async def resolve(host: str, port: int) -> list[str]:
            if host not in table:
                raise OSError("no such host")
            return table[host]

        return resolve

    async def test_a_name_that_resolves_public_returns_its_addresses(self) -> None:
        r = self.resolver({"hooks.example.com": ["93.184.216.34"]})
        assert await wh.resolve_public("https://hooks.example.com/x", r) == (
            "hooks.example.com",
            443,
            ["93.184.216.34"],
        )

    async def test_one_private_answer_among_public_ones_refuses_the_name(self) -> None:
        """DNS rebinding's half-and-half answer: ALL addresses must be public."""
        r = self.resolver({"evil.example.com": ["93.184.216.34", "169.254.169.254"]})
        with pytest.raises(wh.UnsafeUrl) as exc:
            await wh.resolve_public("https://evil.example.com/", r)
        assert exc.value.reason == "webhook.url_private"

    async def test_a_name_that_does_not_resolve_is_its_own_reason(self) -> None:
        with pytest.raises(wh.UnsafeUrl) as exc:
            await wh.resolve_public("https://gone.example.com/", self.resolver({}))
        assert exc.value.reason == "webhook.url_unresolvable"

    async def test_an_empty_answer_is_unresolvable(self) -> None:
        with pytest.raises(wh.UnsafeUrl) as exc:
            await wh.resolve_public("https://x.example.com/", self.resolver({"x.example.com": []}))
        assert exc.value.reason == "webhook.url_unresolvable"

    async def test_a_public_ip_literal_needs_no_resolver(self) -> None:
        assert await wh.resolve_public("https://8.8.8.8/hook") == ("8.8.8.8", 443, ["8.8.8.8"])
