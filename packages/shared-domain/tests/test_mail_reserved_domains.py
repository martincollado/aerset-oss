# SPDX-License-Identifier: AGPL-3.0-or-later
"""A mail to a domain that cannot hold a mailbox is not sent through SES.

The review studio's two people live on `example.test` (RFC 2606/6761). Sending
there is a hard bounce against our own sending domain, every time a job mails
them — and the expiring demo policy is exactly what the expiry job mails about.
"""

import asyncio

import pytest

from aerset_domain.mail import Message, SesMailer, is_reserved_address


@pytest.mark.parametrize(
    "address",
    [
        "laura.gomez@example.test",
        "x@EXAMPLE.TEST",
        "a@foo.example",
        "a@b.invalid",
        "a@localhost",
        "a@example.com",
        "a@mail.example.org",
    ],
)
def test_reserved_addresses_are_recognised(address):
    assert is_reserved_address(address)


@pytest.mark.parametrize(
    "address",
    ["info@aerset.com", "someone@gmail.com", "a@examples.com", "a@test.es", "a@notexample.net"],
)
def test_real_addresses_are_not(address):
    assert not is_reserved_address(address)


def test_ses_never_calls_the_provider_for_a_reserved_address():
    mailer = SesMailer.__new__(SesMailer)  # no boto3 client: a call would raise

    def boom(_message):
        raise AssertionError("SES was called for a reserved address")

    mailer._send_blocking = boom
    sent = asyncio.run(mailer.send(Message(to="laura.gomez@example.test", subject="s", body="b")))
    assert sent is True
