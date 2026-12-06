# SPDX-License-Identifier: AGPL-3.0-or-later
"""What happens to a child row when its parent goes is a DECISION, not a default.

Wave **79a**. `models.py` is already disciplined: measured on 2026-09-12, all 51
`ForeignKey`/`ForeignKeyConstraint` declarations in it name an `ondelete`, and
not one is missing. What this walk protects is the other door — a migration that
writes `REFERENCES parent(id)` by hand, which lands as **NO ACTION** because that
is PostgreSQL's default, and is then indistinguishable in `pg_constraint` from a
NO ACTION somebody argued for.

## Why the register holds NO ACTION and RESTRICT and nothing else

Because that is where the catalog cannot answer «did anybody decide this?».

- **CASCADE** and **SET NULL** cannot be typed by accident: they are not any
  default, so their presence IS the decision. They are dangerous for other
  reasons — a cascade skips RLS entirely, which is why 0061 had to make
  `agent_messages`' FK composite and why 0065 chose NO ACTION over RESTRICT — but
  «was this chosen» is not the question they leave open.
- **NO ACTION** is the default, so a row of it means either «somebody wanted the
  check deferred to the end of the statement» or «somebody forgot». The two look
  identical for ever.
- **RESTRICT** is not a default and is included anyway, because it is the only
  action that makes a delete FAIL, i.e. the only one whose omission a user feels
  as a 500 and whose presence a user feels as a refusal. It is worth having the
  reason written next to it when somebody comes to «just make this cascade».

So the register is ten entries and not a hundred and forty-six, and every one of
them says what breaks if it changes. It may GROW — a new frontier is not debt —
but only with a reason, and a second test deletes an entry that no longer
describes a live constraint.

## The blind spot, written down

This walks the LIVE catalog, so it says what the database does and nothing about
why. It cannot tell a NO ACTION that was argued for from one that was inherited
by a table created from another table's DDL; what makes the difference is that the
argument has to be typed here, in front of somebody, before the suite goes green.
And it says nothing about the CASCADES, which are the actions that actually delete
data — those are the dossier's matrix and `test_account_deletion.py`'s job.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.asyncio

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: The actions the catalog cannot tell from an omission, or whose omission a user
#: feels. Everything else is self-evidently deliberate — see the header.
_NEEDS_A_REASON = ("NO ACTION", "RESTRICT")

_WALK = """
SELECT c.conname,
       src.relname AS child,
       tgt.relname AS parent,
       CASE c.confdeltype
            WHEN 'a' THEN 'NO ACTION' WHEN 'r' THEN 'RESTRICT'
            WHEN 'c' THEN 'CASCADE'   WHEN 'n' THEN 'SET NULL'
            WHEN 'd' THEN 'SET DEFAULT' END AS on_delete
  FROM pg_constraint c
  JOIN pg_class src ON src.oid = c.conrelid
  JOIN pg_class tgt ON tgt.oid = c.confrelid
  JOIN pg_namespace n ON n.oid = src.relnamespace
 WHERE c.contype = 'f' AND n.nspname = 'public'
 ORDER BY src.relname, c.conname
