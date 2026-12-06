# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every metered action costs us, to the nano-euro.

The goal is being profitable from day one, which means knowing the margin on a
single user before the invoice arrives — not reconciling a cloud bill at the end
of the month against a number nobody can break down.

## Nano-euros, and why cents would have made this useless

**One assistant answer costs a fraction of a cent.** Measured on a real call:
9 input tokens, 185 output tokens, about 0.0004 €. Stored in cents that rounds
to zero. Store a thousand of them and the month's cost is still zero, and the
dashboard says the product is free to run right up until the card is charged.

So the unit is the **nano-euro** (1e-9 €) as an integer. Integers because money
in floats drifts, and nano rather than micro because a short prompt genuinely
costs single-digit nano-euros and micro would round *that* to zero too. A bigint
holds billions of calls without coming near its ceiling.

## Reasoning tokens are the trap

Gemini reports `candidates_token_count` (the visible answer) and
`thoughts_token_count` (the reasoning) SEPARATELY, and **both are billed as
output**. On that measured call the answer was 1 token and the reasoning was
184. Billing on `candidates_token_count` alone would have undercounted the real
cost by 99% — silently, with every number in the product looking healthy.

`total_token_count` is not a substitute either: it lumps input and output
together, and they have different prices.

## A list price is not a measurement, and three have already been wrong here

OCR cost DOUBLE what Google documents per page (532 tokens against 258), the
sketch 32% MORE than its advertised per-image price, and the embedding of a
query —the last thing measured, issue #145— came out BELOW what anybody would
have assumed, because what gets embedded is not the user's question but the
shorter rewrite the model writes. The lesson is not that the brochure
exaggerates nor that it falls short: it is that **the brochure does not talk
about this product**, and the only way to know is to count a real call. That is
why every measured constant in this file carries its sample and its date beside
it.

## The prices are curated, not authoritative

