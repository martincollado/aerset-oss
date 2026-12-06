# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public contact page: the policy, in one single place.

Issue #216. Somebody with no account writes to us from `/contacto`, receives in
their inbox **an email with the summary of what they wrote and a validate
button**, and only what is validated reaches the panel, where it gets answered.
The answer travels INSIDE the reply email.

## What class of data this is: the FOURTH, the waiting list's

`CLAUDE.md` describes four frontiers: the TENANT (`app_current_tenant()`), the
AUTHOR (`app_current_user()`: the spots, support, the two one-click questions),
the REFERENCE data that belongs to nobody, and the one #155 declared —**whoever
holds the token we sent to their inbox**—.

A contact message belongs to the fourth and not to the third, and the difference
is not one of resemblance: **support is written by somebody with a session**
(`support_tickets` hangs off `user.id`), and here whoever writes has neither
account nor organisation, so there is no `user_id` nor `tenant_id` to hang a
policy off. It is a person BEFORE being a customer, exactly as in the waiting
list. So it is implemented the same: `aerset_app` **with not one privilege** on
`contact_message` —not even `SELECT`—, and the two public operations through
`SECURITY DEFINER` functions that take a token's hash and return a verdict as a
string, never rows. There is no query to enumerate, so there is no `WHERE` to
forget. See migration 0085.

## Why the email goes to the SENDER and not to us

It is the decision that structures everything else. A public form that sends an
email to US is a spam mailbox with our domain inside it; and worse, if what gets
typed is a third party's address, that third party learns nothing about it and we
believe they wrote to us.

Sending it to them fixes both halves at once: **whoever they say they are is
whoever sends it** (the button can only be pressed by whoever opens THAT inbox)
and **there is a person behind it** (a mailbox scanner follows links, it does not
press buttons — which is why the `GET` does not validate and the `POST` does).
And the victim of an impersonation receives an email with a summary they can
ignore and a message that expires on its own.

**It carries no `List-Unsubscribe`.** It is one-shot transactional, not a list:
there is nothing to unsubscribe from because we are not going to write again
except to answer what that person wrote to us. Offering an unsubscribe here would
be offering to unsubscribe from the answer that has just been asked for — the
same argument by which the expiry notices do not carry one
(`test_mail_builders`).

## The two directions in which it can fail, and which one is chosen

