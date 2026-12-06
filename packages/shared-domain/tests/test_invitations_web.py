# SPDX-License-Identifier: AGPL-3.0-or-later
"""The five properties of the team invitation that can only be seen in the tree.

Issue #60. What really decides —that the row gets written, that the plan cap
rejects, that the beta's door opens— is exercised against PostgreSQL in
`apps/api/tests/test_team_invitations.py`. What is here is the other thing:
decisions that produce no error at all when they are undone, and that for that
reason come back by themselves.

This directory belongs to `shared-domain` and here it reads from `apps/*`. The
repository's hard rule speaks about the package's CODE —what travels in the
wheel—, not about its tests; it is the same licence `test_plan_limits_web.py`,
`test_web_tokens.py` and `test_platform_hosts.py` already take, and for the same
reason: this is the only place that has the whole tree in front of it.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
WEB = REPO / "apps" / "web" / "src"
ACEPTAR = WEB / "pages" / "invitacion" / "[id].astro"
SETTINGS = WEB / "pages" / "studio" / "ajustes" / "index.astro"
MIDDLEWARE = WEB / "middleware.ts"
INVITATIONS = WEB / "lib" / "invitaciones.ts"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_the_accept_screen_does_not_act_on_a_GET():
    """The rule of `/lista-de-espera/confirmar`, here with more reason.

    Many corporate mailboxes run a scanner that opens every link of an incoming
    message. An acceptance by `GET` would be given by that robot, and here that
    is not signing somebody up to a list: it is putting them into somebody else's
    organization and spending a seat of the inviter's plan. Rejecting does not
    act on the `GET` either, and that is the difference with the waiting list's
    unsubscribe: there the scanner's click costs a mail that is recovered by
    signing up again.

    The signal is textual: both calls have to land INSIDE the block that demands
    `POST`, and that block opens with the check on the method.
    """
    source = _text(ACEPTAR)
    guard = source.index("Astro.request.method === 'POST'")
    for action in ("acceptInvitation(", "rejectInvitation("):
        uses = [m.start() for m in re.finditer(re.escape(action), source)]
        # The import is the first use and does not count; what is being hunted is
        # a call above the guard, which would be the one that runs on every `GET`.
        calls = [p for p in uses if not source[:p].rstrip().endswith(",")]
        assert calls, f"{action} is no longer called on the acceptance screen"
        assert all(p > guard for p in calls), (
            f"{action} is called before checking that it is a POST: a link "
            "scanner would accept the invitation all by itself"
        )


def test_the_member_cap_is_not_decided_on_the_screen():
    """The cap lives in Better Auth's hooks (`membership.ts`, issue #142).

    A screen that hid the form on reaching the cap would be a SECOND place
    deciding the same number, and this repository's lesson about that has already
    been paid for three times: a copied number drifts from the one that really
    rejects, and then the screen lies. It would also leave whoever invites
    looking at an unexplained gap, when the hook's message names the plan, what
    there is inside and the next rung.
    """
    source = _text(SETTINGS)
    # The CALL is what is searched for and not the name, the other way round from
    # `test_money_authority.py`: that screen's comments have to be able to say
    # where the seats are counted in order to explain why it does not count them.
    # Same choice, and for the same reason, as `test_repairs_vocabulary.py`.
    #
    # What the screen CAN do is count in order to explain it (`howManyMembers`,
    # `nextMemberRung`); what it cannot do is ask whether one more
    # fits.
    for forbidden in ("checkRoomForOneMore(", "plazasOcupadas(", "memberCap("):
        assert forbidden not in source, (
            f"/studio/ajustes has started resolving the cap on its own ({forbidden}); "
            "the one that rejects is `beforeCreateInvitation`"
        )


def test_the_live_invitation_condition_is_written_only_once():
    """The list that is shown and the seats that are counted have to be the same.

    If `plazasOcupadas` and the Settings list each write their own `status =
    'pending' AND expiresAt > now()`, the day one of them learns something
    —another expiry, a new state— either there is a seat the cap does not let you
    use, or an invitation that occupies nothing appears on screen. It is the same
    discipline as the waiting list's cool-off travelling as a parameter.
    """
    assert "PENDING_SQL" in _text(INVITATIONS)
    # Narrowed down to the files that also NAME the table: a `'pending'` that
    # talks about something else —a permit's state, a proposal's— is not this
    # condition, and a list that accuses falsely is a list that gets silenced.
    culprits = []
    for path in WEB.rglob("*.ts"):
        if path == INVITATIONS:
            continue
        source = path.read_text(encoding="utf-8")
        if "'pending'" in source and "invitation" in source:
            culprits.append(path.relative_to(REPO))
    assert not culprits, (
        f"the «live invitation» condition has been hand-written again in {culprits}; "
        "it lives in PENDING_SQL (apps/web/src/lib/invitaciones.ts)"
    )


def test_the_invitation_screen_belongs_to_the_platform():
    """Served under a customer's domain it could not work, and it would not say so.

    The session cookie is issued for the platform's origin and is host-only, so
    on `<slug>.lowlevel.studio` this screen would see no session at all and
    signing up with Google could not be completed either — the callback is not
    registered for that origin. It is exactly the 404 on the way to the login
    that `PLATFORM_ONLY` exists to avoid.
    """
    source = _text(MIDDLEWARE)
    block = source[
        source.index("const PLATFORM_ONLY") : source.index(
            "];", source.index("const PLATFORM_ONLY")
        )
    ]
    assert "'/invitacion'" in block


def test_whoever_arrives_with_no_studio_lands_on_the_invitation():
    """The other half of `getsOwnStudio`, and the one that gives no error.

    An account created from an invitation has no organization until it accepts
    it. Without this redirect, every studio screen asks `/v1/tenant` and receives
    the 409 «The account has no organization yet» — the dead end
    `ensureOrganizationOf` exists to avoid, reintroduced through the back door.
    """
    source = _text(MIDDLEWARE)
    assert "!session.orgId" in source
    assert "redirect('/invitacion'" in source
