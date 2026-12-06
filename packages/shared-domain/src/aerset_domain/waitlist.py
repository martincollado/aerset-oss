# SPDX-License-Identifier: AGPL-3.0-or-later
"""The beta waiting list: the policy, in one place.

Issue #155. Somebody leaves their address on the public site and we write to them
**once**, when there is room. Nothing else: no newsletter, no sequence and no
segmentation — widening this is how a CRM ends up built by accident.

## What class of data this is, because it fits none of the three

`CLAUDE.md` describes three frontiers: the TENANT (`app_current_tenant()`), the
AUTHOR (`app_current_user()`, the spots and support) and the REFERENCE data that
is nobody's (`protected_areas`, the catalogue). A waiting-list address **is none
of the three**: whoever writes it has no organisation, has no account and
therefore has no `user_id` to tie it to. It is a person BEFORE being a customer.

The frontier is then the only one left, and it is declared here out loud:
**whoever holds the token**. Nobody can read this table — not even the
application role — and the three public operations go through `SECURITY DEFINER`
functions that take the hash of a token or an address and return one row or none.
There is no query to enumerate, so a forgotten `WHERE` cannot pull out the list
of addresses: it is the same correction 0060 made to `extension_tokens`, and for
the same reason — whoever acts here is anonymous, so there is no context to hang
a policy off.

The panel reads with the owner role and through the `app_platform_waitlist()`
door, like everything else since 0052. See migration 0067.

## The two directions it can fail in, and which one is chosen

A waiting list fails in two ways: **too much** (we mail somebody who did not ask
for it) and **too little** (somebody signs up and the notice never arrives). The
first is irreversible and is the one that turns the form into a spam amplifier
pointed at a third party; the second is fixed by writing to us. So everything
below falls on the same side:

- Unconfirmed is nobody. The sign-up does not count until somebody clicks in the
  mail, and until then the row is good for nothing but expiring.
- An UNSUBSCRIBE never expires and a confirmation does.
- An unsubscribed address does not receive mail through this path again even if
  somebody types it into the form once more (see `suprimida` below).
"""

from __future__ import annotations

import re

from aerset_domain.errors import Coded

#: Deliberately lax, and **the same one `studio_invite` uses**: a row of this
#: list turns into an invitation through a button in the panel, so if the two did
#: not understand the same thing by «an address», there would be addresses this
#: one accepts and `add_invite` rejects — right at the moment of granting access,
#: with the person waiting. See `aerset_backoffice.invites`, importing from
#: here.
#:
#: This does not validate that an address EXISTS —that is what the confirmation
#: does, and it is the only check worth anything— but heads off the typos: one
#: space too many, a comma stuck on, a `nombre` with no at sign.
EMAIL_RE = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")


class InvalidEmail(Coded, ValueError):
    """The address does not have the shape of an address.

    Its «message» is the raw input and never a sentence: the two public routes
    catch it and write their own. So the `code` of #226 is the only thing here
    that ever names the reason, which is what it is for.
    """


def normalizar(raw: str) -> str:
    """Lowercase and with no spaces, which is how it is stored and compared.

    A list that fails on capitalisation is a list somebody ends up widening at
    two in the morning because «it does not work».
    """
    email = (raw or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise InvalidEmail(raw, code="email.not_an_address")
    return email


# --- What the person is told, word for word ----------------------------------
#
# **The consent text is STORED with the row, not referenced.** A
# `consent_version` pointing at a constant from here breaks the day somebody
# edits the sentence: the old rows would keep pointing at a version that no
# longer exists in the code, and what has to be provable is WHAT that person said
# yes to that day. It is a few hundred bytes per row in a table of tens of rows;
# the cheap alternative is the one that does not work.

#: The purpose, in one concrete sentence. «Novedades» is not a purpose: it bounds
#: nothing and therefore cannot be consented to. This sentence is the one that
#: appears next to the checkbox, in the confirmation mail and on the unsubscribe
#: page — and it is what limits what can be done with the address.
PROPOSITO = "avisarme cuando abráis plazas en la beta"

#: The exact sentence beside the checkbox. **The checkbox is born unticked** and
#: the server is what enforces that, not the `checked` of an `<input>`: without
#: this consent the API answers 422 and writes nothing.
#:
#: The colon is not style: `PROPOSITO` is interpolated here and also on the page,
#: so it has to fit both sentences without being rewritten. Written as a
#: subordinate clause («con el fin de avisarte…») the voice wobbled between the
#: first and the second person; announced after the colon, the same string works
#: in both places and there is still one single written purpose.
CONSENTIMIENTO = (
    "Doy mi consentimiento para que Aerset guarde mi dirección con un único fin: "
    f"{PROPOSITO}. Recibiré un correo para confirmarla y otro cuando haya sitio. "
    "Puedo darme de baja con un clic en cualquiera de los dos."
)


# --- The deadlines, each one with its reason ---------------------------------

#: How long the confirmation link is worth. Three days: it covers a whole weekend
#: —which is when half the people read their personal mail— and is still short
#: for what it is, a link anybody with access to the mailbox can use. Past the
#: deadline nothing is lost: the form sends it again.
CONFIRMACION_HORAS = 72

#: How long the same address has to wait before it gets ANOTHER confirmation
#: mail. Fifteen minutes.
#:
#: **This number is the amplifier's brake.** Without it, pasting a third party's
#: address into the form and clicking a thousand times sends a thousand of our
#: mails to somebody who asked for none — and the sender is us, so the one that
#: ends up on a blocklist is our domain. Fifteen minutes lets the legitimate case
#: through («it has not arrived, I will try again» at two minutes sends no other
#: one, but at twenty it does) and turns the attack into 96 mails a day per
#: address instead of unlimited. The per-IP cap and the API's global one close
#: what is left.
REENVIO_MINUTOS = 15

#: How long an address that was never confirmed is kept. Thirty days.
#:
#: Nobody consented to anything, so the only thing that justifies holding it is
#: that the link still works. Past the link's deadline, the row is personal data
#: with no legal basis — and one in two could belong to somebody signed up by
#: another person.
CONSERVACION_SIN_CONFIRMAR_DIAS = 30

#: How long a confirmed address we have not written to is kept. One year.
#:
#: The purpose is to give notice when there is room. A promise that has not been
#: kept in twelve months is no longer a promise, and keeping the address «just in
#: case» is exactly the use the consent does not cover.
CONSERVACION_CONFIRMADOS_DIAS = 365

#: How long a row that has already been given access is kept. Ninety days.
#:
#: From the moment somebody is invited, who can get in is what `studio_invite`
#: says, and this row only serves to know where that person came from. Three
#: months is how long that question lasts.
CONSERVACION_TRAS_INVITAR_DIAS = 90

#: **An unsubscribe is NEVER deleted, and this is not an oversight.** What is
#: left of an unsubscribed row is the address and the date, and the two are what
#: makes the unsubscribe stick: without the address stored, anybody —the person
#: themselves included— could put it back into the form and would receive mail
#: again, which is literally the opposite of what they asked for. It is a
#: suppression list, and a suppression list with an expiry suppresses nothing.
#:
#: Deleting outright is done on request, by hand and from the panel: it is the
#: only operation on this table with no button, because it has to cost something
#: to say it.
CONSERVACION_TRAS_LA_BAJA = "nunca"
