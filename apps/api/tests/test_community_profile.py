# SPDX-License-Identifier: AGPL-3.0-or-later
"""How you sign in the community: the rules that stop you passing for somebody else.

These are pure domain functions, so they need no database. They live here rather
than mixed in with the classification because what they pin is not formatting
but a security property: **a signature is an assertion about who you are**, and
in a product that says what paperwork a flight needs, who says it changes how
much they are believed.

The two families that matter:

  - the characters that are NOT visible (`test_strips_invisible_characters`),
    because a bidi override lets you write a name that READS as another one and
    compares as a different one — the unique index does not catch it and neither
    does the eye;
  - the reserved addresses (`test_rejects_reserved_handles`), because `/u/aesa`
    signing spots is somebody giving regulatory instructions with the
    credibility of the aviation authority.
"""

import pytest

from aerset_domain.spots import (
    MAX_BIO,
    MAX_DISPLAY_NAME,
    InvalidProfile,
    clean_bio,
    clean_display_name,
    clean_handle,
)


class TestDisplayName:
    def test_collapses_whitespace(self):
        assert clean_display_name("  Martín   el   del   dron ") == "Martín el del dron"

    def test_empty_means_no_signature(self):
        """Emptying the field returns the signature to the account name, which is
        the state everybody is in today. If this returned an empty string
        instead of None, removing the signature would be impossible."""
        assert clean_display_name("") is None
        assert clean_display_name("   ") is None
        assert clean_display_name(None) is None

    def test_strips_invisible_characters(self):
        """Zero-width space and bidi override: they are invisible, and they serve
        to make one signature look like somebody else's."""
        assert clean_display_name("Mart​in‮") == "Martin"

    def test_invisible_only_is_not_a_name(self):
        """A name made only of invisibles comes down to nothing, and nothing is
        «no signature» — not a blank name that would show up empty on the page."""
        assert clean_display_name("​​​") is None

    def test_normalises_to_nfc_before_measuring(self):
        """`n` + a combining tilde and `ñ` look the same and take up different
        room. Composing before measuring makes the limit mean what it shows."""
        descompuesto = "ñ" * 20  # 40 code points, 20 perceived characters
        assert clean_display_name(descompuesto) == "ñ" * 20

    def test_rejects_links(self):
        for attempt in ("compra-drones.es", "www.algo.com", "https://x.io", "mira algo.shop ya"):
            with pytest.raises(InvalidProfile, match="enlaces"):
                clean_display_name(attempt)

    def test_accepts_a_dot_that_is_not_a_domain(self):
        """The rule cannot be so wide that it swallows a real name."""
        assert clean_display_name("J. Martín") == "J. Martín"

    def test_rejects_too_short_and_too_long(self):
        with pytest.raises(InvalidProfile):
            clean_display_name("a")
        with pytest.raises(InvalidProfile):
            clean_display_name("a" * (MAX_DISPLAY_NAME + 1))


class TestBio:
    def test_collapses_newlines(self):
        assert clean_bio("Vuelo\n\npor el norte") == "Vuelo por el norte"

    def test_rejects_links(self):
        with pytest.raises(InvalidProfile, match="enlaces"):
            clean_bio("Mis vídeos en youtube.com")

    def test_rejects_too_long(self):
        with pytest.raises(InvalidProfile):
            clean_bio("a" * (MAX_BIO + 1))


