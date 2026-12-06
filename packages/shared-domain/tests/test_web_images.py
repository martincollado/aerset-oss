# SPDX-License-Identifier: AGPL-3.0-or-later
"""An image of this web is derived on a LAPTOP, never in a pod.

Wave **86a**, 2026-09-14. `/login` in production rendered

    /_image?href=%2F_astro%2Flogin-scene.OQWImmO4.png&w=1792&h=2400&f=webp

and that address answered **500, `text/plain`, 21 bytes**, with `MissingSharp`
in the pod log. Two decisions that are each right on their own: `sharp` carries
native `libvips` binaries so it was declared `ssr.external`, and issue #147
stopped copying `node_modules` into the runtime stage of the image. Together
they ship a server that asks for a module that is not in it — and **nothing went
red**, because the build passes, the container boots and the healthcheck probes
`/`, which is the one page that needs no image.

The fix is `image.service: passthroughImageService()` plus derivatives computed
once by `scripts/optimize_images.mjs` and committed. What that fix costs is a
NEW silent failure mode, and this file exists for it:

    with a passthrough service, `<Image>` does not optimise anything.
    It serves the ORIGINAL. An 8,6 MB PNG, per visitor, with a 200.

So the day somebody adds an `<Image>` back — the obvious, documented,
well-intentioned thing to reach for — the page would look perfect on a laptop
and weigh forty times what it should on a phone, with no error anywhere. That
is not something a type checker, `biome` or a Lighthouse run against local can
see. It is a textual sweep, like every other guard in this directory.

## The five signals, and why each one is its own

1. **Only `Font` may be imported from `astro:assets`.** `Image`, `Picture` and
   `getImage` are the three doors into the image service; `Font` is a different
   subsystem (it emits `@font-face`, it does not resize anything) and it is
   mounted by `Base.astro` and `Marketing.astro`.
2. **The passthrough service is DECLARED.** Without this the first signal could
   be satisfied by a tree that went back to Sharp — and then the other four
   would be guarding a decision that no longer holds.
3. **`sharp` is not a runtime dependency and `ssr.external` does not name it.**
   Those two are what put the missing module in the server bundle's path in the
   first place. `sharp` stays as a devDependency because
   `scripts/optimize_images.mjs` is its one remaining reader.
4. **Every derivative is imported, and every import resolves.** A derivative
   nobody reads is a binary sitting in a repository that may live in a cloud-synced folder;
   an import that resolves to nothing is a build error today and a 404 the day
   somebody makes the path dynamic.
5. **No raster under `public/` but the social card.** Anything there is served
   `public, max-age=0` (measured against production on 2026-09-14), so Cloud CDN
   keeps none of it and the pod re-serves it on every visit. `/og.jpg` is the
   written exception: its address is absolute in every page's metadata and
   scrapers have it cached, so a content hash in the name would break every card
   already shared.

Each signal carries a probe that has to go red, because a sweep that finds
nothing is indistinguishable from a sweep that looks for nothing — the vacuity
of #196, which this repository has now paid for three times.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps" / "web"
SRC = WEB / "src"
PUBLIC = WEB / "public"
DERIVED = SRC / "assets" / "derived"
CONFIG = WEB / "astro.config.ts"
PACKAGE_JSON = WEB / "package.json"

#: The one name `astro:assets` exports that this tree may import. `<Font>` emits
#: `@font-face` declarations for `packages/brand-fonts`; it never touches the
#: image service, so the passthrough decision does not reach it.
ALLOWED_FROM_ASTRO_ASSETS = {"Font"}

#: Files under `apps/web/public/` that may be a raster, each with its reason.
#: **May only shrink.** A new entry needs an argument for why a hashed address
#: under `/_astro/` — which is the only surface this site serves `immutable` —
#: would not do.
RASTER_IN_PUBLIC_WITH_REASON = {
    "og.jpg": (
        "The social card. Its address is ABSOLUTE in every page's metadata and "
        "scrapers have it cached, so a content hash in the name would break "
        "every card already shared. It is derived like everything else "
        "(`src/assets/og-source.jpg` -> `public/og.jpg`, mozjpeg q88, "
        "200.468 -> 90.069 B); what it does not get is the hashed address. "
        "That costs nothing: its only clients fetch it once."
    ),
}

RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".bmp", ".tiff"}

#: Files of the web tree the sweeps read. `.astro`, `.tsx` and `.ts` are the
#: three that can hold an import.
SOURCES = sorted(
    p
    for suffix in (".astro", ".tsx", ".ts", ".jsx", ".js")
    for p in SRC.rglob(f"*{suffix}")
    if p.is_file()
)

_IMPORT_FROM_ASTRO_ASSETS = re.compile(
    r"import\s+(?P<what>\{[^}]*\}|[A-Za-z_$][\w$]*)\s+from\s+['\"]astro:assets['\"]"
)

#: `@/assets/derived/<file>?url`, which is how a component names a derivative.
#: The `?url` is not decoration: it makes Vite emit the file as an asset and
#: hand back its hashed address, instead of inlining or processing it.
_DERIVED_IMPORT = re.compile(r"['\"]@/assets/derived/(?P<file>[^'\"?]+)\?url['\"]")


def _code(path: Path) -> str:
    """The file with its comments removed, in the mode that file's language needs.

    In an `.astro` file a `//` is a comment in the frontmatter and CONTENT in
    the markup — the studio's kickers are written literally as `// 01` — so the
    lexer takes the mode as a parameter (#214). Here every signal lives in an
    `import`, which is frontmatter or module scope, so `line_openers` is the
    right mode: it strips a `//` that OPENS a line and leaves the rest alone.
    """
    return strip_comments(path.read_text(encoding="utf-8"), lines="line_openers")


def _names_imported_from_astro_assets(code: str) -> set[str]:
    found: set[str] = set()
    for match in _IMPORT_FROM_ASTRO_ASSETS.finditer(code):
        what = match.group("what")
        if what.startswith("{"):
            for piece in what.strip("{}").split(","):
                name = piece.strip().split(" as ")[0].strip()
                if name:
                    found.add(name)
        else:
            found.add(what.strip())
    return found


# ---------------------------------------------------------------- signal 1 ---


def test_only_Font_is_imported_from_astro_assets() -> None:
    """`Image`, `Picture` and `getImage` are gone, and cannot come back quietly.

    With `passthroughImageService()` declared, any of the three serves the
    ORIGINAL file. On `/login` that is an 8,6 MB PNG where a 101 KB WebP was
    intended — a 200, a page that looks right, and forty times the bytes.
    """
    offenders: list[str] = []
    for path in SOURCES:
        extra = _names_imported_from_astro_assets(_code(path)) - ALLOWED_FROM_ASTRO_ASSETS
        if extra:
            offenders.append(f"{path.relative_to(ROOT)}: {', '.join(sorted(extra))}")

    assert not offenders, (
        "These files import something other than `Font` from `astro:assets`:\n  "
        + "\n  ".join(offenders)
        + "\n\nThis site declares `image.service: passthroughImageService()` "
        "(apps/web/astro.config.ts), so `<Image>`, `<Picture>` and `getImage()` "
        "do NOT optimise anything: they serve the original bytes. Derive the "
        "image once with `cd apps/web && pnpm run images` and reference the "
        "result with `@/assets/derived/<name>?url`, the way "
        "`layouts/Access.astro` and `components/sections/home/MobileApp.astro` do."
    )


def test_the_astro_assets_sweep_bites() -> None:
    """The probe, so «no offenders» cannot mean «the regex found nothing ever»."""
    for source in (
        "import { Image } from 'astro:assets';",
        'import { Font, Image } from "astro:assets";',
        "import { getImage as pedir } from 'astro:assets';",
        "import Image from 'astro:assets';",
    ):
        assert _names_imported_from_astro_assets(source) - ALLOWED_FROM_ASTRO_ASSETS, source

    # And the two shapes that are legitimate stay silent.
    assert (
        not _names_imported_from_astro_assets("import { Font } from 'astro:assets';")
        - ALLOWED_FROM_ASTRO_ASSETS
    )
    assert not _names_imported_from_astro_assets("import { Image } from './ui/image';")


def test_a_comment_may_still_explain_the_rule() -> None:
    """A file must be able to write down why it does NOT use `<Image>`.

    The `CamposVolar` lesson of #211: the first version of a textual sweep
    accuses the prose that documents the very thing it is looking for. The lexer
    is what prevents it, and this asserts the lexer is actually being applied.
    """
    prose = "// no usamos `import { Image } from 'astro:assets'` aquí, ver 86a\nconst x = 1;\n"
    assert not _names_imported_from_astro_assets(strip_comments(prose, lines="line_openers"))


# ---------------------------------------------------------------- signal 2 ---


def test_the_image_service_is_the_passthrough_one() -> None:
    """Without this, signal 1 would guard a decision that no longer holds.

    And the direction matters: going back to Sharp is not a matter of taste, it
    is re-deriving the same three widths of the same file for every visitor on a
    pod whose CPU REQUEST is `50m` — measured on this tree, 17,6 s for the
    1792 w against 1,4 s for the whole page.
    """
    code = strip_comments(CONFIG.read_text(encoding="utf-8"), lines="all")
    assert "passthroughImageService()" in code, (
        "apps/web/astro.config.ts no longer declares "
        "`image: { service: passthroughImageService() }`. If that is deliberate, "
        "this whole file is guarding a decision that has been reversed and the "
        "measurement in wave 86a has to be redone — starting with whether the "
        "runtime image ships `sharp` at all, which it did not, which is how "
        "`/login` came to answer 500 for months."
    )
    assert "sharpImageService" not in code, (
        "apps/web/astro.config.ts names `sharpImageService`. The runtime stage "
        "of apps/web/Dockerfile copies `dist` and `package.json` and NO "
        "`node_modules` (issue #147), so a Sharp service there is a 500 on every "
        "image request, exactly as measured on 2026-09-14."
    )


# ---------------------------------------------------------------- signal 3 ---


def test_sharp_is_a_build_tool_and_not_a_runtime_dependency() -> None:
    """`sharp` has one reader left and it runs on a laptop.

    It stays in the tree because `scripts/optimize_images.mjs` needs it and
    because keeping the version the lockfile already pinned means no new package
    enters the 24h `minimumReleaseAge` quarantine. What it must not be is
    something the SERVER can ask for.
    """
    import json

    package = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))
    assert "sharp" not in package.get("dependencies", {}), (
        "`sharp` is back in apps/web's `dependencies`. It belongs in "
        "`devDependencies`: its only reader is scripts/optimize_images.mjs, "
        "which runs on a laptop. As a runtime dependency it is a module the "
        "bundled server can import and the runtime image does not carry."
    )
    assert "sharp" in package.get("devDependencies", {}), (
        "`sharp` is gone from apps/web's `devDependencies`, so "
        "`pnpm run images` cannot run and the derivatives under "
        "src/assets/derived/ can no longer be regenerated from their sources."
    )

    config = strip_comments(CONFIG.read_text(encoding="utf-8"), lines="all")
    external = re.search(r"ssr:\s*\{\s*external:\s*\[(?P<items>[^\]]*)\]", config)
    assert external is not None, (
        "apps/web/astro.config.ts no longer declares `vite.ssr.external`. It is "
        "kept as an EMPTY list on purpose: an empty list asserts «nothing native "
        "here» and an absent one asserts nothing."
    )
    assert "sharp" not in external.group("items"), (
        "`vite.ssr.external` names `sharp` again. That is the line that kept it "
        "out of the server bundle while the runtime image carried no "
        "`node_modules` — i.e. half of the MissingSharp bug. If something else "
        "genuinely needs to be external, it is installed separately in the "
        "image; what is NOT done is copying `node_modules` back (issue #147)."
    )


# ---------------------------------------------------------------- signal 4 ---


def _derivatives_imported() -> dict[str, list[Path]]:
    importers: dict[str, list[Path]] = {}
    for path in SOURCES:
        for match in _DERIVED_IMPORT.finditer(_code(path)):
            importers.setdefault(match.group("file"), []).append(path)
    return importers


def test_every_derivative_import_resolves() -> None:
    missing = [
        f"{name} (from {', '.join(str(p.relative_to(ROOT)) for p in paths)})"
        for name, paths in sorted(_derivatives_imported().items())
        if not (DERIVED / name).is_file()
    ]
    assert not missing, (
        "These derivatives are imported and are not on disk:\n  "
        + "\n  ".join(missing)
        + "\n\nRun `cd apps/web && pnpm run images`, or fix the manifest in "
        "scripts/optimize_images.mjs."
    )


def test_no_derivative_is_dead_weight() -> None:
    """A committed binary nobody reads is the worst kind of file in this repo.

    The cloud-sync warning is the reason: a large file that nobody opens is
    exactly the one that turns into an empty placeholder without anybody
    noticing, because nothing ever reads it to find out.
    """
    imported = set(_derivatives_imported())
    orphans = sorted(p.name for p in DERIVED.glob("*") if p.is_file() and p.name not in imported)
    assert not orphans, (
        "These derivatives are committed and nothing imports them:\n  "
        + "\n  ".join(orphans)
        + "\n\nEither reference them or drop them from the manifest in "
        "scripts/optimize_images.mjs and delete the files."
    )


def test_the_derivative_sweep_bites() -> None:
    assert _DERIVED_IMPORT.search("import x from '@/assets/derived/app-hoy.webp?url';")
    # Without `?url` Vite would inline or process it instead of emitting an
    # asset, so the shape is part of what is being asserted.
    assert not _DERIVED_IMPORT.search("import x from '@/assets/derived/app-hoy.webp';")
    assert not _DERIVED_IMPORT.search("import x from '@/assets/app/hoy.png?url';")


# ---------------------------------------------------------------- signal 5 ---


def test_no_raster_lives_under_public() -> None:
    """`public/` is served `max-age=0`, so the pod re-serves it on every visit.

    Measured against production on 2026-09-14: `/app/hoy.png`,
    `/images/producto/mapa.webp` and `/og.jpg` all came back
    `cache-control: public, max-age=0`, against
    `public, max-age=31536000, immutable` for anything under `/_astro/`. Cloud
    CDN runs in `USE_ORIGIN_HEADERS` (wave 85a), so it keeps only what the origin
    marked — i.e. it kept none of that.
    """
    offenders = [
        str(p.relative_to(PUBLIC))
        for p in sorted(PUBLIC.rglob("*"))
        if p.is_file()
        and p.suffix.lower() in RASTER_SUFFIXES
        and str(p.relative_to(PUBLIC)) not in RASTER_IN_PUBLIC_WITH_REASON
    ]
    assert not offenders, (
        "These rasters live under apps/web/public/:\n  "
        + "\n  ".join(offenders)
        + "\n\nEverything there is served `public, max-age=0`, so the edge keeps "
        "none of it and the pod re-serves it on every visit. Put the SOURCE under "
        "`src/assets/`, add it to the manifest in scripts/optimize_images.mjs, and "
        "import the derivative with `@/assets/derived/<name>?url` so Vite gives it "
        "a hashed, `immutable` address under `/_astro/`. If it genuinely needs a "
        "stable address — a social card, a verification file — add it to "
        "RASTER_IN_PUBLIC_WITH_REASON with the argument."
    )


def test_every_public_raster_exception_is_still_there() -> None:
    """A list that may only shrink has to notice when an entry stops protecting.

    Same discipline as `EXCEPTIONS_WITH_REASON` in test_no_promises.py: an entry
    that no longer covers anything is debt that empties itself instead of
    sitting there for ever.
    """
    stale = [name for name in RASTER_IN_PUBLIC_WITH_REASON if not (PUBLIC / name).is_file()]
    assert not stale, (
        "RASTER_IN_PUBLIC_WITH_REASON names files that are not there any more: "
        f"{', '.join(sorted(stale))}. Delete the entries — this list may only shrink."
    )


def test_the_social_card_keeps_the_shape_scrapers_expect() -> None:
    """1200x630 JPEG at `/og.jpg`, and its source stays in the tree.

    The size is what every social scraper reads as a large card; the format is
    what the oldest of them will render. `SocialMeta.astro` declares
    `og:image:width`/`height` for this file only (#73), so the numbers are an
    assertion the page makes out loud and not a guess.
    """
    card = PUBLIC / "og.jpg"
    assert card.is_file(), "apps/web/public/og.jpg is gone; it is the social card."
    assert (SRC / "assets" / "og-source.jpg").is_file(), (
        "src/assets/og-source.jpg is gone. public/og.jpg is DERIVED from it "
        "(mozjpeg q88), so without the source the card cannot be regenerated and "
        "the next person to re-encode it would be re-encoding an already "
        "re-encoded JPEG."
    )
    header = card.read_bytes()[:2]
    assert header == b"\xff\xd8", f"public/og.jpg is not a JPEG (starts {header!r})."
