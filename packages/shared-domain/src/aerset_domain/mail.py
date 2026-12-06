# SPDX-License-Identifier: AGPL-3.0-or-later
"""Transactional email.

Aerset sends EIGHT mails, and every one of them is triggered by something that
happened, never by a schedule of ours:

  invitation        the closed beta letting someone in (`aerset_backoffice`)
  document expiry   a certificate about to lapse (`aerset_worker`)
  trial ending      a subscription about to lapse (`aerset_api`)
  support reply     an answer to a ticket (`aerset_backoffice`)
  platform alert    a job failing, to US and not to a customer (`aerset_worker`)
  waitlist confirm  «is this really your address?» (`aerset_api`)
  team invite       a STUDIO inviting somebody to its own team (`aerset_api`)
  notice mail       the bell, sent on by mail (`aerset_worker`, issue #262)

**This docstring said "exactly three" until 2026-08-12 and had been wrong since
the support reply shipped; it said SEVEN until 2026-09-09 and the notice mail of
#262 made it eight.** The count is not decoration: it is the number that
`test_mail_builders.py::every_builder()` and `scripts/mail_preview.py::CASOS` have to
agree with, and a template missing from either is a template with no contract
and nowhere to look at it.

**The eighth is the first one whose reader can turn it OFF from inside the
message** (issue #262). It is a COPY of something that person can already see in
the product, so it is the one mail where «show me this in the app and nowhere
else» is a reasonable thing to want — and saying it must not need a session,
because whoever reaches for it is reading a mail. It is a signed link in the
body and not a `List-Unsubscribe` header, which stays what it always was: the
one-click for somebody who is NOT a customer.

**The seventh is the first one WE do not send** (issue #60): the sender is a
customer inviting a colleague, so it opens with the studio's name and not with
ours, and its `Reply-To` is the person who invited — the reader's question is
"what is this?", and only they can answer it.

**The sixth is the first that goes to somebody who is NOT a user and did not ask
us for anything yet** (issue #155). That is what `list_unsubscribe` below exists
for, and it is why that mail is the only one whose recipient can say «no» with
one click. Everything else here is part of what somebody is paying for.

Each one has a `build_*_email` next to the code that triggers it, and all render
through `mail_template.py`. `scripts/mail_preview.py` writes them all to disk so
they can be looked at without sending anything. See `infra/aws/SES.md` for the
account side.

Two backends behind one interface, chosen by configuration and never by a branch
in calling code:

  console  writes the message to the log and reports success. **The default**,
           in local development and in tests. Nothing leaves the machine, and
           the fact that nothing left is visible rather than silent.
  ses      AWS SES in eu-north-1. Needs credentials and a verified identity.

**A FAILED SEND MUST NEVER BREAK THE THING THAT TRIGGERED IT.** Every notice
this module carries also exists as an in-app notification, and that notification
is the source of truth. If SES is down, or the account is still in its sandbox,
or a recipient bounced into the suppression list, the operator must still see
their document expiring when they open the app. So `send` returns a bool and
raises nothing: callers log the false and carry on.

That asymmetry is deliberate and worth stating plainly — email here is a
*second* channel, not the channel. Making it load-bearing would mean a permit
deadline could be lost to a DNS record at a registrar.
"""

import asyncio
from dataclasses import dataclass
from typing import Protocol

import structlog

log = structlog.get_logger()


