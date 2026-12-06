# SPDX-License-Identifier: AGPL-3.0-or-later
"""The same email is the same account, and Meta is NOT trusted (issue #228).

It reads the tree —`apps/web/src/lib/auth.ts` and Better Auth's installed
package—, the way `test_brand.py` does with the CSS and `test_money_authority.py`
with the money modules, and for the same reason: it is the only place with all of
it in front of it.

## The two halves, and both are needed

1. **The configuration**, pinned literally: `enabled`, `trustedProviders` and
   `allowDifferentEmails`. None of the three raises an error when it is changed
   —what changes is who ends up inside whose account.

2. **THE VERDICT ON META, with its evidence and not with its citation.** The
   decision to leave it out of `trustedProviders` rests on a fact of the
   provider's code: in 1.6.25 `@better-auth/core`'s `facebook` **never returns
   `emailVerified: true`**. If one day it did, the decision would have to be taken
   again — and that is exactly the situation in which an aged comment warns about
   nothing. So it is checked against the installed file.

## Why this is a test and not a written rule

`trustedProviders` is a list of names inside an options object. There is no type
validating it, no compilation looking at it and **adding one breaks nothing**:
what it produces is that a provider that does not verify emails can get into the
account of somebody who does. The failure mode is the same as
`NO_RLS_WITH_REASON`'s: silent and only visible the day it is charged for.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

REPO = Path(__file__).resolve().parents[3]
AUTH_TS = REPO / "apps" / "web" / "src" / "lib" / "auth.ts"
WEB = REPO / "apps" / "web"

#: The providers that may go in `trustedProviders`, with the reason.
#:
#: **It may only shrink.** Every entry asserts that that provider VERIFIES the
#: email it returns, and that assertion is what makes linking by email not an
#: account takeover.
TRUSTED_WITH_REASON = {
    "google": (
        "Devuelve `email_verified` en su userinfo y solo lo pone a cierto sobre "
        "direcciones que ha verificado."
    ),
    "apple": (
        "Deriva `emailVerified` del claim `email_verified` del id_token firmado por "
        "Apple. El relay `@privaterelay.appleid.com` es suyo y por definición está "
        "verificado."
    ),
}


def _auth_source() -> str:
    if not AUTH_TS.is_file():
        pytest.skip(f"no está {AUTH_TS}")
    return AUTH_TS.read_text(encoding="utf-8")


def _linking_block(source: str) -> str:
    """The `accountLinking` object, exactly as it is written."""
    found = re.search(r"accountLinking:\s*\{(.+?)\n    \},", source, re.S)
    assert found, "`accountLinking` has changed shape in auth.ts"
    return found.group(1)


def _providers_source() -> str:
    path = WEB / "src" / "lib" / "providers.ts"
    if not path.is_file():
        pytest.skip(f"no está {path}")
    return path.read_text(encoding="utf-8")


def _callback_mjs() -> str:
    path = WEB / "node_modules" / "better-auth" / "dist" / "api" / "routes" / "callback.mjs"
    if not path.is_file():
        pytest.skip("no están las dependencias de apps/web instaladas")
    return strip_comments(path.read_text(encoding="utf-8"))


def _facebook_mjs() -> Path:
    """Meta's provider, from the INSTALLED package.

    It is looked for under `.pnpm` because `@better-auth/core` is a transitive
    dependency of `better-auth` and pnpm does not hoist it.
    """
    candidates = sorted(
        (WEB / "node_modules" / ".pnpm").glob(
            "@better-auth+core@*/node_modules/@better-auth/core/dist/social-providers/facebook.mjs"
        )
    )
    if not candidates:
        pytest.skip("no están las dependencias de apps/web instaladas")
    return candidates[-1]


class TestTheConfiguration:
    def test_linking_is_on_and_written_out(self) -> None:
        """It is the default value, and it is written out anyway.

        A capability that decides whether two identities are the same person
        cannot depend on a default that a minor version can change.
        """
        assert re.search(r"\benabled:\s*true", _linking_block(_auth_source()))

    def test_the_trusted_ones_are_exactly_those_that_verify(self) -> None:
        block = _linking_block(_auth_source())
        found = re.search(r"trustedProviders:\s*\[([^\]]*)\]", block)
        assert found, "`trustedProviders` has changed shape"
        declared = [p.strip().strip("'\"") for p in found.group(1).split(",") if p.strip()]
        extra = set(declared) - set(TRUSTED_WITH_REASON)
        assert not extra, (
            f"{sorted(extra)} is declared trusted and there is nothing written about why "
            "it verifies the email. Linking on an unverified email is an account takeover."
        )

    def test_meta_is_NOT_trusted(self) -> None:
        """The issue's decision, pinned by its name.

        With Meta in, whoever signs up on Facebook with somebody else's address
        gets into THEIR account and into THEIR studio.
        """
        block = _linking_block(_auth_source())
        found = re.search(r"trustedProviders:\s*\[([^\]]*)\]", block)
        assert found
        assert "facebook" not in found.group(1)
        assert "meta" not in found.group(1)

    def test_different_emails_do_not_link(self) -> None:
        """`allowDifferentEmails: false`, written out.

        At `true` an identity from another provider with ANOTHER address could be
        tied to this account — which is exactly what Apple's relay invites you to
        want and exactly what cannot be granted.
        """
        assert re.search(r"allowDifferentEmails:\s*false", _linking_block(_auth_source()))

    def test_implicit_linking_is_not_switched_off(self) -> None:
        """`disableImplicitLinking` exists in 1.6.25 and at `true` it undoes the issue.

        What is looked for is not «that it is false»: it is that it is NOT THERE,
        because its absence is its default value and writing it out would invite
        somebody to move it.
        """
        assert "disableImplicitLinking" not in _linking_block(_auth_source())


class TestTheEvidenceAboutMeta:
    def test_the_meta_provider_never_says_verified(self) -> None:
        """The fact the verdict rests on, read from the installed package.

        Two paths and both give `false`: the id_token one (Limited Login) writes
        it by hand, and the OAuth one takes it from a field that **is not asked
        for** (`fields=id,name,email,picture`).
        """
        source = _facebook_mjs().read_text(encoding="utf-8")
        assignments = re.findall(r"emailVerified:\s*([^,\n]+)", source)
        assert assignments, (
            "the Meta provider no longer assigns `emailVerified`: it has to be read again"
        )
        for value in assignments:
            assert value.strip() in {"false", "profile.email_verified ?? false"}, (
                f"the Meta provider can now return `emailVerified: {value.strip()}`. "
                "The verdict from #228 —Meta out of trustedProviders— was taken because it "
                "NEVER returns it: it has to be decided again with this fact in front of you."
            )

    def test_the_field_that_would_say_so_is_not_even_requested(self) -> None:
        """The other half, and the one that makes the `?? false` not a nuance.

        `profile.email_verified` comes out of the `graph.facebook.com/me` response
        with the field list the provider itself composes. `email_verified` is not
        in that list, so that `??` ALWAYS falls on the `false` side.
        """
        source = _facebook_mjs().read_text(encoding="utf-8")
        # 1.7 builds the list first and joins it into the URL (re-read 2026-11-21):
        # `const fields = ["id", "name", "email", "picture", ...options?.fields || []]`.
        fields = re.search(r"const fields = \[(.+?)\];", source, re.S)
        assert fields, "Meta's field list has changed shape: it has to be read again"
        assert '"https://graph.facebook.com/me?fields=" + fields.join(",")' in source
        assert "email_verified" not in fields.group(1)
        # The one way to add it is `options.fields`, and our provider config never
        # passes it: Meta stays «never verified».
        assert "...options?.fields" in fields.group(1)
        assert "fields:" not in strip_comments(_providers_source())


class TestTheSignupHook:
    def test_a_linked_provider_does_not_open_a_new_studio(self) -> None:
        """The property is demonstrated in Better Auth's code, not cited.

        The `databaseHooks.user.create.after` hook is what creates the personal
        organization, and it only runs when a `user` row is written. In 1.6.25 the
        only `user` write of the OAuth path is `createOAuthUser`, which
        `handleOAuthUserInfo` calls **only in the branch where there was no
        account**; the link goes through `linkAccount`, which writes with
        `createWithHooks(..., "account", ...)`, i.e. another model.

        If that changed, a link would create one organization too many in the name
        of somebody who never asked for it — silently and with no error at all.
        """
        candidates = sorted(
            (WEB / "node_modules" / "better-auth" / "dist" / "oauth2").glob("link-account.mjs")
        )
        if not candidates:
            pytest.skip("no están las dependencias de apps/web instaladas")
        source = candidates[0].read_text(encoding="utf-8")
        # The link writes an account and never a user.
        link = re.search(
            r"await c\.context\.internalAdapter\.linkAccount\(\{(.+?)\}\);", source, re.S
        )
        assert link, "`linkAccount` has changed shape in link-account.mjs"
        assert "createOAuthUser" not in link.group(1)

        adapter = (
            WEB / "node_modules" / "better-auth" / "dist" / "db" / "internal-adapter.mjs"
        ).read_text(encoding="utf-8")
        link_body = re.search(r"linkAccount: async \(account\) => \{(.+?)\n\t\t\},", adapter, re.S)
        assert link_body, "`linkAccount` has changed shape in internal-adapter.mjs"
        assert '"account"' in link_body.group(1)
        assert '"user"' not in link_body.group(1)


class TestTheProviderContract:
    def test_the_scope_is_not_written_because_it_is_ADDED(self) -> None:
        """Writing `scope` does not select: it adds.

        Measured in the installed provider: the default scope is composed and
        `options.scope` is concatenated to it AFTERWARDS. Writing
        `['email','name']` sends `email name email name`. It is pinned so that
        nobody «fixes» this by adding it.
        """
        candidates = sorted(
            (WEB / "node_modules" / ".pnpm").glob(
                "@better-auth+core@*/node_modules/@better-auth/core/dist/social-providers/apple.mjs"
            )
        )
        if not candidates:
            pytest.skip("no están las dependencias de apps/web instaladas")
        apple = candidates[-1].read_text(encoding="utf-8")
        assert 'options.disableDefaultScope ? [] : ["email", "name"]' in apple
        assert "_scope.push(...options.scope)" in apple

        source = _auth_source()
        block = re.search(r"socialProviders:\s*\{(.+?)\n  \},", source, re.S)
        assert block, "`socialProviders` has changed shape in auth.ts"
        # Neither `scope` nor `scopes` — the second does not even exist in this type.
        assert not re.search(r"\n\s+scopes?:", block.group(1)), (
            "there is a `scope` written in socialProviders: in 1.6.25 it is ADDED to the "
            "default one, so it selects nothing and duplicates what is already asked for."
        )


class TestTheBetaIsStillByEMAIL:
    def test_no_gate_of_the_product_looks_at_the_provider(self) -> None:
        """The invitation (#60), the picker (#185) and the beta go by EMAIL.

        It is what makes arriving through Apple or through Meta behave the same as
        arriving through Google, and it is a property that can be lost with one
        `if`: as soon as one of those decisions looks at `providerId`, the same
        email starts being worth something different depending on where it enters.

        The signal is textual and its blind spot is written down: it reaches the
        files that decide, not a query composed somewhere else.
        """
        deciding = [
            "invites.ts",
            "invitaciones.ts",
            "membership.ts",
            "miembros.ts",
            "organizaciones.ts",
        ]
        culprits = {}
        for name in deciding:
            path = WEB / "src" / "lib" / name
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            if "providerId" in text or "provider_id" in text:
                culprits[name] = "nombra el proveedor"
        assert not culprits, (
            f"{sorted(culprits)} decides something by looking at the provider. The invitation, "
            "the studio picker and the beta go by email on purpose: with account linking "
            "(#228) the same email through Google, Apple or Meta is the same person."
        )


def test_the_trusted_list_may_only_shrink() -> None:
    """That every entry of `TRUSTED_WITH_REASON` still protects something.

    Without this, the list above ages full of names nobody uses any more and stops
    saying anything — the failure of the exception lists nobody cleans out.
    """
    block = _linking_block(_auth_source())
    found = re.search(r"trustedProviders:\s*\[([^\]]*)\]", block)
    assert found
    declared = {p.strip().strip("'\"") for p in found.group(1).split(",") if p.strip()}
    stale = set(TRUSTED_WITH_REASON) - declared
    assert not stale, (
        f"{sorted(stale)} has a written reason and is no longer in trustedProviders: "
        "drop its entry, or the list stops describing the product. "
        f"(reasons: {json.dumps(TRUSTED_WITH_REASON, ensure_ascii=False)})"
    )


# ── Google One Tap ───────────────────────────────────────────────────────────
#
# The server half is the official plugin of the installed package. Like the rest
# of this file, the properties are read from that package: they are what keeps
# One Tap from being a second, weaker way in. Each one skips (never passes
# vacuously) when the dependencies are not installed.


def _one_tap_mjs() -> str:
    path = WEB / "node_modules" / "better-auth" / "dist" / "plugins" / "one-tap" / "index.mjs"
    if not path.is_file():
        pytest.skip("no están las dependencias de apps/web instaladas")
    return strip_comments(path.read_text(encoding="utf-8"))


def _google_mjs() -> str:
    candidates = sorted(
        (WEB / "node_modules" / ".pnpm").glob(
            "@better-auth+core@*/node_modules/@better-auth/core/dist/social-providers/google.mjs"
        )
    )
    if not candidates:
        pytest.skip("no están las dependencias de apps/web instaladas")
    return candidates[-1].read_text(encoding="utf-8")


class TestGoogleOneTap:
    def test_one_tap_goes_through_handleOAuthUserInfo(self) -> None:
        """The plugin writes nothing on its own.

        If it wrote a `user` row by itself it would skip `user.create.before`
        (the closed beta) and `.after` (the personal studio). Through
        `handleOAuthUserInfo` it takes the same path as the OAuth callback.
        """
        plugin = _one_tap_mjs()
        assert "handleOAuthUserInfo(" in plugin
        for forbidden in (
            "createOAuthUser",
            "linkAccount",
            "createUser(",
            "createWithHooks",
            "internalAdapter.",
        ):
            assert forbidden not in plugin, (
                f"the One Tap plugin now calls `{forbidden}` itself: it can write a user "
                "without the beta gate and the personal studio. Read it again."
            )

    def test_one_tap_does_not_override_trust(self) -> None:
        """Same trust verdict, same `account` row as the button.

        The plugin passes no trust overrides, so `google` is judged by name against
        `trustedProviders` like the button. It writes `providerId: "google"` and
        `accountId: sub`, and the button's account key is the provider's
        `accountSubject`, `profile.sub` (1.7; it was `id: user.sub` in 1.6): the
        SAME row, so whoever signed in with the button and now taps lands on the
        linked account instead of a second user and a second studio.
        """
        plugin = _one_tap_mjs()
        for forbidden in ("isTrustedProvider", "trustProviderByName"):
            assert forbidden not in plugin
        # 1.7 passes the provider's `overrideUserInfoOnSignIn`, exactly what the
        # button's callback passes, so it is parity and not an override of its own.
        # Our Google config never sets it: neither path rewrites the user's name.
        assert "overrideUserInfo: googleProvider?.overrideUserInfoOnSignIn" in plugin
        assert "overrideUserInfo: provider.options?.overrideUserInfoOnSignIn" in _callback_mjs()
        assert "overrideUserInfoOnSignIn" not in strip_comments(_providers_source())
        assert "overrideUserInfoOnSignIn" not in strip_comments(_auth_source())
        assert not re.search(r"disableSignUp:\s*true", plugin)
        assert 'providerId: "google"' in plugin
        assert "accountId: sub" in plugin
        assert "id: sub" in plugin
        assert "accountSubject: ({ profile }) => profile.sub" in _google_mjs()
        assert "google" in TRUSTED_WITH_REASON

    def test_one_tap_audience_is_the_social_provider_client_id(self) -> None:
        """ONE source for the audience, and signup is not the plugin's to refuse."""
        calls = re.findall(r"\boneTap\(([^)]*)\)", strip_comments(_auth_source()))
        assert calls == [""], (
            f"auth.ts registers oneTap({calls}): it takes no options. A `clientId` would be a "
            "second source for the audience and `disableSignup` would move the beta gate "
            "out of `databaseHooks.user.create.before`."
        )
        assert "options?.clientId || googleProvider?.clientId" in _one_tap_mjs()
        # Registered only with credentials, like the button.
        assert re.search(r"isConfigured\('google'\)\s*\?\s*\[oneTap\(\)\]", _auth_source())

    def test_one_tap_token_checks_are_what_we_measured(self) -> None:
        """What the plugin verifies, and what it does NOT (parity with the button).

        `email_verified` is not required and no `nonce` is checked server side. Both
        are the same exposure as the button's callback, so they are accepted, and
        pinned: the day a newer version adds either, the verdict is reopened on
        purpose (the same idea as `test_the_meta_provider_never_says_verified`).
        """
        google = _google_mjs()
        assert 'issuer: ["https://accounts.google.com", "accounts.google.com"]' in google
        assert "audience" in google
        assert 'GOOGLE_ID_TOKEN_MAX_AGE = "1h"' in google
        assert "https://www.googleapis.com/oauth2/v3/certs" in google
        plugin = _one_tap_mjs()
        assert "nonce" not in plugin, "One Tap now checks a nonce: reopen the verdict"
        assert "email_verified === true" not in plugin
        # It forwards the claim as it comes; it does not refuse on it.
        assert not re.search(r"if \(!?email_verified", plugin)
