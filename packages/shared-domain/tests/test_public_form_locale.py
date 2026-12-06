# SPDX-License-Identifier: AGPL-3.0-or-later
"""A public form takes its language from its own ADDRESS, never from the browser.

Issue **#226**, appendix F5. The two sessionless forms — `/v1/public/waitlist`
and `/v1/public/contacto` — have no principal to ask, so the only two candidates
were `Accept-Language` and a field the page fills in from the route it is served
at. F5 chose the second and forbade the first, and this file is what holds that:

  - **`Accept-Language` says what a browser was configured with**, possibly years
    ago in another country, and would send the summary in a language different
    from the one the person is looking at while they type. A6 had already fixed
    the softer half of the same rule — by that header a language is OFFERED and
    never redirected to.
  - **The page at `/en/…` knows what it is painting.** That is the whole source.

## Why `route_locale` is not `resolve`, and the silence is the decision

`resolve` reads a value that came out of our own database, where the only two
ways to be wrong both need somebody to look — a retired locale, or a write that
did not come through the one door — so it says so at ERROR. What arrives here is
a field of a public request body: attacker-controllable, and an unknown value
proves only that somebody typed one. A line at ERROR per request would be a knob
for filling the error log, which is the same reasoning that keeps the sign-up
verdict out of the response. So it folds to Spanish in silence.

## What this file does NOT check

That a page passes it — that is the web tree's, and `lib/i18n::answersIn` carries
its own bank. What is checked here is that the cable is CONTINUOUS on the server:
the policy answers in the language it was asked for and says so, the submit
freezes the sentence that answer served, and the mail's link comes back in the
same language. Each of those three seams is a place where a locale can be
accepted and then quietly dropped, with a 200 on top and nothing going red.
"""

from __future__ import annotations

import ast

from test_comment_stripping import ROOT

from aerset_domain.language import DEFAULT_LOCALE, LOCALES, route_locale

ROUTES = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes"

#: The two public forms, and the mail each one sends. Named rather than
#: discovered: «a public route» is not a shape a sweep can recognise, and a sweep
#: that guesses would accuse the policy endpoints, which deliberately do NOT take
#: a locale (see below).
FORMS = {
    "waitlist.py": (
        "SignupIn",
        "_send_confirmation",
        "build_waitlist_confirm_email",
        "consent.waitlist",
    ),
    "contacto.py": (
        "MessageIn",
        "_send_summary",
        "build_contact_summary_email",
        "consent.contact_form",
    ),
}

#: The two endpoints that serve the small print, by module. Since 2026-08-21 they
#: DO take a locale and they ECHO the one they served — see `served_consent`.
#:
#: That echo is the load-bearing half and it is why this file names them: a
#: locale that goes out and is not honoured is invisible, so the answer has to
#: say which language it is written in and the page refuses to paint a form when
#: it is not the one it asked for (`lib/i18n::answersIn`).
POLICY_ENDPOINTS = ("policy",)


def _module(name: str) -> ast.Module:
    return ast.parse((ROUTES / name).read_text(encoding="utf-8"))


def _function(tree: ast.Module, *names: str) -> ast.AsyncFunctionDef | ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and node.name in names:
            return node
    raise AssertionError(f"{names} no longer exists")


def _submit(tree: ast.Module, model: str) -> ast.AsyncFunctionDef | ast.FunctionDef:
    """The endpoint that RECEIVES the form, found by the body it takes.

    By its parameter and not by its name: the two are called `sign_up` and
    `submit`, and a list of two names is a list that stops matching the day one
    of them is renamed — while «the function that takes a `SignupIn`» is what
    the endpoint IS. It also keeps the assertions below inside that one function
    instead of anywhere in the module, which matters because `served_consent` is
    also called by the policy endpoint next door: a module-wide search would be
    satisfied by the neighbour and would have stopped looking at the submit.
    """
    for node in ast.walk(tree):
        if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        for arg in node.args.args + node.args.kwonlyargs:
            if arg.annotation is not None and ast.unparse(arg.annotation) == model:
                return node
    raise AssertionError(f"no endpoint takes a {model} any more")


# ---------------------------------------------------------------------------
# 1 · The reader
# ---------------------------------------------------------------------------


def test_a_language_we_serve_comes_through() -> None:
    for locale in LOCALES:
        assert route_locale(locale) == locale


def test_anything_else_is_spanish_and_never_an_error() -> None:
    """A public field cannot cost somebody their message. Both directions fold."""
    for value in (None, "", "de", "en-GB", "ES", "  en  ", "'; drop table", "es,en;q=0.9"):
        assert route_locale(value) == DEFAULT_LOCALE, value


def test_it_is_not_the_resolver_that_shouts() -> None:
    """The two functions are separate on purpose — see this file's header.

    Checked by SHAPE and not by capturing a log line: `resolve` takes a `where`
    so a caller can be named in the ERROR it writes, and `route_locale` takes
    nothing, because there is nobody to name and nothing to look at.
    """
    import inspect

    from aerset_domain.language import resolve

    assert "where" in inspect.signature(resolve).parameters
    assert "where" not in inspect.signature(route_locale).parameters


# ---------------------------------------------------------------------------
# 2 · The cable, from the body to the mail
# ---------------------------------------------------------------------------


