# SPDX-License-Identifier: AGPL-3.0-or-later
"""The mailer's one job is to never be the reason something else breaks.

Email here is the SECOND channel. Every notice it carries also exists as an
in-app notification, and that notification is the source of truth — so a
misconfigured backend, an expired credential or a bounced address must all cost
exactly one log line and nothing more.
"""

import pytest

from aerset_domain.mail import ConsoleMailer, Message, SesMailer, build_mailer
from aerset_domain.recipients import NOTIFIED_ROLES


class TestBackendSelection:
    def test_console_is_the_default(self):
        # Nothing leaves a machine that was not configured to send.
        assert build_mailer("").name == "console"
        assert build_mailer("console").name == "console"

    def test_ses_without_a_sender_degrades_instead_of_raising(self):
        """Raising at startup would take the worker down over an optional
        channel — and the worker's real job is creating the in-app notices."""
        assert build_mailer("ses", region="eu-west-1").name == "console"

    def test_an_unknown_backend_degrades_too(self):
        assert build_mailer("sendgrid").name == "console"
        assert build_mailer("paloma-mensajera").name == "console"

    def test_a_broken_credential_chain_degrades_instead_of_raising(self, monkeypatch):
        """boto3 resolves credentials when the CLIENT IS BUILT, not when a
        message is sent — so a missing profile or an SSO session that needs an
        extra dependency raises right here. Unguarded, that takes the worker down
        at startup over a channel that is optional by design."""
        import boto3

        monkeypatch.setattr(
            boto3, "client", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no creds"))
        )
        assert build_mailer("ses", region="eu-west-1", sender="a@b.test").name == "console"

    def test_ses_is_selected_when_the_client_builds(self, monkeypatch):
        import boto3

        monkeypatch.setattr(boto3, "client", lambda *a, **k: object())
        mailer = build_mailer("ses", region="eu-west-1", sender="avisos@aerset.com")
        assert isinstance(mailer, SesMailer)
        assert mailer.name == "ses"


@pytest.mark.asyncio
class TestFailuresAreContained:
    async def test_console_reports_success(self):
        ok = await ConsoleMailer().send(Message(to="a@b.test", subject="S", body="B"))
        assert ok is True

    async def test_a_broken_client_returns_false_and_does_not_raise(self):
        """The property the whole module exists for. SES being down, the account
        still in its sandbox, or the address suppressed — all of them land here,
        and none of them may propagate into the caller."""

        class Exploding:
            def send_email(self, **_):
                raise RuntimeError("SES is having a day")

        mailer = SesMailer.__new__(SesMailer)
        mailer._client = Exploding()
        mailer._sender = "avisos@aerset.com"
        mailer._configuration_set = "lowlevel-transactional"
        # A real-looking domain on purpose: a reserved one (`.test`) is now
        # suppressed before the client is called, and the test would pass without
        # ever reaching the exploding client it exists to exercise.
        assert await mailer.send(Message(to="piloto@aerset.com", subject="S", body="B")) is False


class TestRecipients:
    def test_only_owner_and_admin_are_notified(self):
        """A pilot on the team does not need the billing and licence mail of the
        business they fly for."""
        assert NOTIFIED_ROLES == ("owner", "admin")
        assert "member" not in NOTIFIED_ROLES