Same rule this codebase already applies to permit lead times: a figure we copied
from a vendor page carries the date we read it and the URL we read it from, and
a stale price is a wrong margin. `PRICES_REVIEWED_AT` is what makes that
checkable instead of assumed.
"""

import math
import re
from dataclasses import dataclass

#: Nano-euros in one euro. The storage unit for every cost in this module.
NANO = 1_000_000_000

#: When the prices below were last checked against the vendor's own page, and
#: where. Treat anything older than a couple of months as suspect: model pricing
#: moves, and a stale number here is a margin that is wrong everywhere.
PRICES_REVIEWED_AT = "2026-12-04"
#: 2026-12-04, against the INVOICE this time (detailed billing export in
#: BigQuery, issue #610), not a page: Vertex EU bills the Gemini list figures in
#: euros one for one (`ModelPrice.eur_per_usd`) and cached input at 10 % for the
#: Flash rows, 5 % for 4 Argon (`cached_input_ratio`). It bills NO promo: the
#: 0.75/3.75 of the page is the Gemini API's, not Vertex's. Measured on one real
#: assistant turn in stg (15.524 in, 3.817 of them cached, 181 out): 0,0194 €
#: billed; the table said 0,0227 € before this change and says 0,0195 € after.
#: Re-read item by item on 2026-11-14, against each vendor's own page. **No
#: figure of an existing row changed.** What the reading found, so the next one
#: starts from here:
#:
#:   Gemini 4          **The first pass of this review MISSED them** (it checked
#:                     the rows we had, not the page against the table), and the
#:                     owner caught it on 2026-11-15. Added that day, read from
#:                     the same page: `gemini-4-carbon` and `gemini-4-argon` at
#:                     4/20 (2/10 «through November 30, 2026»; paid tier only)
#:                     and `gemini-4-hydrogen` at 1,50/7,50. `FALLBACK_PRICE`
#:                     rose with them. `gemini-decision-1` (0,10 input, zero
#:                     output) is NOT in this table on purpose: it is the
#:                     Decisions API, not `generateContent`, and a row here would
#:                     make it eligible for the assistant by its name. A review
#:                     reads the page against the table in BOTH directions.
#:   Gemini text       3.8 and 3.6 Flash match: the page now writes the 0,75/3,75
#:                     as a DATED price («through December 31, 2026», 1,50/7,50
#:                     «starting January 1, 2027») rather than a promotion; we
#:                     keep pricing at the January rate, as before. 3.5 Flash-Lite
#:                     and 3.1 Flash-Lite match. **`gemini-3.7-flash` and
#:                     `gemini-3.5-flash` are NO LONGER ON THE PAGE**: their rows
#:                     keep the last price read and cannot be re-verified. Not
#:                     retired here — `RETIRED_MODELS` records a measured 404 and
#:                     nobody has measured one — and not moved to
#:                     `PRICES_UNVERIFIED`, which would close them in the panel's
#:                     dropdown: both are the owner's call.
#:   Gemini 2.5        2.5 Pro and 2.5 Flash are marked deprecated, routed to
#:                     3.8 Flash and 3.5 Flash-Lite from 2026-12-01; their prices
#:                     were not re-read (historic rows only, see below).
#:   Gemini image      The three Nano Banana rows match. `gemini-2.5-flash-image`
#:                     is still «$0.039 per image» and now shuts down 2027-03-15.
#:   Gemini embeddings Both match (0,20 and 0,15).
#:   OpenAI            The three text and five image rows match.
#:   Geocoding         Matches: $5,00 / 1000 on the first tier, 10.000 free.
#:   Places            Unchanged: «Autocomplete Session Usage» free with no
#:                     limit, «Autocomplete Requests» $2,83 / 1000. Still not
#:                     integrated, still in `PRICES_UNVERIFIED`.
#:   OpenFreeMap       Still free, commercial use allowed, no view limits.
#:   Stripe            Matches: 1,5 % / 2,8 % + 0,25 €, Billing 0,7 %.
#:   SES               À la carte still $0,10 / 1000. AWS now also sells plans
#:                     (Essentials/Pro/Enterprise, $0,16 to 0,23 / 1000) that we do
#:                     not use.
#:   GCS               Both SKUs match, read from the billing catalogue
#:                     (effectiveTime 2026-11-14T08:00Z): Madrid storage $0,023
#:                     per GiB-month; egress $0,12 per GiB from 100 GiB (the
#:                     first 100 free), $0,11 from 1 TiB, $0,08 from 10 TiB.
#:   ElevenLabs        See `VOICE_PRICES_REVIEWED_AT`: the three voices match
#:                     the list price (the v4 launch discount is gone), and
#:                     `scribe_v2` lists at $0,20 / h against the 0,22 measured
#:                     here, which overstates and stays.
#:   USD_TO_EUR        ECB reference 2026-11-13: 1 € = 1,1052 $, i.e. 0,905 €
#:                     per dollar. 0,92 still overstates, the safe direction.
#:
#: The Gemini page moved: `ai.google.dev/gemini-api/docs/pricing` answers 301
#: to `aistudio.google.com/docs/pricing`, which is what `PRICES_SOURCE` says now.
#:
#: Re-read item by item on 2026-08-11 (FinOps review, issue #141). What changed,
#: and why this line is not bureaucracy:
#:
#:   Gemini text       OK, the six text models match.
#:   Gemini image      TWO wrong: the Lite's input (0,30 -> 0,25) and the big
#:                     one's (0,30 -> 0,50). Corrected.
#:   Gemini embeddings THEY WERE NOT THERE. `gemini-embedding-2` is what runs in
#:                     pro. Added then from the page; the TOKENS per query were
#:                     measured afterwards against the vendor (issue #145, same
#:                     day): see `MEASURED_QUERY_EMBEDDING_TOKENS`.
#:   Maps              OK then: 7 $/1000 and 10.000 free a month per account.
#:                     **WITHDRAWN on 2026-08-13** with the migration to MapLibre
#:                     + OpenFreeMap + PNOA (issue #212). See `TARIFAS_RETIRADAS`.
#:   Places            The page now marks the autocomplete session as free with
#:                     no limit. See its entry: not confirmed by hand.
#:   Stripe card       The PREMIUM one was wrong: 1,9% -> 2,8%. Corrected.
#:   Stripe Billing    OK, 0,7%.
#:   SES               OK, 0,10 $/1000.
#:   GCS               NOT RE-READ then; re-read on 2026-10-02 (ADR-060): storage
#:                     moved to Madrid ($0.023) and the egress was added.
#:
#: Plus two measurements against production, which is the part no page gives:
#: the OCR's input matches the formula to the token, and its OUTPUT was 43% below
#: (see `OCR_BILLED_OUTPUT_TOKENS`).
#:
#: What this module CANNOT assert about any of them: that it is the price Google
#: actually bills us. It is the list price. An invoice next to this file is still
#: the only real verification.
#:
#: A price here is a price that CANNOT be used to size a plan. It is kept even
#: when it is empty: a new price has to justify itself.
PRICES_UNVERIFIED: tuple[str, ...] = (
    # `storage_gb_month` was here until 2026-10-02: re-read that day from the
    # billing catalogue (see its entry) and moved to MADRID, where the bucket is.
    # Its output is billed PER IMAGE, not per million tokens, and this table only
    # knows how to express the second. It is not used; see its comment.
    "gemini-2.5-flash-image",
    # The page gave it as unlimited free on 2026-08-11, against the 2,83 $ per
    # 1000 sessions written here. Places is not integrated yet, so nobody has
    # been able to check it against an invoice. See its entry.
    "places_autocomplete_session",
)
PRICES_SOURCE = "https://aistudio.google.com/docs/pricing"

#: Assumed when converting a dollar-priced vendor to euros. A real accounting
#: system would use the settlement rate; this is a planning figure and is
#: deliberately conservative (a higher rate overstates cost, never understates
#: margin).
USD_TO_EUR = 0.92


@dataclass(frozen=True)
class ModelPrice:
    """Per-MILLION-token prices, in USD, as the vendor publishes them.

    Kept in the vendor's own units so a value can be compared to their page
    without arithmetic — the conversion to nano-euros happens once, below.
    """

    input_per_million_usd: float
    output_per_million_usd: float
    #: Free tiers exist and change. When a model is free this stays True and the
    #: computed cost is still recorded: knowing what it WOULD cost is how you
    #: find out whether the free tier is load-bearing before it disappears.
    note: str = ""
    #: Euros billed per listed dollar, when the invoice says so instead of the
    #: exchange rate. **Vertex AI in the EU region bills the Gemini list figures
    #: in euros one for one**: the detailed billing export (BigQuery, from
    #: 2026-11-01, issue #610) reads 1,485 € / 7,419 € per million for 3.8
    #: Flash regional against the 1,50 / 7,50 $ list, and the same for 3.5 Flash,
    #: 3.5 Flash Lite, 4 Argon and 4 Carbon. ONLY those rows carry it: 3.7 has no
    #: invoice line, 3.6 shows only on the Gemini API route and 4 Hydrogen only
    #: as Global (x0,898). `None` means "convert at `USD_TO_EUR`", which would
    #: understate those rows by 8 %.
    eur_per_usd: float | None = None
    #: Cached input as a fraction of the input price. Measured on the same
    #: export: 0,1484 € against 1,4847 € for 3.8 Flash (and 3.5 Flash), 0,1978
    #: against 3,9609 € for 4 Argon. 1.0, the default, prices a cached token as
    #: ordinary input, which overstates: it stays wherever no invoice line
    #: has shown the discount.
    cached_input_ratio: float = 1.0

    @property
    def eur_rate(self) -> float:
        """The euros one listed dollar of this model costs us."""
        return self.eur_per_usd if self.eur_per_usd is not None else USD_TO_EUR


#: VERIFY against `PRICES_SOURCE` before trusting a margin figure derived here.
#:
#: **Never point production at a `*-latest` alias.** It is not a version, it is a
#: moving target, and it moved: `gemini-flash-latest` resolved to 2.5 Flash when
#: this table was written and to 3.6 Flash by 2026-08-01 — 5x the input price and
#: 3x the output price, arriving with no deploy, no error and no log line. Every
#: margin figure computed in between was wrong by roughly 26x and looked fine.
#: The aliases stay in the table so that a stray one is priced honestly, at what
#: they cost TODAY. **They are not selectable anywhere** — since issue #99 the
#: model is chosen per plan from the panel, and `aerset_domain.model_eligibility` refuses
#: a `*-latest` name in the dropdown, on the write path and on the read path.
MODEL_PRICES: dict[str, ModelPrice] = {
    # Pinned models — what production is allowed to name.
    # 3.8/3.7/3.6 Flash: Google's page (re-read 2026-09-18,
    # ai.google.dev/gemini-api/docs/pricing) lists a PROMOTIONAL 0.75/3.75
    # "through December 31, 2026" for the three, doubling to 1.50/7.50 on
    # 2027-01-01. We price and size at the PERMANENT rate on purpose: sizing a
    # plan on a four-month promo is the brochure trap, and for counting, over is
    # the safe direction. Thinking tokens bill as output.
    #
    # 3.8 Flash was added on 2026-09-18 for the model benchmark the owner asked
    # for, and it was added at the SAME permanent rate as its two siblings rather
    # than at the promo — a row that priced one of the three differently would
    # make a benchmark rank them by whoever wrote the table, not by what they
    # cost. **It is elegible the moment it is here**: `eligible_models` asks for a
    # known price and nothing else, so this line is what puts it in the panel's
    # dropdown.
    # Gemini 4, added 2026-11-15 on the owner's decision that they be ELIGIBLE in
    # `/modelos` (no plan serves them by default: `PLAN_MODELS` is untouched).
    # Carbon and Argon are priced at the permanent 4/20 that starts 2026-12-01,
    # not at the 2/10 of the dated promo, same rule as the Flash rows below. They
    # REASON and thinking bills as output: whoever points a plan at one of them
    # re-measures CHAT_MEDIDO_SALIDA. Argon was benched on 2026-10-20 (91/105, 35 s
    # p50, about twice 3.8's cost per answer at 2/10, four times from December);
    # Carbon and Hydrogen have never been benched here.
    "gemini-4-carbon": ModelPrice(4.00, 20.00, "reasons", eur_per_usd=1.0),
    "gemini-4-argon": ModelPrice(4.00, 20.00, "reasons", eur_per_usd=1.0, cached_input_ratio=0.05),
    "gemini-4-hydrogen": ModelPrice(1.50, 7.50, "reasons"),
    "gemini-3.8-flash": ModelPrice(
        1.50, 7.50, "reasons; Vertex bills no promo", eur_per_usd=1.0, cached_input_ratio=0.10
    ),
    "gemini-3.7-flash": ModelPrice(1.50, 7.50, "promo 0.75/3.75 until 2026-12-31; reasons"),
    "gemini-3.6-flash": ModelPrice(1.50, 7.50, "promo 0.75/3.75 until 2026-12-31"),
    "gemini-3.5-flash": ModelPrice(1.50, 9.00, eur_per_usd=1.0, cached_input_ratio=0.10),
    "gemini-3.5-flash-lite": ModelPrice(0.30, 2.50, eur_per_usd=1.0),
    "gemini-3.1-flash-lite": ModelPrice(0.25, 1.50, "audio input is 0.50"),
    # OpenAI TEXT models. Priced on 2026-09-18 so a report from
    # `scripts/eval_agent.py` carried an honest euro beside the Gemini rows;
    # **eligible for the ASSISTANT since 2026-09-19 (#272)**, by the owner's
    # decision to serve both providers — `model_eligibility.provider_of` and
    # `SURFACES_A_PROVIDER_CAN_SERVE` are what admit them there and nowhere
    # else (the OCR and the storyboard have no provider seam).
    #
    # USD per million tokens, from developers.openai.com/api/docs/pricing read
    # on 2026-09-18. `FALLBACK_PRICE` deliberately stays the dearest GEMINI text
    # model: it prices what an UNKNOWN name runs into, and an unknown OpenAI
    # name is refused by the panel before it reaches a plan. If they reason,
    # `engine.usage_of` reads the count under `reasoning_tokens` and bills it as
    # output, same as Gemini's thoughts. **A response NAMES ITS SNAPSHOT**
    # (`gpt-5.4-mini-2026-03-17`, measured 2026-09-19): `dated_snapshot_base`
    # is what keeps that row priced as `gpt-5.4-mini`.
    "gpt-5.6-terra": ModelPrice(
        2.00, 12.00, "openai; assistant since #272; pricing page read 2026-09-18"
    ),
    "gpt-5.6-luna": ModelPrice(
        0.20, 1.20, "openai; assistant since #272; pricing page read 2026-09-18"
    ),
    "gpt-5.4-mini": ModelPrice(
        0.75, 4.50, "openai; assistant since #272; pricing page read 2026-09-18"
    ),
    # OpenAI IMAGE generation, BENCH-ONLY (issue #274, 2026-09-19). The vendor
    # bills the OUTPUT image by TOKENS («Image · output $30.00 / 1M» for the
    # gpt-image-2 family, «$8.00» for the 1-mini, «$32.00» for the 1.5, under
    # «Image generation models» of the same pricing page, read 2026-09-19) and
    # the prompt's TEXT as input, so they fit this table like the Nano Banana
    # rows. What the table CANNOT say is the price of an input IMAGE ($8.00 /
    # $2.50 per 1M), which the sketch never sends: a bench that sent one would
    # be underpriced here, and says so. The `gpt-image-` prefix is what
    # `_is_image_model` reads, so they sit on the storyboard surface and never on
    # the assistant's;
    # `BENCH_ONLY_MODELS` is what keeps them out of the panel's dropdown.
    "gpt-image-2": ModelPrice(5.00, 30.00, "bench-only; per output image TOKENS; read 2026-09-19"),
    "gpt-image-2.5-flare": ModelPrice(5.00, 30.00, "bench-only; read 2026-09-19"),
    "gpt-image-2.5-sunburst": ModelPrice(5.00, 30.00, "bench-only; read 2026-09-19"),
    "gpt-image-1.5": ModelPrice(5.00, 32.00, "bench-only; read 2026-09-19"),
    "gpt-image-1-mini": ModelPrice(2.00, 8.00, "bench-only; read 2026-09-19"),
    #: The next three are WITHDRAWN by the vendor since 2026-08-17
    #: (`model_eligibility.RETIRED_MODELS`): `generateContent` answers 404 «no longer
    #: available to new users», even though `models.get` still says they exist.
    #: **They stay here and they have to stay**: a `usage_events` row that used
    #: them in July is priced with the model that served it, and removing them
    #: would send that spend to the fallback —the dearest known— and `/analitica`
    #: would give a number that is not one. Withdrawn means it can no longer be
    #: chosen; with no price it would mean what it cost can no longer be counted.
    "gemini-2.5-flash": ModelPrice(0.30, 2.50),
    "gemini-2.5-flash-lite": ModelPrice(0.10, 0.40),
    "gemini-2.5-pro": ModelPrice(1.25, 10.00),
    # Image generation — the «Nano Banana» family. The output is billed by image
    # TOKENS just like text, so they fit in this same table and `cost_nanoeuros`
    # prices them with no special case.
    #
    # The input price is the prompt's text price, which here is small change: a
    # storyboard prompt is ~115 tokens.
    #: Re-read one by one on 2026-08-11. The INPUT of the first two was wrong: the
    #: page publishes 0,25 for the Lite (this said 0,30, which overstates and is
    #: the safe direction) and **0,50 for the big one, where it said 0,30** — that
    #: understates. In a sketch the input is ~117 tokens, so the error is worth
    #: nano-euros; it is corrected because a miscopied price does not stay put.
    "gemini-3.1-flash-lite-image": ModelPrice(0.25, 30.00, "Nano Banana 2 Lite"),
    "gemini-3.1-flash-image": ModelPrice(0.50, 60.00, "Nano Banana 2"),
    "gemini-3-pro-image": ModelPrice(2.00, 120.00, "Nano Banana Pro"),
    #: **This one is NOT billed by tokens and this table cannot say so.** The page
    #: publishes «$0.039 per image» for the output, not a price per million, so
    #: the 30,00 here is a translation into the wrong unit. It comes out about the
    #: same (1484 tokens x 30 $/M = 0,0445 $ against 0,039 $) and that is why it
    #: went unnoticed. It is not used —`DEFAULT_IMAGE_MODEL` is the Lite— so it is
    #: left overpriced rather than rebuilding the table; it is in
    #: `PRICES_UNVERIFIED` so that no plan can be sized with it.
    "gemini-2.5-flash-image": ModelPrice(0.30, 30.00, "Nano Banana original — POR IMAGEN"),
    #: Embeddings. **`gemini-embedding-2` is what runs in stg and in pro**
    #: (`EMBEDDINGS_BACKEND=gemini`) and it was not in this table, so `price_for`
    #: priced it at the FALLBACK — the dearest known, 1,25/10,00 — if anybody ever
    #: got round to asking. Nobody asked: `agent/retrieval.py`'s call did not go
    #: through `record_usage`, so embedding the question of every assistant query
    #: was real cost that appeared in no figure of the panel. **Both halves have
    #: been closed since issue #145**: the price here and the recording in
    #: `retrieval.py`, with its own `kind` (`agent_embedding`).
    #:
    #: **The price is from the page; the TOKENS are measured** against the vendor,
    #: which is the part no page can tell. `MODEL_PRICES` is not a token table, so
    #: the measurement lives in `MEASURED_QUERY_EMBEDDING_TOKENS` with its sample.
    #:
    #: The output is 0,00: an embedding returns a vector, not billed tokens.
    #: Checked on 2026-08-11 against a real response —`usageMetadata` carries
    #: `promptTokenCount` and NO output counter— so the zero is what the vendor
    #: reports and not a comfortable assumption.
    "gemini-embedding-2": ModelPrice(0.20, 0.00, "embeddings del corpus y de cada consulta"),
    "gemini-embedding-001": ModelPrice(0.15, 0.00, "anterior; devuelve vectores sin normalizar"),
    # Aliases, priced at what they resolve to on PRICES_REVIEWED_AT. Measured by
    # reading `modelVersion` off a live response, not by reading the docs — the
    # pricing page does not say what an alias points at.
    "gemini-flash-latest": ModelPrice(1.50, 7.50, "alias -> gemini-3.6-flash; do not use"),
    "gemini-flash-lite-latest": ModelPrice(
        0.30, 2.50, "alias -> gemini-3.5-flash-lite; do not use"
    ),
}

#: Used when a model is not in the table. Deliberately the MOST expensive entry
#: rather than zero: an unknown model must overstate cost, because a cost of
#: zero is indistinguishable from a feature that is free and would hide exactly
#: the runaway this module exists to catch.
#: Raised to the Gemini 4 Carbon/Argon permanent rate on 2026-11-15. Before that
#: it was 1.25/10, which had already stopped being «the dearest known» on input
#: when the 3.x Flash rows arrived at 1.50: `test_costs.py` now checks it against
#: every Gemini text row, input and output separately.
FALLBACK_PRICE = ModelPrice(4.00, 20.00, "unknown model — priced as the dearest known")

#: What the assistant runs on, and what a margin figure assumes when nobody says
#: otherwise.
#:
#: **`gemini-3.8-flash` since 2026-10-20, by the owner's decision over a measured
#: tanda** (`docs/decisiones/benchmark-modelos-2026-10-20.md`): three passes of the
#: 35-case bench over 3.6-flash, 3.8-flash, 3.1-pro-preview and gemini-4-argon
#: against the stg corpus. 3.8 had the best total (92/105 against 3.6's 84/105) and
#: 16/18 on the six protected-space questions against 3.6's 8/18, which is the
#: reputational risk the owner named; argon tied it (91/105) at twice the cost and
#: 35 s per answer. **The 12 billed empty turns that ruled 3.8 out on 2026-09-18
#: did not happen: none in 105.** The owner had already pointed pro at it from
#: `/modelos` on 2026-10-17; this moves the code's default and the sizing with it,
#: and the plan caps came down in the same commit («baja los topes y mantén 3.8 en
#: todos los planes, prefiero una certeza que la ambigüedad»).
#:
#: What follows is the history that put 3.6 here on 2026-09-18 and the Lite before
#: it, kept because each decision was right about what it measured.
#:
#: **`gemini-3.6-flash` since 2026-09-18, by the owner's decision over a measured
#: tanda** — three passes of the bench over six models plus 35 video probes
#: (`docs/decisiones/benchmark-modelos-2026-09-18.md`). The Lite that used to be
#: here scored 3/7 on `verdict-boundary` in all three passes and wrote «Sí,
#: puedes volarlo en ciudad» to a legacy drone in a probe; the owner's rule was
#: «no podemos tener un modelo malo aunque sea en la cuota básica para dar
#: respuesta a preguntas críticas de volar o no volar». 3.6 had the best mean,
#: the best refusal and the best verdict of the large models and one empty turn
#: in 96; 3.8 and 3.5-flash were ruled out on 12 and 11 billed empty turns. It
#: costs 11x the Lite per turn (0,040 €), which is why the EXPERT ceiling moved
#: with it (`entitlements.py`) and why the measured turn below was re-taken.
#:
#: What follows is the measurement that put the Lite here on 2026-08-01, kept
#: because the reasoning is still right about what it measured — tool choice and
#: citing on six cases — and wrong about what it could not see, which is where a
#: small model breaks: the fly-or-not boundary.
#:
#: - it picked the correct tool with the correct arguments in 6 of 6 cases,
#:   matching gemini-3.6-flash exactly and beating gemini-3.5-flash, which
#:   dropped an argument;
#: - grounded, cited answers were as good — the flagship truncated and 3.5 Flash
#:   opened with "no tengo información" and then answered anyway;
#: - 0,68 USD per 1000 answers against 10,52, and 0,9 s against 6,4 s.
#:
#: The gap is not intelligence, it is the thinking budget: the big Flash models
#: burned ~1100 reasoning tokens deliberating over an extract-and-cite task, and
#: reasoning bills as output. Retrieval-grounded questions with a fixed tool list
#: are the case where that spend buys nothing. **Re-measure before assuming this
#: still holds** — free-form advice or vision would very likely flip it, which is
#: why OCR names its own model instead of inheriting this one.
DEFAULT_MODEL = "gemini-3.8-flash"

#: What the pre-flight video reading (#370) runs on. Deliberately NOT
#: `DEFAULT_MODEL` since 2026-10-20: the assistant moved to 3.8 on a TEXT bench,
#: and video understanding was measured on 3.6 (35 video probes, 2026-09-18) and
#: never on 3.8. A surface moves when it is measured, not when another one does.
PREFLIGHT_VIDEO_MODEL = "gemini-3.6-flash"

#: What OCR runs on. Deliberately NOT `DEFAULT_MODEL`.
#:
#: OCR reads an expiry date off a photographed certificate and writes it into the
#: record that fires the renewal warning. A wrong date there is worse than no
#: date: it replaces "I don't know" with a confident lie, and the operator finds
#: out when an insurance policy lapsed a month ago. The assistant's failure mode
#: is milder — it says it has no information and the user asks again.
#:
#: So this one is not tuned for cost until it has been measured against real
#: scanned documents, which the Lite benchmark did not cover. It stays on the
#: current flagship Flash: ~26x the per-call cost of the assistant, on a call
#: that happens once per uploaded document rather than once per question.
DEFAULT_OCR_MODEL = "gemini-3.6-flash"

#: **OCR IS PAID PER PAGE, NOT PER DOCUMENT.** Written here because this
#: confusion already cost money: `document_ocr_per_month` in `entitlements.py`
#: caps READS —one per document read, counted in `usage_events` since issue
#: #118— and the vendor bills PAGES, which are different units with two orders of
#: magnitude between them. A plan sized thinking about one-sheet certificates is
#: a euro away from losing money if somebody burns the quota with two-hundred-page
#: manuals.
#:
#: Google documents 258 tokens per PDF page. **Measured on this product it comes
#: out double**, because a scanned certificate is not a page of text: it carries
#: logos, stamps and background. From two real calls on 2026-08-11 with
#: `gemini-3.6-flash`, solving the system of two equations:
#:
#:     1 page   (AESA operator registration)  ->    729 input tokens
#:     24 pages (an insurance policy wording) -> 12.965 input tokens
#:     => ~532 per page + ~197 fixed for prompt and instructions
#:
#: Checked with a third measurement: the same policy, already cropped to two
#: pages, gave 1.261 input tokens — exactly 532 more than the one-page one.
#:
#: The practical consequence is in `aerset_api.documents.extract`: only the
#: first `OCR_MAX_PAGES` pages of a PDF travel, so this number bounds the cost
#: instead of multiplying it. The domain may not import from `apps/`, hence the
#: constant lives there and the reason lives here.
OCR_TOKENS_PER_PDF_PAGE = 532
#: What the vendor publishes per PDF page, so it can be compared against what was
#: measured. Kept because the difference (2x) is the finding, not the noise.
OCR_TOKENS_PER_PDF_PAGE_DOCUMENTED = 258
#: Prompt, instructions and wrapper: what an OCR call costs even if the document
#: had zero pages.
#:
#: **197 → 733 on 2026-08-12, and the reason is issue #82**: the prompt now
#: carries the document-type vocabulary so the read ALSO says what paper it is.
#: Measured with `count_tokens` over the two texts, which is where this figure
#: literally lives —the previous prompt counted exactly 197 tokens, and the new
#: one 733—, and confirmed on a real call: a one-page PDF went from 729 input
#: tokens to **1.265**, that is 733 + the page's 532, with the per-page cost
#: intact.
#:
#: **It is paid once, not twice.** Classifying in a second call would have sent
#: the pages again, which is the expensive part and the one the vendor bills;
#: this is +536 INPUT tokens on a call that was already being made. On the worst
#: case (two pages) the read goes from 0,0078 € to 0,0085 €, a **9,5%**, and the
#: crop to `OCR_MAX_PAGES` is still what decides the order of magnitude: a second
#: call would have cost 100% more.
#:
#: This number **grows if the type list grows**, so widening `DocumentKind` is a
#: spend and not just an enum: whoever adds a value has to measure here again.
OCR_FIXED_INPUT_TOKENS = 733
#: Billed output of one read. It does not grow with the pages —the four fields
#: are the same— and that is why the crop attacks the input, which is the part
#: that did grow.
#:
#: **611 was the sample's minimum, not its mean.** Contrasted on 2026-08-11
#: against the THREE calls there are in production's `usage_events`, visible +
#: reasoning:
#:
#:     81 + 489 =   570
#:    102 + 952 = 1.054
#:     81 + 919 = 1.000
#:    => mean 875, and the reasoning runs from 489 to 952 on the same job
#:
#: The visible ones are stable (81-102, the same four fields); **what varies
#: almost 2x is the reasoning**, which is the expensive part. With 611 the
#: modelled cost of a read came out 0,0060 € against the 0,0073 € those three
#: rows average: 22% short on the line that sizes a plan's OCR quota.
#:
#: Three measurements are few. If the sample grows and the mean moves, this
#: number gets recomputed — `OCR_MEDIDO_SALIDA` is the sample, so the next review
#: does not have to go looking for it in the database again.
OCR_BILLED_OUTPUT_TOKENS = 875
#: The real calls the above was computed from, in production, with
#: `gemini-3.6-flash`. They are kept because a mean without its sample is a
#: number nobody can argue with.
OCR_MEDIDO_SALIDA: tuple[int, ...] = (570, 1054, 1000)

#: What the storyboard sketches are drawn with. The cheapest of the family, and
#: on purpose: a frame is WORKING material —composition and framing— that gets
#: looked at, corrected and thrown away. The quality of the big models is paid
#: for in full and nobody looks at it.
#:
#: **Measured, not copied from the price table (2026-08-05).** Google advertises
#: «$0.0336 per 1K resolution image», but a real call returned
#: `candidatesTokenCount: 1484` for a 1376x768 frame. At 30 $/M that is
#: 0,0445 $ ≈ 0,041 € — 32% MORE than the advertised per-image price. It is
#: priced by the tokens the response reports, which is what actually gets billed.
#:
#: A twelve-frame storyboard therefore costs ~0,49 €. With Nano Banana Pro it
#: would be ~1,48 €, that is, twenty-six storyboards would eat a whole Pro
#: subscription: that is why this carries a quota from day one and why the model
#: is the small one.
DEFAULT_IMAGE_MODEL = "gemini-3.1-flash-lite-image"

#: What a genuinely measured frame cost, so it can be compared. It is not used
#: for billing —that comes out of each response's tokens— but so that a change of
#: model is decided with a number in front of it.
MEASURED_SKETCH_TOKENS = 1484

#: What embedding runs on, both for the corpus (once) and for EVERY QUERY to the
#: assistant.
#:
#: It lives here and not in `embeddings.py` for the same reason as
#: `DEFAULT_OCR_MODEL`: the model name is what decides the price, so the place it
#: is written has to be the same one as the price table. `GeminiEmbedder` imports
#: it from here.
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-2"

#: **ONE QUERY TO THE ASSISTANT IS NOT ONE EMBEDDING: MEASURED, IT IS 1,63.**
#:
#: The briefing embeds the question once, but the chat —which is the real
#: surface— embeds the query THE MODEL WRITES every time it calls
#: `search_regulation`, and it calls it more than once as soon as the question
#: has two parts or the first search does not convince it. Measured on 2026-08-11
#: against the real backend in local: **13 paid calls for 8 queries**.
#:
#: **The distribution matters more than the mean, and that is why the mean was
#: computed AFTER seeing the tail.** Five queries spent one search, two spent
#: two, and one —«¿qué formación necesito para la subcategoría A2?»— spent FOUR:
#: the model kept refining («formacion subcategoria A2 UAS dron» → «certificado
#: de competencia…» → «…condiciones examen» → «…UAS.OPEN.030»). With the first
#: seven it came out 1,29; that eighth query pushed it to 1,63. It is the warning
#: that whoever measures this with a small sample will fall short, never long.
#:
#: It is written apart from the token count because they are two things that move
#: for different reasons: this one is moved by what the model decides, the other
#: by what people write. And because the trap of counting «one per turn» is the
#: same family as counting «one per document» in OCR when you pay per page.
#:
#: **Measured on the Lite and NOT re-measured on 3.8** (2026-10-20), which searches
#: more — its turns read twice the input of 3.6's. Left as it is on purpose: at
#: 0,20 $/M and 18 tokens a query, even three times this figure is under a
#: hundredth of a cent a turn, against the 0,085 € of the generation.
EMBEDDINGS_PER_AGENT_QUERY = 1.63

#: **Embedding tokens ONE QUERY pays for** (not one call): the sum of the 1,63
#: searches it fires. Sample mean, rounded up: 141 tokens / 8 queries = 17,63.
#: Per single call it is 10,85.
#:
#: **It does not come from the brochure, and it could not.** Google does not
#: publish «tokens per question» because it depends on what gets written; what it
#: does return is `usageMetadata.promptTokenCount` alongside the vectors, and that
#: is where this comes from — the same discipline that corrected OCR (532 measured
#: against the 258 published) and the sketch (+32% over the advertised per-image
#: price).
#:
#: **And here what was measured came out the opposite of what would have been
#: assumed in both directions at once**, which is exactly why you have to measure:
#: every search is SHORTER than the user's question —what gets embedded is the
#: model's rewrite: «dron 900g subcategoria abierta requisitos santander», 12
#: tokens against the question's 16— and yet there are MORE searches than queries.
#: Anybody who had estimated «one question, its tokens» would have hit the order
#: of magnitude by accident and missed the mechanism.
MEASURED_QUERY_EMBEDDING_TOKENS = 18
#: The thirteen real calls the above was computed from, with
#: `EMBEDDINGS_BACKEND=gemini` and the 2.225-chunk corpus loaded. They are kept
#: because a mean without its sample is a number nobody can argue with — and
#: because thirteen calls are few: if the sample grows and the mean moves, this is
#: recomputed instead of inherited. It already happened once inside the same
#: measuring session; see `EMBEDDINGS_PER_AGENT_QUERY`.
EMBEDDING_MEDIDO_ENTRADA: tuple[int, ...] = (12, 8, 8, 12, 6, 13, 8, 13, 6, 8, 14, 15, 18)

#: **What the mixed corpus's bilingual expansion adds** (issue #218), per QUERY
#: and in the worst case. It goes apart from the constant above instead of being
#: added into it, and that is not ceremony: those thirteen calls were measured
#: WITHOUT expansion, so fattening their mean with a number that did not come out
#: of that sample would be inventing a measurement. Every figure with its sample,
#: which is the discipline this module applies to OCR and to the sketch.
#:
#: `agent/retrieval.py` embeds a second variant —only the English EASA terms—
#: when the query carries specific-category vocabulary, in the SAME call to
#: `batchEmbedContents`. Measured on 2026-08-14 against the vendor over the nine
#: bench queries that fire the dictionary: mean **3,56** tokens per call,
#: maximum 7.
#:
#: It is written as **6 and not 4**, which would be 1,63 x 3,56 = 5,8 rounded
#: down: it is counted as if the dictionary fired on ALL searches, when over the
#: bench it fires on 56% — and that bench is built on purpose to exercise the
#: bug, so its firing rate is not real traffic's. Overshooting is the safe
#: direction when COUNTING a spend, same as `FALLBACK_PRICE`. When there is real
#: traffic (issue #80: today it is 70 questions in the whole history and zero in
#: production) this gets measured again over the queries the model wrote, not
#: over the ones we wrote.
MEASURED_EXPANSION_EMBEDDING_TOKENS = 6

#: The nine measurements the above comes out of: `tokens(es + en) - tokens(es)`
#: in the same call. Kept for the same reason as the thirteen next door — a mean
#: without its sample cannot be argued with.
EXPANSION_MEDIDA_SOBRECOSTE: tuple[int, ...] = (4, 7, 4, 5, 4, 2, 2, 2, 2)

#: **What the glossary of issue #489 adds**, per QUERY and in the worst case.
#: Same reasoning as the expansion above and its own constant for the same
#: reason: neither of the two samples above was measured with this variant, so
#: neither mean can carry it.
#:
#: `retrieve` embeds a third text —the sentence of art. 54.5 of Ley 42/2007,
#: `glossary.ART_54_5`— in the SAME `batchEmbedContents` when the query names a
#: protected space or wildlife. Measured on 2026-10-19 against the vendor over
#: nine queries that fire it, as `tokens(query + sentence) - tokens(query)` in
#: the same session: **22 tokens every time**. It is always 22 because the
#: sentence does not change, and that is also why there is no spread to average:
#: what varies is how OFTEN it fires, not how much it adds.
#:
#: Written as **36 = 1,63 x 22 rounded up**, as if it fired on ALL searches. It
#: fires on a handful of questions (6 of the 42 in the evaluation bench) and
#: overshooting is the safe direction when counting a spend. At 0,20 $/M it is
#: 0,0000044 $ per firing.
MEASURED_GLOSSARY_EMBEDDING_TOKENS = 36

#: The nine measurements behind the above, in the order of the queries in
#: `test_glossary.py::MEASURED_QUERIES`.
GLOSSARY_MEASURED_OVERHEAD: tuple[int, ...] = (22, 22, 22, 22, 22, 22, 22, 22, 22)

#: **ONE CHAT TURN IS NOT ONE CALL TO THE MODEL: IT IS SEVERAL, AND ALL OF THEM
#: ARE BILLED.** Re-measured on 2026-10-20 over 105 bench turns of
#: `gemini-3.8-flash`, the model the assistant serves since that day (see
#: `docs/decisiones/benchmark-modelos-2026-10-20.md`), and it moved the most it
#: ever has: **52.434 input tokens a turn against 3.6's 20.919**. Not because the
#: answers are longer —the billed output barely moved, 1.809 against 1.693— but
#: because 3.8 SEARCHES MORE: every round resends the prompt, the tool declarations
#: and the passages the previous round returned, and the tail reaches 198.037 input
#: tokens on a single turn. At the permanent price it
#: is **0,085 € a turn against 0,040 €**, and that is what lowered the caps.
#: The sample was taken with the prompt BEFORE #494 (the protected-space block): a
#: 35-turn pass with #494 gave 47.143 / 1.834 —cheaper— so the older, dearer sample
#: stays, because counting short is the forbidden direction.
#: **These turns are BENCH turns, not conversations**: single questions on an empty
#: tenant, with the corpus search live. Pro had 18 real turns of 3.6 in the 60 days
#: before (23.679 input on average, close to the bench) and NONE of 3.8, so the
#: bench is the only measurement there is. The day the served model moves again,
#: this sample moves with it, in the same commit.
MEASURED_CHAT_TURN_INPUT_TOKENS = 52434
MEASURED_CHAT_TURN_OUTPUT_TOKENS = 1809
#: The sample: the 105 turns of `gemini-3.8-flash` over the three bench passes of
#: 2026-10-20, in pass and case order. Kept entire because the mean alone would
#: hide exactly what decides, which is the tail.
CHAT_MEDIDO_ENTRADA: tuple[int, ...] = (
    175453, 96700, 16326, 41842, 16156, 42346, 56718, 28161, 16236, 81314, 75334, 45089,
    16479, 16399, 27787, 61635, 28327, 43723, 100680, 41808, 126200, 41800, 59547,
    16089, 100178, 56594, 21889, 16653, 28040, 53140, 38307, 47126, 35997, 29413,
    116230, 28431, 28033, 16520, 30476, 16311, 27857, 118579, 28186, 16143, 104164,
    95797, 63874, 16547, 28217, 31457, 28154, 28184, 59595, 176288, 41797, 198037,
    57590, 59311, 15960, 78789, 40730, 21725, 27085, 28649, 55207, 28603, 37158, 36126,
    44808, 74788, 26760, 57776, 16320, 41640, 16158, 58746, 75009, 28047, 16190, 58685,
    95514, 142397, 16589, 16423, 56854, 28205, 42288, 79249, 126293, 57942, 179098,
    119195, 76079, 16172, 60539, 41698, 22187, 27211, 44121, 48215, 16492, 71705, 36288,
    43354, 41222,
)  # fmt: skip
#: The BILLED output (visible + reasoning) of those same turns.
CHAT_MEDIDO_SALIDA: tuple[int, ...] = (
    1924, 3625, 747, 1473, 399, 1246, 2119, 1252, 708, 2070, 2180, 2180, 723, 878, 1132,
    1686, 761, 1332, 1187, 2476, 3201, 3251, 1575, 1000, 1560, 1698, 1048, 646, 2085,
    3457, 3475, 3361, 1614, 2126, 1743, 1132, 1293, 523, 1235, 466, 824, 2356, 1154,
    801, 3572, 2190, 2959, 898, 1080, 1792, 1247, 865, 1097, 1470, 2437, 4382, 2852,
    1566, 957, 1437, 2505, 1851, 1987, 1943, 3876, 2027, 2636, 1319, 2496, 2002, 2156,
    1874, 589, 1370, 399, 1642, 1086, 1075, 567, 2742, 1646, 5424, 709, 913, 2779, 1098,
    1010, 1106, 1466, 2157, 4269, 3041, 1245, 923, 1366, 1555, 1447, 1644, 2313, 3661,
    1425, 3827, 1543, 3157, 1554,
)  # fmt: skip


@dataclass(frozen=True)
class MeasuredChatTurn:
    """What ONE assistant turn bills with a given model, and where that came from."""

    input_tokens: int
    output_tokens: int
    measured_on: str
    source: str


#: **The measured turn PER MODEL**, because the turn is not a property of the
#: product: it is a property of the model that serves it.
#:
#: Written down after 2026-10-17, when `/modelos` pointed the four plans at
#: `gemini-3.8-flash` and nothing noticed. 3.8 and 3.6 have the SAME rate
#: (1,50 / 7,50 $), so a worst case that priced 3.8 with 3.6's tokens came out
#: identical — 0,0405 € a query — while the bench of 2026-10-20 measured 0,0848 €:
#: 3.8 searches the corpus more often, and every round resends the prompt, the
#: tools and the passages. **The rate is half of a turn's cost and the tokens are
#: the other half**, and only the tokens move between models of one family.
#:
#: A model that is NOT here has no measured turn, and `plan_margin` never prices
#: it with the served model's tokens — that is exactly the hole this table closes.
#: It takes the HEAVIEST shape below at its own rate and says so.
MEASURED_CHAT_TURNS: dict[str, MeasuredChatTurn] = {
    # The served model's sample, entire, a few lines above.
    DEFAULT_MODEL: MeasuredChatTurn(
        MEASURED_CHAT_TURN_INPUT_TOKENS,
        MEASURED_CHAT_TURN_OUTPUT_TOKENS,
        "2026-10-20",
        "105 turnos del banco; la muestra entera está en CHAT_MEDIDO_*",
    ),
    # The served model from 2026-09-18 to 2026-10-20: the means of its 191 bench
    # turns, whose sample lived in `CHAT_MEDIDO_*` until #496 replaced it with
    # 3.8's (it is in git's history). Kept because 3.6 is still one click away in
    # `/modelos`, and without it 3.6 would be priced with 3.8's heavier turn.
    "gemini-3.6-flash": MeasuredChatTurn(
        20919,
        1693,
        "2026-09-18",
        "191 turnos del banco; la muestra está en el historial de git (antes de #496)",
    ),
}

#: What each cost source is called where a person reads it.
#:
#: The slugs are defined by `aerset_api.tenancy` and are `usage_events`'s key;
#: this is their rendering, and it lives in the domain so that the API and the
#: back office do not each invent their own. The cost panel used to print the raw
#: slug, which reads like a database column and not like a line of spend — and
#: whoever looks at that panel is deciding whether a feature pays for itself.
USAGE_KIND_LABELS: dict[str, str] = {
    "agent_query": "Asistente normativo",
    #: **It is a line apart from «Asistente normativo» on purpose.** This one is
    #: paid per QUERY and the other per ANSWER, and they are not the same count: a
    #: question whose generation fails leaves an embedding and leaves no answer.
    #: Adding them together on screen would hide exactly that — that there is a
    #: cost which fires even when nothing is delivered.
    "agent_embedding": "Embedding de consultas",
    #: The geocoder the ASSISTANT calls to turn «el Casino de Santander» into a
    #: point (wave 91). Its own line for the embedding's reason: paid per CALL to
    #: another vendor, and paid whether or not the answer arrives. Priced from
    #: `METERED_PRICES["google_geocoding"]`, so it is NOT in `NO_COST_ON_THE_ROW`:
    #: an empty `cost_nanoeuros` here is missing data.
    "geocode_lookup": "Geocodificación (asistente)",
    #: **Turns that were paid for and delivered nothing.** Its own line for the
    #: embedding's reason and with a sharper edge: folding it into «Asistente
    #: normativo» would hide precisely what that `kind` exists to make visible.
    #: Its row carries a cost like any other — which is why it is NOT in
    #: `NO_COST_ON_THE_ROW`: an empty `cost_nanoeuros` here IS missing data —
    #: and what it does not carry is quota. See `aerset_api.tenancy`.
    "agent_empty_turn": "Asistente: turnos sin respuesta",
    #: A turn paid with the studio's OWN provider key (#612): recorded with its tokens,
    #: cost zero for the platform, counted by NOBODY's quota. See `aerset_api.tenancy`.
    "agent_query_byok": "Asistente: turnos con clave propia",
    "agent_query_trial": "Asistente: turnos de la prueba gratuita",
    "document_ocr": "OCR de documentos",
    "storyboard": "Bocetos de storyboard",
    "map_load": "Cargas de mapa",
    #: The drone briefings a third party asks for with a studio's API key
    #: (#585). Counted for the monthly cap, never priced: see
    #: `NO_COST_ON_THE_ROW`.
    "drone_briefing": "Briefings de dron por clave de API",
    #: The two Open-Meteo ones (issue #191), and **they go separate on purpose**:
    #: they are two different calls to the same vendor, and if one day they are
    #: priced differently —or if only one is covered by a contract— joining them
    #: now would force the history to be reinterpreted. The labels say «llamadas»
    #: and not «consultas» because what they count are OUTGOING calls, not our own
    #: requests: a request to `/v1/geo/airspace` leaves an elevation row even when
    #: the caller only came for the zones.
    "weather_forecast": "Previsión meteorológica",
    "terrain_elevation": "Elevación del terreno",
    #: The Catastro's building and parcel lookups (issue #280). Counted, never
    #: priced: see `NO_COST_ON_THE_ROW`.
    "cadastre_lookup": "Consultas al Catastro (edificios)",
    #: AEMET OpenData's latest station observations (issue #287). Counted per
    #: OUTGOING call, never priced: see `NO_COST_ON_THE_ROW`.
    "aemet_observation": "Observaciones de AEMET",
    #: adsb.lol's traffic around a cell (issue #296). Counted, never priced: see
    #: `NO_COST_ON_THE_ROW`.
    "air_traffic_lookup": "Tráfico aéreo visible (adsb.lol)",
    #: The Open Glider Network's two calls (issue #304), separate for the Open-Meteo
    #: reason: two different requests, the positions and the privacy check. Counted,
    #: never priced: see `NO_COST_ON_THE_ROW`.
    "ogn_lookup": "Tráfico aéreo visible (Open Glider Network)",
    "ogn_devices_lookup": "Privacidad de dispositivos (DDB de OGN)",
    #: OpenFreeMap's tiles read by the SERVER for the shoot's buildings (#292).
    #: Counted, never priced: see `NO_COST_ON_THE_ROW`.
    "building_tile": "Teselas de edificios (OpenFreeMap)",
    #: The premium voice of «Rodando» (#341, wave D). Three lines and not one: a
    #: synthesis is PAID per character, a phrase served from the cache was paid
    #: once already and costs nothing now, and a transcription is paid per hour of
    #: audio. Folding them would hide the cache's hit rate, which is the only
    #: number that says whether the cache is worth its table.
    "voice_tts": "Voz premium: síntesis (ElevenLabs)",
    "voice_tts_cached": "Voz premium: servida de la caché",
    "voice_stt": "Voz premium: transcripción (ElevenLabs)",
    #: A signed URL to an ORIGINAL of the media library (ADR-060, #383), with the
    #: object's bytes in `size_bytes`: the unit of the monthly download cap.
    #: Counted, never priced on the row: see `NO_COST_ON_THE_ROW`.
    "media_download": "Biblioteca: descarga de un original",
    #: The pre-flight video of «Rodando» (#370), read by Gemini in the worker. A
    #: line of its own: it is paid per CLIP (frames are the input) and it spends
    #: `preflight_video.ASSISTANT_QUERIES_PER_READING` of the assistant's quota,
    #: so folding it into «Asistente normativo» would hide both. Priced on the row
    #: from the real tokens, so NOT in `NO_COST_ON_THE_ROW`.
    "preflight_video": "Rodando: lectura del vídeo antes de despegar",
    #: The money spent on a reading whose answer the parser could not use: priced
    #: like the reading and counted by NOBODY's quota — `agent_empty_turn`'s rule.
    "preflight_video_unread": "Rodando: lecturas de vídeo sin respuesta utilizable",
}


def usage_kind_label(kind: str) -> str:
    """The name of a cost source, including one this code does not know about.

    A new `kind` shows up in the panel the day it starts being recorded, and
    before anybody adds its label: better to see it with its slug than not at all.
    """
    return USAGE_KIND_LABELS.get(kind, kind.replace("_", " ").capitalize())


@dataclass(frozen=True)
class TokenUsage:
    """What one model call consumed.

    `reasoning` is separate because the vendor reports it separately, and folding
    it into `output` at the call site is how it gets forgotten. It is billed at
    the output rate.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    #: Cached input is billed at a lower rate by some vendors. Priced at
    #: `ModelPrice.cached_input_ratio`, which stays 1.0 (ordinary input, the
    #: overstating direction) until an invoice line shows the discount.
    cached_tokens: int = 0

    @property
    def billed_output(self) -> int:
        """Output as the vendor bills it: the answer PLUS the reasoning."""
        return self.output_tokens + self.reasoning_tokens

    @property
    def total(self) -> int:
        return self.input_tokens + self.billed_output


