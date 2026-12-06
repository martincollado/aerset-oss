# SPDX-License-Identifier: AGPL-3.0-or-later
"""Twenty-six more release years, from FOUR makers this time.

Revision ID: 0139
Revises: 0138

0138 filled thirty of seventy and wrote that the other forty had no dated page
from their maker. The owner asked whether that was really so («los datos que nos
faltan no los podemos conseguir?»), and the honest answer, measured on
2026-09-22, is that twenty-six of them CAN be had under the same standard —only
the manufacturer counts— and fourteen cannot. What 0138 got wrong is written
here so nobody re-derives it.

## The Spanish archive is a SUBSET, and DJI's own region cookie opens the rest

`dji.com` picks its site by GEOGRAPHY and ignores `Accept-Language` (issue #134
measured that for the spec sheets). The thirteen pages 0138 walked are the
SPANISH media centre: 149 announcements. DJI's sitemap lists **1.431** English
newsroom entries, and among them are exactly the launches 0138 said did not
exist — `dji-introduces-mavic-2-pro-and-mavic-2-zoom` (2018-08-23),
`dji-introduces-v2-edition-of-the-phantom-4-pro` (2018-05-08),
`get-ready-to-up-your-creative-game-with-the-new-dji-mavic-air-2` (2020-04-28)
and `dji-flex-inspire-2-muscle-at-official-la-product-launch` (2016-11-18).

They are served at `https://www.dji.com/media-center/announcements/<slug>`,
the United States site, and ONLY with DJI's own region cookie (`region=US;
lang=en`, the very cookie its redirect sets to `ES`/`es` for a Spanish visitor).
Without it the same URL bounces to `/es/media-center/announcements/<slug>`,
which answers **404**. So a person in Spain who opens one of these five
`year_source_url` values sees a 404 unless they switch the country to United
States in DJI's own selector first. That is the trap, and it is written on the
row's page rather than hidden: the page exists, it is the maker's, and it is
dated.

## Accessories are NAMED in the announcement of the aircraft they ship with

DJI publishes no announcement for a remote, a pair of goggles or a lens on its
own; it names them in the launch of the product they belong to, and that is a
dated statement by the maker. Each of these was read in the announcement:

- `dji-launch-avata-2-es` (2024-04-11) names **Goggles 3** and **RC Motion 3**
  in its TITLE;
- the Air 3 announcement (2023-07-25) sells «DJI Air 3 (DJI **RC-N2**)» and
  «Pack Vuela Más (DJI **RC 2**)» from that day;
- the Neo announcement (2024-09-05) pairs it with the **RC-N3**;
- the Mavic 3 announcement (2021-11-05) introduces «el nuevo control inteligente
  DJI **RC Pro**»;
- `dji-pro-launches-next-generation-tools-es` (2024-04-09) is the launch of
  **RS 4** and **RS 4 Pro** (and Focus Pro), both in the first sentence;
- the Ronin 4D Flex announcement (2023-03-07) says «Hoy también se anuncia el
  objetivo **DL PZ 17-28 mm T3.0**»;
- the Osmo Pocket 3 announcement (2023-10-25) lists «Objetivo gran angular
  Osmo Pocket 3» among the accessories on sale;
- the Mini 4 Pro announcement (2023-09-25) names «una **batería de vuelo
  inteligente DJI Mini 4 Pro**» in the box and «Juego de filtros ND
  (**ND16/64/256**) DJI Mini 4 Pro» among the accessories;
- the Flip announcement (2025-01-14): «La **batería de vuelo inteligente** del
  DJI Flip ofrece hasta 31 minutos».

Two are named only as the CONTENTS of a pack, and they are kept apart so the
weaker reading is visible: the Avata 2 «Pack Vuela Más (tres baterías)»
(2024-04-11) and the Air 3S «Pack Vuela Más» that «incluye … un juego de filtros
ND» (2024-10-15). Each pack has exactly one such item, so the identification is
not ambiguous; what is weaker is that the page does not spell the row's name.

## Three other makers DO publish dated pages, contrary to 0138

- **Autel**: `autelrobotics.com/news/732` (2022-01-07, dateline «December 29,
  2021») reports «the first shipment for the long-awaited EVO Nano and Lite
  Series drones … arrived» and names **EVO Lite+** and **EVO Nano+**; year 2021,
  the shipment. `news/1063` (2022-11-09): «On 10/28 we launched our exciting new
  EVO II V3 lineup» — the LINEUP, not the Pro V3 by name, and that is written on
  the entry. (Autel's newsroom answered 403 to our `User-Agent` in August; with
  a browser one it answers 200. Same host, same pages.)
- **Parrot**: `parrot.com/en/newsroom/parrot-anafi-ai` — «Parrot unveils ANAFI
  Ai», 30/06/2021.
- **HoverAir**: `hoverair.com/blogs/news/fun-filled-flight-unveiled-at-ces-2024`
  (2023-12-20) speaks of «the groundbreaking success of the HOVERAir X1 in
  2023»; `hoverair-launches-worlds-first-8k-flying-action-camera` (2024-08-26)
  announces the crowdfunding launch of «HOVERAir X1 PRO and HOVERAir X1 PROMAX».

## The fourteen that stay NULL, each with its reason

- **Mini 2 SE** and **Mini 4K**: DJI published no announcement in either
  language; the sitemap has none and `dji.com/global/mini-4k` is a 404.
- **Batería Air 3**, **Batería Air 3S**, **Batería Neo**: no announcement names
  them. The Air 3S pack lists «dos baterías adicionales», but the Air 3S flies
  on the Air 3 battery, so that line cannot say which of our two rows it is —
  and having both rows may itself be the error to fix.
- **Batería Mavic 3 Pro**: the Mavic 3 Pro uses the Mavic 3 SERIES battery,
  which the Mavic 3 announcement (2021) does list; the row's NAME is what is
  wrong, and a year under a wrong name would be two errors.
- **ND Mavic 3 Classic**, **ND Mavic 3 Pro** (ND8/16/32/64): neither
  announcement names a filter set.
- **Parrot Anafi**: Parrot withdrew the consumer ANAFI pages; its newsroom
  sitemap has no launch and the SDK release (2019) does not date it.
- **Lowepro** (three) and **Peli** (two): no dated news page — Lowepro's news
  section is a JavaScript shell, `peli.com` has no newsroom and `pelican.com`
  answers 403 at the edge.

Same rules as 0138: a row the seed has not created yet is skipped, a year a
person entered is never overwritten, and the seed carries the same table
(`test_release_years.py` crosses the two and checks that each entry cites ITS
maker's site).
"""