@dataclass(frozen=True)
class Message:
    """One email. `body` is the plain-text part and is always required.

    ## No tracking, and that part has not changed

    SES's open and click tracking rewrites every URL through `awstrack.me`, so
    the recipient hovers a link and sees a domain that is not ours — on a
    deadline reminder that is the exact shape of a phishing mail. We do not need
    to know who opened a permit alert.

    That is a property of the CONFIGURATION SET, not of the content type, and
    ours has it off: `lowlevel-transactional` reports `TrackingOptions: None`,
    and its only event destination captures BOUNCE, COMPLAINT, DELIVERY_DELAY,
    REJECT and RENDERING_FAILURE — no OPEN, no CLICK. **Verified against the
    live account, and it is what has to stay true.** Turning on click tracking
    there would rewrite our links again whatever this file says.

    ## `html` is optional, `body` is not

    A message may carry an HTML alternative, and then SES sends
    multipart/alternative. The text part is never skipped: it is what a text
    client, a screen reader and a spam filter read, and an HTML-only mail scores
    worse at every provider. Write the text part as a real message, not as an
    apology for not rendering.
    """

    to: str
    subject: str
    body: str
    #: Optional HTML alternative. `None` = plain text only.
    html: str | None = None
    #: Where a reply should land. `None` = replies go to the sender, and the
    #: sender is usually `no-reply@`, so a message that ASKS for a reply must
    #: set this or it is lying to the reader. See `build_invite_email`.
    reply_to: str | None = None
    #: The `List-Unsubscribe` URL, for the mail that goes to somebody who is not
    #: a customer — today only the waitlist confirmation (issue #155).
    #:
    #: **This is a native button in the client, not a link in the body**, and it
    #: is what stops somebody who did not ask for this from reaching for «report
    #: spam» instead: a complaint costs the whole sending domain, an unsubscribe
    #: costs one row. The body carries the same link anyway — a header the client
    #: may or may not render is not «one click in every mail».
    #:
    #: **Sent in the URL form, WITHOUT `List-Unsubscribe-Post` (RFC 8058).** The
    #: one-click variant needs an endpoint that accepts a cross-origin POST with
    #: no `Origin` header, and Astro's `checkOrigin` — on, deliberately, all over
    #: this repo — answers 403 to exactly that. Gmail and Yahoo only *require*
    #: one-click above 5.000 messages a day; this list is expected to be tens, so
    #: turning off a CSRF protection to satisfy a threshold three orders of
    #: magnitude away would be paying a real risk for a hypothetical one.
    #:
    #: SES v2 carries it in `Content.Simple.Headers`, which is why no third-party
    #: ESP is needed for this — measured against botocore 1.43.64.
    list_unsubscribe: str | None = None


#: Domains that cannot hold a mailbox by definition (RFC 2606 and RFC 6761): the
#: `.test`, `.example`, `.invalid` and `.localhost` top-level domains and the three
#: `example.*` second-level names. The review studio's two people live on
#: `example.test` (`scripts/seed_review_studio.py`), and so do the test benches.
RESERVED_MAIL_TLDS = ("test", "example", "invalid", "localhost")
RESERVED_MAIL_DOMAINS = ("example.com", "example.net", "example.org")


def is_reserved_address(address: str) -> bool:
    """True when `address` is on a domain no mailbox can exist on.

    Sending there through SES is not «nothing happens»: the attempt is a hard
    bounce recorded against OUR sending domain, and a job that mails every run
    (the expiry of a seeded policy, in production) would keep adding them.
    """
    domain = address.rpartition("@")[2].strip().lower().rstrip(".")
    if not domain:
        return False
    if domain in RESERVED_MAIL_DOMAINS or any(
        domain.endswith("." + d) for d in RESERVED_MAIL_DOMAINS
    ):
        return True
    return domain.rpartition(".")[2] in RESERVED_MAIL_TLDS


class Mailer(Protocol):
    name: str

    async def send(self, message: Message) -> bool:
        """True when the message was handed off. Never raises."""
        ...


class ConsoleMailer:
    """Writes the mail to the log instead of sending it.

    The default everywhere except a deployment with credentials, so a developer
    running the worker cannot accidentally mail a real operator — and so the
    absence of email in local development is something you can see in the log
    rather than something you have to remember.

    **It logs the text part, never the HTML**, and that is on purpose: a 20 kB
    table dumped into structured logging is unreadable and buries every other
    line of the run. To LOOK at the HTML, use `scripts/mail_preview.py`, which
    writes every template to disk. `html_bytes` is here only so a message that
    lost its HTML alternative is visible without opening anything.
    """

    name = "console"

    async def send(self, message: Message) -> bool:
        log.info(
            "email_not_sent_console_backend",
            to=message.to,
            subject=message.subject,
            body=message.body[:400],
            html_bytes=len(message.html or ""),
        )
        return True