#: An OpenAI response names the SNAPSHOT that answered and not the name asked
#: for: measured on 2026-09-19 (#272), asking `gpt-5.4-mini` answers
#: `gpt-5.4-mini-2026-03-17` — in `ModelResponse.model_name` and in the
#: `gen_ai.response.model` span attribute alike. A usage row written with that
#: name would be priced at `FALLBACK_PRICE`, the dearest Gemini, with no error
#: anywhere, and `/analitica` would split one model into a row per snapshot.
#: Gemini does not do this (`model_name` comes back as asked), so the rule is
#: written narrow: one trailing date, and only when what is left is priced.
_SNAPSHOT_DATE = re.compile(r"-\d{4}-\d{2}-\d{2}$")


def dated_snapshot_base(model: str) -> str:
    """The priced name behind a dated snapshot, or the name itself.

    An unknown name stays unknown and is still priced at the fallback, which is
    the direction that protects a margin.
    """
    if model in MODEL_PRICES:
        return model
    base = _SNAPSHOT_DATE.sub("", model)
    return base if base in MODEL_PRICES else model


def price_for(model: str) -> ModelPrice:
    return MODEL_PRICES.get(dated_snapshot_base(model), FALLBACK_PRICE)


def cost_nanoeuros(model: str, usage: TokenUsage) -> int:
    """What one call cost, in nano-euros, rounded UP.

    Rounding up rather than to nearest: across thousands of small calls a
    round-half-down systematically understates the bill, and this number exists
    to protect a margin. One nano-euro of pessimism per call is free.
    """
    price = price_for(model)
    # `input_tokens` already INCLUDES the cached ones (Gemini's
    # `prompt_token_count`, and the 15.524 = 7.713 + 7.811 of the #610 turn).
    cached = min(max(usage.cached_tokens, 0), usage.input_tokens)
    usd = (
        (usage.input_tokens - cached) * price.input_per_million_usd
        + cached * price.input_per_million_usd * price.cached_input_ratio
        + usage.billed_output * price.output_per_million_usd
    ) / 1_000_000
    nano = usd * price.eur_rate * NANO
    # `int(x) + (x > int(x))` is ceil without importing math for one call, and
    # without float surprises on an exact integer.
    whole = int(nano)
    return whole + (1 if nano > whole else 0)


