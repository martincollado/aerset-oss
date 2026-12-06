# SPDX-License-Identifier: AGPL-3.0-or-later
"""The release years are written TWICE, so something has to cross them.

The seed carries `RELEASE_YEARS` for environments born after today; migrations
0138 and 0139 carry their own copies because that is the only thing that reaches
a row which already exists (`seed_equipment_models` creates what is missing and
never updates, deliberately, since the catalogue became editable from the panel).

Two copies of the same table drift, and the way this one would drift is silent:
a year corrected in the seed and not in the migration is right on a laptop and
wrong in production, or the other way round, with nothing red anywhere. So they
are read from the files with `ast` —never imported, because a migration must not
import from the domain and this test must not import a migration— and compared
entry by entry.

It also pins the two properties the owner's decision rests on: every year
carries a page, and that page is the MAKER's — its OWN maker's. Since 0139 there
are four makers and five bases, so «the maker's page» is checked per brand
(`MAKER_BASES`): a DJI row citing `autelrobotics.com` is exactly the kind of
mistake a single «starts with dji.com» would have waved through, or refused
for the wrong reason.

And it is where the TYPO guard lives, which is not where it started. 0138 first
aborted on a model it could not find; CI proved that wrong within the hour,
because migrations run BEFORE the seed and on a fresh database twenty-five of
those thirty rows do not exist yet. The names live in the database the seed
builds, so the cross belongs here: red in the suite, before anything is deployed.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "src" / "aerset_api" / "scripts" / "seed.py"
MIGRATIONS = (
    ROOT / "alembic" / "versions" / "0138_thirty_release_years_from_the_maker.py",
    ROOT / "alembic" / "versions" / "0139_twenty_six_more_release_years_from_four_makers.py",
    # 0140 creates ONE row and carries its year in the same shape, so the cross
    # covers it too: a migration that writes a year and is not listed here would
    # look like a year the seed invented.
    ROOT / "alembic" / "versions" / "0140_the_mavic_4_pro_joins_the_catalogue.py",
)

#: The owner's standard, 2026-09-22: only the manufacturer counts. Per BRAND,
#: because since 0139 a source is the maker's own site and there are four of
#: them. Widening this is the conversation: a fifth brand arrives with its base.
MAKER_BASES: dict[str, tuple[str, ...]] = {
    "DJI": (
        "https://www.dji.com/es/media-center/announcements/",
        "https://www.dji.com/media-center/announcements/",
    ),
    "Autel": ("https://www.autelrobotics.com/news/",),
    "Parrot": ("https://www.parrot.com/en/newsroom/",),
    "HoverAir": ("https://hoverair.com/blogs/news/",),
}

#: The owner role, because `equipment_models` is reference data the app role may
#: only read.
#:
#: `ADMIN_DATABASE_URL` and NOT the `TEST_ADMIN_DATABASE_URL` some older files in
#: this suite read, and the difference decides whether this runs in CI at all:
#: `scripts/ci_postgres.sh` exports the first one, and `conftest`'s
#: `requires_database` probes with the first one too. A file reading the second
#: would find nothing on the runner, skip, and look green while checking nothing.
ADMIN_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


def _assigned(tree: ast.Module, name: str) -> ast.expr:
    """The value assigned to `name` at module level, annotated or not."""
    for node in tree.body:
        targets = (
            [node.target]
            if isinstance(node, ast.AnnAssign)
            else node.targets
            if isinstance(node, ast.Assign)
            else []
        )
        for d in targets:
            if isinstance(d, ast.Name) and d.id == name and node.value is not None:
                return node.value
    raise AssertionError(f"{name} is not assigned at module level")


def _bases(tree: ast.Module) -> dict[str, str]:
    """Every module-level string constant that is a base URL, by name."""
    out: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if (
                isinstance(target, ast.Name)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and node.value.value.startswith("https://")
                and node.value.value.endswith("/")
            ):
                out[target.id] = node.value.value
    assert "ANNOUNCEMENTS" in out, "the DJI base is the one every file has had since 0138"
    return out


def _resolve(node: ast.expr, bases: dict[str, str]) -> tuple[str, str]:
    """`<BASE> + "slug"` as `(base_url, slug)`; a bare string is not accepted.

    The slug is one path segment — a trailing slash is allowed, because Autel's
    site answers 301 without it, and nothing else in it may be a slash.
    """
    assert isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add), (
        "a year's source is composed with a named base or it is not composed at all"
    )
    left = node.left
    assert isinstance(left, ast.Name) and left.id in bases, (
        f"unknown base {ast.dump(left)}: the base is a module-level constant"
    )
    slug = ast.literal_eval(node.right)
    assert isinstance(slug, str) and slug and "/" not in slug.rstrip("/"), (
        f"that is not a slug ({slug!r}): the base carries the path"
    )
    return bases[left.id], slug


def _from_the_seed() -> dict[tuple[str, str], tuple[int, str]]:
    tree = ast.parse(SEED.read_text(encoding="utf-8"))
    bases = _bases(tree)
    table = _assigned(tree, "RELEASE_YEARS")
    assert isinstance(table, ast.Dict)
    out: dict[tuple[str, str], tuple[int, str]] = {}
    for key, value in zip(table.keys, table.values, strict=True):
        brand, model = ast.literal_eval(key)
        assert isinstance(value, ast.Tuple) and len(value.elts) == 2
        base, slug = _resolve(value.elts[1], bases)
        out[(brand, model)] = (ast.literal_eval(value.elts[0]), base + slug)
    return out


def _from_the_migrations() -> dict[tuple[str, str], tuple[int, str]]:
    """Both migrations together: one row, one migration, never two."""
    out: dict[tuple[str, str], tuple[int, str]] = {}
    for path in MIGRATIONS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        bases = _bases(tree)
        table = _assigned(tree, "RELEASE_YEARS")
        assert isinstance(table, ast.List)
        for row in table.elts:
            assert isinstance(row, ast.Tuple) and len(row.elts) in (4, 5), path.name
            brand, model, year = (ast.literal_eval(e) for e in row.elts[:3])
            if len(row.elts) == 4:
                # 0138's shape: the slug alone, composed with ANNOUNCEMENTS.
                slug = ast.literal_eval(row.elts[3])
                assert "/" not in slug, f"{path.name}: {slug!r} is not a slug"
                source = bases["ANNOUNCEMENTS"] + slug
            else:
                # 0139's shape: the base is named in the row.
                base_node, slug = row.elts[3], ast.literal_eval(row.elts[4])
                assert isinstance(base_node, ast.Name) and base_node.id in bases, path.name
                assert "/" not in slug.rstrip("/"), f"{path.name}: {slug!r} is not a slug"
                source = bases[base_node.id] + slug
            assert (brand, model) not in out, (
                f"{brand} {model} is written by two migrations; the second cannot win"
            )
            out[(brand, model)] = (year, source)
    return out


def test_the_seed_and_the_migrations_say_the_same_thing() -> None:
    seed, migrations = _from_the_seed(), _from_the_migrations()
    assert seed.keys() == migrations.keys(), (
        "the seed and the migrations do not name the same rows: "
        f"only in the seed {sorted(seed.keys() - migrations.keys())}, "
        f"only in the migrations {sorted(migrations.keys() - seed.keys())}"
    )
    differing = {k: (seed[k], migrations[k]) for k in seed if seed[k] != migrations[k]}
    assert not differing, f"same model, different year or source: {differing}"


def test_every_year_carries_its_OWN_makers_page() -> None:
    """The owner's standard, 2026-09-22: only the manufacturer counts.

    Checked per brand against `MAKER_BASES`, because the assertion is about
    WHOSE page it is — and since 0139 there are four makers, so «the maker's» has
    to mean this row's maker and not any maker.
    """
    for (brand, model), (year, source) in _from_the_seed().items():
        assert brand in MAKER_BASES, (
            f"{brand} {model}: a year from a maker with no base written here; add its "
            "site to MAKER_BASES BY HAND, which is the conversation"
        )
        assert source.startswith(MAKER_BASES[brand]), (
            f"{brand} {model} cites {source}, which is not {brand}'s own site"
        )
        assert 2010 <= year <= 2030, f"{brand} {model}: year out of range, {year}"


def test_the_cross_would_SEE_a_divergence() -> None:
    """The probe: without it this file passes over two empty tables for ever."""
    seed = _from_the_seed()
    assert seed, "the seed carries no year at all: this check would be passing vacuously"
    tampered = dict(seed)
    one = next(iter(tampered))
    tampered[one] = (tampered[one][0] + 1, tampered[one][1])
    assert tampered != _from_the_migrations(), "a manufactured divergence has to be seen"


def test_the_maker_check_would_SEE_a_foreign_page() -> None:
    """The probe for the per-brand check: a DJI row on Autel's site must fail."""
    foreign = "https://www.autelrobotics.com/news/732/"
    assert not foreign.startswith(MAKER_BASES["DJI"]), "the probe has to be foreign to DJI"
    assert foreign.startswith(MAKER_BASES["Autel"]), "and native to Autel"


