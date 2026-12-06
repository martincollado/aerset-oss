# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan limits and entitlement checks.

Pure data + pure functions. Enforcement happens in the API write paths; this
module only says what a plan allows. `None` means unlimited.

THE LADDER — free / basic / pro / expert. Two things move a tenant up it:

1. **Volume.** Projects, shoots per month, portfolio pieces, clients, team
   members.
2. **Capabilities that cost us money or sell the product.** Own permit rules,
   the regulatory agent, storyboard generation.

**The compliance core is free for everyone on purpose.** The permit engine, the
MIR extension, the flight and maintenance logbooks, the weather VERDICT, the live
ENAIRE/NOTAM lookup and the field dossier — the single PDF a shoot exports to
show an inspector — are never gated. Charging to plan a *legal* flight would push
a free user to fly without planning — the worst thing a compliance product can
incentivise. What is paid is what grows a business (more projects, a team) or
what runs up a real per-call bill. The dossier is the sharpest case of the rule:
it composes documents the operator already uploaded and costs us nothing per
call, so gating it would mean someone cannot show their own insurance because
they did not pay.

**And since issue #241 the same holds for the way OUT of the logbook**, which is
the sharper half of the rule: `GET /v1/flights/{id}/sheet` and
`GET /v1/flights/export.csv` carry no plan check either. Rationing somebody's
export of their own data is precisely the behaviour this product differentiates
itself from — the customer who asks about it first is the one who already has
years of hours written down somewhere else and is measuring what happens if we
do not convince them. A quota there would also be decoration in the sense the
member cap and the OCR one taught: `csv` is in the standard library, `reportlab`
is already in the image, and there is no model, no third party and no bucket
behind either route, so it would protect us from no spending at all.

