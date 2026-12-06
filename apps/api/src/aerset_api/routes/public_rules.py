# SPDX-License-Identifier: AGPL-3.0-or-later
"""The GLOBAL permit catalogue, with no session. Wave 83.

The owner's observation is the premise: more of the traffic that matters now
arrives through an assistant than through a search box. Measured against
`https://lowlevel.studio` on 2026-09-13, before this existed: the catalogue —
the one genuinely unique, citable thing this product maintains — had **no public
address at all**. `/normativa` answered 404, and the only way to see a rule was
to be inside `/studio`. So an assistant asked «¿qué hay que comunicar para volar
un dron en ciudad en España?» had nothing of ours to quote, and answered from
whatever it had crawled.

This route is the other half of `routes/stats.py`. That one publishes how MANY
rules there are; this one publishes WHICH, with the provenance each row already
carries since migration 0064.

## Only `tenant_id IS NULL`, and it is the whole security argument

A tenant's own rules are that tenant's compliance work, sometimes bought with
the plan that allows them (`custom_permit_rules`). They are not in this answer
and cannot be: the `WHERE` names `tenant_id IS NULL` explicitly rather than
relying on RLS to hide the rest. RLS is the belt — `permit_rules` has it enabled
and the anonymous context sees only the global rows — and this is the braces,
because a route with no principal is the worst place to find out which of the two
was doing the work. `active = true` as well: a rule we have retired must not be
quoted back at us for years by something that crawled it once.

## Cached five minutes, exactly like `/public/stats`

Same reason, said there: this is now one of the most-crawled addresses we have,
and nineteen named crawlers plus a `/llms.txt` that reads the same data means a
crawl must not turn into a query per hit. Five minutes is short enough that
correcting a rule shows up while somebody is still looking at it.

## `conditions_text`: Spanish, composed HERE, and deliberately not the studio's words

The engine's condition keys (`permits.engine.KNOWN_CONDITION_KEYS`) are
identifiers, and printing `unmarked_drone_over_250g` at a stranger is what wave
66 already fixed once on the studio screen. That screen names them from the
message catalogue (`copy.conditions.*`, two languages) and
`test_condition_labels_web.py` keeps that table the ONLY one in the web tree —
so this text cannot be written there without breaking a guard, and should not be:
the two audiences are different. `/studio/normativa` labels a form field for a
customer who already knows what a trámite is; this labels a row for somebody who
arrived from a search engine and may not. Hence full sentences here
(«en entorno urbano») against labels there («Entorno»).

`test_public_rules_conditions.py` crosses this table against the engine's set in
both directions, so an eighth condition cannot arrive unnamed — the same cross
the studio table already has.

## The i18n frontier (#226, decision 3 of the owner)

**Spanish only, and that is not a phase.** «La normativa alemana es OTRA
normativa»: this catalogue quotes articles of RD 517/2024 and of Reg. (UE)
2019/947, and a translated rule reads perfectly while describing nobody's
obligation anywhere. So the payload carries no `locale` parameter — not «not
yet», but because there is nothing here a language could select — and the pages
that render it (`/normativa`, `/normativa/<code>`) exist under no `/en/` prefix.
`test_i18n_frontier.py` holds the module side of that; `test_agent_surfaces.py`
holds the route side.

## The product ADVISES; it never grants permission (#223)

Nothing in this module composes a verdict. It publishes what the catalogue
stores and it publishes the two fields that say how much to trust the number
(`lead_time_verified`, `lead_time_note`), because «un plazo legal no lo decide un
modelo de lenguaje» and an agent quoting a lead time needs to be able to see
whether anybody checked it. The licence line of `/public/rules.json` says the
same thing in the place a dataset consumer reads.

## Who can (issue #186 audit)

Nobody: it carries no principal. Global reference data, published on purpose.
"""

import time
from typing import Any

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.community.context import set_user_context
from aerset_api.deps import DbSession

router = APIRouter(tags=["public-rules"])

#: Same TTL and same reason as `routes/stats.py::TTL_SECONDS`.
TTL_SECONDS = 300