def ocr_cost_nanoeuros(pages: int, model: str = DEFAULT_OCR_MODEL) -> int:
    """What reading a `pages`-page document costs, in nano-euros.

    It exists so that «the cost of OCR» can be written with a number in front of
    it instead of with an adjective, and so it can be seen that it USED TO BE a
    function growing with the file size and NOW is a constant: whoever calls this
    with the pages cropped always gets the same, be it a certificate or a manual.
    """
    usage = TokenUsage(
        input_tokens=OCR_FIXED_INPUT_TOKENS + max(pages, 0) * OCR_TOKENS_PER_PDF_PAGE,
        output_tokens=OCR_BILLED_OUTPUT_TOKENS,
    )
    return cost_nanoeuros(model, usage)


#: **The pre-flight video reading of «Rodando» (#370) — ESTIMATED, not measured.**
#: Written 2026-10-01 without a call: the only Gemini key on the laptop answered
#: `API_KEY_INVALID`, so these are the vendor's DOCUMENTED rates, and the first
#: real rows of `usage_events` (`kind = preflight_video`, which carry the real
#: tokens) are what replaces them. Source:
#: https://ai.google.dev/gemini-api/docs/media-resolution (read 2026-10-01): for
#: Gemini 3, a video frame is 70 tokens at low/medium and **280 at high**, sampled
#: at the default 1 frame per second; audio 25 tokens/s (our clips are recorded
#: muted, so none). The reading asks for HIGH because a power line is a few pixels
#: wide against the sky, and 70 tokens a frame is the resolution that misses it.
VIDEO_FRAME_TOKENS_HIGH = 280
VIDEO_FRAMES_PER_SECOND = 1
#: The prompt (with the ~20 lines of the house «antes de despegar» list) and the
#: response schema: 4.074 + 740 characters on 2026-10-01, ≈ 1.300 tokens.
VIDEO_READING_PROMPT_TOKENS = 1300
#: The answer: up to 16 short observations and 8 proposals ≈ 1.400 visible tokens,
#: plus the reasoning `gemini-3.6-flash` bills as output — taken at the turn's
#: measured order of magnitude (`MEASURED_CHAT_TURN_OUTPUT_TOKENS`, 1.693 billed).
VIDEO_READING_OUTPUT_TOKENS = 1400
VIDEO_READING_REASONING_TOKENS = 1500