**This paragraph used to say «weather (hourly dashboard included)» and it stopped
being true on 2026-08-12 (issue #98), so the sentence moved rather than the
promise.** What is tiered is the PLANNING HORIZON — how many days ahead you can
browse, and how far the hour-by-hour grid reaches — through
`extended_forecast`. What is NOT tiered, on any plan, is the answer to «can I
fly this shoot»: `GET /v1/geo/weather` always assesses the window that was asked
about, always keeps the day that was asked about, and never drops a field. The
line is written once, in `forecast_horizon()` below and in `geo.py::_por_plan`,
and it fails towards showing MORE: a plan whose horizon is shorter than the
shoot's own date still gets that date in full.

**Three cuts were considered and REFUSED, and they are written down because the
reason is safety and not taste.** (1) Hiding `wind_gusts_10m` from the base tier
while still showing mean wind: 6 m/s of wind next to a hidden 18 m/s gust is a
frame that invites somebody to fly. (2) Hiding `visibility`, for the same reason
one step further — it is the field that turns a legal VLOS operation into one
that is not. (3) Dropping the per-hour `worst` verdict and leaving the numbers:
that would hand the free tier five raw figures and no reading of them, which is
worse than either extreme. **Depth is sellable; a partial hazard picture is
not** — the free tier is shown less, never something different.

**`custom_domain` WAS on this ladder and was withdrawn on 2026-08-12 (issue
#157, from #102), and its absence is pinned by `test_entitlements.py`.** It is
the only capability this table has ever lost, so the reason is written where the
table is: issue #102 measured the path against production and the verdict is not
about code. The application works end to end; the customer's request never
reaches it. The TLS handshake is cut for an SNI we do not know — there is not
even a certificate to reject — and behind it an empty Envoy 404 would be
waiting. Port 80 answers nothing, so no ACME HTTP-01 is possible either. Every
domain would need, by hand and per customer: an authorisation, a certificate, an
entry in the certificate map, an edit to the `HTTPRoute`, and a deploy.

**Selling what cannot be delivered is worse than not offering it**, and #63 —
pricing — was about to be decided on a table that still carried it. What is NOT
withdrawn is the free `<slug>.lowlevel.studio` subdomain (ADR-011) nor the
resolution machinery it shares: `classifyHost()`, `/p/<slug>` and
`app_tenant_by_domain()` are untouched, because they are what reactivation
starts from. The plan for that is written in the reactivation issue and in
`apps/backoffice-web/src/pages/docs/dominio-propio.astro`, which is the record of
what was measured.

**The two AI capabilities are metered, not just gated.** The regulatory agent
and storyboard generation each cost real money per call, so a plan that included
them without a ceiling would be an open invoice. `*_per_month` caps them; the
write path returns 402 when the cap is reached, it never fails silently.

**And since issue #99 the plan also decides WITH WHICH MODEL it is served**, in
`PLAN_MODELS` further down — a margin lever that touches no price. It is not a
`Limits` column and the reason is written where the table is; what matters here
is that it obeys the same rule as everything else in this file: nothing else in
the product may hold a second copy of it.

**OCR is the one core feature that is paid.** Storing a document and typing its
expiry by hand stays free; having Gemini read the expiry off it is the metered,
per-call part, so it starts at `basic`. That is the deliberate exception to
"the core is free".

**The crew roster and third-party operators carry NO cap, and that is a decision
with an argument** (issue #114, ADR-030). Naming the observers of an EVLOS
operation is what makes it communicable at all, so a cap there would charge for
flying legally — the thing the paragraph above forbids. What settles it is that
**the cap for people who need ACCESS already exists and it is `members`**: a crew
row has no session, cannot open the studio and consumes no seat, so a second cap
would charge twice for the same thing under two names. The day these rows become
collaborators with accounts (issue #44), the cap that applies is that one, not a
new one. `test_entitlements.py` pins the absence so it stays a decision.

**The repair log carries NO cap either, and the argument is a different one**
(issue #113, ADR-034). Charging to record what broke pushes people not to record
it, and that record is exactly what an operator shows when something goes wrong —
so a cap there would price the one artefact this whole section says must stay
free. It also costs us nothing per call: no model, no third party, no bucket.
And then the same finisher as the crew roster applies: **a repair hangs off a
piece of equipment, and `equipment` is already capped**, so a second cap would
charge twice for the same thing under two names. `test_entitlements.py` pins this
absence too.

**The operational checklists carry NO cap either, and here the argument is the
bluntest of the three** (issue #229). Those are the three moments a pilot checks
before leaving, before taking off and after landing — a safety list. **Charging
for a safety list pushes people to skip it**, and a checklist that gets skipped
because a counter ran out is worse than one that never existed, because the
studio believed it had one. Nothing here costs anything per call: no model, no
third party, no bucket. And the finisher of the other two applies unchanged — a
checklist hangs off a SHOOT, and `shoots_per_month` is already capped, so a second
cap would charge twice for the same thing under two names. That covers the
templates, the ticks and the per-item switch alike: switching off a house line is
deciding which checks apply to your own operation, which is the same call as
toggling a global permit rule, and that one has been free on all four rungs since
it existed. `test_entitlements.py` pins the absence.

**THE SEPTEMBER 2026 SPLIT (issue #306, the owner's decision of 2026-09-23).**
The features built that month were split between «always free» and «from a
paid rung», printed on `/precios` — and **no gate closes during the closed
beta**. They switch on when the beta ends, all at once, with ONE environment
key (`PLAN_GATES_ENFORCED`, see `DEFERRED_GATES` below).

**Always free, and no column may ever gate them**, for the reason of the
paragraphs above told once more: they are what a pilot reads before deciding
whether and how to fly, so charging for them pushes somebody to fly without
reading them. The shoot's traffic light (#278); the RD 517 distances to
buildings, A3's 150 m and the infrastructure zones (#280, #286); the NOTAM; the
visible traffic of adsb.lol and the Open Glider Network (#296, #304); the
shoot's light (#279); the GNSS satellites under an OPEN sky (#288); the link to
the ministry's mobile coverage map (#305); the shoot's own 3D view (#292); and
the insurance policies that name aircraft (#281). None of them is a column of
`Limits`, and `test_entitlements.py` pins that none of their names can become
one — `ALWAYS_FREE_SAFETY` is the list it reads.

**From Piloto** — what deepens the reading without changing it:
`advanced_weather` (choosing the model, the density altitude and AEMET's «now»;
the wind at the shoot's height and the shear are NOT in it — they are shown on
every plan, because hiding them beside the 10 m wind is the cut #98 refused for
safety, see the column), `flight_3d` (the
flight in 3D inside the analysis, #303), `gnss_terrain` (the satellites with the
terrain that hides them, #288) and `cadastre_heights` (the Catastro's building
heights in the two 3D views, #303). **From Estudio**: `equipment_labels`, the
fleet's printable QR sheet (#281) — a fleet big enough to need a label sheet is
a team's fleet.

**`advanced_weather` is a column of its own and does NOT reuse
`extended_forecast`, and the reason is the switch.** `extended_forecast` is
ENFORCED today (a Gratis browses seven days), while the model chooser, the air
at height and the station are open to every plan today. Folding the new ones
into that column would have closed them for Gratis the day this deployed —
exactly what the owner ruled out — or it would have made one column obey two
regimes, enforced for the days and deferred for the rest, which is a
distinction nobody reading `Limits` could see. Two columns on the same rung
cost one row on `/precios` and say the truth: depth of days since August,
depth of air from the end of the beta.
"""

from dataclasses import dataclass

from aerset_domain.costs import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_MODEL,
    DEFAULT_OCR_MODEL,
    PREFLIGHT_VIDEO_MODEL,
)
from aerset_domain.enums import Plan
from aerset_domain.errors import QuotaExceeded
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import quota_messages


@dataclass(frozen=True)
class Limits:
    projects: int | None
    shoots_per_month: int | None
    locations: int | None
    equipment: int | None
    portfolio_pieces: int | None
    #: The client book (issue #46).
    #:
    #: **It is capped, and the argument is this module's header applied, not an
    #: exception to it**: what is free is the COMPLIANCE CORE —planning a legal
    #: flight, the flight logbook, the dossier—, and what is paid for is «what
    #: grows a business (more projects, a team)». Knowing who you work for, with
    #: their tax number and their history, is exactly that: commerce, not
    #: compliance. Nobody stops flying legally for want of a fourth client card.
    #:
    #: **It costs no money per call, and that is why the cap is one of VOLUME and
    #: not of spend** — the same family as `locations` and `equipment`, not that
    #: of `agent_queries_per_month`. It is counted with `enforce_quota` over the
    #: `clients` rows, which is the same counter painted in `/studio/ajustes`:
    #: showing a number different from the one that refuses is what turns a cap
    #: into a bug (issues #118 and #142).
    #:
    #: **And the 402 never offers a plan upgrade to whoever is already at the
    #: top, by construction and not by an `if`**: PRO and EXPERT are unlimited, so
    #: this cap can only fire on FREE and on BASIC, which always have a rung
    #: above. `QuotaExceeded.upgradable` is `True` here and it is true. The day
    #: PRO stops being unlimited, this comment stops holding and it has to go
    #: through `plan_above` the way `enforce_agent_query` does.
    #:
    #: Deleting a client is a hard delete, so this counter cannot be reset any
    #: other way than the visible one — and it **frees no quota of anything
    #: else**: it is not the OCR trap (issue #118), where deleting handed back
    #: reads already paid for to Gemini. Here deleting a card hands back a slot in
    #: a list, which is what the list means.
    clients: int | None
    members: int
    #: **`custom_domain` was here and was withdrawn on 2026-08-12 (issue #157).**
    #: It is not replaced by a boolean at `False` on all four plans: that would
    #: leave it in `capacidades.ts` as a closed door and the studio would go on
    #: naming the custom domain, which is exactly what is being withdrawn. The
    #: `tenant_settings.custom_domain` column DOES stay (see
    #: `persistence/models.py`).
    custom_permit_rules: bool
    # AI capabilities. The boolean is the gate (is it in the plan at all); the
    # per-month integer is the ceiling (how much, 0 = none, None = unlimited).
    # They are kept apart so a plan can include a feature with a hard cap.
    agent: bool
    agent_queries_per_month: int | None
    #: Briefings a third party (Lightwake, issue #585, its ADR-047) may ask for
    #: this month with one of the studio's read-only API keys, counted per STUDIO
    #: over every key it holds. **Every plan has it, Gratis included**, which is
    #: the owner's decision of 2026-11-28 («todos los planes, con cupo»): the
    #: briefing is the free compliance core read from somewhere else, and what
    #: the figure bounds is not money —no model is called on that path— but the
    #: calls to ENAIRE it spends on the platform's shared budget. Figures chosen
    #: conservatively by the session that built it and listed for the owner;
    #: `aerset_domain.api_keys` has the per-key rate on top of this.
    drone_briefings_per_month: int | None
    storyboards: bool
    storyboard_generations_per_month: int | None
    #: The frames come out WITHOUT the Aerset watermark (issue #66).
    #:
    #: **The mark is composed on SERVE, not on generate, and that is the whole
    #: decision.** See `aerset_api/storyboard_watermark.py` for the how; what
    #: has to be known here is why it is a column and not a side effect of
    #: generation: stamped onto the stored bytes, whoever upgrades keeps the mark
    #: **for ever** unless they pay for a sketch again (0,041 € and one unit of
    #: quota) to obtain exactly the same drawing. A lever that survives the
    #: payment is not a lever, it is a fault. Composed on serve, upgrading removes
    #: it on the next load and downgrading puts it back, which is what turns it
    #: into a difference of plan and not a mark of the moment it was drawn.
    #:
    #: **The rung is «Piloto and Estudio MARKED / Productora clean», and since
    #: 2026-08-13 that lever does real work** (issue #63's repricing). Until today
    #: it said «Estudio marked / Productora clean» with a written caveat: Gratis
    #: and Piloto did not generate a single frame to mark (`storyboards=False` on
    #: both since 2026-08-05), so the column only separated the top two rungs.
    #: **That sentence is no longer true**: Piloto draws five sketches a month,
    #: and it draws them marked.
    #:
    #: Gratis stays at `False` and still does not draw, so there the column
    #: remains monotonic and not decorative: the day Gratis generates a frame, the
    #: mark is already in place.
    #:
    #: What the lever now separates is **whoever hands the frame to an end
    #: client** —Productora— from whoever uses it as working material, which is
    #: what makes a marked sketch a difference that shows in the place where it
    #: matters: when sharing the storyboard.
    unbranded_storyboards: bool
    # OCR of uploaded documents. `document_ocr` is the gate; the cap bounds the
    # Gemini bill. Document storage itself is never gated — and that stays true
    # after ADR-060 (2026-10-02): what is capped there is MEDIA (a studio's photo
    # and video originals, `media_storage_bytes` below), never a compliance paper,
    # the flight manual, an export or what already has its own cap.
    document_ocr: bool
    document_ocr_per_month: int | None
    #: Minutes of PREMIUM voice (ElevenLabs) a month in «Rodando» (#341, wave D):
    #: synthesised alerts, reports and spoken answers, plus the transcribed
    #: questions — counted in REAL audio seconds from `usage_events.audio_ms`. Only
    #: what ElevenLabs bills spends them (synthesis, transcription): a phrase served
    #: from the cache is recorded for the panel and spends NOTHING (owner,
    #: 2026-10-01; `aerset_api.live_voice.QUOTA_KINDS`). The owner's numbers of
    #: 2026-10-01: 0 / 15 / 60 / 240. The SYSTEM voice (`speechSynthesis`) is free
    #: on every plan and is what speaks when this runs out — the quota closes the
    #: premium voice, never the alert: a 402 here makes the client fall back to the
    #: browser's voice.
    #:
    #: **No boolean gate beside it, on purpose**: 0 already means «not included»,
    #: and the feature is behind a per-ACCOUNT switch (`user_features`) that is the
    #: real door while «Rodando» is experimental. **Printed on `/precios` since
    #: 2026-10-01** (owner's decision) WITH the door said out loud: the row of
    #: «Rodando» reads «en pruebas · se activa por invitación», which is what keeps
    #: it from being the CTA to a closed door DESIGN.md forbids. Mirrored in
    #: `planes.ts::premium_voice` and crossed by `test_plan_limits_web.py`.
    premium_voice_minutes_per_month: int
    #: The EXTENDED forecast: more days to browse and more hour-by-hour detail
    #: (issue #98). See this module's header for what it does NOT cut.
    #:
    #: **It is not a door to the weather, it is the depth of the planning**, and
    #: the difference shows in where it applies: the verdict on a shoot's window,
    #: the day being consulted and all of its fields travel the same on all four
    #: plans. What changes is how many days can be BROWSED ahead — the question
    #: «which day next week do I set up the shoot?», which is studio work, not
    #: compliance work.
    #:
    #: **It carries no monthly quota and it cannot carry one.** There is no
    #: per-call invoice to bound: Open-Meteo is not in `costs.METERED_PRICES`
    #: because its free tier is not billed per query — what it has is a
    #: non-commercial LICENCE, noted in `geo.py`, which a counter does not fix. A
    #: quota that protects from no spend is decoration, and that lesson is already
    #: paid for twice in this file.
    extended_forecast: bool
    #: PUBLISHING on the community job board (issue #231, the owner's decision
    #: 3). **Applying is free on all four plans**, Gratis included, and that is
    #: not an omission: it is the community's thesis, which is why the 402 itself
    #: says it out loud (`job_board.CANNOT_PUBLISH_YET`).
    #:
    #: **It is a DOOR and not a quota, and that is the whole argument.**
    #: Publishing costs no money per call —there is no model, no third party and
    #: no bucket behind it—, so a monthly cap would protect no spend and would be
    #: decoration, which is the lesson this file already has paid for twice. And
    #: «having shoots» does not distinguish anything either: `shoots_per_month` is
    #: `None` on all four plans and is noted as decorative in
    #: `COMPROBACIONES_HOY_DECORATIVAS`, so the door had to be a new capability.
    #:
    #: **And what it buys is not margin, it is who publishes.** Risk 7.2.2 of the
    #: dossier is that a board is a list of verified emails of active pilots, that
    #: is, a target: a posting published by a tenant created that morning can
    #: collect applications carrying the qualification status of dozens of people.
    #: With the door at Estudio and Productora, whoever publishes has paid, has
    #: tax details in Stripe and is identifiable — which is a structural
    #: mitigation and not a check somebody has to write.
    job_postings: bool
    #: The EXTENDED WEATHER of issue #287 (issue #306): choosing the numerical
    #: model, and reading hour by hour the wind at the shoot's height, the shear,
    #: the density altitude and the nearest AEMET station's observation.
    #:
    #: **What it does NOT open is the verdict, and that is the column's whole
    #: argument.** The window verdict, each hour's `worst` and their concerns are
    #: computed with the wind aloft and the shear on EVERY plan
    #: (`geo.py::weather`), because the verdict is the free part (see the module
    #: header, #98): a plan without this column sees the same verdict with fewer
    #: figures beside it, never a verdict that forgot the wind at 120 m. And the
    #: default model — the one the traffic light uses — is everybody's.
    #:
    #: A DEFERRED gate (`DEFERRED_GATES`): nothing closes while
    #: `PLAN_GATES_ENFORCED` is off.
    advanced_weather: bool
    #: The recorded flight in 3D inside the analysis screen (#303). The shoot's
    #: own 3D view (#292) is NOT this column: that one shows the zones and the
    #: ceiling over the place somebody is about to fly, and it is free.
    #: A DEFERRED gate.
    flight_3d: bool
    #: The GNSS satellites with the TERRAIN that hides them (#288). The open-sky
    #: count, its DOP and its traffic-light row stay free: measured on six
    #: points, four constellations keep the PDOP far from 6 even in the Cares, so
    #: what the terrain adds is the count, not a different verdict. A DEFERRED
    #: gate.
    gnss_terrain: bool
    #: The Catastro's building heights (floors x 3,66 m) in the two 3D views
    #: (#303). Without it the views extrude OpenStreetMap's buildings, which is
    #: what they did before the Catastro was wired. The RD 517 distances to
    #: buildings (#280) read the Catastro's FOOTPRINTS and are not this column.
    #: A DEFERRED gate.
    cadastre_heights: bool
    #: The fleet's printable QR label sheet, `/studio/equipo/etiquetas` (#281).
    #: From Estudio: a sheet of labels is a team's tool. The per-piece QR's
    #: address and the policies that name an aircraft are not this column.
    #: A DEFERRED gate.
    equipment_labels: bool
    #: How many BYTES of media —a studio's photo and video originals, ADR-060—
    #: the studio may hold (issue #383). GB of 10⁹ bytes, the unit every screen
    #: prints. **A VOLUME cap and not a monthly one**: it does not reset on the
    #: 1st. It is per STUDIO, never per person — fifteen people of a Productora
    #: share it. What is counted is media and nothing else: a compliance paper,
    #: the flight manual, an export, a sketch or the pre-flight clip never count
    #: (see the OCR comment above, still true).
    #:
    #: The capacity a studio really has is this PLUS the extra bytes of the
    #: storage add-on (`tenant_storage.extra_bytes`, written only by the Stripe
    #: webhook through a definer). The counter in `/studio/ajustes` and the 402 of
    #: an upload come out of the SAME function, `tenancy.media_storage_usage`.
    #:
    #: **Downgrading deletes nothing** (ADR-060, the members' rule applied to
    #: bytes): above the cap, the studio keeps, sees, downloads and deletes; it
    #: only cannot upload more.
    media_storage_bytes: int
    #: How many BYTES of ORIGINALS the studio may download in a calendar month.
    #: **Mandatory and not decoration** (the owner's decision 4 of 2026-10-02):
    #: storing 1 GiB in Madrid costs 0,021 € a month and serving it once costs
    #: 0,110 €, so a capacity with no download cap is an open invoice — a
    #: Productora watching its 250 GB twenty times a month is 486 € (study §4.8).
    #: Counted at the moment a signed URL is issued, for the WHOLE object: the
    #: bytes GCS really serves are not observable from here, and counting the
    #: whole file errs towards charging the quota, never the invoice. Posters and
    #: thumbnails do not count. The add-on adds capacity, NOT downloads.
    media_download_bytes_per_month: int


#: One gigabyte as every screen prints it: 10⁹ bytes, like consumer
#: cloud-storage services. GiB (2³⁰) is only for COST (`costs.storage_gb_month`).
GB = 1_000_000_000
MB = 1_000_000


#: **THE LADDER IS NO LONGER READ BY THE RUNG, IT IS READ BY WHO YOU ARE**
#: (repricing of 2026-08-13, issue #63). At 0 → 6 → 29 → 99 €/month each rung
#: describes a JOB, not a height of caps. The question whoever was choosing asked
#: themselves was «how much am I going to use?», and that one cannot be answered
#: before having used the product; the one that can be answered on day one is «do
#: I fly alone, do I have a team, or is this my business?».
#:
#:   - **Gratis** — really trying it out. One project and the whole compliance
#:     core, which is charged for on no plan (see the module header).
#:   - **Piloto (BASIC)** — *the lone enthusiast*. `members = 1` is not a cut: it
#:     is the rung's identity, and charging a second seat to somebody who flies
#:     alone was selling an empty slot. In exchange they get what makes the
#:     product enjoyable without a team — the assistant with a real quota,
#:     document reading, the first sketches and the extended forecast.
#:   - **Estudio (PRO)** — *the team*. What separates it from Piloto stops being
#:     «the same product with bigger numbers»: it is the five people, the
#:     uncapped projects and client book, and the own permit rules.
#:     `members = 5` is the rung's frontier.
#:   - **Productora (EXPERT)** — *the business*. Fifteen people and the clean
#:     frame, which is what gets handed to an end client.
#:
#: **What does NOT change with the repricing**: flying is still charged for on no
#: plan (unlimited shoots on all four) and the ladder is still MONOTONIC, so
#: opening something at the bottom forces it open at the top. The internal names
#: `FREE/BASIC/PRO/EXPERT` are never touched: they live in `tenant_settings.plan`,
#: in the metadata of Stripe's Prices and in the webhook.
PLAN_LIMITS: dict[Plan, Limits] = {
    # Realigned 2026-08-03 with the landing page's hobbyist funnel: ONE project
    # with UNLIMITED shoots and chat on a small quota. Flying is charged for on no
    # plan — the monotonic ladder forces it as soon as FREE is unlimited, and it
    # is the pricing thesis: you pay for projects, team and AI features.
    Plan.FREE: Limits(
        projects=1,
        shoots_per_month=None,
        locations=10,
        equipment=25,
        portfolio_pieces=3,
        # Three: the client of the only project that fits in FREE, and two you
        # are pitching to. It serves to really try the client book out and stops
        # short of being one.
        clients=3,
        members=1,
        custom_permit_rules=False,
        agent=True,
        agent_queries_per_month=9,
        drone_briefings_per_month=50,
        storyboards=False,
        storyboard_generations_per_month=0,
        unbranded_storyboards=False,
        document_ocr=False,
        document_ocr_per_month=0,
        premium_voice_minutes_per_month=0,
        extended_forecast=False,
        # Publishing on the board belongs to Estudio and Productora (issue #231,
        # decision 3). Applying IS free here and on all four plans.
        job_postings=False,
        # The September split (#306). Closed here — and OPEN in practice while
        # `PLAN_GATES_ENFORCED` is off, which is the whole closed beta.
        advanced_weather=False,
        flight_3d=False,
        gnss_terrain=False,
        cadastre_heights=False,
        equipment_labels=False,
        # Gratis: 1 GB and 500 MB of downloads. 2 GB was the owner's example
        # for «basic» and would leave Gratis at 0,498 € of worst case, two
        # thousandths from the 0,50 € ceiling of the money test (study §4.1).
        media_storage_bytes=1 * GB,
        media_download_bytes_per_month=500 * MB,
    ),
    Plan.BASIC: Limits(
        projects=15,
        shoots_per_month=None,
        locations=None,
        equipment=None,
        portfolio_pieces=15,
        # Fifteen projects are more than covered by fifty cards: the cap is there
        # so the rung exists, not so it gets hit daily.
        clients=50,
        # **ONE person, and dropping it from 2 to 1 is the rung's decision**
        # (issue #63, 2026-08-13). Piloto is «the lone enthusiast»: the second
        # seat it used to carry was an empty slot nobody used and which at the
        # same time erased the frontier with Estudio, whose identity IS the team.
        # Whoever needs a second person does not need a bigger cap, they need
        # another plan.
        #
        # Lowering a cap expels nobody: `check_quota` refuses the NEXT addition,
        # it never deletes what is already there, and the member cap is enforced
        # by `apps/web/src/lib/membership.ts` with the policy already written in
        # `lib/auth.ts` («downgrading expels nobody»). A Piloto who has two people
        # today keeps both and cannot invite a third.
        members=1,
        custom_permit_rules=False,
        agent=True,
        # 25 → 50. The assistant's quota never bounded anything here: at the
        # measured cost (~0,0018 € a query) fifty are 0,09 € on a 6 € fee. What
        # it bounded was the feeling of counting, which is the opposite of what
        # gets sold to somebody who flies alone.
        agent_queries_per_month=50,
        drone_briefings_per_month=500,
        # **Piloto draws since 2026-08-13** (issue #63). The frame is the
        # catalogue's expensive capability —0,041 € measured, see
        # `costs.DEFAULT_IMAGE_MODEL`—, so the number is chosen for its cost and
        # not for the product: five sketches are 0,20 € a month, that is, a trial
        # sketch and room to redo a couple of frames. What it opens is not a
        # twelve-frame storyboard, it is discovering that the feature exists.
        storyboards=True,
        storyboard_generations_per_month=5,
        # And it draws them MARKED: the watermark is what separates Productora
        # from the rest (issue #66), and from today that column does real work on
        # two rungs instead of one. See `Limits.unbranded_storyboards`.
        unbranded_storyboards=False,
        document_ocr=True,
        document_ocr_per_month=20,
        premium_voice_minutes_per_month=15,
        # The extended forecast belongs to Piloto (issue #63): sixteen days and
        # all the hourly detail. It costs no money per call —Open-Meteo is not in
        # `costs.METERED_PRICES`, see `Limits.extended_forecast`— so leaving it
        # out protected no margin; what it did was take planning depth away from
        # precisely the person who plans without help.
        extended_forecast=True,
        # The job board does NOT belong to Piloto, and the monotonic ladder
        # forces it closed here if it is closed on Gratis. The rung is the one of
        # the dossier's risk 7.2.2: whoever publishes has paid and is
        # identifiable. Applying is still free on this plan.
        job_postings=False,
        # Piloto is the rung of whoever plans alone, and these four deepen the
        # reading of a flight without changing its verdict (#306).
        advanced_weather=True,
        flight_3d=True,
        gnss_terrain=True,
        cadastre_heights=True,
        # The label sheet is a team's tool: it opens with Estudio.
        equipment_labels=False,
        media_storage_bytes=25 * GB,
        media_download_bytes_per_month=10 * GB,
    ),
    Plan.PRO: Limits(
        projects=None,
        shoots_per_month=None,
        locations=None,
        equipment=None,
        portfolio_pieces=50,
        clients=None,
        # **Five people: this rung's identity since #63's repricing.** With
        # Piloto at a single one, the jump to Estudio is no longer explained by
        # «the same caps, higher» — it is explained by the team. The number did
        # not move; what moved is what it means.
        members=5,
        custom_permit_rules=True,
        agent=True,
        agent_queries_per_month=100,
        drone_briefings_per_month=2_000,
        # Opened to PRO on 2026-08-05: it is a production-company feature, and at
        # EXPERT almost nobody ever saw it. The cap comes out of the MEASURED
        # cost —0,041 € per sketch, see `costs.DEFAULT_IMAGE_MODEL`—: 40 are
        # 1,64 € a month, that is, three storyboards with plenty of room to redo
        # frames, which is what actually gets done. **On the 29 € fee of the
        # 2026-08-13 repricing (#63) they are still 5,7% of the revenue**, so the
        # number did not move when the price moved.
        storyboards=True,
        storyboard_generations_per_month=40,
        # Estudio generates sketches and generates them WITH the mark (issue
        # #66). It stopped being «the first one that draws» on 2026-08-13, when
        # Piloto started drawing (issue #63): it is now the second of the two
        # marked rungs.
        unbranded_storyboards=False,
        document_ocr=True,
        document_ocr_per_month=200,
        premium_voice_minutes_per_month=60,
        extended_forecast=True,
        # **Estudio publishes.** It is where the team starts and where hiring
        # somebody from outside for a shoot starts, which is literally what a
        # posting does.
        job_postings=True,
        advanced_weather=True,
        flight_3d=True,
        gnss_terrain=True,
        cadastre_heights=True,
        # **Estudio prints the fleet's labels** (#306): the rung of the team,
        # and of a fleet big enough to need a sheet of them.
        equipment_labels=True,
        media_storage_bytes=150 * GB,
        media_download_bytes_per_month=30 * GB,
    ),
    # **EXPERT stopped being unlimited on assistant and OCR on 2026-08-11 (issue
    # #118), and this is the decision, not an adjustment.** It was at `None` on
    # both, and not because anybody chose it: this very module's header says that
    # a plan with both AI capabilities uncapped «would be an open invoice», and
    # EXPERT had been contradicting it for months.
    #
    # Of the issue's three exits —a high ceiling, leaving it open and alerting,
    # leaving it open and accepting it— the first is chosen: «no limit» becomes
    # «no limit in practice», with its number written down. An alert warns AFTER
    # the spend and bounds nothing; accepting it leaves open the very invoice the
    # docstring forbids.
    #
    # **Where the two numbers come from.** With the per-query cost MEASURED over
    # 37 real chat turns (`costs.MEASURED_CHAT_TURN_INPUT_TOKENS`), EXPERT's
    # margin —99 € minus sketches and fee— runs out at about 49.900 queries a
    # month or about 11.700 OCR reads. The caps are set at around **10%** of that
    # break-even point:
    #
    #   - 5.000 queries = 50x PRO's cap, and 16x what a 15-person team would
    #     spend at a PRO's rate (20 queries per person per month). A production
    #     company does not reach them; a script sustained at 47 an hour —the case
    #     that opened the issue— burns them in four and a half days.
    #     **1.000 since 2026-09-18**: the 5.000 were sized for the Lite (18,5 €
    #     worst case); the assistant now serves `gemini-3.6-flash` at 0,040 € a
    #     turn, so 5.000 would be 200 € on a 99 € plan. The owner chose 1.000 —
    #     40 € worst case, still 10x PRO's cap and 3x what a 15-person team
    #     spends at PRO's rate — with the break-even in view (~2.250 turns; see
    #     `test_money_authority.py`). It is a commercial cap now and says so.
    #     **2026-10-20: the assistant moved to `gemini-3.8-flash`** (0,085 € a turn
    #     at the permanent price, it searches more) and **the 1.000 stays**: the
    #     break-even fell to ~968 turns, so a Productora that uses EVERY cap loses
    #     ~30 € a month from 2027-01-01 (the 3.8 promo halves it until 2026-12-31).
    #     The owner accepted that loss in writing rather than lower the caps:
    #     «estoy dispuesto a perder algo de dinero al principio pero que sea fiable
    #     la plataforma» — see `plan_margin.ACCEPTED_LOSS_AT_THE_CEILING_EUR`.
    #   - 2.000 reads = 10x PRO's cap. 91 documents per working day.
    #
    # The ceiling is NOT a sales argument and the 402's message says so: there is
    # no plan above, so no upgrade is offered there (see
    # `tenancy.enforce_agent_query`). And usage travels in `/v1/tenant` since this
    # same issue, because running into a 402 without having been able to see a
    # counter first is what makes a cap read like a broken product.
    Plan.EXPERT: Limits(
        projects=None,
        shoots_per_month=None,
        locations=None,
        equipment=None,
        portfolio_pieces=None,
        clients=None,
        members=15,
        custom_permit_rules=True,
        agent=True,
        agent_queries_per_month=600,
        drone_briefings_per_month=10_000,
        storyboards=True,
        storyboard_generations_per_month=100,
        # The only plan that delivers the clean frame. It is what separates
        # Estudio from Productora in something that shows when sharing a
        # storyboard, which is exactly where a production company's client looks
        # at it.
        unbranded_storyboards=True,
        document_ocr=True,
        document_ocr_per_month=1_000,
        premium_voice_minutes_per_month=120,
        extended_forecast=True,
        job_postings=True,
        advanced_weather=True,
        flight_3d=True,
        gnss_terrain=True,
        cadastre_heights=True,
        equipment_labels=True,
        # 250 and not 1 TB (decision D3): the assistant ceiling's 2x headroom
        # is what bounds this plan, not its margin; with 250 GB + 40 GB it stays at
        # ~2,02x (`test_money_authority.py`). More is the add-on.
        media_storage_bytes=250 * GB,
        media_download_bytes_per_month=40 * GB,
    ),
}


@dataclass(frozen=True)
class MediaFileLimits:
    """The largest single file a plan may upload to its media library (#383).

    **NOT a `Limits` column, and the absence is a decision** — the shape of
    `PLAN_MODELS` and of the flight import's 20 MB. A per-file maximum is a
    FRONTIER, not a quota: it is not counted, it does not accumulate and it
    does not reset on the 1st, so it has no counter to paint, and
    `test_plan_capabilities_web.py` treats every numeric column of `Limits` as a
    counter that travels in `/v1/tenant`. It is mirrored in `planes.ts`
    (`MEDIA_FILE_CELLS`) and crossed by `test_plan_limits_web.py`, so `/precios`
    prints what the upload route refuses with.

    Why these numbers (study §3.2): at 150 Mbit/s a DJI splits a long take into
    files of ~4 GB, so 4 GB holds any piece of a card without accepting an
    exported hour; 200 MB holds a DNG. Gratis is 100 MB / 500 MB.
    """

    photo_max_bytes: int
    video_max_bytes: int


MEDIA_FILE_LIMITS: dict[Plan, MediaFileLimits] = {
    Plan.FREE: MediaFileLimits(photo_max_bytes=100 * MB, video_max_bytes=500 * MB),
    Plan.BASIC: MediaFileLimits(photo_max_bytes=200 * MB, video_max_bytes=4 * GB),
    Plan.PRO: MediaFileLimits(photo_max_bytes=200 * MB, video_max_bytes=4 * GB),
    Plan.EXPERT: MediaFileLimits(photo_max_bytes=200 * MB, video_max_bytes=4 * GB),
}


def media_file_max(plan: Plan, kind: str) -> int:
    """The largest file of `kind` (`photo` or `video`) this plan uploads."""
    limits = MEDIA_FILE_LIMITS[plan]
    if kind == "video":
        return limits.video_max_bytes
    if kind == "photo":
        return limits.photo_max_bytes
    raise ValueError(f"«{kind}» is not a media kind")


def storage_capacity(plan: Plan, extra_bytes: int) -> int:
    """What the studio may hold: the plan's bytes plus the add-on's (#383)."""
    return limits_for(plan).media_storage_bytes + max(0, extra_bytes)


#: THE STORAGE ADD-ON (issue #383, F3; the owner's decisions 2 and 10).
#:
#: Blocks of 50 GB sold as a QUANTITY line of the SAME subscription as the plan
#: (one invoice, one fixed Stripe fee), with VOLUME pricing: the block is
#: cheaper from 4 and from 20. Amounts in CENTS per block and interval, the
#: intention `sync_stripe_catalog` seeds and reports drift against — **Stripe
#: charges, this does not** (the rule of `PLAN_PRICING`).
#:
#:   1-3 blocks   2,00 €/block/month · 20 €/block/year   (+50 GB  = 2 €)
#:   4-19 blocks  1,75 €              · 17,50 €          (+200 GB = 7 €)
#:   20+ blocks   1,25 €              · 12,50 €          (+1 TB   = 25 €)
#:
#: Not for Gratis (decision D10): Gratis is marketing budget, and whoever needs
#: more than 1 GB is already a Piloto. And it adds CAPACITY, never downloads.
STORAGE_ADDON_BLOCK_BYTES = 50 * GB
STORAGE_ADDON_TIERS: dict[str, tuple[tuple[int | None, int], ...]] = {
    # (up_to blocks — None is «and above» —, cents per block)
    "month": ((3, 200), (19, 175), (None, 125)),
    "year": ((3, 2000), (19, 1750), (None, 1250)),
}
STORAGE_ADDON_PLANS: tuple[Plan, ...] = (Plan.BASIC, Plan.PRO, Plan.EXPERT)
#: How many blocks one studio may hold (1 TB x 4). A ceiling so a typo in the
#: quantity field cannot put 900 blocks on somebody's invoice.
STORAGE_ADDON_MAX_BLOCKS = 80


def storage_addon_cents(blocks: int, interval: str = "month") -> int:
    """What `blocks` blocks cost per interval under VOLUME pricing (all at one tier)."""
    if blocks <= 0:
        return 0
    for up_to, cents in STORAGE_ADDON_TIERS[interval]:
        if up_to is None or blocks <= up_to:
            return blocks * cents
    raise AssertionError("the last tier has no ceiling")  # pragma: no cover


#: **Two checks in this table check nothing today, and they are written down
#: here instead of deleted** (FinOps review of 2026-08-11, issue #118).
#:
#:   - `shoots_per_month` is `None` on all four plans, so `enforce_shoot_quota`
#:     always leaves through the top door. **It is deliberate and it is the
#:     pricing thesis**: flying is charged for on no plan (see FREE's comment).
#:     The check stays because the ladder is monotonic — the day a paid plan
#:     wanted to cap shoots, FREE would have to stop being unlimited first.
#:   - `agent` is `True` on all four, so `enforce_agent_query`'s `check_feature`
#:     never fires. That is deliberate too: the assistant is in FREE with ten
#:     queries, and what separates the plans is the QUOTA, not the door. Removing
#:     the boolean would leave a plan with no way of withdrawing the feature
#:     without setting it to zero, which reads differently on the pricing page
#:     («—» against «0/mes»).
#:
#: They are named because a decorative check gives the feeling of being protected
#: without protecting you: it is the same family as issue #142's member cap,
#: declared and charged for over months without anybody looking at it. The
#: difference is that those OUGHT to have refused something and these ought not,
#: and that difference can only be known if it is written down.
COMPROBACIONES_HOY_DECORATIVAS: tuple[str, ...] = ("shoots_per_month", "agent")

#: **THE GATES THAT WAIT FOR THE END OF THE BETA** (issue #306).
#:
#: The owner's decision of 2026-09-23: the September features get their plan,
#: printed on `/precios`, and **none of these doors closes during the closed
#: beta**. What decides whether they close is ONE environment key,
#: `PLAN_GATES_ENFORCED` — read by the API (`config.py`) and by the web
#: (`lib/config.ts`) out of the same `aerset-config` ConfigMap, off in the base
#: and in both overlays. Turning it on is task t32 of the owner's board, when the
#: beta ends, and it is one line in each overlay (`docs/PENDIENTE-DUENO.md`).
#:
#: **The switch touches ONLY these five.** `extended_forecast`, the storyboard
#: and OCR quotas, the assistant's quota, the job board and every other column
#: enforce exactly as before whichever way it is set — the gates that were
#: already closed stay closed, the ones born this month wait. With the switch
#: off, a route behaves byte for byte as it did before these columns existed.
#:
#: **And a screen never decides on its own**: the web mirrors this set in
#: `apps/web/src/lib/plan-gates.ts`, `test_plan_gates_switch.py` crosses the two,
#: and `capacidades.ts` asks it before marking anything as closed.
DEFERRED_GATES: frozenset[str] = frozenset(
    {"advanced_weather", "flight_3d", "gnss_terrain", "cadastre_heights", "equipment_labels"}
)

#: The surfaces of September that are FREE ON EVERY PLAN, before and after the
#: beta (issue #306). Not columns and never columns: see the module header.
#: They are named here so `test_entitlements.py` can fail the day one of these
#: names appears in `Limits` — a column is the only shape a paywall on them
#: could take.
ALWAYS_FREE_SAFETY: tuple[str, ...] = (
    # The shoot's traffic light (#278).
    "viability",
    "traffic_light",
    # RD 517 distances to buildings, A3's 150 m, infrastructures (#280, #286).
    "buildings",
    "a3_areas",
    "infrastructure",
    # NOTAM, visible traffic (adsb.lol + OGN), the shoot's light (#296, #304, #279).
    "notam",
    "air_traffic",
    "glider_traffic",
    "light",
    # GNSS under an open sky (#288), the mobile coverage link (#305).
    "gnss",
    "mobile_coverage",
    # The shoot's own 3D view (#292) and the policies naming aircraft (#281).
    "shoot_3d",
    "scene",
    "insurance_coverage",
)


def opens(plan: Plan, feature: str, *, gates_enforced: bool) -> bool:
    """Whether this plan opens this capability NOW.

    For a gate of `DEFERRED_GATES` the answer is «yes» on every plan while
    `gates_enforced` is off — the closed beta — and the plan table's once it is
    on. For any other column it is the plan table's, and the switch changes
    nothing. `gates_enforced` has no default on purpose: a caller that forgot to
    ask the environment would close a door during the beta, which is the one
    thing the owner ruled out.
    """
    if feature in DEFERRED_GATES and not gates_enforced:
        return True
    return bool(getattr(limits_for(plan), feature))


#: **WHICH MODEL EACH PLAN IS SERVED WITH** (issue #99). The product's largest
#: measured cost is Gemini, so this is a margin lever: cheap model at the bottom,
#: good one at the top, without touching a single price.
#:
#: It lives in `entitlements.py` because it is the only thing the API obeys, and a
#: second plan table in the route that calls the model would be exactly the bug
#: `capacidades.ts` exists to remove.
#:
#: **It is NOT a `Limits` column, and the absence is a decision.** That table's
#: columns are DOORS (a boolean that closes) and QUOTAS (a number that runs out),
#: and `test_plan_capabilities_web.py` treats any non-boolean column as a quota:
#: it would demand a counter label in `capacidades.ts` and that the name travelled
#: in `/v1/tenant`. A counter of a model name does not exist, and publishing it in
#: the studio's payload would be announcing to a customer which model they are
#: served with — which is not a promise this product makes. What is promised is
#: the verdict and the citations, not the vendor.
#:
#: **It comes out the same on all four plans on purpose**, that is, with no
#: change of behaviour the day it is deployed: tiering it is a decision of price
#: and of perceived quality, and the owner takes it from the panel —with its
#: record of who, when and from what to what— or here, with a deploy. What this
#: issue delivers is the lever; moving it was not for whoever built it.
#:
#: **These three names are the FALLBACK**, and that is why they matter more than
#: they look: if what was chosen in the panel stops being eligible, it falls back
#: here. See `model_eligibility.resolver` — the fallback can never be «the dearest
#: known».
PLAN_MODELS: dict[Plan, dict[str, str]] = {
    Plan.FREE: {
        "asistente": DEFAULT_MODEL,
        # FREE has no OCR (`document_ocr=False`) and no sketches, so nobody uses
        # these two entries today. They are written anyway because the table is
        # read by plan and by surface: a hole would force every consumer to decide
        # what to do with it, and that `if` would end up answering something
        # different in each place. It is cheaper for them to be there and not be
        # called.
        "ocr": DEFAULT_OCR_MODEL,
        "storyboard": DEFAULT_IMAGE_MODEL,
        "voice_alerts": "eleven_flash_v2_5",
        "voice_answers": "eleven_flash_v2_5",
        # The pre-flight video reading (#370), the same on every plan: it spends
        # the ASSISTANT's quota, so its price is already tiered by that cap.
        "preflight_video": PREFLIGHT_VIDEO_MODEL,
    },
    Plan.BASIC: {
        "asistente": DEFAULT_MODEL,
        "ocr": DEFAULT_OCR_MODEL,
        "storyboard": DEFAULT_IMAGE_MODEL,
        "voice_alerts": "eleven_flash_v2_5",
        "voice_answers": "eleven_flash_v2_5",
        # The pre-flight video reading (#370), the same on every plan: it spends
        # the ASSISTANT's quota, so its price is already tiered by that cap.
        "preflight_video": PREFLIGHT_VIDEO_MODEL,
    },
    Plan.PRO: {
        "asistente": DEFAULT_MODEL,
        "ocr": DEFAULT_OCR_MODEL,
        "storyboard": DEFAULT_IMAGE_MODEL,
        "voice_alerts": "eleven_v4",
        # v4 and not v4 Turbo since 2026-10-01 (the coordinator, on the owner's
        # complaint about the answers' quality): 1,2 s is acceptable for an answer.
        "voice_answers": "eleven_v4",
        "preflight_video": PREFLIGHT_VIDEO_MODEL,
    },
    Plan.EXPERT: {
        "asistente": DEFAULT_MODEL,
        "ocr": DEFAULT_OCR_MODEL,
        "storyboard": DEFAULT_IMAGE_MODEL,
        "voice_alerts": "eleven_v4",
        # v4 and not v4 Turbo since 2026-10-01 (the coordinator, on the owner's
        # complaint about the answers' quality): 1,2 s is acceptable for an answer.
        "voice_answers": "eleven_v4",
        "preflight_video": PREFLIGHT_VIDEO_MODEL,
    },
}


#: The CROSS-PROVIDER reserve, per surface (#272, form 4 — the owner's decision
#: on 2026-09-20: «vamos con la reserva cruzada con terra»).
#:
#: `PLAN_MODELS` is what SERVES by default and what a discarded panel choice
#: falls back to; this is the SECOND RUNG behind whatever serves: the model the
#: agent's `FallbackModel` turns to when the served provider retires the model
#: (404) or has a bad minute (5xx, 429, a transport failure). It is on the OTHER
#: provider on purpose — until today served and reserve were the same family, so
#: an outage at Google took both rungs at once, and that is the strongest reason
#: this product has two providers at all.
#:
#: `gpt-5.6-terra` and not `gpt-5.4-mini`: over three passes terra matched
#: `gemini-3.6-flash` on `verdict` (8/8 in all three) and `refusal`, at the same price and
#: half the latency (`docs/decisiones/benchmark-2026-09-18/openai-3pasadas.md`);
#: mini's verdicts moved between passes, and the reserve answers exactly the
#: questions where a worse model is not allowed even for one turn.
#:
#: `None` where the surface has no seam for the other provider (OCR, storyboard:
#: `SURFACES_A_PROVIDER_CAN_SERVE`). When the served model IS the reserve —
#: somebody pointed a plan at terra from `/modelos` — the rung behind it is the
#: code's Gemini default (`model_for_request.served_model_for`), so the reserve
#: is always the other provider whichever one serves.
#:
#: **Inert until `OPENAI_API_KEY` is in `aerset-secrets`**: without the key the
#: agent serves with no second rung and says so once per process
#: (`reserve_key_missing`). The privacy sentence for the turns that DO fall over
#: to a US provider is the owner's (`docs/PENDIENTE-DUENO.md`).
RESERVE_MODELS: dict[str, str | None] = {
    "asistente": "gpt-5.6-terra",
    "ocr": None,
    "storyboard": None,
    # The voice has no second rung of its own: when ElevenLabs cannot speak, the
    # SYSTEM voice of the browser does, and that fallback lives in the client.
    "voice_alerts": None,
    "voice_answers": None,
    # Video understanding has no seam for the other provider.
    "preflight_video": None,
}


def reserve_for(surface: str) -> str | None:
    """The cross-provider second rung for that surface, or `None`."""
    return RESERVE_MODELS[surface]


def model_for(plan: Plan, superficie: str) -> str:
    """The model this plan carries WRITTEN IN THE CODE for that surface.

    It does not look at the database: it is the fallback, not the answer. Whoever
    serves a request asks `aerset_api.model_for_request.modelo_para`, which first
    looks at what was chosen in the panel and uses this when there is no choice or
    when the one there is no longer holds.
    """
    return PLAN_MODELS[plan][superficie]


#: The forecast's BROWSING horizon, in days, per rung (issue #98).
#:
#: They live here and not in `geo.py` for the usual reason: `entitlements.py` is
#: the only thing the API obeys, and a number of days written in the route would
#: be a second plan table — the bug `capacidades.ts` exists to remove.
#:
#: **7 and not 3 at the base.** Seven days is the week that actually gets
#: planned, and it is what issue #98 itself took for granted was already there.
#: Cutting below that stops being «less depth» and starts looking like hiding
#: what the weather will do at the weekend, which is when people shoot.
#:
#: **16 and no more because 16 is what the vendor serves.** Open-Meteo does not
#: give a seventeenth day, so Productora and Estudio tie here on purpose: what
#: separates those two rungs is `unbranded_storyboards`, not an invented number
#: that would not exist on the other side.
FORECAST_DAYS_BASE = 7
FORECAST_DAYS_EXTENDED = 16

#: How many days carry HOUR-BY-HOUR detail. `None` = everything the vendor
#: serves, which today is a few days and not the sixteen.
#:
#: Two days at the base —today and tomorrow— is the window in which a real hourly
#: forecast decides anything; beyond that, `meteo.astro` itself already warns that
#: the hourly detail runs out before the daily series does.
FORECAST_HOURLY_DAYS_BASE = 2
FORECAST_HOURLY_DAYS_EXTENDED: int | None = None


def forecast_horizon(plan: Plan) -> tuple[int, int | None]:
    """`(days of daily series, days with hourly detail)` for that plan.

    One single function for the two dimensions, because both are decided by the
    SAME column and separating them would invite them to stop moving together one
    day. `None` in the second position means «whatever the vendor gives», never
    zero.

    **What this function does NOT decide**, and it has to be read here because it
    is the half that makes the other one defensible: it does not decide whether a
    shoot's window is assessed, nor whether the day consulted comes out in the
    response, nor which fields each hour carries. That is the same on all four
    plans — see the module header and `geo.py::_por_plan`.
    """
    if limits_for(plan).extended_forecast:
        return FORECAST_DAYS_EXTENDED, FORECAST_HOURLY_DAYS_EXTENDED
    return FORECAST_DAYS_BASE, FORECAST_HOURLY_DAYS_BASE


#: The intended catalogue, in CENTS, which is the unit Stripe speaks. Euros as a
#: float would be the classic way to bill someone 38.99999 €.
#:
#: **Stripe is the source of truth for what is actually charged, not this.** A
#: Stripe Price is immutable by design, so changing a number here does not
#: reprice anybody: `sync_stripe_catalog` creates what is missing and REPORTS
#: drift rather than silently minting a second price for the same plan. What
#: this table is for is seeding a fresh account and having something honest to
#: show when billing is switched off.
#:
#: Annual is ten months, so two are free. It is the discount that is easy to say
#: out loud, and paying twelve months up front is the cash a young product needs.
#:
#: VAT: **this is no longer true and it used to say the opposite of what
#: happens.** Since 2026-08-06 `automatic_tax` is ON and Spain is registered and
#: collecting (Stripe Tax -> Locations, `Spain - Small Seller`), so these amounts
#: are the BASE and the customer pays this PLUS VAT — production's Prices carry
#: `tax_behavior: "exclusive"`, checked on 2026-08-11 against the live account.
#: An amount from here presented as «what the customer pays» falls 21% short. See
#: CLAUDE.md (entitlements section) and issue #38, now closed.
#:
#: What that registration does NOT cover still stands: there is no filing setup,
#: and it is the ONLY location, so a customer in another EU country can come out
#: `not_collecting`. `tax_alarm()` logs it at ERROR.
#: **Repricing of 2026-08-13 (issue #63): 0 → 6 → 29 → 99 €/month.** Piloto drops
#: from 15 to 6 and Estudio from 39 to 29; Gratis and Productora do not move. The
#: three paid rungs stop being «the same product for 15, 39 or 99» and start
#: describing a job — see `PLAN_LIMITS`'s header.
#:
#: **This reprices nobody on its own.** A Stripe Price is immutable, so these
#: amounts are the INTENTION: `sync_stripe_catalog` creates what is missing and
#: REPORTS the drift instead of silently minting a second Price for the same plan.
#: Who stays on the old Price and who moves to the new one is a decision of a
#: person with the live account in front of them.
PLAN_PRICING: dict[Plan, dict[str, int]] = {
    Plan.FREE: {"month": 0, "year": 0},
    Plan.BASIC: {"month": 900, "year": 9000},
    Plan.PRO: {"month": 3900, "year": 39000},
    Plan.EXPERT: {"month": 12900, "year": 129000},
}

CURRENCY = "eur"


def price_label(plan: Plan, interval: str = "month") -> str:
    """`"6 €"`, for a plan and interval. Whole euros because every amount in the
    catalogue is whole; a plan priced at 14.99 would need this to change, and the
    assertion in `sync_stripe_catalog` is what would catch it."""
    cents = PLAN_PRICING[plan][interval]
    return f"{cents // 100} €"


# Human-facing plan copy (ES). `order` is the ladder position, so the pricing
# page and the settings screen render the plans without hardcoding the sequence.
#
# **Renamed for the public on 2026-08-12 (issue #175, from the #63 decision):
# the plans are named after the JOB, not the tier** — Gratis · Piloto · Estudio
# · Productora. Only the printed names moved. The internal values
# (`FREE/BASIC/PRO/EXPERT`) live in `tenant_settings.plan`, in the
# `aerset_plan` metadata of the live Prices (see `stripe_metadata.py`) and in the webhook mapping,
# and none of them changed: renaming those would be a migration with a huge
# blast radius for zero user value. Everything that prints a plan name derives
# from this dict (or from its mirror `planes.ts`, tied row by row by
# `test_plan_limits_web.py`), so a future rename is one line here and one line
# there. Known caveat, accepted in #175: the plan «Estudio» coexists with «el
# estudio» (`/studio`, the workspace); if it grates in review, the alternative
# is «Equipo» — a one-line change on each side.
PLAN_INFO: dict[Plan, dict[str, str]] = {
    Plan.FREE: {
        "name": "Gratis",
        "price": "0 €",
        "order": "0",
        "tagline": "Planifica un vuelo legal completo, sin pagar",
    },
    Plan.BASIC: {
        "name": "Piloto",
        "price": price_label(Plan.BASIC),
        "order": "1",
        "tagline": "Para el piloto que empieza a facturar vuelos",
    },
    Plan.PRO: {
        "name": "Estudio",
        "price": price_label(Plan.PRO),
        "order": "2",
        # It named the custom domain until 2026-08-12 (issue #157). This plan's
        # pitch is what it actually delivers: uncapped projects and client book,
        # and the bespoke permit rules. `planes.ts` carries the copy of this very
        # sentence.
        "tagline": "Para el profesional: sin topes y con tus propias reglas",
    },
    Plan.EXPERT: {
        "name": "Productora",
        "price": price_label(Plan.EXPERT),
        "order": "3",
        "tagline": "Para productoras con equipo y storyboards",
    },
}

#: Plans a tenant can actually buy. FREE is the floor, not a purchase.
PAID_PLANS: tuple[Plan, ...] = (Plan.BASIC, Plan.PRO, Plan.EXPERT)


def fallback_catalog() -> list[dict[str, object]]:
    """The catalogue as the code understands it, for when Stripe is not there.

    ## Why it lives here and not in the route that serves it

    It is the PRICE LIST, and the price list is this file. `routes/billing.py`
    used to assemble it by hand reading `PLAN_PRICING`, and that left the billing
    module naming the local catalogue — which is exactly the signal
    `test_money_authority.py` had it flagged for. A route that reads from Stripe
    has no business knowing how our brochure is written.

    **It carries no price ids and therefore nothing can be bought with it.** The
    checkout resolves the id from the catalogue and answers 503 when there is
    none: it informs without pretending to sell.
    """
    return [
        {
            "plan": plan.value,
            "name": PLAN_INFO[plan]["name"],
            "tagline": PLAN_INFO[plan]["tagline"],
            "order": int(PLAN_INFO[plan]["order"]),
            "month_cents": PLAN_PRICING[plan]["month"],
            "year_cents": PLAN_PRICING[plan]["year"],
        }
        for plan in PAID_PLANS
    ]


def limits_for(plan: Plan) -> Limits:
    return PLAN_LIMITS[plan]


#: Places autocomplete SESSIONS a studio may open a month (issue #543). One session is
#: what Google bills (`costs.METERED_PRICES["places_autocomplete_session"]`: the typing
#: of one search up to choosing a place), and it is the unit this cap counts.
#:
#: **Not a column of `Limits` on purpose.** It bounds a platform-paid third-party
#: call, not a product capability: a `Limits` column would have to be printed on
#: `/precios`, mirrored in `planes.ts`, labelled in both languages and carried by
#: `/v1/tenant`, none of which is wanted for an anti-abuse ceiling the owner may move.
#: **BYOK does NOT lift it** (#612, D5): the studio's own key pays the AI providers, and
#: Places is Google Maps money the platform pays whatever the studio's AI key is.
#: Generous next to real use: a studio looks up a handful of places per shoot.
PLACES_SESSIONS_PER_MONTH: dict[Plan, int] = {
    Plan.FREE: 30,
    Plan.BASIC: 150,
    Plan.PRO: 400,
    Plan.EXPERT: 1_500,
}


#: Assistant turns that may be IN FLIGHT at once for one studio (F2, #612, D7).
#:
#: The monthly count bounds how many turns a plan pays for; this bounds how many a studio
#: may run at the same moment, which is what keeps a script on the studio's own key (no
#: cap of ours behind it) from opening hundreds of streams against our agent and database.
#: A lease with a TTL (`reservations`, the pending rows expire), so a killed stream cannot
#: lock a studio out. `None` = no limit; paid plans keep the behaviour they always had.
#: Not a column of `Limits`: an anti-abuse ceiling, not a capability (the Places cap's rule).
CONCURRENT_AGENT_TURNS: dict[Plan, int | None] = {
    Plan.FREE: 2,
    Plan.BASIC: None,
    Plan.PRO: None,
    Plan.EXPERT: None,
}

#: The same ceiling for a turn paid with the studio's OWN provider key, on any plan.
OWN_KEY_CONCURRENT_TURNS = 2

#: The one-time trial of OUR assistant for a studio on Gratis (F2, #612, D4; the owner's
#: «10 ok», 2026-12-05): turns, per studio, for its whole life — not per month, and on top
#: of the monthly allowance. Spent FIRST, so the monthly counter never reads «9 of 9» while
#: the assistant still answers. Outside `Limits` on purpose: it is not a plan column (no
#: plan after Gratis has one, a trial ends) and `/precios` mirrors it from here.
FREE_TRIAL_TURNS = 10


#: Paid GEOCODINGS the assistant may make for a studio a month (F2, #612, D7).
#:
#: One is one call that leaves the pod to Google (`costs.METERED_PRICES["google_geocoding"]`,
#: the `geocode_lookup` rows): a cached answer is not a call and does not weigh. It bounds a
#: platform-paid third-party call, so, like `PLACES_SESSIONS_PER_MONTH`, **it is not a
#: column of `Limits`** and **a studio's own AI key does not lift it** (the money is
#: Google Maps', not the AI provider's). Only Gratis is bounded here: the paid plans are
#: already bounded by the hourly bucket, and what they pay covers the call. `None` = no
#: monthly ceiling. It degrades: past it the tool asks for coordinates, never a 402.
GEOCODINGS_PER_MONTH: dict[Plan, int | None] = {
    Plan.FREE: 50,
    Plan.BASIC: None,
    Plan.PRO: None,
    Plan.EXPERT: None,
}


def plan_above(plan: Plan) -> Plan | None:
    """The next rung of the ladder, or `None` if it is already the last one.

    It exists so a cap message does not offer «upgrade your plan» to whoever is
    already at the top. The order comes from `PLAN_INFO['order']` and not from a
    list written apart: the ladder is already declared once and a second copy
    would drift the day a plan is added.
    """
    orden = sorted(Plan, key=lambda p: int(PLAN_INFO[p]["order"]))
    posicion = orden.index(plan)
    return orden[posicion + 1] if posicion + 1 < len(orden) else None


def check_quota(
    plan: Plan, resource: str, current_count: int, *, locale: Locale = DEFAULT_LOCALE
) -> None:
    """Raise QuotaExceeded if adding one more of `resource` would exceed the plan.

    **`locale` is what language to refuse in** (issue #226, appendix F5), and it
    comes from `Principal.locale`, i.e. from the account's own preference. The
    default is the fail-closed direction the whole product uses — a refusal in
    the wrong language is recoverable, half a sentence in each is not — and it
    exists so the sixty-odd doubles that construct a plan check by hand do not
    have to be rewritten. What stops a real caller relying on it is
    `packages/shared-domain/tests/test_quota_messages.py`, which walks the route
    tree and fails on an `enforce_*` that does not pass one.

    **The plan's NAME is not translated**, here or anywhere: it is the word the
    invoice and the trial-end mail print. See `messages.shapes.QuotaMessages`.
    """
    limit = getattr(limits_for(plan), resource)
    if limit is not None and current_count >= limit:
        words = quota_messages(locale)
        raise QuotaExceeded(
            words.quota_reached.format(
                plan=PLAN_INFO[plan]["name"],
                limit=limit,
                # The human noun, never the field: see `QuotaMessages.resource_names`.
                resource=words.resource_names.get(resource, (resource, resource))[
                    0 if limit == 1 else 1
                ],
            )
        )


def refuse_quota(
    value: int, plan: str | None, upgradable: bool, resource: str, *, locale: Locale
) -> QuotaExceeded:
    """The 402 for a cap that comes from an `Entitlements` answer (#611).

    With a `plan` label it is `check_quota`'s sentence word for word (the Cloud parity test pins
    it); without one it is the instance's, which offers no upgrade whatever `upgradable` says.
    """
    words = quota_messages(locale)
    noun = words.resource_names.get(resource, (resource, resource))[0 if value == 1 else 1]
    if plan is None:
        return QuotaExceeded(
            words.instance_cap_reached.format(limit=value, resource=noun), upgradable=False
        )
    return QuotaExceeded(
        words.quota_reached.format(plan=plan, limit=value, resource=noun), upgradable=upgradable
    )


def refuse_feature(
    plan: str | None, upgradable: bool, feature: str, *, locale: Locale
) -> QuotaExceeded:
    """`check_feature`'s refusal for an `Entitlements` answer; see `refuse_quota`."""
    words = quota_messages(locale)
    noun = words.resource_names.get(feature, (feature, feature))[0]
    if plan is None:
        return QuotaExceeded(words.instance_feature_off.format(feature=noun), upgradable=False)
    return QuotaExceeded(
        words.feature_not_included.format(feature=noun, plan=plan), upgradable=upgradable
    )


def check_feature(plan: Plan, feature: str, *, locale: Locale = DEFAULT_LOCALE) -> None:
    """Raise QuotaExceeded if the plan does not include a boolean feature.

    See `check_quota` for what `locale` is and why it has a default.

    **A gate of `DEFERRED_GATES` is refused here, loudly** (issue #306): this
    function does not know the switch, so it would close that door during the
    beta. Those go through `check_deferred_feature`, which is told it.
    """
    if feature in DEFERRED_GATES:
        raise ValueError(
            f"«{feature}» waits for the end of the beta (DEFERRED_GATES): "
            "use check_deferred_feature, which is told PLAN_GATES_ENFORCED"
        )
    if not getattr(limits_for(plan), feature):
        words = quota_messages(locale)
        raise QuotaExceeded(
            words.feature_not_included.format(
                # The plan is the subject of the sentence, so the name never has
                # to agree with a verb or open a line.
                feature=words.resource_names.get(feature, (feature, feature))[0],
                plan=PLAN_INFO[plan]["name"],
            )
        )


def check_deferred_feature(
    plan: Plan, feature: str, *, gates_enforced: bool, locale: Locale = DEFAULT_LOCALE
) -> None:
    """Raise QuotaExceeded if a gate of `DEFERRED_GATES` is closed for this plan NOW.

    With `gates_enforced` off it never raises — the closed beta (issue #306).
    `upgradable` is computed and not assumed, the rule of `QuotaExceeded`: every
    deferred gate opens somewhere above the plans it closes on, and computing it
    is what keeps the 402 from offering an upgrade to the top rung the day the
    ladder moves.
    """
    if feature not in DEFERRED_GATES:
        raise ValueError(f"«{feature}» is not a deferred gate: use check_feature")
    if opens(plan, feature, gates_enforced=gates_enforced):
        return
    words = quota_messages(locale)
    raise QuotaExceeded(
        words.feature_not_included.format(
            feature=words.resource_names.get(feature, (feature, feature))[0],
            plan=PLAN_INFO[plan]["name"],
        ),
        upgradable=plan_above(plan) is not None,
    )
