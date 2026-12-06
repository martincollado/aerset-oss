# SPDX-License-Identifier: AGPL-3.0-or-later
"""Features switched on PER ACCOUNT from the panel (issue #341, migration 0149).

A feature here is not a plan capability (`entitlements.py` sells those) and not a
studio setting: it is an experimental view the owner opens to one PERSON at a time
from the back office, and closes the same way. Today there is one, «Rodando»
(`LIVE_MODE`): the live view of the day of a shoot.

The vocabulary is written three times — `FEATURES` here, the `CHECK` of migration
0149 (`_VOCABULARY`) and the panel's screen — and `test_user_features.py` crosses
them, because a feature the database refuses is a switch that 500s and a feature
the screen does not know is a switch nobody can press.

The API reads a person's switches under their own `app.user_id` (the RLS policy of
0149 answers one row: theirs), and a missing row means OFF. A forgotten context is
also zero rows, i.e. OFF: the side that fails closed for an experimental view.
"""

from __future__ import annotations

#: «Rodando»: `GET /v1/shoots/{id}/live`, the shoot sessions and the alerts on the
#: traffic layer. Refused with 403 `live.not_enabled` without it.
LIVE_MODE = "live_mode"

#: Every feature the panel can switch on, in the order its screen lists them.
FEATURES: tuple[str, ...] = (LIVE_MODE,)
