# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every sign-up CTA reaches its address through `pathIn`.

Finding F1 of the 49c driven review: five hardcoded `href`s meant every main
call to action on an English page walked the reader back to Spanish — and in
production, where `PRIVATE_PREVIEW` is true, straight to the SPANISH consent
form while the English one with the owner's signed sentence sat one prefix
away. The addresses were already in `TRANSLATED_PATHS`; only the wrapping was
missing, and one file (`ParaQuien.astro`) proved the failure mode by wrapping
one href and leaving its neighbour raw on the same line pair.

So the rule is per-file and textual: in the files that RENDER a sign-up CTA,
`SIGNUP_CTA.href` / `CTA_UNETE.href` and the literal `'/lista-de-espera'` may
only appear wrapped in `pathIn(`. `lib/alta.ts` keeps the raw addresses — it
is the vocabulary, deliberately canonical and localized at render — and
`banner.tsx` keeps its Spanish default because every mount now passes a
localized `url` (checked here too).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

#: The files that render a sign-up CTA. A new renderer of SIGNUP_CTA/CTA_UNETE
#: must join this list — the second test makes sure the list cannot rot.
RENDERERS = [
    "apps/web/src/components/marketing/HomePage.astro",
    "apps/web/src/components/marketing/ProductPage.astro",
    "apps/web/src/components/marketing/PricingPage.astro",
    "apps/web/src/components/sections/producto/ParaQuien.astro",
    "apps/web/src/components/sections/home/CtaFinal.astro",
    # The mobile app's section (wave 69m). It imports nothing from `alta.ts` —
    # its waiting-list link is the last step for somebody who has no studio yet,
    # not the sign-up CTA — but it writes the address, and this list is what
    # keeps that address localised.
    "apps/web/src/components/sections/home/MobileApp.astro",
    "apps/web/src/lib/planes.ts",
    "apps/web/src/layouts/Marketing.astro",
]

RAW = re.compile(r"SIGNUP_CTA\.href|CTA_UNETE\.href|[\x27\"]/lista-de-espera[\x27\"]")


def offending_lines(source: str) -> list[str]:
    out = []
    for line in source.splitlines():
        for m in RAW.finditer(line):
            before = line[: m.start()]
            if "pathIn(" not in before:
                out.append(line.strip())
    return out


def test_every_cta_renderer_wraps_the_address_in_pathIn():
    culprits = {}
    for rel in RENDERERS:
        bad = offending_lines((ROOT / rel).read_text(encoding="utf-8"))
        if bad:
            culprits[rel] = bad
    assert not culprits, f"a CTA leaves the reader's language: {culprits}"


def test_no_new_renderer_escapes_the_list():
    """Whoever imports the CTA constants is a renderer and must be listed."""
    web = ROOT / "apps/web/src"
    consumers = set()
    for f in list(web.rglob("*.astro")) + list(web.rglob("*.ts")) + list(web.rglob("*.tsx")):
        rel = str(f.relative_to(ROOT))
        if rel == "apps/web/src/lib/alta.ts":
            continue  # the vocabulary itself
        text = f.read_text(encoding="utf-8")
        if "from '@/lib/alta'" in text and ("SIGNUP_CTA" in text or "CTA_UNETE" in text):
            consumers.add(rel)
    known = set(RENDERERS) | {
        # /u/<handle> has no English twin, so its locale can only be Spanish —
        # pathIn there would be the identity. Measured in wave 47d.
        "apps/web/src/pages/u/[handle].astro",
        # Comunidad receives an already-localized `ctaHref` prop and imports
        # nothing from alta since F1; listed here only if the import returns.
    }
    strays = consumers - known
    assert not strays, f"new CTA renderer(s) not under the guard: {sorted(strays)}"


def test_the_banner_mount_passes_a_localized_url():
    source = (ROOT / "apps/web/src/layouts/Marketing.astro").read_text(encoding="utf-8")
    mount = next(line for line in source.splitlines() if "<Banner" in line)
    assert "url={pathIn(" in mount, (
        "the Banner mount must pass a localized url — its default is the "
        "Spanish address on purpose (the eleven Spanish mounts predate F1)"
    )


def test_the_probe_still_bites():
    """A raw href in a renderer has to be seen — the vacuity check."""
    assert offending_lines("const x = { href: SIGNUP_CTA.href };") != []
    assert offending_lines("const x = { href: pathIn(locale, SIGNUP_CTA.href) };") == []
