# SPDX-License-Identifier: AGPL-3.0-or-later
"""The platform assistant's transcript: what it is, and how long it lives.

A conversation here is NOT the studio assistant's. That one belongs to a person
inside a tenant and its retention question is about that person (migration 0076).
**This one contains data from every tenant at once** — a question about the
platform's numbers, answered with the panel's cross-tenant reads — so its
retention is the family of migration 0128 and not a preference.

## The two deadlines, and why they are not the same number

They are the shape `notices.py` already uses, for the same reason and with the
answer inverted, which is worth reading before changing either:

* **`SESSION_KEPT_DAYS` = 90.** A platform conversation stops being work in
  progress in weeks. Ninety days is long enough that «what did we decide about
  that tenant last quarter» still answers, and short enough that a leaked backup
  is a quarter of cross-tenant text and not a history of the company.
* **`PROPOSAL_KEPT_DAYS` = 365.** A proposal that a person PRESSED is the trace of
  who approved what, and that is the half somebody comes back to when a tenant
  asks why they got an email. It outlives the conversation that produced it on
  purpose: the sentence matters for a year, the chat around it does not.

**Neither is executed by this module.** A deadline nothing runs is a promise and
not a policy (#155, #216), so `apps/worker/jobs/agent_admin_sweep.py` applies them
and they travel to it as PARAMETERS — baked into a function body, changing them
here would stop changing anything.
"""

from __future__ import annotations

from aerset_domain import turn_token

#: How long a whole conversation is kept, counted from its last message.
SESSION_KEPT_DAYS = 90

#: How long an EXECUTED proposal's receipt is kept, counted from the execution.
PROPOSAL_KEPT_DAYS = 365

#: What the panel writes as the author of a message. Two values and no more: the
#: person who typed, and the assistant. A third would be a role the transcript
#: cannot render.
ROLES = ("admin", "assistant")

#: How many turns of a conversation travel back to the agent. The whole transcript
#: would grow without bound and the compaction capability works on what it is
#: given, so the window is decided HERE — by the owner of the transcript — and not
#: by the process that has no way to know how much it costs to send.
HISTORY_TURNS = 24


# ---------------------------------------------------------------------------
# The TURN TOKEN: how the platform assistant is allowed to read the panel.
# ---------------------------------------------------------------------------
#
# The agent has to call `aerset-backoffice-api` for every fact it reports, and
# that service's gate is a PERSON's Better Auth session. Three ways were weighed
# and two are worse than they look:
#
# * **Forward the person's cookie.** Then the agent can act AS them against every
#   panel route, including the ones that move money. That is a far bigger surface
#   than the four things its tools read.
# * **A shared service secret.** A standing credential that grants the platform,
#   held by two pods for ever, and the panel is INTERNET-FACING (`admin.` has an
#   HTTPRoute for `/`), so the network does not narrow it.
# * **A token minted PER TURN, signed by the panel, carried by the agent** —
#   this one. Only the panel holds the key; the agent holds a string that is
#   useless in five minutes; and it names the admin, so a panel line can say who
#   the agent was reading for.
#
# ## It is READ-ONLY, and that is enforced at the gate and not by convention
#
# `require_admin` accepts it for a GET and refuses it for anything else. That is
# what makes «el agente PROPONE y el panel EJECUTA» mechanical: even a bug in a
# tool cannot turn into a write, because the credential it holds cannot open one.
#
# ## No table, deliberately
#
# Same argument as `notice-token.ts`: what this carries is an identity the panel
# already knows and a deadline, so the token IS its own store. A table would be a
# second thing to sweep for a credential that outlives one question.


#: How long a turn token is worth anything. The number lives in `turn_token`,
#: which is where the arithmetic moved on 2026-09-18 when the studio assistant
#: gained a token of the same shape; this name stays because the panel reads it.
TURN_TOKEN_TTL_S = turn_token.TURN_TOKEN_TTL_S


def mint_turn_token(
    secret: str, *, admin_email: str, session_id: str, now: float | None = None
) -> str:
    """Sign «this address, this conversation, until then». The PANEL calls this."""
    return turn_token.mint(secret, {"e": admin_email, "s": session_id}, now=now)


def read_turn_token(secret: str, token: str, *, now: float | None = None) -> dict[str, str] | None:
    """Verify and open it, or `None`. The PANEL calls this."""
    payload = turn_token.read(secret, token, now=now)
    if payload is None:
        return None
    return {"email": str(payload.get("e", "")), "session_id": str(payload.get("s", ""))}