async def _catalogue() -> set[tuple[str, str]]:
    """Every `(brand, model)` the catalogue ACTUALLY holds, read from the database.

    Not from the seed's literal, and that was the second wrong guess of the day:
    `EQUIPMENT_MODELS` carries 39 of the 70 rows, because migration 0057 seeded
    thirty more into the six categories that were empty and later migrations
    added the newest products. A cross against the literal would have declared a
    perfectly good `DJI Mini 5 Pro` unknown.

    The database is where the two halves meet, and since issue #190 CI has one:
    `scripts/ci_postgres.sh` migrates AND seeds before pytest runs, so this is
    checked on every push rather than only on a laptop.
    """
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            rows = (await conn.execute(text("SELECT brand, model FROM equipment_models"))).all()
    finally:
        await engine.dispose()
    return {(r.brand, r.model) for r in rows}


@pytest.mark.asyncio
@pytest.mark.usefixtures("requires_database")
async def test_every_year_names_a_model_the_CATALOGUE_has() -> None:
    """A typo is caught HERE, and 0138 is what proved this has to exist.

    The migration cannot do it: it runs BEFORE the seed, so on a fresh database
    it legitimately finds most of these rows absent — which is why it skips
    them instead of aborting. This is the check that still bites: a `Mini 3 Pro`
    typed `Mini 3 pro` fails the suite instead of quietly writing nothing, for
    ever, in every environment.
    """
    catalogue = await _catalogue()
    assert len(catalogue) > 50, (
        f"the catalogue has {len(catalogue)} rows: the database is not the seeded one "
        "and this check would be passing over almost nothing"
    )
    unknown = sorted(k for k in _from_the_seed() if k not in catalogue)
    assert not unknown, f"these years name a model the catalogue does not have: {unknown}"


@pytest.mark.asyncio
@pytest.mark.usefixtures("requires_database")
async def test_that_cross_would_SEE_a_typo() -> None:
    """The probe: a name the catalogue lacks has to be recognised as lacking."""
    catalogue = await _catalogue()
    assert ("DJI", "Mini 3 pro") not in catalogue, "lower-case probe has to be unknown"
    assert ("DJI", "Mini 3 Pro") in catalogue, "and the real one has to be known"