Same as the waiting list: **too much** (email goes out to somebody who did not
ask for it) is irreversible and turns the form into an amplifier; **too little**
(somebody writes and the validation email does not reach them) is fixed by trying
again. Everything below falls on the same side, and that is why the deadlines are
short and the cooldown is imposed by the database inside the same statement that
writes.
"""

from __future__ import annotations

from aerset_domain.waitlist import EMAIL_RE, InvalidEmail, normalizar

#: **The waiting list's is reused on purpose, another one is not written.**
#: `waitlist.EMAIL_RE` is already the same one `studio_invite` uses (see its
#: header), and a third definition of «what an address is» produces addresses one
#: public form accepts and another rejects — with the person in front of it and
#: with nothing failing. Here, besides, the one that rules is the same one that
#: decides whether the validation email can go out.
__all__ = [
    "CONSENTIMIENTO",
    "CONSERVACION_CONTESTADOS_DIAS",
    "CONSERVACION_SIN_VALIDAR_DIAS",
    "CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS",
    "EMAIL_RE",
    "MENSAJE_MAX",
    "NOMBRE_MAX",
    "PROPOSITO",
    "REENVIO_MINUTOS",
    "VALIDACION_HORAS",
    "InvalidEmail",
    "normalizar",
]


# --- What the person is told, word by word -----------------------------------
#
# **The consent text is SAVED with the row, not referenced.** Same rule as #155
# and for the same reason: a `consent_version` pointing at a constant breaks the
# day somebody edits the sentence, and what has to be demonstrable is WHAT that
# person said yes to that day.

#: The purpose, in a concrete and bounded sentence. «Atenderte» bounds nothing;
#: this says what is done with the address and what is NOT done, and it is what
#: limits the legitimate use of the datum. It is interpolated into the sentence
#: below and into the page, so it has to fit both without being rewritten.
PROPOSITO = "leer tu mensaje y contestarte"

#: The exact sentence next to the send button. **There is no checkbox here and
#: that absence is a decision**: in the waiting list the checkbox exists because
#: what is asked for is storing an address in order to write LATER, which is a
#: use separate from the act of filling in the form. Here the only use is
#: answering the message the person has just written, so the consent is the
#: sending itself and a pre-ticked box would by definition be theatre. What IS
#: kept from #155 is the important part: the sentence is saved with the row and
#: SERVED to the screen, so that it is byte for byte the same one.
CONSENTIMIENTO = (
    "Al enviar, Aerset guarda tu nombre, tu dirección y tu mensaje con un único fin: "
    f"{PROPOSITO}. Te mandaremos un correo para que valides que la dirección es tuya; "
    "hasta que lo pulses, nadie lee el mensaje. Si no lo validas, se borra solo."
)


# --- The form's caps ---------------------------------------------------------

#: The column's width. A name is not a verified identity here —it is how they
#: want us to call them— so the only thing needed is that it fits.
NOMBRE_MAX = 80

#: What fits in a message. Four thousand characters are the same ones a support
#: reply admits, and for the same reason: whoever has a problem tells it whole or
#: tells it badly.
#:
#: **There is no minimum**, and it is deliberate: any number put here would
#: reject «No puedo entrar» with no measurement behind it. The only thing
#: required is that it does not arrive empty.
MENSAJE_MAX = 4000


# --- The deadlines, each one with its reason ---------------------------------

#: How long the validation link is worth. Three days, the same as the waiting
#: list and by the same argument: it covers a whole weekend —which is when
#: personal email gets read— and is still short for what it is, a link anybody
#: with access to that inbox can use. Past the deadline nothing is lost that is
#: not recovered by writing again.
VALIDACION_HORAS = 72

#: How long it takes for the same address to receive ANOTHER validation email.
#: Fifteen minutes, **imposed inside the same statement that writes**
#: (`app_contact_submit`).
#:
#: It is the amplifier's brake: without it, pasting a third party's address and
#: pressing a thousand times sends a thousand emails OF OURS to somebody who
#: asked for none, and the one that ends up in a reputation blacklist is our
#: domain.
#:
#: **Inside the window the row is not written either**, which is the opposite of
#: what might look reasonable. Saving and not sending would leave the attacker
#: filling the table for free, and what was saved would never reach the panel
#: (unvalidated it is not seen). The price is measured and accepted: whoever
#: leaves something out and resends two minutes later loses that second text and
#: has to wait; the email already in their inbox carries the summary of the
#: first, so they know what arrived.
REENVIO_MINUTOS = 15

#: How long a message nobody validated is kept. Thirty days.
#:
#: Nobody has demonstrated that address is theirs, so half of these rows could be
#: about somebody another person wrote about — and the text alongside them is a
#: third party's about a third party. Past the link's deadline, the only thing
#: that justified having them was that the link still worked.
CONSERVACION_SIN_VALIDAR_DIAS = 30

#: How long a VALIDATED message we never answered is kept. One hundred and
#: eighty days, and this is the deadline the issue left to be decided.
#:
#: The reasoning, with the two extremes that were ruled out:
#:
#: - **Not 90.** At three months an unanswered message does stop being pending
#:   work — but it stops being it because WE did not answer, and deleting the
#:   proof of that at three months is deleting the trail of our own failure to
#:   comply precisely when somebody may come and claim it.
#: - **Not 365.** The waiting list's deadline is a year because there the promise
#:   —«te avisamos cuando haya sitio»— can legitimately take months to be
#:   fulfilled. Here the promise is to answer, and answering takes days. A year
#:   keeping the message of somebody who was not answered is not retention, it is
#:   an archive.
#:
#: Six months leave the message alive for the quarter it was written in and the
#: whole of the next one, which is the real horizon in which somebody comes back
#: saying «os escribí y no me contestasteis».
CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS = 180

#: How long an ANSWERED message is kept, with its reply. One year from the reply.
#:
#: **«It is kept» cannot mean «for ever», and that is why it carries a number.**
#: What makes this row valuable is that it is the trace of what we told whom —a
#: procedural deadline, a «that cannot be done yet»— and that trace is useful
#: while somebody can still lean on it. A year later the answer speaks of a
#: product that has already changed underneath, and what is left is the message
#: of a person who was never a customer kept with nothing to justify it.
#:
#: It counts from the REPLY and not from the intake: a message answered on the
#: last day of its deadline starts its year then.
CONSERVACION_CONTESTADOS_DIAS = 365