#: What this process's own cache is WORTH TO EVERYBODY ELSE (wave 84c).
#:
#: Measured on 2026-09-14: every `/v1/public/*` route answered with **no
#: `Cache-Control` at all**. That is not neutral — a response with no freshness
#: information is one every shared cache has to guess about, and the callers of
#: this particular route are the ones that ask in a loop: `apps/mcp` on behalf of
#: an assistant, the crawlers `robots.txt` invites by name, and `/normativa`
#: itself, which renders server-side on every hit.
#:
#: The number is `TTL_SECONDS` and not a bigger one on purpose: it is exactly how
#: stale THIS process will let its own copy get, so promising anybody else more
#: than that would be publishing a freshness we do not keep ourselves. The web
#: already sends `public, max-age=600` on `/robots.txt`, `/llms.txt` and the
#: sitemap index with the same argument.
#:
#: **It goes on this route and NOT on `public_regulation.requirements`**, and the
#: line is the one `geo.py` already drew: a catalogue is a document, a
#: requirements answer is the verdict somebody is about to fly on, and a verdict
#: is not something to hand a shared cache.
CACHE_CONTROL = f"public, max-age={TTL_SECONDS}"

_cache: dict[str, Any] = {"at": 0.0, "data": None}

#: The licence of THIS dataset, and the boundary of what it covers.
#:
#: Two different things travel in one answer and conflating them would be the
#: mistake: the CATALOGUE — which rules exist, how they are coded, what conditions
#: they fire on, what we verified and when — is our editorial work and is given
#: away under CC BY 4.0, because being cited with a link is the entire point of
#: this route. The SOURCES it points at are the BOE's and the EU's, and those are
#: not ours to relicense; `source_url` is a pointer for exactly that reason. What
#: this route never does is republish the official text.
LICENCE = "CC-BY-4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/deed.es"
ATTRIBUTION = "Aerset — https://aerset.com/normativa"

#: What every condition the engine evaluates is called, in a sentence.
#:
#: The keys are `permits.engine.KNOWN_CONDITION_KEYS` and the cross is in
#: `test_public_rules_conditions.py`. Written so that joining them with « y »
#: produces a readable clause: «Aplica cuando el vuelo es en entorno urbano y con
#: aeronave de 250 g o más».
_CONDITION_PHRASES: dict[str, str] = {
    "environment": "el vuelo es en {values}",
    "in_ctr": "el punto está dentro de un CTR",
    "near_aerodrome": "el punto está en el entorno de un aeródromo",
    "in_protected_area": "el punto está dentro de un espacio natural protegido",
    "is_night": "el vuelo es nocturno",
    "min_weight_g": "la aeronave pesa {value} g o más",
    "unmarked_drone_over_250g": ("la aeronave no lleva marcado de clase EASA y pesa 250 g o más"),
    # Wave 92. The values are the engine's own words (`A2`, `SPECIFIC`,
    # `CERTIFIED`) and `_SUBCATEGORY_WORDS` says them.
    "subcategory": "la operación cae en {values}",
}

#: The subcategory values, in words — the second vocabulary `{values}` can take.
#: `A1`/`A2`/`A3` are what the regulation calls them; the other two are ours for
#: «the open category does not reach this» (art. 8.2 b and c).
_SUBCATEGORY_WORDS: dict[str, str] = {
    "A1": "la subcategoría A1",
    "A2": "la subcategoría A2",
    "A3": "la subcategoría A3",
    "SPECIFIC": "la categoría específica",
    "CERTIFIED": "la categoría certificada",
}

#: The stored enum values of `environment`, in words. They are VALUES and not
#: copy — `URBAN` is what the column holds — so printing them raw is what wave 66
#: found on the studio screen and what this table exists to avoid here.
#:
#: The five members of `enums.Environment`, crossed against it by
#: `test_public_rules_conditions.py`. The words are FULLER than the studio's
#: dropdown (`forms.ts::ENVIRONMENTS` says «Urbano», a label under a field
#: heading); here they have to survive on their own inside a sentence a stranger
#: reads, so they carry the noun.
_ENVIRONMENT_WORDS: dict[str, str] = {
    "URBAN": "entorno urbano",
    "RURAL": "entorno rural",
    "COASTAL": "la costa",
    "INDUSTRIAL": "entorno industrial",
    "PROTECTED_NATURAL": "un espacio natural protegido",
}