def test_each_public_form_accepts_the_language_of_its_page() -> None:
    for module, (body_model, _, _, _) in FORMS.items():
        tree = _module(module)
        declared = {
            node.target.id
            for klass in ast.walk(tree)
            if isinstance(klass, ast.ClassDef) and klass.name == body_model
            for node in klass.body
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
        }
        assert "locale" in declared, (
            f"{module}::{body_model} does not accept the page's language, so the "
            "only source left would be `Accept-Language`, which F5 forbids"
        )


def test_the_language_is_read_with_route_locale_and_not_believed() -> None:
    """The field is a `str` on the wire, so something has to narrow it."""
    for module in FORMS:
        source = (ROUTES / module).read_text(encoding="utf-8")
        assert "route_locale(body.locale)" in source, (
            f"{module} takes a locale from the body and does not fold it: an "
            "unserved value would travel into the mail builder"
        )


def test_the_language_reaches_the_mail_builder() -> None:
    """A route that ACCEPTS the field and drops it is the silent failure.

    The sender helper is where it would get lost, because it sits between the
    route and the builder and neither end would complain.
    """
    for module, (_, sender, builder, _) in FORMS.items():
        tree = _module(module)
        node = _function(tree, sender)
        assert any(
            isinstance(arg, ast.arg) and arg.arg == "locale" for arg in node.args.kwonlyargs
        ), f"{module}::{sender} cannot be told which language to write in"
        body = ast.unparse(node)
        assert builder in body and "locale=locale" in body, (
            f"{module}::{sender} does not pass the language on to {builder}"
        )


def test_the_policy_endpoints_take_a_locale_and_echo_the_one_they_served() -> None:
    """A locale that goes out unhonoured is the invisible failure — see above."""
    for module in FORMS:
        tree = _module(module)
        node = _function(tree, *POLICY_ENDPOINTS)
        names = [a.arg for a in node.args.args + node.args.kwonlyargs]
        assert "locale" in names, (
            f"{module}::policy cannot be asked for a language, so an English page "
            "would paint a Spanish consent sentence and the row would freeze it"
        )
        body = ast.unparse(node)
        assert "served_consent(route_locale(locale))" in body, (
            f"{module}::policy does not narrow the locale it was handed"
        )
        assert "locale=served" in body, (
            f"{module}::policy does not say which language it answered in. Without "
            "the echo the page cannot tell an honoured locale from an ignored one"
        )


def test_what_is_served_as_consent_is_what_gets_stored() -> None:
    """The invariant the whole chain rests on, checked at the seam where it breaks.

    Both write functions take the consent TEXT as a parameter — not a version,
    not an id — precisely so that what a person read is what the row freezes
    (`app_waitlist_join`, `app_contact_submit`, migrations 0067 and 0085). With
    two signed languages the module constant and the served sentence stopped
    being the same string, so storing the constant would record consent to a text
    the page never showed. What is checked is that the submit stores the value of
    the SAME `served_consent` call the policy endpoint makes, by name.
    """
    for module, (model, _, _, stored) in FORMS.items():
        source = (ROUTES / module).read_text(encoding="utf-8")
        submit = _submit(_module(module), model)
        assert f'"consent": {stored}' in source, (
            f"{module} no longer stores the sentence it served. Two copies of that "
            "sentence is the database recording a consent to a text nobody was shown"
        )
        # **Read as a PAIR and not as one substring** (issue #226, the refusal
        # catalogue). It used to be `served_consent(route_locale(body.locale))`
        # written out in one expression, and that literal was the check. Since
        # the four public refusals started coming out in the reader's language
        # the route resolves the locale ONCE at the top —before anything can be
        # refused, because a form that refuses in Spanish under an English page
        # is the same invisible failure one seam further back— and hands the
        # name on. So what is asserted is what actually has to be true: that the
        # locale comes from the BODY through `route_locale`, and that
        # `served_consent` is called with THAT resolution and not with a second
        # one. It survives a rename, which the substring did not.
        resolved = {
            target.id
            for node in ast.walk(submit)
            if isinstance(node, ast.Assign)
            and ast.unparse(node.value) == "route_locale(body.locale)"
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        assert resolved, (
            f"{module}'s submit does not resolve the locale of the body through "
            "`route_locale`, so it cannot be storing what the page painted"
        )
        served = {
            ast.unparse(node.args[0])
            for node in ast.walk(submit)
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", "") == "served_consent"
            and node.args
        }
        assert served & (resolved | {"route_locale(body.locale)"}), (
            f"{module} calls `served_consent` with something other than the "
            f"locale it resolved from the body ({sorted(served)} vs {sorted(resolved)}): "
            "served and stored would come from two resolutions"
        )


def test_the_second_round_link_is_read_in_the_same_language() -> None:
    """The last arrow of the chain (appendix I3), and the one that pointed wrong.

    A second round is reached from the mail and from nowhere else, so composing
    its address without a locale sent somebody who had just consented in English
    to a Spanish page to finish. The prefix comes from a REGISTRY, never from an
    f-string: the three public addresses do not all exist in every language.
    """
    for module, (_, sender, _, _) in FORMS.items():
        source = (ROUTES / module).read_text(encoding="utf-8")
        assert "localized_path(" in source, f"{module} composes a mail link with no language in it"
        assert "public_links" in source, (
            f"{module} does not take its prefix from the registry, so it is "
            "guessing which pages exist in which language"
        )
        node = _function(_module(module), sender)
        body = ast.unparse(node)
        assert "locale=locale" in body, (
            f"{module}::{sender} has the reader's language and does not pass it to the link builder"
        )