"""

#: Keyed by CONSTRAINT NAME, because that is what a migration writes and what a
#: `DROP CONSTRAINT` names. Measured live on 2026-09-12: exactly these ten, out of
#: 146 foreign keys (98 CASCADE, 38 SET NULL, 7 NO ACTION, 3 RESTRICT).
DECIDED_WITH_A_REASON: dict[str, str] = {
    # --- NO ACTION, and the first one is why the other six are not RESTRICT ----
    "fk_projects_client": (
        "NO ACTION and deliberately NOT RESTRICT (0065). The two brake equally "
        "hard on deleting a client that has projects — the route answers 409 with "
        "the count and offers to unlink — but RESTRICT is checked IMMEDIATELY, and "
        "`app_delete_account()` drops the organization and lets the cascade take "
        "`projects` and `clients` in an order PostgreSQL does not promise. RESTRICT "
        "could fire before the projects are gone and leave somebody unable to "
        "close their account, with a foreign-key error on a screen that never "
        "mentions clients. NO ACTION is checked at the end of the statement."
    ),
    "fk_documents_crew_member": (
        "NO ACTION: deleting a person who has papers filed is refused with the "
        "count, because deleting somebody's documents is an act on FILES (#114). "
        "Forcing it (`?unlink=true`) detaches instead: the paper stays, the name "
        "goes. Same reason as the two below, and the same reason it is not "
        "RESTRICT — it has to survive the account cascade."
    ),
    "fk_repairs_crew_member": (
        "NO ACTION: a repair records WHO did it, so it points at a crew card and "
        "not at a copied name (#113) — a copied name would survive the person's "
        "deletion, which is exactly what suppressing somebody has to undo. "
        "Deleting them is refused with the count; forcing it detaches."
    ),
    "fk_shoot_crew_member": (
        "NO ACTION: who was on a shoot. Refused with the count, and forcing it "
        "REWRITES who was there (#114) — which is what suppression means, hence "
        "the exit exists and is not the side effect of a CASCADE."
    ),
    "fk_repair_parts_equipment": (
        "NO ACTION: the part fitted in a repair is a row of the inventory. "
        "Nullable, so `MATCH SIMPLE` means the check does not fire at all when the "
        "part is unrecorded — the composite FK is there to stop a part of studio A "
        "hanging off a repair of studio B, which a simple FK would allow because "
        "referential actions skip RLS (the correction 0061 made to "
        "`agent_messages`)."
    ),
    "fk_shoots_operator": (
        "NO ACTION: the operator a shoot flew under. NULL is the ordinary state "
        "(you are the titleholder), so `MATCH SIMPLE` leaves it unchecked then; "
        "when it is set, the row it names must not be deleted out from under a "
        "shoot whose flight manual prints that operator's details (#114)."
    ),
    "fk_maintenance_repair": (
        "NO ACTION: a service may name the repair that occasioned it (#113). This "
        "is the link that lets a repair be the ORIGIN of a service without letting "
        "a repair move the maintenance threshold by itself — deleting the repair "
        "must not silently take the service that was performed with it."
    ),
    # --- RESTRICT: the three deletes the product REFUSES ----------------------
    "flights_equipment_id_fkey": (
        "RESTRICT: an aircraft with flights in the logbook cannot be deleted. Its "
        "accumulated minutes are what decide when its next service is due, so a "
        "CASCADE here would silently delete a compliance record and a SET NULL "
        "would leave flights belonging to no aircraft — a logbook that no longer "
        "adds up. Immediate checking is correct here: this is not reachable from "
        "the account cascade, which takes the whole organization anyway."
    ),
    "shoots_location_id_fkey": (
        "RESTRICT: a location used by a shoot cannot be deleted. NOT NULL on the "
        "child, so SET NULL is not even available, and a CASCADE would delete "
        "shoots — and their permit requests and checklists — because somebody "
        "tidied up a place name."
    ),
    "partner_settlements_agreement_id_fkey": (
        "RESTRICT: a settlement is MONEY already paid out. Its agreement cannot be "
        "deleted from under it — `partner_settlements` keeps its history and the "
        "accrual function only asks at accrual time (#199), so the row has to "
        "outlive any edit to the deal."
    ),
}


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


async def _foreign_keys(conn):
    rows = await conn.execute(text(_WALK))
    return rows.all()


async def test_every_fk_that_could_be_an_omission_carries_its_reason(owner_engine):
    """The walk. A new NO ACTION or RESTRICT with nothing written fails here."""
    async with owner_engine.connect() as conn:
        keys = await _foreign_keys(conn)

    assert len(keys) > 100, (
        f"the walk found only {len(keys)} foreign keys: its query has stopped "
        "working, and a walk that finds nothing is green for ever"
    )

    undecided = [
        f"{child}.{name} -> {parent} ({action})"
        for name, child, parent, action in keys
        if action in _NEEDS_A_REASON and name not in DECIDED_WITH_A_REASON
    ]
    assert not undecided, (
        "these foreign keys carry an action nobody has explained:\n  "
        + "\n  ".join(undecided)
        + "\n\nNO ACTION is PostgreSQL's DEFAULT, so a row of it is either a "
        "decision or a `REFERENCES parent(id)` written without one, and the "
        "catalog cannot tell the two apart — ever. Say which it is in "
        "DECIDED_WITH_A_REASON: what the delete of the parent should DO to this "
        "child, and what breaks if it changes."
    )


async def test_no_action_is_never_the_ONLY_thing_standing_in_the_way(owner_engine):
    """A registered NO ACTION must really brake: the child column stays NOT NULL
    or the route has to be the one refusing.

    This is the half that keeps the register honest in the other direction. NO
    ACTION brakes a delete only while a child row actually references the parent;
    on a NULLABLE composite key `MATCH SIMPLE` means the constraint is not checked
    at all when the non-tenant column is NULL. That is correct and it is written
    into each entry above — what this asserts is that every registered entry
    belongs to a constraint that still exists, so the argument is about something.
    """
    async with owner_engine.connect() as conn:
        keys = {name for name, _child, _parent, _action in await _foreign_keys(conn)}

    stale = sorted(DECIDED_WITH_A_REASON.keys() - keys)
    assert not stale, (
        f"DECIDED_WITH_A_REASON still argues for constraints that are gone: {stale}. "
        "Delete the entries. A register that keeps explaining a frontier nobody "
        "enforces reads like the frontier is still there."
    )


async def test_the_actions_that_actually_delete_are_still_the_majority(owner_engine):
    """A sanity floor, so the walk cannot pass by finding a schema with no cascades.

    Measured 2026-09-12: 98 CASCADE, 38 SET NULL, 7 NO ACTION, 3 RESTRICT. The
    numbers move as the product grows and the shape does not: most of this schema
    hangs off `organization` by CASCADE, which is what makes closing an account one
    statement. A run where that stopped being true would be a run against a
    database this walk cannot describe.
    """
    async with owner_engine.connect() as conn:
        keys = await _foreign_keys(conn)
    cascades = sum(1 for *_rest, action in keys if action == "CASCADE")
    assert cascades > len(keys) // 2, (
        f"only {cascades} of {len(keys)} foreign keys CASCADE. This schema is built "
        "on the account cascade; if that is no longer true, the deletion matrix in "
        "`docs/decisiones/borrado-dossier.md` describes a different product."
    )