#: Which word list fills `{values}` for each key that carries one.
_VALUE_WORDS: dict[str, dict[str, str]] = {
    "environment": _ENVIRONMENT_WORDS,
    "subcategory": _SUBCATEGORY_WORDS,
}


def conditions_in_words(conditions: dict[str, Any]) -> str:
    """The conditions of a rule as one Spanish clause.

    An empty dict is «siempre», which is what `rule_applies` does with it: no
    predicates means the rule is unconditional. Saying «sin condiciones» would
    read as «nothing is known about when it applies», which is the opposite.

    An UNKNOWN key falls back to the raw key on purpose, exactly like the studio
    screen's `describe()`: louder than a blank, and it is the string somebody
    transcribes when they come to ask about it. What makes the fallback
    unreachable for a key the engine ships with is the test, not this function.
    """
    if not conditions:
        return "Siempre: este trámite no depende de dónde ni cuándo se vuele."

    parts: list[str] = []
    for key, value in conditions.items():
        phrase = _CONDITION_PHRASES.get(key)
        if phrase is None:
            parts.append(key)
            continue
        if "{values}" in phrase:
            vocabulary = _VALUE_WORDS.get(key, {})
            words = [vocabulary.get(str(v), str(v)) for v in value]
            parts.append(phrase.format(values=" o ".join(words)))
        elif "{value}" in phrase:
            parts.append(phrase.format(value=value))
        else:
            parts.append(phrase)

    # A Spanish enumeration: commas and a final «y». This is read and never parsed
    # — the raw predicates travel in `conditions` for whoever wants to compute.
    clause = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} y {parts[-1]}"
    return f"Aplica cuando {clause}."


class PublicRule(BaseModel):
    """One global rule, as anybody may read it.

    The field names are the COLUMN names of `permit_rules` and not a shape of
    their own, which is the same decision `routes/stats.py` writes down about its
    nine Spanish keys — except the other way round, because these are not copy
    for a screen: they are the names the catalogue, the engine, the studio API
    (`api.ts::PermitRule`) and the flight manual already use. A public dataset
    that renamed them would be a second vocabulary for the same table.

    `checklist_label` is NOT published, and it is the only field left out. It is
    the line the operator ticks off on their own checklist inside the product —
    interface of the studio rather than a fact about the regulation — and a
    dataset carrying it would invite somebody to read a tick box as an
    obligation.
    """

    code: str
    title: str
    #: The organism that demands it. `""` where the catalogue does not name one.
    authority: str
    #: Markdown. Quotes articles; printed as it arrives, never rewritten.
    description_md: str | None
    #: An impediment rather than a procedure: nothing to file.
    blocking: bool
    lead_time_days: int | None
    #: Was the NUMBER above checked against `source_url`, or is it still our
    #: planning cushion? False is the normal state of a new rule.
    lead_time_verified: bool
    #: Spanish. On a verified rule it names the article; on an unverified one it
    #: says what was looked for and what turned up instead.
    lead_time_note: str | None
    source_url: str | None
    #: The day a human last checked this row against that source.
    reviewed_at: str | None
    #: The raw predicates, for whoever wants to compute with them.
    conditions: dict[str, Any]
    #: The same predicates as one Spanish sentence, for whoever wants to read them.
    conditions_text: str
    country: str


class PublicRules(BaseModel):
    """The catalogue, plus what a consumer has to be told about it."""

    #: ISO date of the most recent `reviewed_at` in the set, or `None`. It is
    #: what the sitemap uses as `<lastmod>` for `/normativa`, so the index does
    #: not have to claim a freshness nobody measured.
    reviewed_through: str | None
    licence: str
    licence_url: str
    attribution: str
    #: The sentence a dataset consumer has to read before quoting a row. It is in
    #: the payload and not only in the docs because a payload is what gets piped
    #: into something else — nobody reads the docs of a JSON they curl.
    notice: str
    rules: list[PublicRule]