import sqlalchemy as sa
from alembic import op

revision = "0139"
down_revision = "0138"
branch_labels = None
depends_on = None

#: The Spanish media centre, as in 0138.
ANNOUNCEMENTS = "https://www.dji.com/es/media-center/announcements/"
#: The United States media centre: five launches the Spanish one never carried.
#: Opens ONLY with DJI's own `region=US; lang=en` cookie — see the header.
ANNOUNCEMENTS_US = "https://www.dji.com/media-center/announcements/"
AUTEL_NEWS = "https://www.autelrobotics.com/news/"
PARROT_NEWSROOM = "https://www.parrot.com/en/newsroom/"
HOVERAIR_NEWS = "https://hoverair.com/blogs/news/"

#: (brand, model, year, base, slug): the base is the maker's site and the slug
#: the page under it that names the product, read on 2026-09-22.
RELEASE_YEARS: list[tuple[str, str, int, str, str]] = [
    # -- DJI, Spanish media centre: the accessory is NAMED in the launch of its aircraft
    ("DJI", "Goggles 3", 2024, ANNOUNCEMENTS, "dji-launch-avata-2-es"),
    ("DJI", "RC Motion 3", 2024, ANNOUNCEMENTS, "dji-launch-avata-2-es"),
    (
        "DJI",
        "RC 2",
        2023,
        ANNOUNCEMENTS,
        "duplica-tu-capacidad-de-capturar-imagenes-aereas-con-el-nuevo-dron-air-3-de-dji",
    ),
    (
        "DJI",
        "RC-N2",
        2023,
        ANNOUNCEMENTS,
        "duplica-tu-capacidad-de-capturar-imagenes-aereas-con-el-nuevo-dron-air-3-de-dji",
    ),
    ("DJI", "RC-N3", 2024, ANNOUNCEMENTS, "dji-neo-es"),
    ("DJI", "RC Pro", 2021, ANNOUNCEMENTS, "dji-mavic-3-release-es"),
    ("DJI", "RS 4", 2024, ANNOUNCEMENTS, "dji-pro-launches-next-generation-tools-es"),
    ("DJI", "RS 4 Pro", 2024, ANNOUNCEMENTS, "dji-pro-launches-next-generation-tools-es"),
    (
        "DJI",
        "DL PZ 17-28mm T3.0 ASPH",
        2023,
        ANNOUNCEMENTS,
        "dji-ofrece-libertad-para-grabar-con-ronin-4d-flex",
    ),
    (
        "DJI",
        "Osmo Pocket 3 Wide-Angle Lens",
        2023,
        ANNOUNCEMENTS,
        "dji-osmo-pocket-3-para-momentos-que-te-mueven",
    ),
    (
        "DJI",
        "Batería de Vuelo Inteligente Mini 4 Pro",
        2023,
        ANNOUNCEMENTS,
        "libera-la-creatividad-con-dji-mini-4-pro-la-solucion-aerea-todo-en-uno",
    ),
    (
        "DJI",
        "Juego de filtros ND Mini 4 Pro (ND16/64/256)",
        2023,
        ANNOUNCEMENTS,
        "libera-la-creatividad-con-dji-mini-4-pro-la-solucion-aerea-todo-en-uno",
    ),
    ("DJI", "Batería de Vuelo Inteligente Flip", 2025, ANNOUNCEMENTS, "dji-release-flip"),
    # -- named only as the contents of a pack (see the header)
    ("DJI", "Batería de Vuelo Inteligente Avata 2", 2024, ANNOUNCEMENTS, "dji-launch-avata-2-es"),
    (
        "DJI",
        "Juego de filtros ND Air 3S (ND8/32/128)",
        2024,
        ANNOUNCEMENTS,
        "dji-release-air-3s-es",
    ),
    # -- DJI, United States media centre (region cookie; see the header)
    ("DJI", "Mavic 2 Pro", 2018, ANNOUNCEMENTS_US, "dji-introduces-mavic-2-pro-and-mavic-2-zoom"),
    ("DJI", "Mavic 2 Zoom", 2018, ANNOUNCEMENTS_US, "dji-introduces-mavic-2-pro-and-mavic-2-zoom"),
    (
        "DJI",
        "Phantom 4 Pro V2.0",
        2018,
        ANNOUNCEMENTS_US,
        "dji-introduces-v2-edition-of-the-phantom-4-pro",
    ),
    (
        "DJI",
        "Mavic Air 2",
        2020,
        ANNOUNCEMENTS_US,
        "get-ready-to-up-your-creative-game-with-the-new-dji-mavic-air-2",
    ),
    (
        "DJI",
        "Inspire 2",
        2016,
        ANNOUNCEMENTS_US,
        "dji-flex-inspire-2-muscle-at-official-la-product-launch",
    ),
    # -- Autel
    # Autel's news ids carry a trailing slash: without it the site answers 301.
    ("Autel", "EVO Lite+", 2021, AUTEL_NEWS, "732/"),
    ("Autel", "EVO Nano+", 2021, AUTEL_NEWS, "732/"),
    # the page dates the V3 LINEUP («On 10/28 we launched our … EVO II V3 lineup»)
    ("Autel", "EVO II Pro V3", 2022, AUTEL_NEWS, "1063/"),
    # -- Parrot
    ("Parrot", "Anafi Ai", 2021, PARROT_NEWSROOM, "parrot-anafi-ai"),
    # -- HoverAir
    ("HoverAir", "X1", 2023, HOVERAIR_NEWS, "fun-filled-flight-unveiled-at-ces-2024"),
    (
        "HoverAir",
        "X1 Pro",
        2024,
        HOVERAIR_NEWS,
        "hoverair-launches-worlds-first-8k-flying-action-camera",
    ),
]