class SesMailer:
    """AWS SES v2.

    boto3 is imported lazily and the client built once: constructing it resolves
    the credential chain and the region, which is not something to do per
    message. It is also what keeps `boto3` out of the import path of anything
    that never sends mail.

    **Constructing this can raise** — credential resolution happens here, not at
    send time. `build_mailer` catches that and degrades to console; nothing
    should call this constructor directly.

    The configuration set is bound to the identity in AWS as the default, so a
    send that forgets it still produces bounce and complaint events. Naming it
    here as well is belt-and-braces, not redundancy: without a configuration set
    a send emits no events at all, and the first symptom is the domain being
    blocked.
    """

    name = "ses"

    def __init__(self, *, region: str, sender: str, configuration_set: str = "") -> None:
        # Deliberately lazy — see the docstring.
        import boto3

        self._client = boto3.client("sesv2", region_name=region)
        self._sender = sender
        self._configuration_set = configuration_set

    def _send_blocking(self, message: Message) -> str:
        # The text part always goes. With `html` present SES sends
        # multipart/alternative and each client picks; with no text part the
        # mail scores worse at every filter and a screen reader is left with
        # nothing to read.
        body: dict = {"Text": {"Data": message.body, "Charset": "UTF-8"}}
        if message.html:
            body["Html"] = {"Data": message.html, "Charset": "UTF-8"}
        simple: dict = {
            "Subject": {"Data": message.subject, "Charset": "UTF-8"},
            "Body": body,
        }
        if message.list_unsubscribe:
            # `Content.Simple.Headers` — SES v2 supports it, so the one
            # capability a third-party ESP brought here is already paid for. The
            # URL form and not the one-click one (RFC 8058): see `Message`.
            simple["Headers"] = [
                {"Name": "List-Unsubscribe", "Value": f"<{message.list_unsubscribe}>"}
            ]
        params = {
            "FromEmailAddress": self._sender,
            "Destination": {"ToAddresses": [message.to]},
            "Content": {"Simple": simple},
        }
        if message.reply_to:
            params["ReplyToAddresses"] = [message.reply_to]
        if self._configuration_set:
            params["ConfigurationSetName"] = self._configuration_set
        return self._client.send_email(**params)["MessageId"]

    async def send(self, message: Message) -> bool:
        if is_reserved_address(message.to):
            # Not sent and not a failure: the address cannot exist, so there is
            # nothing to retry and nothing a retry would reach. `True` = handled,
            # the answer the console backend gives, so a caller that marks
            # «mailed» does not try again every run.
            log.info("email_suppressed_reserved_domain", to=message.to, subject=message.subject)
            return True
        try:
            # boto3 is synchronous, and blocking the event loop on a network
            # call would stall every other request the process is serving.
            message_id = await asyncio.to_thread(self._send_blocking, message)
        except Exception as exc:
            # Swallowed on purpose — see the module docstring. The subject is
            # logged and the body is not: a bounce is an operational event, not
            # a reason to copy someone's data into the log.
            log.error(
                "email_send_failed",
                to=message.to,
                subject=message.subject,
                error=str(exc)[:300],
            )
            return False
        log.info("email_sent", to=message.to, subject=message.subject, message_id=message_id)
        return True


def build_mailer(
    backend: str, *, region: str = "", sender: str = "", configuration_set: str = ""
) -> Mailer:
    """The configured mailer, falling back to console rather than to nothing.

    An unknown backend, or `ses` without a sender, degrades to console with a
    warning. The alternative — raising at startup — would take down the worker
    over a misconfigured optional channel, and the worker's actual job is
    creating the in-app notifications that people rely on.
    """
    if backend == "ses":
        if not sender:
            log.warning("mail_backend_incomplete", note="MAIL_SENDER empty; using console")
            return ConsoleMailer()
        try:
            return SesMailer(region=region, sender=sender, configuration_set=configuration_set)
        except Exception as exc:
            # **Building the client is not free of side effects.** boto3 resolves
            # the credential chain here, so a missing profile, an SSO session
            # that needs `botocore[crt]`, or an unreachable IMDS all raise at
            # CONSTRUCTION — not at send. Left unguarded this takes the worker
            # down at startup over a channel that is optional by design.
            log.error("mail_backend_unavailable", backend="ses", error=str(exc)[:300])
            return ConsoleMailer()
    if backend not in ("console", ""):
        log.warning("mail_backend_unknown", backend=backend, note="using console")
    return ConsoleMailer()
