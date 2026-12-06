# SPDX-License-Identifier: AGPL-3.0-or-later
"""Thirty release years, each with the maker's own dated announcement.

Revision ID: 0138
Revises: 0137

0137 gave the year a source of its own and left every row NULL. This fills the
ones that CAN be filled under the owner's standard, taken on 2026-09-22: only
the manufacturer counts as a source.

## Where the thirty come from, and why there are not seventy

DJI's announcement archive was walked end to end that day —thirteen pages of
`/es/media-center/announcements/page/N`— and it reaches back to 2018. That
covers thirty of our rows and no more. The other forty have no dated page from
their maker: DJI never archived one for the Mavic 2 family, the Phantom 4 Pro
V2.0, the Inspire 2, the remotes, the batteries or the ND filters, and Autel,
Parrot, HoverAir, Lowepro and Peli publish no dated announcement at all. Those
rows keep a NULL year on purpose, and the panel counts them under «sin año» so
the number can come down the day a page turns up.

Three things were measured rather than assumed, in a REAL browser, because by
2026 `dji.com` is client-rendered and a script sees 576 bytes:

- the rendered specification page publishes NO release date, which is issue
  #134's `NO_PUBLICADO` 25/25 re-confirmed five years later;
- `?page=N` does nothing on the archive (the pagination is `/page/N`);
- a guessed announcement slug 404s, so none of this is pattern-matching.

Each entry was read against its own announcement. The four whose slug does not
name the product were opened one by one, and the two announcements that cover
two products each were confirmed to name both.

## Why a migration and not the seed

`seed_equipment_models` creates what is missing and NEVER updates what exists —
deliberately, since the catalogue became editable from the panel. So a migration
is the only thing that reaches a row that is already there. The seed carries the
same table for environments born after today, and `test_release_years.py` cross-
checks the two so they cannot drift.

## A model that is not there yet is SKIPPED, and that is not laxity

The first version aborted naming it, on the grounds that a typo should stop a
deployment. CI proved that wrong within the hour: migrations run BEFORE the
seed, so on a fresh database the catalogue holds only what earlier migrations
inserted —five of these thirty— and the other twenty-five do not exist yet. An
abort there is not catching a typo, it is refusing to build an environment.

So the check moves to where the names actually live:
`apps/api/tests/test_release_years.py` crosses this table against
`EQUIPMENT_MODELS` in the seed, which IS the list of what the catalogue is made
of. A typo is red in the suite, before anything is deployed, which is earlier
and cheaper than a Job that fails at PreSync.

It does NOT overwrite a year somebody already entered by hand: the panel is the
place to correct the catalogue, and a migration that reverses a person's edit is
the failure `seed_equipment_models` stopped causing.
"""

import sqlalchemy as sa
from alembic import op

revision = "0138"
down_revision = "0137"
branch_labels = None
depends_on = None

ANNOUNCEMENTS = "https://www.dji.com/es/media-center/announcements/"