def video_reading_cost_nanoeuros(duration_s: float, model: str = PREFLIGHT_VIDEO_MODEL) -> int:
    """The ESTIMATED cost of reading a clip of `duration_s` seconds (see above).

    At 30 s with `gemini-3.6-flash`: ≈ 33.400.000 nano-euros (0,033 €), against a
    measured assistant turn of ≈ 0,040 € — which is where
    `preflight_video.ASSISTANT_QUERIES_PER_READING` comes from.
    """
    frames = max(0, round(duration_s * VIDEO_FRAMES_PER_SECOND))
    usage = TokenUsage(
        input_tokens=frames * VIDEO_FRAME_TOKENS_HIGH + VIDEO_READING_PROMPT_TOKENS,
        output_tokens=VIDEO_READING_OUTPUT_TOKENS,
        reasoning_tokens=VIDEO_READING_REASONING_TOKENS,
    )
    return cost_nanoeuros(model, usage)


def format_eur(nanoeuros: int) -> str:
    """A human-readable amount that never renders a real cost as `0,00 €`.

    Below a cent it shows four decimals, because "0,0004 €" is information and
    "0,00 €" is the bug this module was written to prevent.
    """
    euros = nanoeuros / NANO
    if euros and euros < 0.01:
        return f"{euros:.4f} €".replace(".", ",")
    return f"{euros:.2f} €".replace(".", ",")


def usage_from_gemini(metadata) -> TokenUsage:
    """Read a google-genai `usage_metadata` into our own shape.

    Defensive on every field: the SDK has already moved these once, and a
    missing attribute must read as zero rather than raise inside a path that has
    just spent money. An undercount is visible in the totals; a 500 after a paid
    call loses the answer as well.
    """
    if metadata is None:
        return TokenUsage()

    def n(name: str) -> int:
        value = getattr(metadata, name, None)
        return int(value) if isinstance(value, int) else 0

    return TokenUsage(
        input_tokens=n("prompt_token_count"),
        output_tokens=n("candidates_token_count"),
        # THE ONE THAT MATTERS. Reported apart from the answer and billed with
        # it; measured at 184 tokens of reasoning against 1 of answer.
        reasoning_tokens=n("thoughts_token_count"),
        cached_tokens=n("cached_content_token_count"),
    )


# --- Costs that are not tokens ------------------------------------------------
#
# The AI bill is the one everybody watches and it is NOT where this product's
# money goes. A Studio subscription is 29 €/month and a hundred assistant answers
# cost about 0.18 €. The variable AI cost is well under 1% of the price.
#
# What actually decides profitability is the fixed infrastructure, which is paid
# whether one tenant uses the platform or four hundred do. Modelling only the
# per-call costs would produce a dashboard that says every customer is
# enormously profitable while the cluster quietly eats the margin.


@dataclass(frozen=True)
class MeteredPrice:
    """A per-unit price for something billed by quantity rather than tokens."""

    eur_per_unit: float
    unit: str
    source: str
    #: Free allowance per month before the meter starts, where the vendor gives
    #: one. Ignoring it overstates cost, which is the safe direction — but it
    #: also hides how close a plan is to falling off the free tier.
    free_per_month: int = 0


