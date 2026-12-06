# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MITECO protected areas a test pins, on a database nobody imported into.

`protected_areas` is reference data (CLAUDE.md, «protected_areas is reference data,
not tenant data»): the migrations create the table and `seed.py` does not fill it,
because the full import is 3.796 polygons downloaded from IEPNB in several minutes.
So on the ephemeral Postgres of `scripts/ci_postgres.sh` — which is what the CI and
`scripts/ci_local.sh` run — the table is EMPTY, and every test that pins a real place
used to SKIP there (issue #285). A skip is the honest answer for a database that
cannot know; it is the wrong answer for one we could hand the data to.

What this hands it is `fixtures/miteco/protected_areas_sample.json`: eight REAL
features, recorded from the same WFS request the importer makes (lon/lat
`srsName`, which is the trap `test_protected_areas.py` exists for), clipped to small
boxes around the three places the tests pin — Santoña twice and Picos de Europa.
The file says how it was clipped and that the pinned points and the 500 m circle of
`test_location_areas_route.py` answer exactly as they do against the full
geometry. It goes into the table through `import_protected_areas.import_recorded`,
i.e. the importer's own row mapping, never a hand-written `INSERT`.

**It only seeds a table that is EMPTY, and it removes exactly what it wrote.** A
laptop with the real import keeps its 3.796 rows untouched and the tests run against
them, which is the stronger check; the sample is what makes the weaker database
answer instead of skipping. The yielded word says which one the test got, because
one assertion — the row count of the full import — only means something against the
real thing (`test_protected_areas.py::test_the_full_import_is_there`).

Imported by path from the back office suite too (`test_platform_data.py`), the
`owning.py` arrangement: one copy of «seed if empty, remove what you wrote».
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy import text

from aerset_api.scripts.import_protected_areas import import_recorded, read_recorded

#: The recorded features. Next to this module, so both suites find the same file.
SAMPLE = Path(__file__).resolve().parent / "fixtures" / "miteco" / "protected_areas_sample.json"

#: What the test got: the real import, or the sample this helper wrote.
IMPORTED = "imported"
SEEDED = "sample"


@asynccontextmanager
async def protected_areas_or_sample(engine) -> AsyncIterator[str]:
    """Yield `IMPORTED` when the table already holds rows, `SEEDED` after seeding it.

    `engine` is the OWNER's (`TEST_ADMIN_DATABASE_URL`): the application role holds
    `SELECT` and nothing else on this table, which is what makes it reference data.
    """
    async with engine.connect() as conn:
        present = (await conn.execute(text("SELECT count(*) FROM protected_areas"))).scalar_one()
    if present:
        yield IMPORTED
        return

    async with engine.begin() as conn:
        written = await import_recorded(conn, read_recorded(SAMPLE))
    assert written, f"{SAMPLE.name} seeded nothing: the recorded file is empty or unreadable"
    try:
        yield SEEDED
    finally:
        async with engine.begin() as conn:
            for source, source_id in written:
                await conn.execute(
                    text(
                        "DELETE FROM protected_areas WHERE source = :source "
                        "AND source_id = :source_id"
                    ),
                    {"source": source, "source_id": source_id},
                )
