# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando» on the home page (#341): the promises the section makes.

The live view is in every plan, in TRIALS, and opened account by account from
the panel. The section tells it the way «Antes de despegar» (#307) does, and
these are the properties that break without anything going red:

1. **Nothing 3D, no island.** The live view is 2D on every size by decision, and
   the home page loads nothing heavy on a phone (owner's rule, 2026-09-23).
2. **Every tab has its light AND dark capture, at both widths.**
3. **It says it is in trials and how to ask — and collects nothing itself.** The
   doors are the ones that exist: the site's signup door (the waiting list in
   the closed beta), Support and the contact address. No `<form>` of its own.
4. **The numbers are not written here.** The premium voice's minutes and the
   assistant's queries are the cells of `planes.ts` (mirror of `entitlements.py`).
5. **Traffic never travels without «not all traffic broadcasts its position»**,
   in both languages.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SECTION = ROOT / "apps/web/src/components/sections/home/Rodando.astro"
HOME = ROOT / "apps/web/src/components/marketing/HomePage.astro"
CATALOGUES = {
    "es": ROOT / "apps/web/src/lib/i18n/es.ts",
    "en": ROOT / "apps/web/src/lib/i18n/en.ts",
}
NOT_ALL_TRAFFIC = {
    "es": "No todo el tráfico emite su posición",
    "en": "Not all traffic broadcasts its position",
}
SCREENS = {"mando", "trafico", "parte", "preguntar", "voz", "sinred", "telefono"}

_HEAVY = re.compile(
    r"""from\s+['"][^'"]*(?:three|maplibre|scene3d|\.glb)[^'"]*['"]|import\(\s*['"][^'"]*(?:three|maplibre|scene3d)""",
    re.I,
)


def _source() -> str:
    return SECTION.read_text(encoding="utf-8")


def _block(locale: str) -> str:
    """The `rodando` block of a catalogue, from its key to the next home key."""
    text = CATALOGUES[locale].read_text(encoding="utf-8")
    start = text.index("    rodando: {")
    end = text.index("\n    },\n", start)
    return text[start:end]


def test_the_section_loads_nothing_3d_and_mounts_no_island() -> None:
    source = _source()
    assert not _HEAVY.search(source)
    assert "client:" not in source
    assert "<FeatureTabs" in source, "the tabs are FeatureTabs.astro, not a second copy"


def test_every_capture_has_its_two_themes_and_two_widths() -> None:
    imported = set(re.findall(r"rodando-(\w+)-(light|dark)-(800|1600)\.webp\?url", _source()))
    assert {name for name, _, _ in imported} == SCREENS
    for name in SCREENS:
        for theme in ("light", "dark"):
            for width in ("800", "1600"):
                assert (name, theme, width) in imported, (name, theme, width)


def test_it_says_it_is_in_trials_and_collects_nothing_itself() -> None:
    source = _source()
    assert "copy.badge" in source, "the «in trials · by invitation» badge is painted"
    assert "<form" not in source, "asking for access goes through the doors that exist"
    for door in ("ctaAlta.href", "supportHref", "mailto:"):
        assert door in source, door
    home = HOME.read_text(encoding="utf-8")
    assert "<Rodando" in home and "copy={t.rodando}" in home
    assert 'supportHref="/studio/soporte"' in home
    assert "contactEmail={CONTACT_EMAIL}" in home


def test_the_badge_says_trials_and_invitation_in_both_languages() -> None:
    assert "badge: 'En pruebas · por invitación'" in _block("es")
    assert "badge: 'In trials · by invitation'" in _block("en")


def test_the_numbers_come_from_the_plan_table() -> None:
    source = _source()
    assert "capOf(" in source and "'premium_voice'" in source and "'agent'" in source
    # The ladder 0 / 15 / 60 / 240 and the assistant's queries live in planes.ts.
    for literal in ("'15", "'60", "'240", "'50", "'100", "'1000"):
        assert literal not in source, f"a plan number written by hand: {literal}"
    assert not re.search(r"'(FREE|BASIC|PRO|EXPERT)'", source), "a plan written by hand"


def test_traffic_never_travels_without_its_caveat() -> None:
    for locale, caveat in NOT_ALL_TRAFFIC.items():
        block = _block(locale)
        traffic = block[block.index("        traffic: {") : block.index("        voice: {")]
        assert caveat in traffic, (locale, "the traffic tab must carry the caveat")