#: VERIFY each of these against the vendor's own pricing page before pricing a
#: plan on them. Same discipline as `MODEL_PRICES`: copied figures carry a date.
METERED_PRICES: dict[str, MeteredPrice] = {
    # **Google Maps IS NO LONGER IN THIS TABLE. It was withdrawn on 2026-08-13
    # with the map migration to MapLibre + OpenFreeMap + PNOA (issue #212), in
    # the same wave as #63's repricing.** See `TARIFAS_RETIRADAS`, right below,
    # which is where the reason and the price that stopped applying live.
    #
    # **And it is NOT replaced by a `MeteredPrice(0.0, …)`, which is the part to
    # understand before «fixing it».** A zero in this table ASSERTS a price: that
    # is what `osm_tile_load` does, and there it is legitimate because
    # openfreemap.org publishes «100% free for commercial use, no limits». A zero
    # with Google's name behind it would assert that Google serves us maps for
    # free, which is false — what happens is that it serves us none. The absence
    # is the correct assertion, and the gap is read in `NO_COST_ON_THE_ROW`.
    #
    # Places Autocomplete: it is billed per SESSION, not per keystroke, and that
    # distinction is the whole difference between cents and tens of euros.
    #
    # A session is «from the moment you start typing until you pick a place», and
    # it only exists if the `sessiontoken` is sent on every request. **Without
    # that token every key is a separately billed request**: typing «Santander»
    # is nine charges instead of one. It is this API's classic mistake and the
    # reason this entry exists before the integration does.
    #
    # The price is the one for «Autocomplete (per session)» — the one that
    # includes the chosen place's details is separate and dearer; here only the
    # name and the coordinates are asked for, so it does not apply. VERIFY
    # against their page before putting this into a plan's price: Google
    # restructured its Places billing in 2025 and the figures in old articles no
    # longer hold.
    #
    # No free tier is declared, on purpose. Google gives a monthly credit in
    # dollars spread across all of its services, not a number of sessions, so
    # putting one here would be inventing a figure — and this file exists for the
    # opposite.
    # **2026-08-11: the pricing page gives this SKU as free with NO LIMIT.** The
    # number is not changed and it goes into `PRICES_UNVERIFIED` instead, for two
    # reasons: Places is not integrated yet, so there is no invoice to contrast
    # it against, and a zero copied from a table Google restructured in 2025 is
    # exactly the class of datum this file exists not to take on trust. Pricing
    # too high breaks nothing; pricing at zero an integration that is later
    # billed does. It gets confirmed when it is integrated.
    "places_autocomplete_session": MeteredPrice(
        0.00259,  # $2,83 per 1000 sessions, at USD_TO_EUR
        "sesión de autocompletado",
        "https://developers.google.com/maps/documentation/places/web-service/usage-and-billing",
    ),
    # Geocoding (forward: a place NAME to a point). It is what the assistant calls
    # when somebody asks about «la playa de Somo» — the studio's own geocoder in
    # `apps/web/src/pages/api/geocode.ts` has always been the same SKU, uncounted.
    #
    # **Read on the pricing page on 2026-09-17** («Last updated 2026-09-10»):
    # SKU «Geocoding» (BAC8-4E68-E261), tier Essentials, $5,00 per 1.000 requests
    # on the first 100.000 of the month, tiered down to $0,38 above 5 million, and
    # **10.000 free events per month**. The figure here is the FIRST tier and not
    # a blend: pricing the top of the ladder overstates, which is the safe
    # direction for a number that sizes a plan. The free allowance goes in
    # `free_per_month` and is NOT subtracted from the unit price: it is per
    # ACCOUNT and shared with the studio's geocoder, so which call is the free one
    # is a platform-level question — the same reason `map_load` was never priced
    # while it was Google's.
    "google_geocoding": MeteredPrice(
        0.0046,  # $5,00 per 1000 requests, at USD_TO_EUR
        "geocodificación",
        "https://developers.google.com/maps/billing-and-pricing/pricing",
        free_per_month=10_000,
    ),
    # OpenFreeMap: the map tiles (MapLibre). It was born serving ONLY the
    # showcase map on the front page; since 2026-08-13 (issue #212) it serves
    # every map in the product, the studio's included, and that is why the
    # `map_load` counted in `usage_events` stopped having a price.
    #
    # It genuinely costs zero — «100% free for commercial use, no limits, no
    # registration», read on openfreemap.org on 2026-08-05 — and that is why the
    # public map stopped being a Google load billable per anonymous visit.
    #
    # The entry exists even though it is 0 by the same discipline as the rest of
    # the file: an unmodelled cost is how the map problem started. And it records
    # two things: (1) MapTiler was evaluated first and discarded — its free tier
    # is only «testing, personal or non-commercial use»
    # (maptiler.com/cloud/pricing, 2026-08-05), and the first commercial plan is
    # 30 $/month; (2) OpenFreeMap is funded by donations, so the way out if it is
    # ever switched off is serving it ourselves: it is self-hostable and the
    # style (Positron) is open. If this entry stops being 0, that migration is
    # the alternative to paying.
    "osm_tile_load": MeteredPrice(
        0.0,
        "carga del mapa público",
        "https://openfreemap.org",
    ),
    # GCS Standard Storage, **europe-southwest1 (Madrid): $0.023 per GiB-month**,
    # SKU `5596-85FF-7F53` «Standard Storage Madrid». VERIFIED on 2026-10-02 against
    # Google's own billing catalogue (`cloudbilling.googleapis.com/v1/services/
    # 95FF-2EF5-5EA1/skus`, effectiveTime 2026-10-01T07:00Z), which is the source
    # and not the pricing page because the page paints regional prices with
    # JavaScript. It used to be Belgium's $0.020 (`A703-5CB6-E0BF`, read the same
    # day): the clients' buckets — documents and, since ADR-060, media — are in
    # Madrid, so the cheaper figure understated the real bill by 15%.
    #
    # Two corrections came out of the first reading (2026-08-01) and still stand:
    # the source is dollars, not euros, and the unit is a GiB, not a GB.
    "storage_gb_month": MeteredPrice(
        0.023 * USD_TO_EUR, "GiB/mes", "https://cloudbilling.googleapis.com (SKU 5596-85FF-7F53)"
    ),
    # GCS → internet, «Download Worldwide Destinations (excluding Asia & Australia)»,
    # SKU `22EB-AAE8-FBCD`, read the same day from the same catalogue: **$0.12 per
    # GiB** from 100 GiB to 1 TiB (the first 100 GiB of the month are free per
    # BILLING ACCOUNT, i.e. a platform-level allowance and not a per-studio one —
    # the reason `google_geocoding`'s free tier is not subtracted either). It is
    # what a media download served by a V4 signed URL costs (ADR-060), and the
    # reason the media library carries a monthly download cap: storing is cheap,
    # serving is not (`docs/decisiones/almacenamiento-dossier.md` §2.3).
    "storage_egress_gib": MeteredPrice(
        0.12 * USD_TO_EUR,
        "GiB descargado",
        "https://cloudbilling.googleapis.com (SKU 22EB-AAE8-FBCD)",
    ),
    # SES outbound. Cheap enough to be noise, modelled so it is not a surprise.
    # SES à la carte: $0.10 per 1000, verified 2026-07-27. Attachments are
    # billed separately at $0.12/GB and we send none — plain text only.
    "email": MeteredPrice(0.10 / 1000 * USD_TO_EUR, "email", "https://aws.amazon.com/ses/pricing/"),
}

# ---------------------------------------------------------------------------
# VOICE — ElevenLabs, the premium voice of «Rodando» (#341, wave D)
# ---------------------------------------------------------------------------

#: When the voice prices were read, and where. Same discipline as `MODEL_PRICES`.
VOICE_PRICES_REVIEWED_AT = "2026-11-14"
#: Re-read on 2026-11-14: v4 0,08 $, v4 Turbo 0,04 $ and Flash v2.5 0,04 $ per 1K
#: characters, the launch discount no longer printed, so list and charge agree
#: again. Scribe v2 lists at 0,20 $ per hour (batch; its Realtime is 0,22 $):
#: `TRANSCRIPTION_PRICES_USD_PER_HOUR` keeps the 0,22 measured on 2026-10-01,
#: which overstates by a tenth, the safe side.
VOICE_PRICES_SOURCE = "https://elevenlabs.io/pricing/api"


@dataclass(frozen=True)
class VoicePrice:
    """A text-to-speech model billed PER CHARACTER of input text.

    **Measured on 2026-10-01 against the live API with one 34-character phrase per
    model** (the `character-cost` header of `POST /v1/text-to-speech/{voice}`):
    `eleven_v4` 34 credits, `eleven_v4_turbo` 17 and `eleven_flash_v2_5` 17 — i.e.
    one credit per character on v4 and half a credit on the other two, which is the
    `character_cost_multiplier` `/v1/models` publishes (1.0 / 0.5 / 0.5). The
    pricing page's dollars per thousand characters agree with that ratio.

    **The LIST price, not the launch discount**: the page prints v4 at 0,022 $ and
    v4 Turbo at 0,011 $ per 1K characters «72% discount until Oct 12» (2026). A
    price that expires in eleven days would size every plan wrong the day after,
    and for COUNTING a spend overshooting is the safe side (`price_for`'s rule).
    """

    usd_per_1k_characters: float
    note: str


#: The three voice models the product can serve (`model_eligibility` offers these
#: and no others on the two voice surfaces). Ordered newest first, like the table
#: above, so the panel's dropdown reads like the price list.
#:
#: Since the voice intents (2026-10-01): the ALERTS and the ANSWERS both go with
#: `eleven_v4` on Estudio and Productora (the answers were `eleven_v4_turbo`; the
#: owner heard the difference and 1,2 s is acceptable for an answer), Piloto keeps
#: `eleven_flash_v2_5` on both — `entitlements.PLAN_MODELS`. And the audio is asked
#: at 128 kbps (`elevenlabs.OUTPUT_FORMAT`): the price is per CHARACTER, so the
#: bitrate costs nothing; what it moves is the size of a cached clip (0154). The
#: intent's opening («Atención, tráfico.») and its audio tags travel as text and
#: count as characters for sizing here. Measured on 2026-10-01 with the four voices:
#: 105 to 109 characters (two tags included) at 128 kbps → `character-cost: 13` each on
#: `eleven_v4` — far under one per character, inside the v4 launch window; this table
#: keeps the LIST price on purpose (the overshoot is the safe side).
VOICE_PRICES: dict[str, VoicePrice] = {
    "eleven_v4": VoicePrice(
        0.08,
        "v4: máxima calidad, 90+ idiomas. 1 crédito/carácter medido; lista 0,08 $/1K "
        "(0,022 $ de lanzamiento hasta el 12-10-2026, no usado para dimensionar)",
    ),
    "eleven_v4_turbo": VoicePrice(
        0.04,
        "v4 Turbo: ~100 ms según la doc; 0,5 créditos/carácter medido; lista 0,04 $/1K "
        "(0,011 $ de lanzamiento hasta el 12-10-2026)",
    ),
    "eleven_flash_v2_5": VoicePrice(
        0.04,
        "Flash v2.5: ~75 ms según la doc, 32 idiomas; 0,5 créditos/carácter medido; 0,04 $/1K",
    ),
}

#: Speech to text, billed per HOUR of audio. Measured on 2026-10-01: 3,44 s of
#: audio → `character-cost: 4` and `fiat-cost-before-overages: 0.0004` (USD) in the
#: response headers, which is 0,22 $/h to the cent (0,21 $/h at that sample).
TRANSCRIPTION_PRICES_USD_PER_HOUR: dict[str, float] = {"scribe_v2": 0.22}
DEFAULT_TRANSCRIPTION_MODEL = "scribe_v2"

#: How many characters one SECOND of synthesised speech carries. Measured on
#: 2026-10-01: 34 characters → 3,44 s (v4), 3,52 s (v4 Turbo), 3,02 s (Flash) with a
#: premade voice speaking Spanish — 9,7 to 11,3 characters per second. The slowest
#: (9,7) is what turns a MINUTE of quota into characters when sizing a plan, because
#: fewer characters per second is more seconds per euro and the cost per minute is
#: what `test_money_authority` needs; the quota itself is counted in REAL audio
#: seconds, never with this number.
MEASURED_VOICE_CHARS_PER_SECOND = 9.7
MEASURED_VOICE_CHARS_PER_SECOND_SAMPLE: tuple[float, ...] = (9.88, 9.66, 11.26)


def voice_price_for(model: str) -> VoicePrice:
    """An unknown voice model is priced as the dearest known, never at zero."""
    return VOICE_PRICES.get(model) or max(
        VOICE_PRICES.values(), key=lambda p: p.usd_per_1k_characters
    )


def voice_cost_nanoeuros(model: str, characters: int) -> int:
    """What synthesising `characters` costs with `model`, rounded UP."""
    usd = characters / 1000 * voice_price_for(model).usd_per_1k_characters
    return math.ceil(usd * USD_TO_EUR * NANO)


def transcription_cost_nanoeuros(model: str, audio_ms: int) -> int:
    """What transcribing `audio_ms` costs, rounded UP; unknown = the dearest known."""
    per_hour = TRANSCRIPTION_PRICES_USD_PER_HOUR.get(
        model, max(TRANSCRIPTION_PRICES_USD_PER_HOUR.values())
    )
    return math.ceil(audio_ms / 3_600_000 * per_hour * USD_TO_EUR * NANO)


def voice_minute_nanoeuros(model: str) -> int:
    """The cost of ONE minute of synthesised speech with `model`, for sizing a plan."""
    return voice_cost_nanoeuros(model, math.ceil(60 * MEASURED_VOICE_CHARS_PER_SECOND))