#: The catalogue's own rows and nothing else. `tenant_id IS NULL` is written out
#: rather than left to RLS — see the header.
_QUERY = text("""
    SELECT code, title, authority, description_md, blocking,
           lead_time_days, lead_time_verified, lead_time_note,
           source_url, reviewed_at, conditions, country
      FROM permit_rules
     WHERE tenant_id IS NULL
       AND active = true
     ORDER BY sort, code
""")

NOTICE = (
    "Este catálogo ORIENTA; no concede permisos y no es asesoramiento legal. "
    "Cita cada regla con su `source_url` y su `reviewed_at`: sin fecha, una regla "
    "no dice nada. Con `lead_time_verified: false` el plazo NO está comprobado "
    "contra la fuente y `lead_time_note` dice qué se buscó. Lo que consta en "
    "nuestras fuentes no es lo que existe en el mundo: la forma correcta es «en "
    "nuestras fuentes no consta X», nunca «no hay X»."
)


async def _load(session: DbSession) -> PublicRules:
    """The catalogue, from the database, cached."""
    now = time.monotonic()
    cached = _cache["data"]
    if cached is not None and (now - _cache["at"]) < TTL_SECONDS:
        return cached

    # Explicit, for the reason `routes/stats.py` writes down: on a pooled
    # connection, not setting the context inherits whoever used it last, and «the
    # public catalogue depends on who happened to hit the API before you» is the
    # kind of bug that never looks like one.
    await set_user_context(session, None)

    rows = (await session.execute(_QUERY)).mappings().all()
    rules = [
        PublicRule(
            code=row["code"],
            title=row["title"],
            authority=row["authority"],
            description_md=row["description_md"],
            blocking=row["blocking"],
            lead_time_days=row["lead_time_days"],
            lead_time_verified=row["lead_time_verified"],
            lead_time_note=row["lead_time_note"],
            source_url=row["source_url"],
            reviewed_at=row["reviewed_at"].isoformat() if row["reviewed_at"] else None,
            conditions=row["conditions"] or {},
            conditions_text=conditions_in_words(row["conditions"] or {}),
            country=row["country"],
        )
        for row in rows
    ]
    dates = [r.reviewed_at for r in rules if r.reviewed_at]
    data = PublicRules(
        reviewed_through=max(dates) if dates else None,
        licence=LICENCE,
        licence_url=LICENCE_URL,
        attribution=ATTRIBUTION,
        notice=NOTICE,
        rules=rules,
    )
    _cache["data"] = data
    _cache["at"] = now
    return data


@router.get("/public/rules", response_model=PublicRules)
async def public_rules(response: Response, session: DbSession) -> PublicRules:
    """The global permit catalogue. No session, cached five minutes."""
    response.headers["Cache-Control"] = CACHE_CONTROL
    return await _load(session)


@router.get("/public/rules.json", response_model=PublicRules)
async def public_rules_dataset(response: Response, session: DbSession) -> PublicRules:
    """The SAME answer, at the address a dataset consumer guesses.

    Two addresses and one handler, and the duplication is deliberate rather than
    lazy: `/v1/public/rules` is the route the web reads, and `.json` is what
    somebody who was handed a link in a `/llms.txt` types. Making the second one a
    redirect would break exactly the client that matters here — a `fetch` in a
    tool that does not follow one — and making it a different shape would be two
    datasets to keep in step.

    FastAPI sees `.json` as an ordinary path segment, so there is no content
    negotiation to get wrong. Registered AFTER the route above for the reason
    `test_route_precedence.py` exists: within one router, a literal path cannot
    shadow another literal path, but the ordering is kept anyway so this file does
    not have to be the exception to a rule this repository lost twelve days to.
    """
    response.headers["Cache-Control"] = CACHE_CONTROL
    return await _load(session)