def upgrade() -> None:
    conn = op.get_bind()

    missing = []
    written = kept = 0
    for brand, model, year, base, slug in RELEASE_YEARS:
        row = conn.execute(
            sa.text(
                "SELECT id, year_released FROM equipment_models WHERE brand = :b AND model = :m"
            ),
            {"b": brand, "m": model},
        ).one_or_none()
        if row is None:
            # Not there YET: on a fresh database the seed has not run. The typo
            # guard is `test_release_years.py`, exactly as for 0138.
            missing.append(f"{brand} {model}")
            continue
        if row.year_released is not None:
            kept += 1
            continue
        conn.execute(
            sa.text(
                "UPDATE equipment_models SET year_released = :y, year_source_url = :u WHERE id = :i"
            ),
            {"y": year, "u": base + slug, "i": row.id},
        )
        written += 1

    total = conn.execute(sa.text("SELECT count(*) FROM equipment_models")).scalar_one()
    with_year = conn.execute(
        sa.text("SELECT count(*) FROM equipment_models WHERE year_released IS NOT NULL")
    ).scalar_one()
    print(
        f"0139: {written} años escritos, {kept} respetados por venir del panel, "
        f"{len(missing)} fichas todavía sin sembrar; {with_year} de {total} con año."
    )


def downgrade() -> None:
    # Only what THIS migration wrote: a row whose year cites another page was
    # put there by a person, and undoing it is the failure this file says it
    # does not commit.
    conn = op.get_bind()
    for brand, model, _year, base, slug in RELEASE_YEARS:
        conn.execute(
            sa.text(
                "UPDATE equipment_models SET year_released = NULL, year_source_url = NULL "
                "WHERE brand = :b AND model = :m AND year_source_url = :u"
            ),
            {"b": brand, "m": model, "u": base + slug},
        )