#: **Prices this product STOPPED paying, with the date and the reason.**
#:
#: A withdrawn price is not deleted without a trace, for the same reason
#: `custom_domain` did not delete its column (issue #157): whoever reads tomorrow
#: that «los mapas eran el 72% del coste variable» has to be able to get here and
#: see when that stopped being true, instead of concluding the sentence was badly
#: measured.
#:
#: And it is kept as PROSE and not as a `MeteredPrice`: a price inside a
#: structure can be read again with a `[...]`, and then it sizes a plan again.
#: This cannot be multiplied by anything.
TARIFAS_RETIRADAS: dict[str, str] = {
    "maps_load": (
        "Google Maps Dynamic Maps, 0,0064 €/carga con 10.000 gratis al mes POR CUENTA "
        "(developers.google.com/maps/billing-and-pricing/pricing). Retirada el 2026-08-13 "
        "con la migración a MapLibre + OpenFreeMap + PNOA (issue #212): ya no se llama a "
        "Google, así que no hay tarifa que aplicar ni tramo gratuito que agotar. Era la "
        "línea MAYOR del coste variable de un Estudio —el 72% del desglose— y su "
        "desaparición es lo que hizo posible el reprecio de la issue #63 sin tocar el "
        "resto del modelo. La carga se sigue CONTANDO (`kind = map_load`); lo que no "
        "tiene es precio. Ver `NO_COST_ON_THE_ROW['map_load']`"
    ),
}

#: What the platform costs to run per month: cluster, Postgres, backups, the
#: Ollama host for embeddings.
#:
#: **40 € — and it is NOT a fixed block, which changes how the break-even below
#: should be read.** The platform starts on borrowed infrastructure billed as a
#: proportional share of consumption, so this figure GROWS with tenants instead
#: of being amortised across them. Classic SaaS unit economics assume a fixed
#: block that gets cheaper per customer as you add customers; that is not the
#: shape here.
#:
#: The practical consequence: `break_even_tenants` is honest at TODAY's scale
#: and increasingly optimistic beyond it, because it holds this constant while
#: reality would raise it. Re-measure rather than extrapolate. The day the
#: infrastructure becomes a real fixed cost — a dedicated cluster, a reserved
#: instance — this comment stops applying and the amortisation logic starts.
INFRASTRUCTURE_EUR_MONTH = 40.0
INFRASTRUCTURE_NOTE = (
    "40 €/mes en infraestructura prestada, facturada como consumo PROPORCIONAL: "
    "crece con los tenants en vez de repartirse entre ellos"
)
#: True while the figure above scales with usage. Read it before treating the
#: break-even as a target: with proportional infrastructure there is no fixed
#: block to spread, and the first paying customer already covers their own share.
INFRASTRUCTURE_IS_PROPORTIONAL = True


# --- Analytical accounting: the allocation criteria ---------------------------
#
# Allocating a shared cost **is not a fact, it is a modelling decision** (issue
# #180). A euro charged to a customer without saying why is a number nobody can
# argue with a month later: you see the figure and you do not see where it came
# from.
#
# They live here, in the domain and not in the template that paints them, for the
# same reason as `USAGE_KIND_LABELS`: one single list, and the screen SERVES it
# instead of writing its own. A second copy in an `.astro` drifts from the first
# the day somebody changes the criterion and not the template — and then the
# panel would explain an allocation that is no longer made.


#: Each allocation criterion, written to be read **next to the number**.
ALLOCATION_CRITERIA: dict[str, str] = {
    "ia": (
        "se imputa al tenant que hizo la llamada: cada fila de `usage_events` lleva su "
        "`tenant_id` y el coste congelado de ESA llamada, así que no hay reparto que "
        "decidir — es atribución directa"
    ),
    "mapas": (
        "NO hay nada que imputar desde el 2026-08-13: los mapas los sirven OpenFreeMap y "
        "el PNOA del IGN y no cobran por carga (#212), así que la línea vale cero por "
        "TARIFA y no por reparto. Hasta ese día no se imputaba por otro motivo — las "
        "10.000 cargas gratis al mes eran por CUENTA de Google, así que «¿costó algo "
        "esta carga?» dependía del orden en que llegaron las de TODOS"
    ),
    "infraestructura": (
        "NO se divide entre los tenants: es consumo proporcional sobre un clúster "
        "prestado, así que CRECE con ellos en vez de diluirse. El reparto clásico "
        "«coste fijo ÷ nº de clientes» miente a escala en este producto"
    ),
    "estructura": (
        "fuera del coste de servir: dominios, Sanity, GitHub y shadcnblocks son gastos "
        "de estructura y no COGS. Meterlos hunde el margen y lo hace moverse por cosas "
        "que no tienen nada que ver con el cliente"
    ),
    "sin_coste": (
        "una llamada sin coste registrado NO se suma como cero: se cuenta aparte y se "
        "enseña. «No lo sé» y «fue gratis» son respuestas distintas y solo una de las "
        "dos se puede sumar"
    ),
}

#: What does NOT go into the cost of serving, by name. It is shown because the
#: absence has to be readable: a gross margin with no list of what is excluded
#: invites the assumption that everything is in there.
FUERA_DEL_COSTE_DE_SERVIR: tuple[str, ...] = ("dominios", "Sanity", "GitHub", "shadcnblocks")

#: Sources whose cost **is not on the row by design**, with the reason. A `NULL`
#: in `cost_nanoeuros` for one of these is not missing data; on any other source
#: it is. Without this distinction the two things get counted together and the
#: real gap —old rows with no cost— stays hidden behind the map loads, which are
#: most of the rows and are unpriced on purpose.
NO_COST_ON_THE_ROW: dict[str, str] = {
    # The briefing by API key (#585). No model is called on that path: what it
    # spends is ENAIRE, Open-Meteo and our own Postgres, and each of those leaves
    # its own row or its own bucket. The row is the COUNTER the plan cap reads.
    "drone_briefing": (
        "el briefing por clave de API no llama a ningún modelo: se cuenta para el cupo "
        "mensual del estudio y lo que gasta fuera (ENAIRE, Open-Meteo) deja su propia "
        "fila o su propio cubo, así que una tarifa aquí contaría dos veces lo mismo"
    ),
    # **The reason changed on 2026-08-13 (issue #212), and the new reason is
    # STRONGER than the old one.** Until today the load was counted unpriced
    # because Google's free tier was per ACCOUNT, so «did THIS load cost
    # anything?» depended on the order everybody else's arrived in and only had
    # an answer at platform level. Now the maps are served by OpenFreeMap (tiles)
    # and the IGN's PNOA (orthophoto), and neither of the two bills per load: the
    # zero is a REAL PRICE and not an impossible allocation. See
    # `TARIFAS_RETIRADAS`.
    "map_load": (
        "la carga se cuenta y no se tarifa: desde el 2026-08-13 los mapas los sirven "
        "OpenFreeMap y el PNOA del IGN, que no cobran por carga (#212). El cero es la "
        "tarifa de verdad, no un coste desconocido — y no un reparto que no se puede "
        "hacer, que es lo que era mientras el proveedor fue Google"
    ),
    "agent_embedding": (
        "solo se factura con `EMBEDDINGS_BACKEND=gemini`; con un backend propio la "
        "llamada se cuenta sin modelo, sin tokens y sin coste, porque un cero tarifado "
        "se sumaría a los totales como si fuera dinero"
    ),
    # The two Open-Meteo ones (issue #191). The reason is NOT the same as the
    # other two entries' and it is worth reading whole: here the zero **is a real
    # price**, the free tier's, not missing data. That is why Open-Meteo stays
    # out of `METERED_PRICES` —a price there would be used to size a plan, and
    # that tier is NON-COMMERCIAL use, that is, not a price this product can lean
    # on (issue #182)—, and that is why these rows start being written today: the
    # day there is a commercial price, it comes into this file with its date and
    # its source and these rows start being worth money, but the earlier history
    # can no longer be written backwards.
    "weather_forecast": (
        "la llamada se cuenta y no se tarifa: hoy la tarifa es CERO de verdad —el tramo "
        "gratuito de Open-Meteo—, no un coste desconocido. Es un cero con fecha de "
        "caducidad: ese tramo es de uso no comercial (#182) y el precio del comercial "
        "entrará aquí con su fuente"
    ),
    "terrain_elevation": (
        "mismo caso que la previsión: mismo proveedor, mismo tramo gratuito y mismo cero "
        "real. Va en su propia línea porque es otra llamada, y tarifarlas juntas el día "
        "que tengan precios distintos obligaría a reinterpretar el histórico"
    ),
    "cadastre_lookup": (
        "la llamada se cuenta y no se tarifa: el servicio INSPIRE del Catastro es público, "
        "con licencia CC BY 4.0 y sin precio. El cero es la tarifa de verdad, como en los "
        "mapas; lo que se guarda es el VOLUMEN, porque el servicio es de un tercero por "
        "cortesía y no por contrato (#280)"
    ),
    "aemet_observation": (
        "la llamada se cuenta y no se tarifa: AEMET OpenData es gratuito y su única "
        "condición es citar a AEMET como autora. El cero es la tarifa de verdad; lo que "
        "se guarda es el VOLUMEN, porque la cuota es por clave y la clave es una sola "
        "para toda la plataforma (#287)"
    ),
    "air_traffic_lookup": (
        "la llamada se cuenta y no se tarifa: la API de adsb.lol es gratuita, con licencia "
        "ODbL y sin precio. El cero es la tarifa de verdad; lo que se guarda es el VOLUMEN, "
        "porque es un servicio de voluntarios por cortesía y no por contrato, que pide que "
        "se le avise antes de usarlo en producción y anuncia una clave «alimentando» la red "
        "(#296)"
    ),
    "ogn_lookup": (
        "la llamada se cuenta y no se tarifa: la pasarela de la Open Glider Network es "
        "gratuita, con licencia ODbL y sin precio. El cero es la tarifa de verdad; lo que "
        "se guarda es el VOLUMEN, porque es un servicio de voluntarios por cortesía y no "
        "por contrato, que no publica límite (#304)"
    ),
    "ogn_devices_lookup": (
        "la llamada se cuenta y no se tarifa: la base de dispositivos de OGN es pública y "
        "gratuita. Se le pregunta para respetar la elección de «no seguirme» de cada "
        "dueño antes de pintar nada; el cero es la tarifa de verdad y lo que se guarda es "
        "el VOLUMEN (#304)"
    ),
    "voice_tts_cached": (
        "la frase se sirvió de la caché de voz: se pagó una vez, al sintetizarla, y esa "
        "fila de `voice_tts` lleva el coste. El cero es de verdad; lo que se guarda es "
        "el SEGUNDO de audio servido, para que el panel vea lo que sirvió la caché. "
        "No gasta minutos del plan: el cupo de voz cuenta solo lo que se sintetiza y "
        "se transcribe (decisión del dueño, 2026-10-01)"
    ),
    "media_download": (
        "la descarga se cuenta en BYTES y no se tarifa en la fila: la salida de GCS se "
        "factura por CUENTA de facturación, con los primeros 100 GiB del mes gratis, así "
        "que qué descarga es la que se paga es una pregunta de plataforma — la de la "
        "geocodificación. Lo que se guarda es el tamaño del original, que es la unidad "
        "del cupo mensual de descargas (ADR-060, #383)"
    ),
    "building_tile": (
        "la llamada se cuenta y no se tarifa: OpenFreeMap sirve sus teselas gratis y "
        "permite el uso comercial. El cero es la tarifa de verdad, como en los mapas del "
        "navegador; lo que se guarda es el VOLUMEN de las que pide el SERVIDOR para el "
        "resumen de edificios del rodaje, porque el servicio vive de donaciones (#292)"
    ),
}


def no_cost_reason(kind: str) -> str | None:
    """Why that source may carry no cost, or `None` if it should not be missing."""
    return NO_COST_ON_THE_ROW.get(kind)


