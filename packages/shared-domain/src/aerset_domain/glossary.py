# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Spanish -> Spanish bridge to the one passage ENAIRE sends drone operators to (issue #489).

On 2026-10-19 ENAIRE relabelled ALL its natural spaces (1.814, `ENP/ENP_APP_Local_V4`
layer 0) and ZEPA (1.321, layer 1) as an *informative zone, «Datos NO AIP»*, with
the same `REMARKS_TXT` on the 3.135: «No implica la restricción o autorización
para el sobrevuelo […] está prohibido dar muerte, dañar, molestar o inquietar
intencionadamente a los animales silvestres […] conforme al artículo 54.5 de la
Ley 42/2007». The owner put that Ley into the corpus for that reason (#478) and
then measured, in stg and in pro, that it does not come out:

| query                                                      | chunk of art. 54.5 | top 6 |
|------------------------------------------------------------|--------------------|-------|
| «Ley 42/2007 artículo 54.5»                                | 0,196 · position 3 | in    |
| «¿Puedo volar un dron en una ZEPA?»                        | 0,405 · position 1.449 | out |
| «¿Necesito autorización para volar sobre un parque natural?» | 0,400 · position 1.712 | out |
| «molestar o inquietar a los animales silvestres con un dron» | 0,316 · position 34 | out |

## What the measurement said, and it is not the chunk

The heading is right (since `CHUNKER_VERSION` 3 the chunk opens with `Artículo
54. Garantía de conservación de especies autóctonas silvestres.`), there is one
embedding per chunk (no parent/child), the callers apply no distance threshold,
and neither the per-document cap nor the fusion could have hidden it: for the
last query it is not even inside the 30 rows `retrieve` fetches. Cleaning the cut
(the chunk is 927 characters of which one third is the end of art. 54.4) moves
the ZEPA question from 0,405 to 0,396 and the third from 0,316 to 0,288.

**It is vocabulary.** The article says nothing about drones, flying, ZEPA or
parks; the question says none of what the article says. The embedding of «dron
en una ZEPA» sits next to the documents that talk about drones AND protected
areas (MITECO's criteria, AESA's zone guide, RD 1180/2018 art. 19), which are
rightly closer, and 54.5 is a different kind of text, about animals. «Con un
dron» is what pushes the literal text out: without it the same sentence ranks 1.

## The rule that decides what gets in here

It is the rule of `crosslingual.py` turned around: that dictionary admits a term
whose authoritative source is in ENGLISH; this one admits a term **an official
source ties to a passage**. Not «what may be useful», not «what a model would
associate»: a pointer that an official text already draws. Today there is one,
and its tie is ENAIRE's own `REMARKS_TXT`:

- the NAMES of the spaces it applies that remark to (ZEPA, espacios naturales
  protegidos, and the categories Ley 42/2007 art. 30 and the Red Natura 2000 chapter
  give them: parques, reservas naturales, ZEC...), and
- the wildlife vocabulary of the article itself (`animales silvestres`, `fauna
  silvestre`), because the third question above has no space name and still asks
  for 54.5.

What the expansion says is **the norm's own sentence** (`ART_54_5`), never a
summary of it and never a verdict. That is what separates this from the rejected
rewriting by a model (#218), which INVENTED scope: here nothing is generated, the
text is fixed, auditable and quoted from the consolidated BOE
(BOE-A-2007-21490), and `test_glossary_corpus.py` checks against the corpus that
it appears in a chunk word for word.

What does NOT get in, because the temptation to widen this is the only way to
break it:

- **Generic vocabulary** (`dron`, `volar`, `autorización`, `permiso`, `fauna`,
  `aves`, `naturaleza`). They name no space and no article; they would fire on
  questions that are answered well and add noise to them.
- **A trigger that is not a name**: `zona`, `parque` on its own (a theme park is
  not a space) or `natural`.
- **Another article**. A second pointer needs its own official tie and its own
  measurement against the bench; it is added as a second entry, with its test.

## How it is used, and the cost of being wrong

`retrieve` embeds the sentence as one more variant in the SAME
`batchEmbedContents` (22 tokens, measured) and it does NOT fuse it like the English
one. The answer to the query is computed exactly as before, and the glossary only
brings a GUEST: the first passage of its own ranking (`MAX_PASSAGES`), which takes
ONE place of the six, the last one of the answer. Three decisions, measured over
the twelve questions that fire it (stg and pro, 2026-10-19):

- **Fused whole, its list is dominated by the rest of Ley 42/2007** (art. 57 and
  the Red Natura chapters), which are not what was asked for, and AESA's zone guide
  dropped out of «¿Necesito autorización para volar sobre un parque natural y quién
  la concede?» — the guide the bench accepts for that very question.
- **And the place it takes is not the last one.** Displacing the sixth took out
  RD 1180/2018 art. 19 —the article that lists the restricted overflights— in six
  of the twelve. `retrieval._admit` takes the lowest passage of a document that was
  in the window twice (a second MITECO or AESA fragment) and the last one only when
  there was no repeat. Result: RD 1180 is displaced in none and the zone guide
  never loses its only place (it loses its second fragment where it had two), so
  what leaves is always a repeated voice.
- **And it goes LAST, not where its rank would put it.** Ranked, it would win the
  first place in 11 of 12 questions and it would be a fiction: it is a literal
  quote measured against its own chunk (~0,22) being compared with the distances
  of a user's query (~0,25-0,28), and distances of two different queries are not
  comparable (chapter 008). It would be citation [1] of every answer about a ZEPA,
  exactly where the verdict «está prohibido volar» is most tempting. Appended, the
  first five are the answer it had before, byte for byte.

The price of the mechanism is also written down: it only fires on its triggers
and it only brings the article that ENAIRE itself cites. **It does not decide
that flying is forbidden or allowed**: 54.5 forbids disturbing animals
INTENTIONALLY and says nothing about drones. Turning that passage into «está
prohibido volar» is the failure the bench measures (`parque-natural-autorizacion-
ley-42-2007`), and it is the model's to avoid, not this file's to prevent.
"""

from __future__ import annotations

import re

from aerset_domain.crosslingual import fold

#: The first sentence of art. 54.5 of Ley 42/2007, as the consolidated BOE prints
#: it (BOE-A-2007-21490). This string IS the passage's own text, with no heading
#: and no apartado number: `test_glossary_corpus.py` looks for it, word for word,
#: in the corpus.
#:
#: **Why the sentence alone, measured on 2026-10-19 against stg (1.024 dims,
#: `gemini-embedding-2`).** Prefixing it with the article's title makes the
#: embedding land on the article's FIRST chunk, which carries that title in its
#: own text (0,190 against 0,196 for the chunk that holds 54.5); adding «5.» makes
#: the chunk with 54.5 and the one with its continuation tie at 0,1396. The bare
#: sentence puts the chunk with 54.5 first (0,223) with the next one, art. 57,
#: 0,008 behind.
ART_54_5 = (
    "Queda prohibido dar muerte, dañar, molestar o inquietar intencionadamente "
    "a los animales silvestres"
)

#: How many passages of the expansion's own ranking enter the fusion. ONE, on
#: purpose and measured: see the module header.
MAX_PASSAGES = 1

#: Terms (already folded: lowercase and without accents) that point to `ART_54_5`.
#:
#: **Widening this is a decision, not maintenance.** The header says what may be
#: here. Plurals are written out because matching is by word and never by
#: substring: `zepa` does not match inside `zepas`, and that is the point.
ART_54_5_TERMS: tuple[str, ...] = (
    # --- The spaces ENAIRE puts the remark on ---------------------------------
    "zepa",
    "zepas",
    "zona de especial proteccion para las aves",
    "zonas de especial proteccion para las aves",
    "espacio natural protegido",
    "espacios naturales protegidos",
    "espacio protegido",
    "espacios protegidos",
    # --- Their categories (Ley 42/2007 art. 30 and the Red Natura 2000 chapter) --
    "red natura 2000",
    "parque natural",
    "parques naturales",
    "parque nacional",
    "parques nacionales",
    "reserva natural",
    "reservas naturales",
    "zona de especial conservacion",
    "zonas de especial conservacion",
    # --- The wildlife vocabulary of the article itself -------------------------
    "animales silvestres",
    "fauna silvestre",
)

#: One pattern for all of them, by word boundary and from longest to shortest so
#: that `zonas de especial proteccion para las aves` is read as one term.
_PATTERN = re.compile(
    r"\b(?:"
    + "|".join(re.escape(t) for t in sorted(ART_54_5_TERMS, key=len, reverse=True))
    + r")\b"
)


def glossary_terms(query: str) -> str | None:
    """The passage this query should also be searched against, or `None`.

    **`None` is the normal answer and it is what makes this cheap**: the caller
    takes exactly the path it took before, with no second vector and no second
    search. It never returns an empty string, for the reason `english_terms`
    does not either.
    """
    return ART_54_5 if _PATTERN.search(fold(query)) else None