#: (brand, model, year, the slug of the maker's announcement that states it).
RELEASE_YEARS: list[tuple[str, str, int, str]] = [
    ("DJI", "Osmo Pocket 4", 2026, "dji-release-osmo-pocket-4"),
    ("DJI", "Osmo Action 6", 2025, "dji-release-osmo-action-6"),
    ("DJI", "Mini 5 Pro", 2025, "dji-release-mini-5-pro"),
    ("DJI", "RS 4 Mini", 2025, "dji-release-rs-4-mini"),
    ("DJI", "Osmo Mobile 7", 2025, "osmo-mobile-7-series"),
    ("DJI", "Osmo Mobile 7P", 2025, "osmo-mobile-7-series"),
    ("DJI", "Flip", 2025, "dji-release-flip"),
    ("DJI", "Goggles N3", 2024, "dji-release-goggles-n3-es"),
    ("DJI", "Air 3S", 2024, "dji-release-air-3s-es"),
    ("DJI", "Osmo Action 5 Pro", 2024, "dji-osmo-action-5-pro-es"),
    ("DJI", "Neo", 2024, "dji-neo-es"),
    ("DJI", "Avata 2", 2024, "dji-launch-avata-2-es"),
    ("DJI", "Osmo Pocket 3", 2023, "dji-osmo-pocket-3-para-momentos-que-te-mueven"),
    (
        "DJI",
        "Mini 4 Pro",
        2023,
        "libera-la-creatividad-con-dji-mini-4-pro-la-solucion-aerea-todo-en-uno",
    ),
    (
        "DJI",
        "Osmo Action 4",
        2023,
        "dji-presenta-osmo-action-4-para-capturar-aventuras-con-una-nitidez-asombrosa",
    ),
    (
        "DJI",
        "Air 3",
        2023,
        "duplica-tu-capacidad-de-capturar-imagenes-aereas-con-el-nuevo-dron-air-3-de-dji",
    ),
    (
        "DJI",
        "Mavic 3 Pro",
        2023,
        "dji-reinventa-la-narracion-aerea-con-el-primer-dron-con-camara-con-tres-objetivos-del-mundo",
    ),
    ("DJI", "Mini 3", 2022, "dji-mini-3-es-el-dron-de-menos-de-249g-para-todos"),
    (
        "DJI",
        "Mavic 3 Classic",
        2022,
        "dji-hace-el-mejor-dron-con-camara-del-mundo-mas-accesible-con-mavic-3-classic",
    ),
    ("DJI", "Osmo Action 3", 2022, "dji-lanza-osmo-action-3"),
    (
        "DJI",
        "Avata",
        2022,
        "dji-presenta-djiavata-el-dron-para-la-experiencia-de-vuelo-inmersivo-definitiva",
    ),
    ("DJI", "Mini 3 Pro", 2022, "dji-mini-3-pro-es"),
    ("DJI", "Mavic 3", 2021, "dji-mavic-3-release-es"),
    ("DJI", "Mavic 3 Cine", 2021, "dji-mavic-3-release-es"),
    ("DJI", "Osmo Action 2", 2021, "captura-la-accion-con-la-dji-action-2"),
    (
        "DJI",
        "Air 2S",
        2021,
        "el-dji-air-2s-combina-una-calidad-de-imagen-alucinante-con-un-rendimiento-de-vuelo-inigualable",
    ),
    ("DJI", "FPV", 2021, "dji-reinventa-la-experiencia-de-volar-con-drones-con-el-dji-fpv"),
    (
        "DJI",
        "Pocket 2",
        2020,
        "capture-con-facilidad-los-momentos-mas-importantes-de-su-vida-con-la-camara-4k-estabilizada-mas-pequena-de-dji-dji-pocket-2",
    ),
    ("DJI", "Osmo Action", 2019, "lanzamiento-DJI-Osmo-Action"),
    ("DJI", "Osmo Pocket", 2018, "Lanzamiento-Osmo-Pocket"),
]


def upgrade() -> None:
    conn = op.get_bind()

    missing = []
    written = kept = 0
    for brand, model, year, slug in RELEASE_YEARS:
        row = conn.execute(
            sa.text(
                "SELECT id, year_released FROM equipment_models WHERE brand = :b AND model = :m"
            ),
            {"b": brand, "m": model},
        ).one_or_none()
        if row is None:
            # Not there YET: on a fresh database the seed has not run. See the
            # header — the typo guard is `test_release_years.py`, not this.
            missing.append(f"{brand} {model}")
            continue
        if row.year_released is not None:
            kept += 1
            continue
        conn.execute(
            sa.text(
                "UPDATE equipment_models SET year_released = :y, year_source_url = :u WHERE id = :i"
            ),
            {"y": year, "u": ANNOUNCEMENTS + slug, "i": row.id},
        )
        written += 1

    total = conn.execute(sa.text("SELECT count(*) FROM equipment_models")).scalar_one()
    with_year = conn.execute(
        sa.text("SELECT count(*) FROM equipment_models WHERE year_released IS NOT NULL")
    ).scalar_one()
    print(
        f"0138: {written} años escritos, {kept} respetados por venir del panel, "
        f"{len(missing)} fichas todavía sin sembrar; {with_year} de {total} con año."
    )


def downgrade() -> None:
    # Solo lo que escribió ESTA migración: una row cuyo año apunte a otra
    # página la puso una persona, y deshacerla sería el fallo que este mismo
    # fichero dice no cometer.
    conn = op.get_bind()
    for brand, model, _year, slug in RELEASE_YEARS:
        conn.execute(
            sa.text(
                "UPDATE equipment_models SET year_released = NULL, year_source_url = NULL "
                "WHERE brand = :b AND model = :m AND year_source_url = :u"
            ),
            {"b": brand, "m": model, "u": ANNOUNCEMENTS + slug},
        )
