# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each metered action actually cost, not just that it happened.

`usage_events` counted events. Counting is enough to enforce a monthly cap and
useless for knowing whether a customer is profitable: two assistant answers can
differ by two orders of magnitude in tokens, and a plan priced on "100 queries"
is priced on a number that does not correlate with the bill.

## Nano-euros

`cost_nanoeuros` is a BIGINT of nano-euros (1e-9 €), not cents and not a float.

Measured on a real call: 9 input tokens and 185 output tokens, about 0.0004 €.
**In cents that is zero.** A thousand of them is still zero, and the dashboard
would report a product that costs nothing to run right up until the card is
charged. Micro-euros would not be enough either — a short prompt genuinely costs
single-digit nano-euros. Floats are out because money in floats drifts.

## Why the prices are frozen onto the row

`unit_prices` stores what the model charged **at the time of the call**. Vendor
prices change, and recomputing history against today's table would silently
rewrite last quarter's margin. A cost is a fact about a moment.

## Reasoning tokens have their own column

The vendor reports the visible answer and the reasoning separately and bills
both as output. On that measured call the answer was 1 token and the reasoning
184 — billing on the answer alone undercounts by 99%. Kept as its own column so
the split is visible in the data, not buried in a sum nobody can decompose.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable throughout: rows written before this migration have no cost, and
    # a default of 0 would state a fact we do not have. "Unknown" and "free" are
    # different answers and only one of them is safe to sum.
    op.add_column("usage_events", sa.Column("model", sa.String(60)))
    op.add_column("usage_events", sa.Column("input_tokens", sa.Integer))
    op.add_column("usage_events", sa.Column("output_tokens", sa.Integer))
    #: Billed as output. Its own column so the 99% share it took on a measured
    #: call is visible rather than folded into a total.
    op.add_column("usage_events", sa.Column("reasoning_tokens", sa.Integer))
    op.add_column("usage_events", sa.Column("cost_nanoeuros", sa.BigInteger))
    #: The price table as it stood for THIS call. History must not move when the
    #: vendor reprices.
    op.add_column("usage_events", sa.Column("unit_prices", JSONB))

    # The question this table exists to answer is "what did this tenant cost me
    # this month", so the index is on the pair that asks it.
    op.create_index("idx_usage_events_tenant_month", "usage_events", ["tenant_id", "created_at"])


def downgrade() -> None:
    op.drop_index("idx_usage_events_tenant_month", table_name="usage_events")
    for column in (
        "unit_prices",
        "cost_nanoeuros",
        "reasoning_tokens",
        "output_tokens",
        "input_tokens",
        "model",
    ):
        op.drop_column("usage_events", column)