class TestHandle:
    def test_lowercases(self):
        """The URL does not distinguish case and the unique index runs over
        `lower()`. Normalising here stops `/u/Martin` and `/u/martin` from
        looking like two places."""
        assert clean_handle("MARTIN") == "martin"

    def test_accepts_inner_hyphens(self):
        assert clean_handle("lucia-ortega") == "lucia-ortega"

    def test_rejects_edge_and_double_hyphens(self):
        for attempt in ("-lucia", "lucia-", "lucia--ortega"):
            with pytest.raises(InvalidProfile):
                clean_handle(attempt)

    def test_rejects_accents_and_spaces(self):
        """They go in a path: whatever does not survive a URL does not get in."""
        for attempt in ("lucía", "lucia ortega", "lucia_ortega", "lucia.ortega"):
            with pytest.raises(InvalidProfile):
                clean_handle(attempt)

    def test_rejects_reserved_handles(self):
        """See the module header: this is not trademark protection, it is that
        `/u/aesa` signing spots reads as the aviation authority."""
        for attempt in ("aesa", "enaire", "aerset", "soporte", "AESA"):
            with pytest.raises(InvalidProfile, match="reservada"):
                clean_handle(attempt)

    def test_rejects_impersonation_composites(self):
        """The bare name is not how anybody gets impersonated.

        `aerset` was already taken, but `aerset-soporte` was free — and that
        is the one somebody who wants to be believed would sign with. Same with
        the authority (`aesa-oficial`) and with the titles (`moderador-drones`).
        """
        for attempt in (
            "aerset-soporte",
            "soporte-aerset",
            "low-level-studio",
            "aesa-oficial",
            "drones-aesa",
            "moderador-drones",
            "perfil-verificado",
        ):
            with pytest.raises(InvalidProfile):
                clean_handle(attempt)

    def test_accepts_names_that_merely_contain_the_letters(self):
        """The rule looks at words, not substrings: if it looked at substrings it
        would take down real names that merely share letters."""
        for attempt in ("travesaesa", "ana-perez", "drones-del-norte", "skypixel"):
            assert clean_handle(attempt) == attempt

    def test_empty_means_no_public_address(self):
        assert clean_handle("") is None
        assert clean_handle(None) is None

    def test_rejects_too_short_and_too_long(self):
        with pytest.raises(InvalidProfile):
            clean_handle("ab")
        with pytest.raises(InvalidProfile):
            clean_handle("a" * 31)


class TestTheRefusalSpeaksTheReadersLanguage:
    """Issue **#226**. The twelve sentences of the `profile` family are pinned
    against a hand-transcribed Spanish baseline in
    `packages/shared-domain/tests/test_refusal_catalogue.py`; what is asserted
    here is that the three cleaners actually CARRY the locale down — including
    into `_rechazar_si_suplanta`, which is a second function and the one a
    refactor would forget.

    The gate that held this family back until 2026-08-24 was «no English screen
    can reach these sentences». It was measured wrong: the entry named the two
    pages where a profile is DISPLAYED, and these twelve are raised by
    `PATCH /v1/spots/me/profile`, whose only caller is `/studio/spots`, English
    since phase 3 of the studio.
    """

    @pytest.mark.parametrize(
        ("call", "spanish", "english"),
        [
            (lambda locale: clean_display_name("a", locale=locale), "El nombre", "Your name"),
            (
                lambda locale: clean_display_name("ver www.x.es", locale=locale),
                "enlaces",
                "links",
            ),
            (lambda locale: clean_handle("ab", locale=locale), "La dirección", "The address"),
            (lambda locale: clean_handle("SOPORTE", locale=locale), "reservada", "reserved"),
            (lambda locale: clean_bio("x" * 999, locale=locale), "La descripción", "description"),
        ],
    )
    def test_each_cleaner_hands_the_locale_down(self, call, spanish, english):
        with pytest.raises(InvalidProfile) as es:
            call("es")
        assert spanish in str(es.value)

        with pytest.raises(InvalidProfile) as en:
            call("en")
        assert english in str(en.value)
        assert spanish not in str(en.value)

    @pytest.mark.parametrize(
        ("handle", "english"),
        [
            ("aerset-soporte", "our name"),
            ("aesa-oficial", "official body"),
            ("moderador-norte", "implies a post"),
        ],
    )
    def test_the_impersonation_refusals_travel_through_a_second_function(self, handle, english):
        """`_rechazar_si_suplanta` is where the three composite refusals live, and
        it is called from `clean_handle` rather than raised there — so a locale
        that stopped at the caller would leave exactly these three in Spanish."""
        with pytest.raises(InvalidProfile) as en:
            clean_handle(handle, locale="en")
        assert english in str(en.value)

    def test_a_locale_we_do_not_serve_falls_back_and_does_not_raise(self):
        """Nothing here may blow up over a preference with a perfectly good
        default: the worst case is a refusal in the source language."""
        with pytest.raises(InvalidProfile) as fallen:
            clean_handle("ab", locale="de")
        assert "La dirección" in str(fallen.value)
