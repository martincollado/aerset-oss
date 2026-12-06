# SPDX-License-Identifier: AGPL-3.0-or-later
"""The DJI Mavic 4 Pro joins the catalogue — DJI's current flagship was missing.

Revision ID: 0140
Revises: 0139

Owner's decision, 2026-09-22, while looking for a 3D model for the hero: the
Mavic 4 Pro is DJI's current flagship, it has been on sale since May 2025, and
the catalogue has 70 rows and none of them is it. A pilot who owns one cannot
register it, so they cannot keep a logbook, a maintenance book or a shoot —
which is the locked door issue #78 exists to keep open.

## Everything here was read off ONE page, which is the rule

`CLAUDE.md`: «a catalog row may only carry what its own `source_url` page says».
Read on 2026-09-22 from `dji.com/global/mavic-4-pro/specs` — which resolves to
the Spanish sheet for a request from Spain, the geography trap of issue #134 —
**20.952 characters of visible text and no `meta refresh`**, so it is a live
sheet and not one of the 204-719 byte husks a withdrawn product serves:

- «Peso de despegue **Aprox. 1063 g**»
- «**Clase C2 (UE)**»
- «Tiempo máximo de vuelo **51 minutos**»
- «Resistencia máxima al viento **12 m/s**»
- «Temperatura de funcionamiento **De -10 a 40 °C**»

**`max_speed_ms` is 25 and not 27**, and that is the one judgement call. The
sheet publishes «A una altitud equivalente al nivel del mar y en un entorno
equivalente sin viento: **25 m/s** (modo Sport)» and then «con un viento de cola
de 2 m/s, volando a favor del viento: 27 m/s». The second is the aircraft plus a
tailwind, not the aircraft; recording it would credit the airframe with two
metres per second of somebody else's wind.

**`ip_rating` stays NULL because the page publishes none**: zero matches for
`IP__` over the whole sheet. That is the correct answer and not a hole — the
column means «what its maker declares», and DJI declares nothing.

The year comes from the maker's own dated announcement, as 0138 and 0139 set
down: `dji-release-mavic-4-pro`, 2025-05-13, whose title names the product
(«DJI Mavic 4 Pro ofrece tomas desde cualquier ángulo para narradores aéreos»).
It travels in `RELEASE_YEARS` below so `test_release_years.py` can cross this
migration against the seed, exactly like the other two.

## Why the nine rows move, when `sort` is only display order

`sort` orders the catalogue a pilot scrolls. The stabilised band reads Air 2S,
Air 3, Air 3S, then the Mavic 3 family, then Mavic 2, Mavic Air 2, Phantom,
Inspire — family groups in a curated order, newest family first. A new family
belongs at the head of the Mavic group, so 23 opens and 23-31 shift to 24-32.
32 was free (the FPV band starts at 40), so nothing collides.

Appending at 32 instead would have cost nothing and put DJI's current flagship
dead last, after a 2016 Inspire 2 — which looks like a bug to the person the
catalogue is for. Nine UPDATEs of an integer that decides nothing but order is
the cheaper mistake.

## The belt

The row is read back after writing, and the migration fails if the two figures
the permit engine reads —`weight_g` and `eas_class`— are not what was written.
They decide a legal verdict, so a silent truncation or a type surprise has to
stop the deployment rather than ship a 1063 g C2 as something else.
"""

import sqlalchemy as sa
from alembic import op

revision = "0140"
down_revision = "0139"
branch_labels = None
depends_on = None

ANNOUNCEMENTS = "https://www.dji.com/es/media-center/announcements/"

#: The same shape 0139 uses: (brand, model, year, base, slug). One entry, and it
#: is here rather than inline so `test_release_years.py` can read it with `ast`.
RELEASE_YEARS: list[tuple[str, str, int, str, str]] = [
    ("DJI", "Mavic 4 Pro", 2025, ANNOUNCEMENTS, "dji-release-mavic-4-pro"),
]

BRAND = "DJI"
MODEL = "Mavic 4 Pro"
SPECS = "https://www.dji.com/global/mavic-4-pro/specs"
SORT = 23
#: Everything from `SORT` up to here moves one place down to open the slot.
SHIFTED_THROUGH = 31


def upgrade() -> None:
    conn = op.get_bind()

    already = conn.execute(
        sa.text("SELECT id FROM equipment_models WHERE brand = :b AND model = :m"),
        {"b": BRAND, "m": MODEL},
    ).one_or_none()
    if already is not None:
        # The seed carries the same row, so a database born after today already
        # has it. Saying so beats a unique-violation at PreSync.
        print(f"0140: «{BRAND} {MODEL}» ya estaba; no se toca nada.")
        return

    # Descending, so no two rows ever hold the same `sort` mid-statement even if
    # a unique index is added to that column later.
    moved = conn.execute(
        sa.text(
            "UPDATE equipment_models SET sort = sort + 1 "
            "WHERE category = 'DRONE_STAB' AND sort BETWEEN :desde AND :hasta"
        ),
        {"desde": SORT, "hasta": SHIFTED_THROUGH},
    ).rowcount

    _, _, year, base, slug = RELEASE_YEARS[0]
    conn.execute(
        sa.text(
            "INSERT INTO equipment_models ("
            "  brand, model, category, weight_g, eas_class, has_camera, source_url, sort,"
            "  reviewed_at, flight_time_min, max_speed_ms, max_wind_ms, temp_min_c,"
            "  temp_max_c, ip_rating, year_released, year_source_url"
            ") VALUES ("
            "  :b, :m, 'DRONE_STAB', 1063, 'C2', true, :src, :sort,"
            "  DATE '2026-09-22', 51, 25, 12.0, -10, 40, NULL, :year, :year_src"
            ")"
        ),
        {
            "b": BRAND,
            "m": MODEL,
            "src": SPECS,
            "sort": SORT,
            "year": year,
            "year_src": base + slug,
        },
    )

    # Read back the two figures the permit engine reads. A wrong weight or a
    # wrong class marking is not an ugly row, it is a wrong legal ruling.
    row = conn.execute(
        sa.text(
            "SELECT weight_g, eas_class, sort FROM equipment_models WHERE brand = :b AND model = :m"
        ),
        {"b": BRAND, "m": MODEL},
    ).one()
    if (row.weight_g, row.eas_class) != (1063, "C2"):
        raise RuntimeError(
            f"0140: la ficha se escribió como {row.weight_g} g / {row.eas_class}, "
            "y su hoja de especificaciones dice 1063 g / C2"
        )
    print(f"0140: «{BRAND} {MODEL}» creada en sort {row.sort}; {moved} fichas desplazadas.")


def downgrade() -> None:
    conn = op.get_bind()
    deleted = conn.execute(
        sa.text("DELETE FROM equipment_models WHERE brand = :b AND model = :m"),
        {"b": BRAND, "m": MODEL},
    ).rowcount
    if deleted:
        conn.execute(
            sa.text(
                "UPDATE equipment_models SET sort = sort - 1 "
                "WHERE category = 'DRONE_STAB' AND sort BETWEEN :desde AND :hasta"
            ),
            {"desde": SORT + 1, "hasta": SHIFTED_THROUGH + 1},
        )
