# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SHORT code of a piece of kit — what its printed QR carries (issue #371, 0157).

## Why a second identifier exists at all

The label of #281 encodes `<origin>/studio/equipo?pieza=<uuid>`: 79 bytes on
production's origin, a version-5 symbol (37 x 37 modules). A QR stuck on a battery
has to stay small, and at a fixed printed width every module it does not need is
a module that gets BIGGER — i.e. readable from further away and with a worse
camera. `<origin>/q/<code>` is 32 bytes: version 3 at level M (29 x 29).

## The alphabet, and why seven characters

Crockford's base32 (`0-9` and `A-Z` without `I L O U`): no letter that reads as a
digit, no `U` to spell words with, and DECODING folds what a person types —
lower case, `I`/`L` → `1`, `O` → `0`, hyphens and spaces dropped — so a code
copied off a scuffed label by hand still lands. It is also printed under the
symbol for exactly that case: the camera that will not focus.

**Seven characters = 35 bits = 34 359 738 368 codes.** Short enough to type off a
label, and on `https://app.aerset.com` the whole payload is 32 bytes, which is a
version-3 symbol at level M (42 bytes of room, so even a laptop's
`http://localhost:4321` fits the same version). A random draw over 35 bits with a
million pieces on the platform collides about once per 34 000 new pieces; the
unique index catches it and the insert draws again (`routes/equipment.py`).
The code is not a secret and does not need to be one: it is
looked up UNDER RLS, so somebody else's code answers the same neutral 404 as a code
nobody has, and guessing one's own codes buys nothing. What it must be is unique
across the whole platform (an index says so) and not sequential (a random draw in
the database, `app_new_equipment_code()`, 0157).

The same alphabet and the same folding live in
`packages/live-core/scan.ts` for the two clients that read a scanned code; the
fixture `packages/live-core/fixtures/equipment_codes.json` is run by both test
suites, so the two halves cannot disagree about a code.
"""

from __future__ import annotations

import re

#: Crockford's base32, in its canonical order. The migration carries a literal copy.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

#: How long a code is. The `CHECK` of 0157 and `scan.ts` say the same.
CODE_LENGTH = 7

#: The shape a STORED code has: exactly `CODE_LENGTH` characters of `ALPHABET`.
CODE_PATTERN = re.compile(rf"^[{ALPHABET}]{{{CODE_LENGTH}}}$")

#: The URL path a label opens: `<origin>/q/<code>`.
SHORT_PATH = "/q/"

_FOLD = str.maketrans({"I": "1", "L": "1", "O": "0"})
_NOISE = re.compile(r"[\s\-]+")


def normalize(raw: str | None) -> str | None:
    """A code as it is stored, from what somebody typed or scanned — or `None`.

    Upper case, hyphens and spaces out, `I`/`L` read as `1` and `O` as `0`
    (Crockford's decoding). Anything else outside the alphabet, or a length that
    is not `CODE_LENGTH`, is `None`: the caller answers that with the SAME neutral
    404 as a code nobody has, so a malformed code cannot be told from a foreign one.
    """
    if not raw:
        return None
    folded = _NOISE.sub("", raw).upper().translate(_FOLD)
    return folded if CODE_PATTERN.match(folded) else None
