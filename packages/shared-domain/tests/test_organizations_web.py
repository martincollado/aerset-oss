# SPDX-License-Identifier: AGPL-3.0-or-later
"""The decisions of belonging to two studios that are only visible in the tree (#185).

What really decides —where a session lands, what the switcher lists, what stops
working on leaving— is exercised against PostgreSQL in
`apps/api/tests/test_two_studios.py`. What is here is the other thing:
**decisions that produce no error at all when they are undone**, and that
therefore come back on their own. Same permission and same reason as
`test_invitations_web.py` and `test_members_web.py`: this directory belongs to
`shared-domain`, and the hard rule talks about the code that travels on the
wheel, not about its tests, which are the only place with the whole tree in front
of them.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
WEB = REPO / "apps" / "web" / "src"
AUTH = WEB / "lib" / "auth.ts"
ORGANIZATIONS_TS = WEB / "lib" / "organizaciones.ts"
MEMBERS_TS = WEB / "lib" / "miembros.ts"
SETTINGS = WEB / "pages" / "studio" / "ajustes" / "index.astro"
LAYOUT = WEB / "layouts" / "Studio.astro"
SELECTOR = WEB / "components" / "layout" / "SelectorDeEstudio.tsx"
CHANGE_ROUTE = WEB / "pages" / "studio" / "api" / "organizacion.ts"

#: The column where the preference lives. It is Better Auth's and **no line of
#: Python writes it or reads it**: what moves a session's active organization is
#: the Node process, and a second writer would be a second place deciding which
#: tenant each request acts as.
COLUMN = "lastActiveOrganizationId"

#: The only Python that may name that column, with the reason. **It may only
#: shrink.** The migration CREATES it —Alembic owns every table, Better Auth's
#: included— and this file names it in order to be able to watch it.
PYTHON_WITH_REASON: dict[str, str] = {
    "apps/api/alembic/versions/0082_last_active_organization.py": (
        "La migración que crea la columna. Alembic es el único camino al esquema "
        "en este repositorio, también para las tablas del plugin; crearla no es "
        "escribirla."
    ),
    "packages/shared-domain/tests/test_organizations_web.py": (
        "Este fichero, que es quien vigila lo demás."
    ),
    "apps/api/tests/test_two_studios.py": (
        "El banco de pruebas que la escribe a mano para comprobar que una "
        "preferencia de un estudio ajeno NO cuenta. Es un arnés: no atiende "
        "ninguna petición y no viaja en ninguna imagen."
    ),
}


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _files(root: Path, suffixes: tuple[str, ...]):
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in suffixes:
            yield path


def test_every_place_that_moves_the_active_organization_REMEMBERS_it():
    """The switcher without this would be a patch that undoes itself on sign out.

    Moving the session (`setActiveOrganization`) and remembering the choice are
    two different writes —one in `session`, another in `user`— and separating
    them raises no error: it looks like a studio that «cambia solo» when signing
    in again, which is literally the issue. Accepting an invitation already moved
    the session and remembered nothing, and that is why whoever was invited to a
    second studio landed the next day in their own empty one.

    The CALL is searched for and not the module's name: the prose of these files
    has to be able to explain the rule without disabling the signal.
    """
    culprits = []
    for path in _files(WEB, (".ts", ".tsx", ".astro")):
        source = _text(path)
        if "auth.api.setActiveOrganization(" not in source:
            continue
        if "rememberActiveOrganization(" not in source:
            culprits.append(str(path.relative_to(REPO)))
    assert not culprits, (
        "these files move the active organization and do not write the choice down, "
        f"so the next sign-in undoes it: {culprits}"
    )
    # And the path that does not go through `setActiveOrganization` because the
    # plugin moves it internally: accepting an invitation.
    #
    # The DEFINITION (`afterAcceptInvitation: async`) is searched for and not the
    # bare name, and this very test taught that by going red: the prose of
    # `getsOwnStudio` names the hook to explain why its decision still
    # stands, so an `index()` over the name found the COMMENT and read the wrong
    # block. Same discipline as `test_money_authority.py`, with the trap on the
    # opposite side: there the prose over-accuses, here it misled.
    source = _text(AUTH)
    definition = "afterAcceptInvitation: async"
    assert definition in source, "the accept hook has disappeared"
    block = source[source.index(definition) :]
    block = block[: block.index("},")]
    assert "rememberActiveOrganization(" in block, (
        "accepting an invitation moves the session to the new studio and no longer "
        "remembers it: that person will land in the oldest one again, which is the "
        "bug from #185"
    )


def test_the_preference_is_written_in_ONE_place_only():
    """Two writers of the same preference drift apart, and the symptom would be
    the usual one: the studio changes on its own and there is no error to look
    at."""
    escritura = re.compile(rf'UPDATE\s+"user"\s+SET\s+"{COLUMN}"', re.I)
    culprits = [
        str(path.relative_to(REPO))
        for path in _files(WEB, (".ts", ".tsx", ".astro"))
        if escritura.search(_text(path)) and path != ORGANIZATIONS_TS
    ]
    assert not culprits, f"the preference is also written in {culprits}"
    assert escritura.search(_text(ORGANIZATIONS_TS)), (
        "nobody writes the preference any more; the picker would not survive a sign-out"
    )


def test_PYTHON_neither_writes_nor_reads_the_preference():
    """It is Better Auth's data, and the frontier belongs to the whole repository.

    `user`, `session`, `member` and `organization` are written by the Node
    process. A read from Python would be harmless today and would be the first
    half of a second writer tomorrow; a write would be a second place deciding
    which tenant a request acts as. The exception list may only shrink.
    """
    culprits = []
    for root in (REPO / "apps", REPO / "packages"):
        for path in _files(root, (".py",)):
            relative = str(path.relative_to(REPO))
            if relative in PYTHON_WITH_REASON:
                continue
            if COLUMN in _text(path):
                culprits.append(relative)
    assert not culprits, (
        f"Python has started touching `{COLUMN}`, which belongs to Better Auth: {culprits}"
    )
    missing = [f for f in PYTHON_WITH_REASON if not (REPO / f).exists()]
    assert not missing, f"exceptions that no longer exist, delete them: {missing}"


def test_the_two_rules_for_leaving_live_in_the_GENERAL_hooks():
    """And not in `organizationHooks`, which does not fire on this route.

    Measured on better-auth 1.6.25: `POST /organization/leave` goes straight to
    `adapter.deleteMember` **without calling `beforeRemoveMember` or
    `afterRemoveMember`**, unlike `removeMember`. And `removeMember` is no good
    for leaving: it requires the `member: ["delete"]` permission, which `memberAc`
    does not have.

    So the rules live in `hooks.before`/`hooks.after`, which is where both ways
    of arriving pass through — our call and a bare `POST` against the plugin's
    route. If somebody moves them to the screen, they stop being in anybody's
    path: it is #101's lesson with `/organization/update`.
    """
    source = _text(AUTH)
    assert "'/organization/leave'" in source, (
        "the leave route is no longer named in auth.ts: the general hooks do not watch it"
    )
    ganchos = source[source.index("hooks: {") :]
    ganchos = ganchos[: ganchos.index("\n  // While the guest list is set")]
    assert "requireYouCanLeave(" in ganchos, (
        "the brake for the orphan studio and the one for the last administrator have "
        "left the `before` hook of /organization/leave"
    )
    assert "moveSessionsOutOf(" in ganchos, (
        "the sessions of whoever leaves are no longer moved: they would keep pointing at "
        "a studio they are no longer a member of, and every screen would answer 409"
    )
    assert "isAPIError(" in ganchos, (
        "the `after` hook also runs when the endpoint has failed; without looking at the "
        "error, a REJECTED leave would move the sessions all the same"
    )


def test_the_screen_does_not_decide_who_can_leave():
    """A second place deciding the same rule is the lesson already paid for four
    times in this repository. The copy drifts from the one that really refuses,
    and then the screen lies: it promises an exit the hook is going to deny, or it
    hides a button that would actually work.

    What the screen DOES do is count how many people there are in order to say
    something else —«eres la única persona, la salida es otra»—, and that is not
    the frontier: it is the copy that gets painted. The frontier is still the
    hook.
    """
    source = _text(SETTINGS)
    for forbidden in (
        "requireYouCanLeave(",
        "PERTENENCIA_Y_AFORO_SQL",
        "someoneCanStillAdminister(",
    ):
        assert forbidden not in source, (
            f"/studio/ajustes has started deciding on its own who may leave "
            f"({forbidden}); the one that decides is the /organization/leave hook"
        )


def test_leaving_does_not_happen_with_a_GET():
    """The invitation-acceptance rule, with the damage the other way round.

    The link scanners of many mailboxes open everything that arrives. Here a
    robot's click **takes you out of your own studio**, and getting back in
    requires another person to send a new invitation. Unrecoverable by whoever
    suffers it, so `POST`.
    """
    source = _text(SETTINGS)
    guard = source.index("Astro.request.method === 'POST'")
    calls = [m.start() for m in re.finditer(r"leaveStudio\(", source)]
    calls = [p for p in calls if not source[:p].rstrip().endswith(",")]
    assert calls, "leaveStudio is no longer called from Ajustes"
    assert all(p > guard for p in calls), (
        "leaveStudio is called before checking that it is a POST: a link scanner "
        "would throw whoever opened the email out of the studio"
    )


def test_switching_studio_does_not_happen_with_a_GET_either():
    """Same reason, different damage: switching somebody's studio while they
    work, in a product where the next screen decides what paperwork is needed to
    fly. The route only exports `POST`, and the switcher submits a form."""
    path = _text(CHANGE_ROUTE)
    assert "export const POST" in path
    assert "export const GET" not in path, (
        "the route that switches studio has learned to answer a GET"
    )
    selector = _text(SELECTOR)
    assert 'method="POST"' in selector
    assert 'href="/studio/api/organizacion' not in selector, (
        "the picker is a link again: a scanner would follow it on its own"
    )


def test_the_switcher_is_only_painted_with_TWO_or_more_studios():
    """With one organization the dropdown is noise in the header of the studio's
    33 screens — and today that is almost everybody. The condition is on the
    NUMBER and not on a flag, which is what makes it impossible to switch on by
    accident."""
    source = _text(LAYOUT)
    assert "estudios.length > 1" in source, (
        "the picker has stopped requiring two studios: a one-item dropdown would show up "
        "across the whole navigation of the product"
    )


def test_the_switchers_order_is_the_LANDING_order():
    """The first one on the list has to be where you land when there is no
    preference. With two different criteria, the switcher would tell one story
    and signing in again another — and that raises no error, it looks like the
    product contradicting itself."""
    assert 'ORDER BY m."createdAt"' in _text(ORGANIZATIONS_TS), (
        "the picker has stopped ordering by the join date, which is the same criterion "
        "as OLDEST_ORGANIZATION_SQL"
    )
    assert 'ORDER BY m."createdAt"' in _text(MEMBERS_TS)
