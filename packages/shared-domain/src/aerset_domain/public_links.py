# SPDX-License-Identifier: AGPL-3.0-or-later
"""The addresses a PUBLIC mail links back to, in the reader's language.

Issue **#226**, appendix I4.3. A public form's second round is reached from one
place and one place only — the mail we just sent — so the language of that link
is the last piece of the chain the appendix describes: *English route → the API
answers the policy in English → the row freezes the English sentence → the mail
goes out in English → **the second round is read in English***. Until this
module existed the last arrow pointed at the Spanish page: `_links` and `_link`
composed `PUBLIC_SITE_URL + '/lista-de-espera/baja?t=…'` with no locale in it, so
somebody who had just read an English form, consented to an English sentence and
received an English mail landed on a Spanish page to finish.

## Why this is a REGISTRY and not `f"/{locale}{path}"`

Because prefixing a path that has no page is a **404**, and the migration is
phased. Measured on 2026-08-21, when this module was written: of the three
addresses a public mail links to, `/lista-de-espera/baja` and `/contacto/validar`
existed under `/en/` and **`/lista-de-espera/confirmar` did not** — deliberately,
because that page paints the Van Westendorp study of #176, a research instrument
crossed word for word against migration 0073, and translating it changes what is
measured. So the naive prefix would have sent an English reader who was trying to
CONFIRM their sign-up — i.e. the one link the whole double opt-in rests on — to a
page that did not exist. The fallback was the Spanish page: a link that works.

**AMENDED the same day: the owner ruled on that page and it now exists.** It is
served in English with the study left in Spanish and LABELLED (the precedent of
#177, which appendix G had already applied to a `/studio/ajustes` question), so
the instrument still measures what it measured and the page around it no longer
drops a reader out of their language. The registry gains the entry **in the same
step as the page**, which is not tidiness: `test_public_link_paths.py` crosses
this list against `TRANSLATED_PATHS` in TypeScript *and* against the files under
`apps/web/src/pages/en/`, so half the change is red on its own — which is exactly
what stops a prefix being written for a page nobody wrote, and stops a page being
written that no mail can reach.

So today **all four are translated**, and this stops being a list with a live
exception in it. The mechanism is unchanged and is not decoration: it is what a
FIFTH address, or a THIRD language, has to pass through. What it costs to have
no live case is written on `localized_path` below.

**AMENDED 2026-09-09 (issue #262): there are FOUR, not three.** The notice mail
added `/avisos/baja`, and that sentence is amended here rather than left standing
because a claim of completeness that ages is not «still roughly right», it is
wrong — and this one is read by whoever is about to compose the fifth link.

## It is the THIRD copy of that vocabulary, and the test is the price

The first is `apps/web/src/lib/i18n/index.ts::TRANSLATED_PATHS` (what the chrome
and the pages link to), the second is the tree under `apps/web/src/pages/en/`
(what makes an address exist at all), and this is the third. A `.py` cannot
import a `.ts`, so the copy is the price and
`packages/shared-domain/tests/test_public_link_paths.py` crossing them **in both
directions** is what keeps it honest — the same shape as `planes.ts` against
`entitlements.py` and `preguntas.ts` against the `CHECK` of 0084.

**The registry is deliberately NOT the whole of `TRANSLATED_PATHS`.** It holds
the addresses a mail can link to and nothing else: the rest of that list is
navigation, which no Python module composes, and a copy of it here would be a
copy nobody reads going stale where nobody looks.
"""

from __future__ import annotations

from aerset_domain.language import DEFAULT_LOCALE, Locale

#: The confirmation link of the waiting list.
#:
#: It carried an EMPTY set of locales until 2026-08-21 — a written absence rather
#: than a missing entry, so the cross-check could see it — because the page it
#: points at paints the Van Westendorp study of #176 and the study is a research
#: instrument. The owner then ruled that the page IS served in English with the
#: instrument kept in Spanish and labelled, so the absence is gone and this is an
#: ordinary translated address. The shape that made the absence writable is what
#: stays: a path is in this registry whatever its answer is.
WAITLIST_CONFIRM = "/lista-de-espera/confirmar"

#: The one-click unsubscribe of the waiting list. This is the address that also
#: travels in the `List-Unsubscribe` header (measured: it is `unsubscribe_url`
#: that goes there, not the confirmation link), so its locale is read by a mail
#: client as well as by a person.
WAITLIST_UNSUBSCRIBE = "/lista-de-espera/baja"

#: The validation link of the contact form.
CONTACT_VALIDATE = "/contacto/validar"

#: Where the notice mail's unsubscribe link lands (issue **#262**). It is the
#: FOURTH address, and the first one that reaches somebody who DOES have an
#: account — which is why it is the first that does not need a stored token: it
#: carries a signed one (`aerset_domain.notices`) and the page it opens flips a
#: column on that person's own row.
#:
#: It belongs in this registry for the reason the registry exists rather than
#: because it is public: it is composed by a MAIL, in the reader's language, and
#: a prefix invented for a page nobody wrote is a 404 at the end of a message
#: somebody is trying to act on.
NOTICE_UNSUBSCRIBE = "/avisos/baja"

#: Which of those addresses exist in which language, mirroring
#: `TRANSLATED_PATHS`. Keyed by PATH and not by locale, because the question a
#: caller asks is «does this address exist in that language», and because it is
#: what makes «translated nowhere» a value one can write down.
TRANSLATED_PATHS: dict[str, frozenset[Locale]] = {
    WAITLIST_CONFIRM: frozenset({"en"}),
    WAITLIST_UNSUBSCRIBE: frozenset({"en"}),
    CONTACT_VALIDATE: frozenset({"en"}),
    NOTICE_UNSUBSCRIBE: frozenset({"en"}),
}


def localized_path(locale: Locale, path: str) -> str:
    """`/contacto/validar` in the reader's language, or the default one's.

    The default locale carries no prefix — that is the routing decision of #226 —
    so it is returned untouched, and so is a path this registry does not carry in
    that language. **Falling back to the Spanish address is the right failure**:
    it is a page that exists and says the same thing, whereas a prefix invented
    for a page nobody wrote is a 404 at the end of a mail somebody is trying to
    act on.

    **Since 2026-08-21 no live address exercises that second branch** —all four
    exist in both languages— and that is worth saying out loud rather than
    leaving as a silence, because it is the shape a guard rots into: a fallback
    nothing reaches is a fallback nobody notices breaking. So
    `test_public_link_paths.py` exercises it over a registry of its own instead
    of over this one, and the day a fourth address or a third language arrives it
    is the live case again.

    An address that is not in the registry at all raises rather than being
    guessed: this module exists so that «which addresses can carry a prefix» is a
    written list, and a caller composing a fourth link has to add it there and
    cross it against the web.
    """
    if path not in TRANSLATED_PATHS:
        raise KeyError(
            f"{path!r} is not a public mail address. Add it to TRANSLATED_PATHS "
            "with the locales it really exists in, and cross it against "
            "apps/web/src/lib/i18n/index.ts"
        )
    if locale == DEFAULT_LOCALE or locale not in TRANSLATED_PATHS[path]:
        return path
    return f"/{locale}{path}"