@dataclass(frozen=True)
class UsageProfile:
    """What one tenant does in a month. The input to a margin calculation."""

    agent_queries: int = 0
    #: What ONE chat turn spends, adding up all of its rounds. **Measured over 37
    #: real turns, not over one call** (issue #118): see
    #: `MEASURED_CHAT_TURN_INPUT_TOKENS`, which explains why the input went up 21%
    #: and the output went down 76% at the same time.
    tokens_in_per_query: int = MEASURED_CHAT_TURN_INPUT_TOKENS
    tokens_out_per_query: int = MEASURED_CHAT_TURN_OUTPUT_TOKENS
    #: What EMBEDDING that same query costs, in tokens of the embedding model. It
    #: goes apart from the two above because **it is paid with another model and
    #: at another price**, which is the same reason OCR stopped sharing the
    #: assistant's `model`. See `MEASURED_QUERY_EMBEDDING_TOKENS`.
    #:
    #: It is THREE measurements added, each with its sample: the Spanish query,
    #: what issue #218's bilingual expansion adds and what issue #489's glossary
    #: adds. It is added here —the place
    #: where a plan is sized— and not in the constant, because what is needed here
    #: is the worst case and what is needed there is what was measured.
    tokens_in_per_query_embedding: int = (
        MEASURED_QUERY_EMBEDDING_TOKENS
        + MEASURED_EXPANSION_EMBEDDING_TOKENS
        + MEASURED_GLOSSARY_EMBEDDING_TOKENS
    )
    ocr_documents: int = 0
    #: The input of one read with the PDF already cropped. **It is not a loose
    #: measurement, it is the formula**: `OCR_FIXED_INPUT_TOKENS + OCR_MAX_PAGES
    #: pages` — 197 + 2 x 532 = 1.261, and the two production rows from
    #: 2026-08-11 give 729 (one page) and 1.261 (two) exactly. The 1.263 that used
    #: to be here was a measurement predating the formula, two tokens over.
    #:
    #: This figure holds as a MEAN because the input is bounded: the API crops
    #: PDFs to `OCR_MAX_PAGES` pages before sending them, so the file size no
    #: longer decides it. Without that crop a mean was a fiction — the same
    #: profile was worth 0,0017 € or 0,0726 € depending on what the user uploaded.
    tokens_in_per_ocr: int = OCR_FIXED_INPUT_TOKENS + 2 * OCR_TOKENS_PER_PDF_PAGE
    #: The BILLED output (visible + reasoning), which is the expensive part and the
    #: one that varies most. See `OCR_BILLED_OUTPUT_TOKENS`: mean of three real
    #: calls.
    tokens_out_per_ocr: int = OCR_BILLED_OUTPUT_TOKENS
    #: Map loads of the month. **They are counted and they no longer cost
    #: anything** since 2026-08-13 (issue #212): the field stays because the
    #: VOLUME is still a fact about the profile —it is the most visited screen in
    #: the product— and because `usage_events` still records it, but it goes into
    #: no sum of euros. See `TARIFAS_RETIRADAS` and
    #: `NO_COST_ON_THE_ROW['map_load']`.
    #:
    #: `billed_map_loads` lived here next door and went with the price: it existed
    #: solely and exclusively to discount Google's free tier, which was per
    #: ACCOUNT and not per tenant. With no price there are no «billed loads», and
    #: a field with that name that never bills anything is the number-shaped
    #: decoration this file hunts.
    map_loads: int = 0
    storage_gb: float = 0.0
    emails: int = 0


#: Stripe. **Bigger than the AI on every plan**, and it comes in two parts that
#: are easy to conflate — the second one was missing here entirely until the
#: prices were checked against the source.
#:
#: Verified 2026-07-27 against https://stripe.com/es/pricing.
STRIPE_CARD_PERCENT = 0.015  # standard EEA card — re-read 2026-08-11, unchanged
#: Premium EEA card — common on business cards. **2,8 %, not 1,9 %**: re-read on
#: stripe.com/es/pricing on 2026-08-11 and the page says «2,8 % + 0,25 €». The
#: 1,9 % that used to be here understated the WORST case's fee by almost a third,
#: which is exactly the case the `premium_card` parameter exists for.
STRIPE_CARD_PERCENT_PREMIUM = 0.028
STRIPE_CARD_FIXED_EUR = 0.25
#: **Stripe Billing charges 0.7% of billing volume ON TOP of the card fee** for
#: pay-as-you-go. Subscriptions go through Billing, so this applies to every
#: charge this product makes. Omitting it understated the fee by about a third.
STRIPE_BILLING_PERCENT = 0.007
STRIPE_SOURCE = "https://stripe.com/es/pricing"


def payment_fee_eur(monthly_price_eur: float, *, premium_card: bool = False) -> float:
    """What Stripe keeps from one monthly charge: card fee PLUS Billing.

    `premium_card` is not exotic: business and rewards cards are premium, and a
    B2B product sees plenty of them. It is off by default because the standard
    rate is the common case, but a margin computed for a worst case should turn
    it on.
    """
    card_percent = STRIPE_CARD_PERCENT_PREMIUM if premium_card else STRIPE_CARD_PERCENT
    return (
        monthly_price_eur * card_percent
        + STRIPE_CARD_FIXED_EUR
        + monthly_price_eur * STRIPE_BILLING_PERCENT
    )


def _agent_nanoeuros(profile: UsageProfile, model: str) -> int:
    return profile.agent_queries * cost_nanoeuros(
        model,
        TokenUsage(
            input_tokens=profile.tokens_in_per_query, output_tokens=profile.tokens_out_per_query
        ),
    )


def _embedding_nanoeuros(profile: UsageProfile, embedding_model: str) -> int:
    """What EMBEDDING this profile's queries costs (issue #145).

    Its own function and its own model, for the same reason as `_ocr_nanoeuros`:
    a call priced with another one's `model` is a wrong cost that adds up. Here
    the error would run the opposite way to OCR's —the embedding model is 7,5
    times cheaper on input than the assistant's— but it makes no difference: the
    bug is not the direction, it is sharing the variable.

    **Careful with reading this number and concluding it was superfluous.** It
    comes out as small change —about a thousand times less than the answer it
    accompanies— and it still has to be counted, for two reasons the total does
    not show: it grows with USE and not with the number of customers, and it is
    paid even when the answer never arrives. A small cost nobody measures is how
    the map one started.
    """
    return profile.agent_queries * cost_nanoeuros(
        embedding_model, TokenUsage(input_tokens=profile.tokens_in_per_query_embedding)
    )


def _ocr_nanoeuros(profile: UsageProfile, ocr_model: str) -> int:
    """**OCR is priced with ITS model, never with the assistant's.**

    The two costs lived in the same function and shared the `model` parameter, so
    OCR was billed at `DEFAULT_MODEL` — `gemini-3.5-flash-lite`, at 0,30/2,50
    $/M — when `DEFAULT_OCR_MODEL` is the big Flash, at 1,50/7,50. **Four times
    dearer, and the breakdown took it as good**: the «ocr» line of a PRO's margin
    came out 0,36 € when the real measured spend is 1,56 €.

    `record_usage` always did it right —it prices by the model the call returned—
    so the RECORDED usage was never wrong; what was wrong was the model a plan is
    sized with, that is, the number looked at BEFORE deciding a price. That the
    constant existed and went unused is what made it invisible:
    `ocr_cost_nanoeuros` does name it.
    """
    return profile.ocr_documents * cost_nanoeuros(
        ocr_model,
        TokenUsage(
            input_tokens=profile.tokens_in_per_ocr, output_tokens=profile.tokens_out_per_ocr
        ),
    )


def cost_breakdown(
    profile: UsageProfile,
    model: str = DEFAULT_MODEL,
    ocr_model: str = DEFAULT_OCR_MODEL,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
) -> dict[str, int]:
    """Variable cost split by source, in nano-euros.

    The split is the point. In aggregate a Pro tenant costs about 7 €/month and
    it read as "AI is expensive"; broken down it was **mapas 72%, OCR 24%,
    asistente 3%** — the map load on the busiest screen in the product was the
    one quietly setting the margin, not the token bill everybody talks about.

    **THE MAPS LEFT THIS BREAKDOWN ON 2026-08-13 (issue #212), and the biggest
    line went with them.** It is not that they got cheaper: they stopped having a
    paying vendor — MapLibre + OpenFreeMap + PNOA, none of them charges per load.
    So the `"mapas"` key is not zero, **it is not there**, which is what stops it
    from being added up and what forces a look at `TARIFAS_RETIRADAS` to find out
    where it went. The split for a Studio with the same quotas becomes **OCR 86%,
    asistente 10%, almacenamiento 3%**: the conclusion is INVERTED, and what was
    left on top is the only capability this product can cap.

    **OCR went from 22% to 24% on 2026-08-12 and not because more gets read**: the
    prompt grew when it started classifying the document (issue #82), 197 → 733
    input tokens per call. It is the line that moves most with a product decision,
    so it is recomputed every time that prompt is touched.

    **That split was «mapas 88%, OCR 6%» until 2026-08-11 and the difference was
    not that the maps changed**: OCR was priced here with `DEFAULT_MODEL`, a
    quarter of its real price (see `_ocr_nanoeuros`). It is kept written down
    because it is the exact precedent of today's: a headline repeated in prose
    without being recomputed turns into folklore, and this one has fallen twice.

    `ocr_model` is a separate parameter and not the same `model`: see
    `_ocr_nanoeuros`. `embedding_model` is one for the same reason.

    **«embeddings» is a line of its own even though it comes out at 0,1%** (issue
    #145). Hiding it inside «asistente» would be exactly what made it invisible:
    it was in no figure, so nobody could say whether it was 0,1% or 30%. A line
    that can be read and dismissed is the opposite of a cost that cannot even be
    looked at.
    """
    agent = _agent_nanoeuros(profile, model)
    ocr = _ocr_nanoeuros(profile, ocr_model)
    return {
        "asistente": agent,
        "embeddings": _embedding_nanoeuros(profile, embedding_model),
        "ocr": ocr,
        "almacenamiento": int(
            profile.storage_gb * METERED_PRICES["storage_gb_month"].eur_per_unit * NANO
        ),
        "email": int(profile.emails * METERED_PRICES["email"].eur_per_unit * NANO),
    }


def variable_cost_nanoeuros(
    profile: UsageProfile,
    model: str = DEFAULT_MODEL,
    ocr_model: str = DEFAULT_OCR_MODEL,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
) -> int:
    """What one tenant costs us in a month, EXCLUDING fixed infrastructure.

    Excludes the payment fee too, which depends on the price rather than on
    usage — see `payment_fee_eur`, and note it is larger than the AI on Basic.

    It includes each query's embedding since issue #145. Being the smallest line
    of the breakdown does not make it optional: it was being paid before just the
    same, only no figure in the product said so.

    **And it does NOT include the maps since 2026-08-13 (issue #212)**, because
    they no longer cost anything: `profile.map_loads` still describes the volume
    and goes into no sum. This function dropped ~72% for a Studio profile from
    one day to the next with no quota changing, and that is what has to be known
    before comparing a figure from today with one from yesterday.
    """
    agent = _agent_nanoeuros(profile, model)
    embeddings = _embedding_nanoeuros(profile, embedding_model)
    ocr = _ocr_nanoeuros(profile, ocr_model)
    metered = (
        profile.storage_gb * METERED_PRICES["storage_gb_month"].eur_per_unit
        + profile.emails * METERED_PRICES["email"].eur_per_unit
    )
    return agent + embeddings + ocr + int(metered * NANO)


def break_even_tenants(monthly_price_eur: float, profile: UsageProfile) -> float:
    """How many tenants on this plan pay for the platform.

    The number that answers "am I profitable from day one", and the reason
    modelling only token costs would have been useless: at these prices the
    variable cost is noise and the answer is almost entirely
    `INFRASTRUCTURE_EUR_MONTH / price`.

    Returns infinity when a tenant costs more than they pay, which is the shape
    a plan takes when its free allowances are too generous.

    **Only valid at today's scale.** `INFRASTRUCTURE_IS_PROPORTIONAL` is true:
    the infrastructure bill grows with tenants rather than being spread over
    them, so this holds constant something that would rise. Treat the answer as
    "how many customers cover today's bill", not as a target that gets easier.
    """
    contribution = (
        monthly_price_eur
        - variable_cost_nanoeuros(profile) / NANO
        # The card fee comes off every charge, so it belongs in the contribution
        # and not in the fixed block.
        - payment_fee_eur(monthly_price_eur)
    )
    if contribution <= 0:
        return float("inf")
    return INFRASTRUCTURE_EUR_MONTH / contribution
