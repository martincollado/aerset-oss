# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every RATE limit in the product, in one place and with its reason beside it.

## A quota and a rate limit are not the same thing, and neither replaces the other

`entitlements.py` measures **value delivered per month** — how many OCR reads fit
in your plan — and its refusal is a **402**: there is a commercial way out, which
is upgrading. This file measures **abuse in an instant** — a hundred calls in ten
seconds — and its refusal is a **429**: there is nothing to buy, you have to
wait. Confusing them produces the two classic breakages: a quota that drains in a
loop, and a rate limit that eats somebody who is working.

**And a rate limit that eats a normal user is worse than not having one**,
because the failure lands on whoever is doing their job. That is why every number
in here carries WHAT WAS MEASURED, with its date, exactly as a price in
`costs.py` carries its source. A round number with no measurement behind it is an
opinion.

## What was measured, on 2026-08-12, and how little it is, said on purpose

The request log has existed since 2026-08-11 (issue #93), so **all the history
available was 22 hours and 790 requests to the API** — and of those, the
authenticated part fits in THREE minutes. There is no sample to talk about
averages with; what there is, is the peak, which is what a rate limit needs:

- **150 requests in one minute from a SINGLE tenant** (2026-08-11 21:51 UTC), and
  117 in the next peak. One person browsing the studio.
- Of that minute, **60 were `/v1/notifications/summary`**, which `layouts/Studio.astro`
  asks for ONCE per studio page: that is, **60 page renders in one minute**, one
  per second.
- Measured in local the same day, **a studio page is 3 to 11 calls to the API**
  (`/studio/normativa` 3, `/studio/equipo` 11).

**The multiplier has a name and it is verified, not assumed**: `Base.astro`
mounts `<ClientRouter />`, and the Astro component calls `init({ prefetchAll:
true })` with a `hover` strategy unless `prefetch: false` — and
`apps/web/astro.config.ts` does not set it. So **hovering over a link renders
that whole page on the server**, with its entire cascade of calls, even if nobody
ever clicks. A limit computed on «how many pages a person can read» is wrong by a
factor of five to ten.

The consequence for the weather is the one that decides its number:
`/studio/rodajes/[id].astro` asks for `/v1/geo/weather` IN THE RENDER, so
**hovering over a shoot card is a call to Open-Meteo**. Sixty renders in a minute
is sixty calls to the provider, made by somebody who has done nothing odd.

## Why there is a provider limit if the weather cannot carry a quota

It is written in `entitlements.py` and in CLAUDE.md's «Costes» chapter: the
forecast **carries no monthly quota and cannot carry one**, because it feeds the
verdict on whether a flight is possible and a 402 in front of somebody about to
take off is unacceptable. What #191 measured is that each query is one to three
calls to `api.open-meteo.com`, whose free tier is **NON-commercial use** (#182):
the volume is licence exposure before it is an invoice.

A RATE limit is the only thing that puts a ceiling on it without turning a
legitimate query into a refusal: it is set at a rate a person does not reach and
a loop does. **It does not bound the month's volume and does not pretend to** —
that is answered by #182 with a licence, not a counter.

## Where each one lives, and why they do not all live in the same place

**The API is internal** (`infra/kustomize/base/httproute.yaml`, ADR-007): the web
talks to it from the server and nobody else reaches it. Two consequences that
govern this whole design:

1. **The API NEVER sees the client's IP.** `apps/web/src/lib/api.ts` does not
   forward `x-forwarded-for`, so as far as the API is concerned every studio
   request comes from the web pod. A per-IP limit there would be a global limit
   dressed up as a per-client one — that is, the product's off switch handed to
   anybody. **In the API the limit is by IDENTITY; the IP is only seen in the
   web, which is where per-IP limiting already happens** (`/api/geocode`, the
   waiting list).
2. **TWO API routes are published to the internet, both `Exact` in
   `httproute-webhook.yaml`**: Stripe's webhook and, since issue #228, Meta's
   data-deletion callback. They are the only two a third party can hammer
   without going through the web, and that is why they are the two
   identity-less limits that live here.

   That sentence said «the only one» until 2026-08-25, and the correction is
   worth more than the count: it was the PREMISE from which «only the webhook
   carries a cap on this side» followed, so the route added by #228 inherited
   the absence without anybody deciding it. A stale claim of completeness does
   not merely go out of date — it keeps answering the question.

   **Amendment of 2026-09-10 (#261, carril A2), and it is the same lesson a
   third time.** «The two identity-less limits» is no longer the whole list:
   `FAILED_BEARER_PER_HASH` and `FAILED_BEARER_GLOBAL` count REFUSED bearer
   presentations, and a refused credential has no identity by definition — that
   is the point of it. They are not published routes and they contradict nothing
   above; what they do contradict is the COUNT, which is what the paragraph was
   really being read for. There are four identity-less limits in the API now: two
   webhooks and these two.

   **Amendment of 2026-09-11 (#261, carril D1), and the count moves again.** Six:
   `ZONES_ENAIRE_PER_MINUTE` and `ZONES_ENAIRE_PER_HOUR` cap the public zone map,
   which has no session BY DESIGN — it is painted for whoever is not signed in —
   so there is no identity to count there either. They are the first limits in
   this file that protect a THIRD PARTY's service rather than our database, our
   invoice or our own front door, and the first that count OUTBOUND calls instead
   of incoming requests. The count is written here again in the knowledge that it
   will age a fourth time; what must not happen is that it ages in silence.

   **Amendment of 2026-09-23 (#296), and it aged a fourth time.** Eight:
   `ADSB_LOL_PER_MINUTE` and `ADSB_LOL_PER_HOUR` are counted against the platform
   because what they protect is adsb.lol's volunteer service, whoever is asking.
   Unlike the ENAIRE pair they sit behind a session —the traffic layer lives on a
   shoot's map— so there IS an identity, and it has its own bucket
   (`TRAFFIC_PER_TENANT`); the platform pair exists because the upstream budget
   is shared by every studio at once.

   **Amendment of 2026-09-23 (#304), the same day, and it ages a fifth time.**
   Ten: `OGN_PER_MINUTE` and `OGN_PER_HOUR` protect the Open Glider Network's
   live gateway, a second volunteer service behind the same traffic layer, with
   the adsb.lol pair's shape and reasons. `OGN_TRAFFIC_PER_TENANT`, its studio
   bucket, has an identity and is not in this count.

## The nine numbers that said SIN MEDIR were read on 2026-09-13, and none moved

Wave 82, lane c. Between 2026-09-10 and 2026-09-12 this file grew nine caps whose
`reason` said, in capitals, that the number was not measured and named the log line
that would measure it. Those lines have now been read in stg and pro
(`docs/decisiones/acceso-movil-dossier.md`, «Lo medido tras el encendido», carries
the table, the windows and the exact LogsQL of every figure). Three results belong
here rather than in a document:

1. **Not one cap moved, and the reason is the window and not timidity.** The lines
   were born between 2026-09-10 20:01 and 2026-09-12 04:05, so the real samples run
   from **2 d 16 h down to 11 h 49 m** — never the week each `reason` demanded. Every
   entry now says its own window in place of its SIN MEDIR sentence, because «medido»
   over twelve hours and «medido» over a week are not the same claim and collapsing
   them would be the dressing-up this file exists to refuse.
2. **Exactly ONE bucket has ever fired in production or staging**: `auth:fallo:`
   (`FAILED_BEARER_PER_HASH`), seven times, all in stg, all against a single
   fingerprint that sent its 21st to 25th attempt **within 106 ms**. That is the
   shape the cap was written for and nothing else has come close — the busiest
   minute of any other credential, in either environment, is three.
3. **A measured number must be read WITH its counting method.** Each log line
   reaches VictoriaLogs once per Alloy replica (five copies in stg, four in pro,
   byte-identical and sharing `_time` to the nanosecond), so every figure quoted in
   this file and in the dossier is `count_uniq(request_id)` and never `count()`.
   Reading the raw line count would have multiplied every one of them by four or
   five and turned «the cap is intact» into «the cap is being hit».

## Cut or degrade: what decides is WHAT IS ON THE OTHER SIDE

The difference was already written in the repository before this file: the
geocoder's cap **degrades** (past the daily quota the search asks for an account)
because a 429 for everybody handed the attacker the public search's off switch;
the waiting list's cap **cuts**, because on the other side there is mail going
out with our domain towards somebody who did not ask for it.

The same criterion is applied here one by one, and it lives in `al_llegar`.

**And there is one degradation that belongs to ALL of them: if the counter cannot
be read, the request goes through.** This traffic light protects an invoice and a
licence, not data; dropping the forecast because the database is not answering
would trade a money problem for a flight-safety one. It is the same thing
`/api/geocode` and `routes/waitlist.py` already do.

## What is source and what is mirror

The four limits that ship with issue #88 —the three API ones and the webhook's—
**come from here**: `apps/api/src/aerset_api/ratelimit.py` imports them and has
not one figure of its own.

The four that already existed live where they are enforced and are **mirrored**
here, because two of them are TypeScript and `shared-domain` cannot import them.
`packages/shared-domain/tests/test_rate_limits.py` crosses all four against the
file that enforces them and fails if they drift apart — same discipline as
`test_plan_limits_web.py` with the plan table. A registry that claims to be
complete and is not is worse than not having one.
"""

from dataclasses import dataclass

MINUTO_S = 60
HOUR_S = 3600
DAY_S = 86400


@dataclass(frozen=True)
class Limit:
    """A rate limit, with everything needed to argue about it."""

    #: The `app_rate_hit` bucket, without the variable part. `api:user:` + the id.
    prefix: str
    #: How many are allowed inside the window. Number `limit + 1` is refused.
    limit: int
    window_s: int
    #: What it is counted against: `usuario`, `tenant`, `ip`, `plataforma`,
    #: `token`. The last one arrived with #248 and it is the odd one out on
    #: purpose: a shared replay link has no session, no IP this API can see and no
    #: studio that can be charged before the work is already done, so what is
    #: counted is the credential that was handed to somebody. The set is closed and
    #: `test_rate_limits.py` holds it closed.
    key: str
    #: Which process enforces it, with the file. A limit with no owner never gets tuned.
    where: str
    #: `corta` (429) or `degrada` (carries on, with less). What is on the other side decides.
    al_llegar: str
    #: What was measured and when. Without this the number is an opinion.
    reason: str


#: 600 requests per minute and per USER, across the whole authenticated surface.
#:
#: **Per user and not per tenant, on purpose.** A loop runs under ONE credential;
#: a studio of fifteen people —Productora's cap— is fifteen people working at the
#: same time, and counting them together would turn the customer who pays most
#: into the first one to collide. The quota is paid by the studio, the rate is set
#: by the person.
#:
#: 600 is **4x the real measured peak** (150 requests in one minute, one person
#: browsing the studio with Astro's prefetch rendering pages they never got to
#: open). At 11 calls per page on the worst screen, 600 is 54 page renders in one
#: minute back to back without stopping. A `while(true)` does that in a second.
#:
#: On the other side there is no third party: it is our Postgres and our CPU. That
#: is why it cuts and why the wait never exceeds a minute.
API_PER_USER = Limit(
    prefix="api:user:",
    limit=600,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · auth.py::current_principal",
    al_llegar="corta",
    reason=(
        "4x el pico medido en producción el 2026-08-11: 150 peticiones en un minuto "
        "de un solo tenant navegando el estudio, con el prefetch de <ClientRouter /> "
        "renderizando páginas que nadie abrió. Una página del estudio son 3-11 "
        "llamadas (medido en local el 2026-08-12)."
    ),
)

#: 300 calls to Open-Meteo per minute and per TENANT.
#:
#: **Per tenant and not per user**, the other way round from the one above, and
#: the reason is that here the number has to be crossable with what is MEASURED:
#: `usage_events` attributes the call to the tenant (`weather_forecast` /
#: `terrain_elevation`, issue #191), and #182's licence is negotiated per account,
#: not per person. The number that limits and the number that is measured have to
#: be the same one, which is the same rule as «the counter that is shown is the
#: one that refuses».
#:
#: 300 is **5x the worst minute one person can cause today**: 60 page renders in
#: one minute (measured) at one provider call each, because the shoot's sheet asks
#: for the forecast in the render and the prefetch renders on hover. A loop
#: reaches 300 in a second.
WEATHER_PER_MINUTE = Limit(
    prefix="meteo:min:",
    limit=300,
    window_s=MINUTO_S,
    key="tenant",
    where="apps/api · routes/geo.py::_open_meteo",
    al_llegar="corta",
    reason=(
        "5x el peor minuto que una persona provoca hoy: 60 renderizados de página "
        "en un minuto (producción, 2026-08-11) y la ficha del rodaje pide la "
        "previsión EN el renderizado, que el prefetch dispara al pasar el ratón."
    ),
)

#: 3.000 calls to Open-Meteo per hour and per tenant.
#:
#: **Both windows are needed because a burst and a volume have different
#: shapes.** The one-minute one tolerates what a person can cause all at once;
#: this one sets the ceiling on the sustained. It is ten minutes of the cap above:
#: whoever browses for real uses 2%, and a loop that sits just below the
#: per-minute cap hits this one after ten minutes instead of spending the hour
#: calling.
#:
#: **It is not a quota and it does not bound the month.** See the header: the
#: weather's monthly volume is deliberately unlimited.
WEATHER_PER_HOUR = Limit(
    prefix="meteo:hora:",
    limit=3000,
    window_s=HOUR_S,
    key="tenant",
    where="apps/api · routes/geo.py::_open_meteo",
    al_llegar="corta",
    reason=(
        "Diez minutos del tope por minuto. Acota lo SOSTENIDO, que es la forma de "
        "un bucle; la ráfaga de una persona (60 en un minuto, medido) usa el 2%."
    ),
)

#: 120 deliveries per minute on Stripe's webhook, for the whole platform.
#:
#: **It is the ONLY API route published to the internet** (`Exact`,
#: `httproute-webhook.yaml`), i.e. the only one where «a published API with no
#: limit is an invitation» is literal. It has no identity to count: the signature
#: acts as the session and is checked before the body is looked at, so the bucket
#: is global.
#:
#: **It cuts, and cutting here is cheap**: Stripe retries a non-2xx with growing
#: backoff for three days, so the cost of erring on the low side is DELAY, not a
#: lost event — exactly the reverse of a 429 to a browser. The biggest legitimate
#: burst is a queue recovery after an outage of ours, and Stripe delivers it
#: serially per endpoint.
#:
#: Measured: **zero deliveries in the 22 hours of log available** and a single
#: paying customer. 120/min is two per second; this product is nowhere near.
WEBHOOK_STRIPE = Limit(
    prefix="webhook:stripe",
    limit=120,
    window_s=MINUTO_S,
    key="plataforma",
    where="aerset-cloud · routes/billing.py::webhook",
    al_llegar="corta",
    reason=(
        "Única ruta de la API en internet. Cero entregas en las 22 h de log "
        "disponibles (2026-08-12) y un cliente de pago; 120/min son dos por "
        "segundo. Cortar es barato: Stripe reintenta tres días."
    ),
)

#: 40 Places session authorisations per minute and PER USER (issue #543).
#:
#: The monthly session cap (`entitlements.PLACES_SESSIONS_PER_MONTH`) bounds the bill; this
#: bounds the RATE, so one account cannot burn its month in a loop and so a stolen session
#: cannot hammer Google. A person typing opens one session per search; 40 a minute is a
#: search every a second and a half, which nobody does by hand.
PLACES_PER_USER = Limit(
    prefix="places:user:",
    limit=40,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/places.py::authorize",
    al_llegar="corta",
    reason=(
        "Una persona abre una sesión de Places por búsqueda; 40 por minuto es una cada "
        "segundo y medio. Acota un bucle, no a quien teclea."
    ),
)

#: MIRROR of `apps/web/src/pages/api/geocode.ts` (`PER_IP_HOUR`), migration 0036.
GEOCODE_PER_IP = Limit(
    prefix="geocode:ip:",
    limit=30,
    window_s=HOUR_S,
    key="ip",
    where="apps/web · pages/api/geocode.ts",
    al_llegar="corta",
    reason="Quien pide treinta veces en una hora desde la misma IP no busca dónde volar.",
)

#: MIRROR of `apps/web/src/pages/api/geocode.ts` (`GLOBAL_PER_DAY`).
#:
#: **The only one that DEGRADES**, and it is the precedent the rule comes from:
#: cutting for everybody handed the attacker the public search's off switch, so
#: past the quota the search stops being anonymous and asks for an account.
GEOCODE_GLOBAL = Limit(
    prefix="geocode:global",
    limit=1000,
    window_s=DAY_S,
    key="plataforma",
    where="apps/web · pages/api/geocode.ts",
    al_llegar="degrada",
    reason="Pasada la cota, la búsqueda pide cuenta en vez de cerrarse para todos.",
)

#: MIRROR of `apps/api/src/aerset_api/routes/waitlist.py` (`SIGNUPS_PER_DAY`).
WAITLIST_GLOBAL = Limit(
    prefix="waitlist:global",
    limit=50,
    window_s=DAY_S,
    key="plataforma",
    where="apps/api · routes/waitlist.py",
    al_llegar="corta",
    reason=(
        "Al otro lado hay correo con nuestro dominio hacia quien no lo pidió. 50 lo "
        "fijó el dueño el 2026-11-04 para abrir poco a poco: eran 500, con 2 altas "
        "reales en dos meses y un bot que metió 92."
    ),
)

#: What the two public forms may ask Google per day (`recaptcha.py`). Counted
#: before asking, because an invented token costs an assessment too and the API
#: is public. Google's 10,000 free a month are per organization and stg and pro
#: share one, each with its own counter here: 150 a day in each stays inside them,
#: so a bot can cost a refused form until tomorrow and not an invoice.
RECAPTCHA_ASSESSMENTS = Limit(
    prefix="recaptcha:assessments",
    limit=150,
    window_s=DAY_S,
    key="plataforma",
    where="apps/api · recaptcha.py",
    al_llegar="corta",
    reason="150/día en stg y pro, 31 días = 9.300, dentro de las 10.000 gratis al mes.",
)

#: MIRROR of `apps/web/src/lib/waitlist-form.ts` (`PER_IP_HOUR`).
#:
#: It lived in `pages/lista-de-espera/index.astro` until 2026-08-21, when the
#: page gained a second address (`/en/lista-de-espera`, issue #226) and its work
#: moved to a module both routes call. The number did not move and neither did
#: its name — what moved is where the textual cross has to look.
WAITLIST_PER_IP = Limit(
    prefix="waitlist:ip:",
    limit=5,
    window_s=HOUR_S,
    key="ip",
    where="apps/web · lib/waitlist-form.ts",
    al_llegar="corta",
    reason="La web es el único lado que ve la IP de quien rellena el formulario.",
)

#: 200 contact messages a day across the whole platform (issue #216).
#:
#: **It cuts, and for the same reason as the waiting list's**: on the other side
#: there is mail going out with our domain towards an address that may not belong
#: to whoever typed it. Losing the form for a day is fixed with the `info@` that
#: still exists; a reputation blacklist is not.
#:
#: There is no peak to measure —the form ships with this issue— so the number
#: comes from the EXPECTED volume and that is said out loud: a closed beta gets
#: single digits a day, so 200 is two orders of magnitude of headroom over what is
#: expected and is still a real ceiling for whoever brings a hundred IPs. It is
#: half the waiting list's on purpose: signing up is a one-click gesture and
#: writing a message is not, so the legitimate volume here is lower.
CONTACT_GLOBAL = Limit(
    prefix="contacto:global",
    limit=200,
    window_s=DAY_S,
    key="plataforma",
    where="apps/api · routes/contacto.py",
    al_llegar="corta",
    reason=(
        "Sin pico que medir: el formulario se estrena con la #216. 200/día son dos "
        "órdenes de magnitud sobre las unidades al día que recibe una beta cerrada, "
        "y la mitad del tope de la lista de espera porque escribir un mensaje no es "
        "un gesto de un clic. Al otro lado hay correo con nuestro dominio."
    ),
)

#: 5 messages per hour and per IP, enforced in the web — the only side that sees the IP.
#:
#: **It is NOT a mirror, and that is the difference with the four above.** The
#: page does not carry the number written in it: it asks
#: `GET /v1/public/contacto`, which serves it from HERE. It is the same discipline
#: as the consent sentence and as the thumbnail cap — the number that decides
#: travels with the screen that enforces it— and it is what lets `MIRRORS` go on
#: not growing: a new limit is written in the registry, not in the file that uses
#: it.
#:
#: And it fails on the right side by construction: with no policy the form is not
#: painted (the `/lista-de-espera` rule), so an unreadable registry does not leave
#: the door open, it closes it.
#:
#: Five an hour, the same number as the waiting list and by the same argument:
#: writing to us is an act you perform once, and whoever tries it six times in an
#: hour has either made a lot of mistakes or is not writing to us.
CONTACT_PER_IP = Limit(
    prefix="contacto:ip:",
    limit=5,
    window_s=HOUR_S,
    key="ip",
    where="apps/web · lib/contact-form.ts (número servido por la API)",
    al_llegar="corta",
    reason=(
        "Escribirnos se hace una vez. Cinco por hora deja pasar el reintento de "
        "quien no vio la confirmación y corta el bucle. Cortar a UNA IP no le "
        "quita el formulario a nadie más, al revés que el tope global."
    ),
)


#: 20 spot re-checks per hour and per USER (issue #221).
#:
#: **Per user and not per tenant**, like the general one and for the same reason:
#: what presses it is a person clicking a button, and counting a studio's fifteen
#: people together would make the customer who pays most collide first.
#:
#: It is the only button in the product that calls THREE third parties at once —
#: Google Geocoding (billed per call), ENAIRE and Open-Meteo — and unlike the
#: other three doors that classify a point it leaves nothing behind to justify
#: itself: creating and editing write a row, the alta form classifies what
#: somebody is looking at, and this one can be held down over somebody else's
#: spot with nothing else happening.
#:
#: 20 and not 200: **re-checking is an act you perform once and then read the
#: answer**. #195 decided there is no scheduled refresh, so there is no legitimate
#: flow here asking for more — whoever presses it twenty-one times in an hour is
#: not checking anything. There is no peak to measure because the button ships
#: with this issue, and that is said rather than fabricating a measurement.
#:
#: **Cuts**, and cutting here is cheap: what is lost is a retry, and the degraded
#: verdict it was meant to fix is already shown on the safe side.
RECLASSIFY_SPOT = Limit(
    prefix="spot:reclasificar:",
    limit=20,
    window_s=HOUR_S,
    key="usuario",
    where="apps/api · routes/spots.py::reclassify_spot",
    al_llegar="corta",
    reason=(
        "Sin pico que medir: el botón se estrena con la #221. Volver a comprobar "
        "se hace una vez y se mira el resultado, y la #195 dejó escrito que no hay "
        "refresco programado, así que no hay flujo legítimo por encima. Al otro "
        "lado hay tres terceros por pulsación, uno de ellos facturado por llamada."
    ),
)


#: 60 llamadas por minuto al callback de borrado de Meta, para toda la plataforma.
#:
#: **La SEGUNDA ruta de la API publicada a internet, y hasta el 2026-08-25 este
#: fichero decía que solo había una.** Dejó de ser cierto con la #228: el
#: `httproute-webhook.yaml` tiene dos reglas `Exact` desde entonces, la del
#: webhook de Stripe y `/services/api/core/v1/meta/data-deletion`. La frase vieja
#: no era una errata: era la premisa de la que salía «solo el webhook lleva tope
#: aquí», así que la ruta nueva heredó la ausencia sin que nadie la decidiera.
#:
#: **No es explotable y aun así lleva tope, y las dos mitades hay que leerlas
#: juntas.** La firma la autentica antes de mirar el cuerpo —HMAC-SHA256 con el
#: App Secret— y sin `META_CLIENT_SECRET` contesta 404, así que nadie borra nada
#: sin la clave. Lo que un tope acota es lo OTRO: la petición sin firma válida
#: sigue costando una consulta a `account` por intento cuando la firma sí casa, y
#: una ruta pública sin techo es la definición de invitación de esta misma
#: cabecera. La forma es la del webhook de Stripe porque el problema es el mismo:
#: no hay identidad que contar —el que llama es un servidor de Meta— así que el
#: cubo es global.
#:
#: **Corta, y cortar es barato por la razón que este repositorio ya midió**: Meta
#: REINTENTA ante un error (es el argumento por el que `routes/meta.py` contesta
#: 200 sobre una negativa de `app_delete_account`), así que equivocarse por lo
#: bajo cuesta retraso y no una solicitud perdida — igual que con Stripe.
#:
#: **Vuelto a leer el 2026-09-13** (oleada 82, carril c), sobre siete días de log de
#: stg y pro: **cero peticiones** a `/services/api/core/v1/meta/data-deletion` en
#: ninguno de los dos, y cero filas de `rate_limit_excedido` con `webhook:meta`. La
#: frase de abajo sigue siendo la que describe el número, y ahora tiene una segunda
#: fecha detrás en vez de una sola.
#:
#: **Sin pico que medir, y se dice**: medido el 2026-08-25 en local hay **0 filas
#: de `account` con `providerId = 'facebook'`** (1 de Google sobre 20 usuarios), y
#: la app de Meta todavía está en trámite. Así que el número no sale de un pico
#: sino de lo que cuesta la ruta: Meta llama por PERSONA que retira la app, una a
#: una, y 60/min es una por segundo sostenida — tres órdenes de magnitud sobre
#: cualquier retirada masiva que este producto pueda tener. La mitad que el
#: webhook de Stripe a propósito: allí el pico legítimo es la recuperación de una
#: cola tras una caída nuestra, y aquí no hay cola que recuperar.
WEBHOOK_META = Limit(
    prefix="webhook:meta",
    limit=60,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · routes/meta.py::data_deletion",
    al_llegar="corta",
    reason=(
        "Segunda ruta de la API en internet desde la #228, y hasta la #237 sin "
        "tope. Cero cuentas de Meta medidas el 2026-08-25 y la app en trámite, así "
        "que el número sale del coste de la ruta y no de un pico: 60/min es una "
        "por segundo. Cortar es barato: Meta reintenta."
    ),
)

#: El llavero de DJI, y es el PRIMER tope que aplica el WORKER.
#:
#: Descifrar un registro de DJI exige pedirle a DJI un llavero, una petición por
#: fichero (issue #242, F0). Lo que se midió el 2026-09-08 sobre 34 importaciones
#: reales con la credencial del dueño: **34 x HTTP 200, código 0, 0,88 s de media,
#: mínimo 1 s entre llamadas, mediana 2 s, y NINGÚN 429**. Lo que esa medición NO
#: prueba está escrito en la propia issue: se sondeó hasta ~30 peticiones por
#: minuto durante 34 llamadas, y de ahí no se deduce nada sobre volumen sostenido
#: ni sobre un tope diario por App Key. **No hay límite documentado en el acuerdo,
#: y «no lo dicen» no es «no hay».**
#:
#: Así que el número sale del RITMO MEDIDO y no de un pico: 30/min es exactamente
#: lo que se sondeó sin que frenaran, o sea el borde de lo comprobado en vez de un
#: número redondo por encima de él. Un vuelo son dos llamadas (los fotogramas y
#: los registros crudos), así que son quince importaciones por minuto — muy por
#: encima de lo que una persona sube y muy por debajo de lo que nadie ha medido.
#:
#: **Es por PLATAFORMA y no por tenant**, al revés que la meteo, y la asimetría
#: es la decisión: lo que hay al otro lado es UNA App Key, la nuestra, para todos
#: los clientes. Un cubo por tenant repartiría una cuota que no está repartida.
#:
#: **DEGRADA y no corta**, que es lo contrario del webhook: el trabajo espera y
#: vuelve a intentarlo en la vuelta siguiente, porque una importación no la está
#: mirando nadie en ese instante y aplazarla no le cuesta nada a nadie. Cortar
#: dejaría el trabajo en `failed` con un `dji.unavailable` que culparía a DJI de
#: un freno nuestro.
DJI_KEYCHAIN = Limit(
    prefix="dji:keychain",
    limit=30,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/worker · jobs/dji_import.py",
    al_llegar="degrada",
    reason=(
        "34 importaciones reales medidas el 2026-09-08: 34 x 200, código 0, 0,88 s "
        "de media, ningún 429, sondeado hasta ~30/min. El tope es el borde de lo "
        "comprobado, no un número por encima de él — DJI no documenta cuota y el "
        "acuerdo permite revocar la clave «in DJI's sole discretion»."
    ),
)

#: 60 openings a minute of ONE shared replay link (issue #248).
#:
#: **The first limit on a `/v1/public/*` route, and the entry below that said
#: those carry none is now amended rather than left standing.** That reason is
#: still right about what it argued — the API is internal, it never sees the
#: client's IP, so a per-IP bucket here would be a global one and a global cap on
#: the front page is the product's off switch handed over. What it did not weigh,
#: because no such route existed, is a public address that DECOMPRESSES something:
#: a share link turns a ~40 KB blob into ~1,6 MB of JSON on every call, which is
#: the amplification the blanket reason never covered. The lesson is `WEBHOOK_META`'s
#: and it is the reason this paragraph exists: a stale claim of completeness does
#: not merely go out of date, it keeps answering the question.
#:
#: **It is counted against the TOKEN, which is the third thing this file has ever
#: counted against.** Not the IP (the API cannot see it), not the tenant (the
#: caller has no session and resolving the studio to charge it would mean doing the
#: work first), not the platform (that hands one visitor the off switch for every
#: studio's shared links at once). A token IS an identity of sorts — it is the
#: thing that was handed to somebody — so a bucket per token caps exactly the link
#: being hammered and takes nothing away from any other. Same shape of argument as
#: `CONTACT_PER_IP`'s last sentence.
#:
#: **The bucket is the token's HASH and never the token**, because a bucket name
#: reaches the log and `ratelimit.note_excess` already writes that the day somebody
#: reuses it from a per-IP bucket, logging the bucket would be logging the IP. Here
#: it would be logging the credential itself.
#:
#: **Sixty, and there is no peak to measure because the feature ships with this
#: issue** — said out loud rather than fabricating a measurement, which is
#: `RECLASSIFY_SPOT`'s discipline. A shared replay is opened by a client who was
#: sent a link: they open it, they scrub the flight, they close it. The screen
#: fetches the telemetry ONCE per load, so sixty a minute is one page load a second
#: sustained by one link — three orders of magnitude over a person, and a loop
#: reaches it in under a second.
#:
#: **Cuts**, and cutting one token is cheap for the reason above: nobody else's
#: link is touched, and the client who hits it waits under a minute.
PUBLIC_REPLAY_PER_TOKEN = Limit(
    prefix="replay:token:",
    limit=60,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · routes/flight_share.py::public_replay",
    al_llegar="corta",
    reason=(
        "Sin pico que medir: el enlace compartido se estrena con la #248. Una "
        "reproducción se abre, se mira y se cierra, y la pantalla pide la "
        "telemetría UNA vez por carga: 60/min es una carga por segundo sostenida "
        "de un solo enlace. Al otro lado hay un blob de ~40 KB que se convierte en "
        "~1,6 MB de JSON en cada llamada, que es la amplificación que la razón de "
        "«las públicas no llevan tope» nunca pesó."
    ),
)

#: 30 redemptions a minute of ONE «Pensar ideas en Lightwake» code (issue #615).
#:
#: Counted against the CODE, which is `PUBLIC_REPLAY_PER_TOKEN`'s argument word for
#: word: this route has no session and no IP this API can see (ADR-055), and the
#: code is the thing that was handed to somebody. The bucket is the code's HASH,
#: never the code, because a bucket name reaches the log.
#:
#: **Cuts.** A redemption is read, painted and, when the person reloads the
#: confirmation screen, read again: 30/min is a reload every two seconds. Behind it
#: is one indexed read of a row of a few hundred bytes, not an amplification, so the
#: number is small only because nothing legitimate comes close to it.
LIGHTWAKE_BRIEF_PER_CODE = Limit(
    prefix="lightwake:code:",
    limit=30,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · routes/lightwake_handoff.py::redeem_brief",
    al_llegar="corta",
    reason=(
        "Sin pico que medir (2026-12-04): la ruta se estrena con la #615. Una "
        "canje se hace al abrir la pantalla de confirmación de Lightwake y otra por "
        "recarga; 30/min es una cada dos segundos de un solo código, y detrás hay una "
        "lectura por índice de una fila de unos cientos de bytes, sin amplificación."
    ),
)

#: 600 THUMBNAILS a minute through ONE shared link (2026-10-01, migration 0155).
#:
#: A bucket of its own and not `PUBLIC_REPLAY_PER_TOKEN`'s, and the reason is a
#: premise that stopped being true: that route's photos were «at most a handful»
#: (the DJI format keeps four), so sharing its sixty was free. A flight with the
#: CARD matched to it can carry three hundred thumbnails, and a strip that lazily
#: loads forty of them would spend the page's own allowance and turn a link the
#: client was sent into a 429 on the scrubber. What is behind each call here is a
#: ≤ 64 KiB object read and nothing decoded, so the amplification that sized the
#: page's limit is not there; 600/min is two full strips a minute from one link.
#:
#: **Sin pico que medir**: the matched files ship with this change.
PUBLIC_REPLAY_MEDIA_PER_TOKEN = Limit(
    prefix="replay:media:",
    limit=600,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · routes/flight_share.py::public_replay_media",
    al_llegar="corta",
    reason=(
        "Sin pico que medir: las miniaturas de la tarjeta se estrenan con la 0155. "
        "Un vuelo puede llevar 300 y la tira las pide con carga diferida; cada "
        "llamada lee un objeto de ≤ 64 KB y no descomprime nada, así que 600/min "
        "son dos tiras enteras por minuto de un mismo enlace."
    ),
)

#: 20 REFUSED bearer presentations a minute for the SAME presented credential
#: (issue #261, carril A2 of `docs/decisiones/acceso-movil-dossier.md`).
#:
#: **It counts failures and only failures.** A credential that resolves never
#: touches this bucket — the hit happens on the refusal path of
#: `auth.py::current_principal`, after the lookup has already said no — so no
#: working phone, extension or studio ever spends a place in it, and it takes
#: nothing away from `API_PER_USER`, which is the general limit and is never
#: reached on this path.
#:
#: **The bucket is EIGHT hex characters of the presented token's sha256**, which
#: is the same string the `bearer_refused` log line carries, and neither the
#: token nor the whole hash. `ratelimit.note_excess` writes the bucket's prefix
#: today, and the day somebody widens that, a bucket that was the token would be
#: the credential in a log line; the FULL hash is no better, because it is
#: literally the stored column (`extension_tokens.token_hash`), so anybody
#: holding it could match it against a leaked table. Same argument, and the same
#: eight characters, as `flight_share._fingerprint`.
#:
#: **The number was DERIVED and is now MEASURED, and the two halves are kept
#: apart on purpose.** Where it came from: on 2026-09-10 there was no counter of
#: refused credentials in this product at all — that is exactly what carril A1
#: added, one `WARNING` per refusal, in the same change as this — so the figure
#: came from what the path COSTS and from what a legitimate client can do:
#:
#: - The cost of one refusal is one round trip and one `app_use_extension_token`,
#:   which is an `UPDATE … WHERE token_hash = …` (migration 0060) — a write path,
#:   even when it matches no row.
#: - The legitimate volume for ONE credential is tiny: the phone checks its
#:   credential once per cold start (`SessionProvider.tsx`) and unlinks on the
#:   first 401, and a person re-pasting a link by hand tries a handful of times.
#:   20 a minute is one every three seconds sustained from a credential that is
#:   already known to be bad.
#:
#: **What the lines say, read on 2026-09-13 (wave 82, lane c) — and the window is
#: 2 d 16 h and NOT the week this paragraph asked for, which is said first
#: because it is the part that bounds every conclusion below.** `bearer_refused`
#: was born at 2026-09-10 20:01 UTC, so a week of it does not exist yet. In that
#: window, stg and pro together: **96 refusals** (73 stg, 23 pro), of which 61
#: `device-credential` and 35 `missing-bearer`. The busiest minute anywhere was
#: **25 refusals from ONE fingerprint** (`c3d9bb28`, stg, 2026-09-10 20:02), and
#: the `rate_limit_excedido` rows pin what that was: counters 21→25 arriving in
#: **106 ms**, all on `/v1/tenant`, i.e. a script and not a phone. The peak from
#: any OTHER credential, in either environment, is **3 a minute**.
#:
#: So the cap fired seven times in the window and every one of them was against
#: the shape it was written for, while the legitimate traffic it has to clear
#: never got past 3. **The number stays at 20**, and the honest gap that remains
#: is the sample: three days is not a week, and nothing here has yet been seen
#: under load.
#:
#: **Cuts**, and cutting one hash is cheap for `PUBLIC_REPLAY_PER_TOKEN`'s
#: reason: nobody else's credential is touched, and what waits is something that
#: was not getting in anyway.
FAILED_BEARER_PER_HASH = Limit(
    prefix="auth:fallo:",
    limit=20,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · auth.py::current_principal",
    al_llegar="corta",
    reason=(
        "Derivado el 2026-09-10 del COSTE del camino —una llamada a "
        "`app_use_extension_token`, que es un UPDATE sobre `token_hash`— y del "
        "volumen legítimo de UNA credencial: el móvil la comprueba una vez por "
        "arranque en frío y se desenlaza al primer 401, y quien pega el enlace a "
        "mano lo intenta un puñado de veces. 20/min es una cada tres segundos de una "
        "credencial ya sabida mala. MEDIDO el 2026-09-13 sobre `bearer_refused` en "
        "stg+pro: 96 rechazos en 2 d 16 h —la ventana real, no la semana que esta "
        "razón pedía, porque la línea nace el 2026-09-10 20:01—, pico de 25 en un "
        "minuto de UNA sola huella y de 3 en el de cualquier otra. El tope disparó 7 "
        "veces y las 7 contra ese pico, que llegó en 106 ms: un guion. Techo intacto."
    ),
)

#: 120 REFUSED `aex_` presentations a minute for the WHOLE platform (issue #261,
#: carril A2). The companion of the one above and the one that bounds a flood.
#:
#: **Why a global one exists at all**: the per-hash bucket is defeated by
#: rotating the token, which is precisely what guessing looks like. §2.10 of the
#: dossier measured the hole: no bucket by identity (there is none — that is the
#: whole point), no bucket by IP (this API never sees it, ADR-055, and reading
#: `x-forwarded-for` here is the spoofable layer #216 removed from three caps),
#: and no global bucket, so a rotating flood was free.
#:
#: **It is the ONLY thing in this file that is checked BEFORE the work it
#: protects.** Every other cap in this registry is hit after the cheap refusal —
#: «el tope va DESPUÉS del 404» — because the limiter is itself a write and
#: capping a branch that costs nothing adds the work it exists to avoid. Here the
#: branch is NOT cheap: it is the `UPDATE` above, once per attempt. So the shape
#: is split and each half sits where it belongs: the **increment** happens after
#: the failed lookup, so a working credential never writes to `rate_limit`; the
#: **gate** is consulted before the lookup, so that once this bucket has been
#: exhausted a flood stops being paid for at all.
#:
#: **What it costs when it trips, said plainly, because it is the ugly half.** A
#: global cut is a global cut: while the window is exhausted, a phone with a
#: perfectly good credential is refused with a 429 too — there is no way to tell
#: it from a guess without doing the lookup, which is the work being refused. Two
#: things bound that damage and both are deliberate. The window is ONE MINUTE, so
#: the denial is at most a minute and heals itself with no intervention; and the
#: gate covers only the `aex_` branch, so the studio's own sessions —a different
#: branch, a plain `SELECT`— are never touched by it. What is left is that
#: whoever can reach this API can deny the phones for up to a minute at a time,
#: and that is accepted here because whoever can reach this API can already flood
#: it, and the answer to that is a per-IP cap at the Gateway (carril D2 of the
#: dossier, ADR-055) and not a counter inside the process.
#:
#: **The 429 does NOT unlink the phone**, and that is a property to keep rather
#: than a coincidence: `SessionProvider.tsx` erases the credential on a 401 or a
#: 403 and on nothing else, so a phone caught by this cap during a flood waits
#: instead of losing the checklist it carries for the field.
#:
#: **Where the number came from** (see the entry above; same date, same
#: argument): the cost. 120 a minute is two a second sustained, the same figure
#: as `WEBHOOK_STRIPE` and by the same argument — no identity to count, and
#: cutting is cheap because on the other side there is nobody who was getting in.
#: The legitimate volume it has to clear is near zero: a live credential never
#: fails, so what lands here is a revoked phone's last cold start, and a whole
#: fleet being revoked at once is a handful of attempts, not a hundred.
#:
#: **Measured on 2026-09-13, same window as its pair (2 d 16 h, not a week).** The
#: busiest minute for the WHOLE platform was **25** — the script its pair's entry
#: describes, which means the global bucket was at 21% of its cap in the worst
#: minute the product has ever had on this path, and **it has never fired**: not
#: one `rate_limit_excedido` row carries `auth:fallo-global`. In pro the busiest
#: minute is 3. The number stays at 120: the observed peak is 4,8x below it, which
#: is headroom and not slack, and the thing it exists to stop —a rotating flood—
#: has not happened yet, so the sample says nothing about it either way.
FAILED_BEARER_GLOBAL = Limit(
    prefix="auth:fallo-global",
    limit=120,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · auth.py::current_principal",
    al_llegar="corta",
    reason=(
        "Derivado el 2026-09-10 del coste del camino, no de un pico: 120/min son dos "
        "por segundo, la misma cifra que el webhook de Stripe y por el mismo "
        "argumento —no hay identidad que contar y cortar es barato, porque al otro "
        "lado no hay nadie que estuviera entrando—. El volumen legítimo que tiene que "
        "dejar pasar es casi cero: una credencial viva no falla nunca. MEDIDO el "
        "2026-09-13 sobre `bearer_refused`, en la misma ventana que su pareja (2 d 16 "
        "h, no una semana): el minuto más cargado de TODA la plataforma son 25 "
        "rechazos, el 21% del tope, y este cubo no ha disparado ni una vez. Techo "
        "intacto."
    ),
)

#: 60 calls a minute to servAIS from the PUBLIC zone map, for the whole platform
#: (issue #261, carril D1 of `docs/decisiones/acceso-movil-dossier.md`).
#:
#: **What it counts is the OUTBOUND call, not the request.** The cache in front of
#: it (`apps/api/src/aerset_api/zone_cache.py`) answers a repeated viewport out of
#: memory, and an answer that never leaves the process costs ENAIRE nothing and
#: spends nothing here. So the bucket measures exactly the thing this cap exists to
#: bound — how hard we can hammer somebody else's server — and normal traffic on a
#: warm box is invisible to it. It is also why the ORDER matters and is pinned by a
#: test: the gate sits after the cache lookup and before the fetch.
#:
#: **Global, because there is nothing else this API can honestly see.** Not by IP
#: (the API never sees it — ADR-055, and reading `x-forwarded-for` here is the
#: spoofable layer #216 removed from three caps), not by identity (the public map
#: has none, by definition), not by box (the cache already bounds one box to one
#: call per TTL; what a bucket per box cannot bound is the attack, which is
#: rotating the box so every call is a fresh key).
#:
#: **DEGRADES and does not cut, and that is the whole reason this is affordable.**
#: A global cut on the public map is the off switch of the product handed over —
#: `NO_LIMIT_WITH_REASON` says so in this same file. Past the cap the route serves
#: the last known answer for that box if it has one, and otherwise `available:
#: false`, which is a state the map already paints as «no lo sé» and never as «no
#: hay zonas». `Retry-After` travels on that answer even though it is a 200,
#: because what it says is true: this is a wait, not a fault.
#:
#: **What it costs when it trips, plainly, because it is the ugly half**: while the
#: window is spent, a viewport nobody has looked at recently comes back unknown for
#: everybody. That is accepted because on the other side there is a service we have
#: NO reuse authorisation from (README ADR-012) and that this product depends on for
#: a verdict: losing it is worse than an incomplete map for a minute.
#:
#: **Where the number came from, on 2026-09-11**: there was no traffic counter for
#: the public map — it is served without a session, `usage_events` needs a tenant,
#: and `rate_limit` is a traffic light with no history (0036) — so it came from what
#: the path COSTS, measured against servAIS the same day: one miss is ONE request,
#: 180-210 ms, and between 28.819 bytes (a phone's 0,05° box over Santander, 5
#: zones) and 935.213 (the widest viewport this route allows, 161 zones). 60 a
#: minute is one outbound call per second sustained, the shape the two webhook caps
#: already use — and at the top of that range it is ~55 MB a minute of somebody
#: else's bandwidth, which is why the hour window below exists.
#:
#: **Measured on 2026-09-13 (wave 82, lane c), over 2 d 3 h and not the week this
#: paragraph asked for** — `public_zones_upstream` was born at 2026-09-11 07:26
#: UTC. **24 real calls to servAIS in the whole window** (19 stg, 5 pro), busiest
#: minute **3** (stg) and **2** (pro). The cap has never fired: not one
#: `rate_limit_excedido` row carries `zones:enaire:min`, and the single
#: `public_zones_served_stale` line in the window names `upstream` and not a
#: bucket — servAIS itself failed, two milliseconds earlier, and the degradation
#: worked.
#:
#: **Two things the sample DID settle, and one it cannot.** It settled that the
#: cache is not decoration: over the SAME window 38 requests reached the route and
#: 24 left it, so **14 of them — 37% — were answered from memory** on traffic this
#: thin, which is the
#: property the order of the three steps exists to produce. And it settled which
#: end of the byte range is real: **every one of the 24 calls came back with 5
#: zones and at most 331 vertices**, i.e. the 28.819-byte end, so 60 a minute is
#: ~1,7 MB and not ~55 MB of ENAIRE's bandwidth — the derivation was pessimistic
#: by a factor of thirty. What it cannot settle is the cap itself: **the number
#: stays at 60 and the ratio to observed traffic is deliberately not the
#: argument.** 24 events over two days from a product with the public traffic
#: this one has is not a rate, and shrinking a cap to fit it would be this file's
#: own opening mistake inverted — «a rate limit that eats a normal user is worse
#: than not having one» — on the one route that may not cut.
ZONES_ENAIRE_PER_MINUTE = Limit(
    prefix="zones:enaire:min",
    limit=60,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · routes/geo.py::zones_in_box (y `zones_for_box`, que lee el rodaje en 3D, #292)",
    al_llegar="degrada",
    reason=(
        "Derivado el 2026-09-11 del COSTE del camino, medido contra servAIS ese día: "
        "un fallo de caché es UNA petición, 180-210 ms y de 28.819 bytes (caja de "
        "0,05° del móvil sobre Santander, 5 zonas) a 935.213 (el visor más ancho que "
        "esta ruta admite, 161 zonas). 60/min es una por segundo sostenida, la misma "
        "forma que los dos webhooks. Cuenta LLAMADAS A ENAIRE, no peticiones: la "
        "caché de `zone_cache.py` contesta las repetidas y ésas no gastan cubo. "
        "MEDIDO el 2026-09-13 sobre `public_zones_upstream`: 24 llamadas reales en 2 "
        "d 3 h —la ventana real, no la semana pedida—, pico de 3 por minuto, y el "
        "cubo no ha disparado nunca. Las 24 traían 5 zonas y ≤331 vértices, o sea el "
        "extremo bajo del rango: 60/min son ~1,7 MB y no ~55. Y la caché se midió "
        "haciendo su trabajo: en la misma ventana entraron 38 peticiones y salieron "
        "24, o sea 14 de memoria (37%). "
        "Techo intacto a propósito — 24 sucesos en dos días no son un ritmo."
    ),
)

#: 600 calls to servAIS an hour from the same map, same bucket key.
#:
#: **Both windows are needed because a burst and a volume have different shapes**,
#: which is `WEATHER_PER_HOUR`'s argument and it applies here without a change: a
#: script that sits just under 60 a minute by rotating the bounding box would send
#: 3.540 calls an hour to a third party, for ever, and the minute window would never
#: notice. Ten minutes of the per-minute cap is the same middle point that one
#: chose.
#:
#: **600 is 600 distinct boxes of the key grid an hour** (0,05°, about a town each),
#: which is far more map than a person looks at: the phone asks for ONE box per
#: point it reads, and the web's own in-browser cache absorbs the panning. What it
#: refuses is the profile of a sweep.
#:
#: **Measured on 2026-09-13, same window as its pair (2 d 3 h).** The busiest HOUR
#: anywhere was **5 calls** (stg, 2026-09-11 09:00 UTC) and **2** in pro, and this
#: bucket has never fired either. That leaves the cap 120x above the busiest hour
#: observed, and **it is not moved, which is the decision rather than an
#: omission**: this window holds 24 events in total, so «120x the observed rate»
#: is a statement about how little public-map traffic exists and not about the
#: number. What the cap has to bound is the profile it was written for — a sweep
#: that rotates the box just under 60 a minute — and the sample contains no such
#: thing, so it neither confirms nor refutes the figure. The measured byte shape
#: (see the pair above: every call the small end of the range) makes 600 an hour
#: **~41 MB** of somebody else's bandwidth rather than the half a gigabyte the
#: derivation feared, which argues for leaving it where it is and not for cutting
#: it to fit a fortnight of nobody looking at the map.
ZONES_ENAIRE_PER_HOUR = Limit(
    prefix="zones:enaire:hour",
    limit=600,
    window_s=HOUR_S,
    key="plataforma",
    where="apps/api · routes/geo.py::zones_in_box (y `zones_for_box`, que lee el rodaje en 3D, #292)",
    al_llegar="degrada",
    reason=(
        "Diez minutos del tope por minuto, que es lo que acota lo SOSTENIDO: un guion "
        "que rote la caja justo por debajo de 60/min mandaría 3.540 llamadas por hora "
        "a un tercero sin que la ventana corta se enterara. 600 son 600 cajas "
        "distintas de la rejilla (0,05°, un pueblo cada una) en una hora, mucho más "
        "mapa del que mira una persona. MEDIDO el 2026-09-13 igual que su pareja: la "
        "hora más cargada son 5 llamadas y el cubo no ha disparado nunca. El tope "
        "queda a 120x de eso A PROPÓSITO: la ventana tiene 24 sucesos en total, así "
        "que el cociente habla del tráfico que no hay y no del número, y lo que este "
        "cubo acota —un barrido que rote la caja— no aparece en la muestra."
    ),
)

#: 60 embedding calls a minute for the PUBLIC regulation search, the tool the MCP
#: server exposes to any agent (ADR-056, wave 83 lane c).
#:
#: **What it counts is the call to the EMBEDDING PROVIDER, not the request**, and
#: that is the whole of the ordering in `routes/public_regulation.py`: first the
#: cache of normalised queries, then the traffic light, then `retrieve()`. A
#: repeated question never reaches Gemini and therefore spends no bucket, which is
#: `ZONES_ENAIRE_PER_MINUTE`'s property and the reason its three steps are in that
#: order. Swapping the cache and the traffic light turns this into a cap on
#: requests and `test_public_regulation.py` goes red.
#:
#: **Global, because it is the only thing this route can honestly see.** Not by IP
#: (the API does not see it — ADR-055 — and reading `x-forwarded-for` here is the
#: spoofable layer #216 took out of three quotas), not by identity (an MCP caller
#: is anonymous by definition: that is the point of the server), and not by query
#: (the cache already bounds one query to one call per TTL; what a per-query bucket
#: would not bound is the attack, which consists of varying the query).
#:
#: **SIN MEDIR, and it says so**, the discipline of `WEBHOOK_META`: the route is
#: born with this cap, so there is no traffic to derive a peak from. The number
#: comes from what the path COSTS, which is the only honest source before the
#: first week:
#:
#:   · ONE billed call to `gemini-embedding-2` per miss — 10,85 tokens measured
#:     (`costs.MEASURED_QUERY_EMBEDDING_TOKENS` / `EMBEDDINGS_PER_AGENT_QUERY`),
#:     i.e. **0,0000020 €**, and up to 0,0000033 € when #218's dictionary fires and
#:     the English variant travels in the same `batchEmbedContents`.
#:   · one or two HNSW searches over the 3.078 chunks of the corpus, in OUR
#:     Postgres, plus the reordering of a few dozen rows in memory.
#:
#: So 60 a minute is one call a second sustained — the shape the two webhooks and
#: the ENAIRE pair already use — and **0,00012 € a minute of somebody else's
#: tokens**, 0,17 € a day if a script held it there for twenty-four hours. What
#: makes that assumable is not the figure, it is that the money is OURS and the
#: provider has no non-commercial clause: unlike ENAIRE, nobody else's licence is
#: being spent, so the failure mode of a number set too high is a bill and not a
#: relationship.
#:
#: **`public_regulation_embedding` is the counter that is missing**, exactly as the
#: `rate_limit` row and `public_zones_upstream` were for the map. Both numbers have
#: to be read again after a week of that line, and until they are this comment may
#: not lose its `SIN MEDIR`.
REGULATION_SEARCH_PER_MINUTE = Limit(
    prefix="regulation:search:min",
    limit=60,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · routes/public_regulation.py::search_regulation",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-13: la ruta nace con el tope, así que no hay ritmo del "
        "que sacar un pico y el número se deriva del COSTE del camino. Un fallo de "
        "caché es UNA llamada facturada a `gemini-embedding-2` —10,85 tokens "
        "medidos, 0,0000020 €, hasta 0,0000033 € cuando salta el diccionario de la "
        "#218— más una o dos búsquedas HNSW sobre los 3.078 trozos del corpus. 60/min "
        "es una por segundo sostenida, la misma forma que los dos webhooks y que la "
        "pareja de ENAIRE, y son 0,00012 € por minuto de tokens ajenos. Cuenta "
        "LLAMADAS AL PROVEEDOR, no peticiones: la caché de consultas normalizadas "
        "contesta las repetidas y ésas no gastan cubo. El contador que falta es la "
        "línea `public_regulation_embedding`; hay que releer el número tras una "
        "semana de ella."
    ),
)

#: 600 embedding calls an hour from the same public search, same bucket key.
#:
#: **Two windows because a burst and a volume have different shapes**, which is
#: `WEATHER_PER_HOUR`'s argument and `ZONES_ENAIRE_PER_HOUR`'s, and it applies here
#: without a change: a script sitting just under 60 a minute by VARYING THE QUERY —
#: which is free, because a question is a string — would send 3.540 billed calls an
#: hour for ever and the minute window would never notice. Ten minutes of the
#: per-minute cap is the same middle point both of those chose.
#:
#: **600 is 600 DISTINCT questions an hour**, which is far more than a fleet of
#: agents advising real pilots produces: the cache answers the repeats, and the
#: questions people ask about Spanish drone regulation are a small set — the corpus
#: bench needed 33 to cover the product's whole surface.
#:
#: **SIN MEDIR, same as its pair**, and the same obligation to come back: 600 an
#: hour is 0,0012 € an hour, i.e. **0,86 € a month** held flat, which is the number
#: that says this cap is about abuse and not about the invoice.
REGULATION_SEARCH_PER_HOUR = Limit(
    prefix="regulation:search:hour",
    limit=600,
    window_s=HOUR_S,
    key="plataforma",
    where="apps/api · routes/public_regulation.py::search_regulation",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-13, igual que su pareja. Diez minutos del tope por "
        "minuto, que es lo que acota lo SOSTENIDO: un guion que VARÍE LA CONSULTA "
        "justo por debajo de 60/min mandaría 3.540 llamadas facturadas por hora sin "
        "que la ventana corta se enterara, y variar una cadena es gratis. 600 son "
        "600 preguntas DISTINTAS en una hora —la caché contesta las repetidas— y el "
        "banco del corpus cubre toda la superficie del producto con 33. En dinero "
        "son 0,0012 € por hora, o sea 0,86 € al mes sostenido: este cubo acota el "
        "abuso, no la factura. Hay que releer el número con la línea "
        "`public_regulation_embedding` delante."
    ),
)

#: 10 redemption attempts a minute for the SAME presented link code (issue #261,
#: carril B2 of `docs/decisiones/acceso-movil-dossier.md`).
#:
#: **`POST /v1/link/exchange` is UNAUTHENTICATED by construction** — a phone with
#: no credential is exactly what it exists to serve — so it has the shape §2.10
#: measured as the hole: no bucket by identity (there is none), no bucket by IP
#: (this API never sees one, ADR-055) and, until this, no bucket at all. It is the
#: third identity-less pair in this file and it is counted against the CODE, which
#: is `PUBLIC_REPLAY_PER_TOKEN`'s argument word for word: a code IS an identity of
#: sorts, it is the thing that was handed to somebody, so a bucket per code caps
#: exactly the code being hammered and takes nothing away from anybody else.
#:
#: **The bucket is EIGHT hex characters of the code's sha256**, the same shape as
#: `FAILED_BEARER_PER_HASH` and for the same two reasons: `ratelimit.note_excess`
#: writes the bucket's prefix today, and the FULL hash is literally the stored
#: column (`extension_tokens.link_code_hash`), so a log line carrying it could be
#: matched against a leaked table.
#:
#: **It counts EVERY attempt and not only the failures**, which is the opposite of
#: the bearer pair and is right here: a link code is redeemed exactly ONCE in its
#: whole life — redemption clears it — so a second attempt on the same code is by
#: definition either a retry of a lost response or somebody else holding a
#: photograph of the QR. There is no legitimate volume to protect.
#:
#: **Where the number came from**: on 2026-09-11 this route did not exist yet, so
#: there was nothing to measure and the figure came from the ACT — somebody opens
#: the settings screen on a computer, picks up the phone and scans. Ten a minute is
#: a scanner firing every six seconds against one code, which is already an app
#: retrying wrongly.
#:
#: **Measured on 2026-09-13, over 15 h 57 m** — `link_exchange_refused` was born at
#: 2026-09-11 16:44 UTC, so this is the second thinnest window of the six (only the
#: challenge's is thinner) and its conclusions are worth the least accordingly. **5 refusals in total** (2 stg, 3 pro),
#: every one `reason=invalid`, and the busiest single code produced **2** across
#: the whole window. Nothing came near a minute's worth, the cap has never fired,
#: and the number stays at 10. What the sample proves is only that the route is
#: alive and that the honest volume is the handful the argument predicted; what it
#: does not contain is a single attempt at the thing the cap exists for.
LINK_EXCHANGE_PER_CODE = Limit(
    prefix="link:canje:",
    limit=10,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · routes/link.py::exchange",
    al_llegar="corta",
    reason=(
        "El número sale del ACTO —abrir Ajustes en el ordenador, coger el móvil y "
        "escanear— y no de un volumen: un código se canjea UNA vez en toda su vida, "
        "porque el canje lo borra, así que un segundo intento sobre el mismo código o "
        "es un reintento de una respuesta perdida o es una foto del QR. 10/min es un "
        "escáner disparando cada seis segundos. MEDIDO el 2026-09-13 sobre "
        "`link_exchange_refused`: 5 negativas en 15 h 57 min —la ventana real, la "
        "segunda más corta de las seis—, todas `invalid`, y el código más golpeado "
        "acumuló 2 en "
        "toda la ventana. El cubo no ha disparado. Techo intacto."
    ),
)

#: 60 redemption attempts a minute for the WHOLE platform (issue #261, carril B2).
#: The companion of the one above and the one that bounds a flood, because the
#: per-code bucket is defeated by rotating the code — which is what guessing looks
#: like.
#:
#: **It CUTS, and what that costs is the ugly half said plainly**: while the window
#: is spent, somebody linking a phone for the first time is refused too. Two things
#: bound it and both are deliberate — the window is ONE MINUTE, so the denial heals
#: itself, and **this route is not on any working phone's path**: a linked handset
#: never calls it again, so a flood here cannot take the checklist away from
#: anybody in the field. That is the whole reason this one may cut where
#: `ZONES_ENAIRE_PER_MINUTE` may not.
#:
#: **Sixty and not a hundred and twenty**, which is the bearer pair's global
#: figure, and the difference is what is on the other side: a refused bearer is an
#: `UPDATE` against one indexed hash, and a redemption is a definer that writes a
#: row and mints two secrets. The legitimate platform volume is a handful of links
#: a day for as long as this product has the customers it has.
#:
#: **Measured on 2026-09-13, same window as its pair (15 h 57 m).** The busiest
#: minute for the whole platform is **1** refusal, the bucket has never fired, and
#: the number stays at 60.
LINK_EXCHANGE_GLOBAL = Limit(
    prefix="link:canje-global",
    limit=60,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · routes/link.py::exchange",
    al_llegar="corta",
    reason=(
        "Sale del coste del camino y no de un pico: un canje acuña dos secretos y "
        "escribe una fila, así que es más caro que el UPDATE de un bearer rechazado y "
        "su cifra es la mitad de la de aquél. El volumen legítimo de la plataforma son "
        "un puñado de enlaces al día. CORTA, y se puede permitir cortar porque esta "
        "ruta no está en el camino de ningún teléfono ya enlazado. MEDIDO el "
        "2026-09-13 igual que su pareja: el minuto más cargado de la plataforma es 1 "
        "negativa y el cubo no ha disparado. Techo intacto."
    ),
)

#: 10 challenges a minute for ONE link code (issue #261, carril C1 of
#: `docs/decisiones/acceso-movil-dossier.md`).
#:
#: `POST /v1/link/challenge` is the move that makes App Attest possible: it writes
#: a one-time nonce on the PENDING row so the phone can ask Apple to attest
#: against it. So it is a definer and an `UPDATE` on an indexed hash — the same
#: cost as `LINK_EXCHANGE_PER_CODE`'s branch, capped the same way and for the same
#: reason: **the gate comes first**, because the branch it protects is a write and
#: counting afterwards would notice a flood and go on paying for it.
#:
#: **It is NOT the same bucket as the exchange's, and that is deliberate.** The
#: two routes are hit once each in a healthy link, so sharing a bucket would make
#: the normal act spend two places out of ten and — worse — make a flood of
#: challenges consume the allowance of the redemption that follows, i.e. one
#: route's abuse denying the other. Two buckets is also what lets the logs say
#: which half is being hammered.
#:
#: **A challenge is NOT a credential and refusing one is cheap**, which is why
#: this may cut: a phone whose challenge is refused retries in a minute, and a
#: linked handset never calls this route at all.
#:
#: **Where the number came from**: the route was born on 2026-09-11, so there was
#: no peak to measure, and the number is the exchange's on purpose — the same act,
#: one step earlier.
#:
#: **Measured on 2026-09-13, over 11 h 49 m** — `link_challenge_refused` was born
#: at 2026-09-12 02:39 UTC, so this is the thinnest sample in the registry and it
#: is labelled as such rather than presented as a week. **5 refusals** (2 stg, 3
#: pro), all `reason=invalid`, busiest code **2** in the whole window, cap never
#: fired. The number stays at 10.
LINK_CHALLENGE_PER_CODE = Limit(
    prefix="link:reto:",
    limit=10,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · routes/link.py::challenge",
    al_llegar="corta",
    reason=(
        "El número es el de `LINK_EXCHANGE_PER_CODE` porque es el MISMO acto un paso "
        "antes —abrir Ajustes, coger el móvil, escanear— y el mismo coste: un "
        "definidor que escribe sobre un hash indexado. Cubo PROPIO y no compartido "
        "con el canje, para que un enlace sano no gaste dos plazas de diez y para que "
        "una inundación de retos no deje sin cupo al canje que viene detrás. MEDIDO "
        "el 2026-09-13 sobre `link_challenge_refused`: 5 negativas en 11 h 49 min —la "
        "ventana real y la más pobre del registro—, todas `invalid`, el código más "
        "golpeado con 2, y el cubo sin disparar. Techo intacto."
    ),
)

#: 60 challenges a minute for the WHOLE platform (issue #261, carril C1). The
#: companion of the one above, for the same reason its pair has one: the per-code
#: bucket is defeated by rotating the code, which is what guessing looks like.
#:
#: Same figure and same argument as `LINK_EXCHANGE_GLOBAL`, including the ugly
#: half: while the window is spent, somebody linking their first phone during a
#: flood is refused too — bounded by a one-minute window and by the fact that this
#: route is on nobody's working path.
LINK_CHALLENGE_GLOBAL = Limit(
    prefix="link:reto-global",
    limit=60,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · routes/link.py::challenge",
    al_llegar="corta",
    reason=(
        "Sale del coste del camino y no de un pico, y CORTA porque esta ruta no está "
        "en el camino de ningún teléfono ya enlazado. MEDIDO el 2026-09-13 igual que "
        "su pareja por código: el minuto más cargado de la plataforma es 1 negativa y "
        "el cubo no ha disparado. Techo intacto."
    ),
)

#: 20 families an hour out of ONE App Review demo link (migration 0148).
#:
#: A demo `aex_` is redeemed by `POST /v1/auth/upgrade` WITHOUT being spent — each
#: redemption inserts a whole new family — which is exactly what makes the link in
#: the review notes survive the first reviewer. **It is also what would make a
#: leaked demo link a factory of credentials**, and this is the cap on the factory.
#: Counted against the demo ROW (`key="token"`, `PUBLIC_REPLAY_PER_TOKEN`'s
#: argument): what was handed to somebody is that one link, so the bucket caps
#: exactly it and nobody else's phone.
#:
#: **The gate comes FIRST, before the family is written**, `LINK_EXCHANGE_*`'s
#: order and its reason: the branch it protects mints two secrets and inserts a
#: row, so counting afterwards would notice a flood and go on paying for it. It
#: counts every redemption and not only refusals — there is no «failed» redemption
#: of a demo to count.
#:
#: **What a 429 costs here is nothing a reviewer can see**: the app treats a failed
#: upgrade as «keep the legacy credential» (`SessionProvider.upgradeIfLegacy`,
#: rule (a) of B5), so the demo `aex_` goes on working as a bearer and the reviewer
#: is inside the studio either way. That is why it may CUT.
#:
#: **SIN MEDIR el 2026-09-30, and it says so.** Nothing has ever redeemed a demo:
#: the number comes from the ACT. An App Review round is one to three reviewers,
#: each linking one or two devices (iPhone, iPad), so a busy hour is under ten;
#: twenty is twice that. VOLVER A LEERLO with `review_demo_redeemed` after the
#: first review round that uses it. `REVIEW_DEMO_LIVE_FAMILIES` in
#: `aerset_domain.tokens` bounds the TOTAL where this bounds the rate.
REVIEW_DEMO_UPGRADES_PER_HOUR = Limit(
    prefix="link:demo:",
    limit=20,
    window_s=HOUR_S,
    key="token",
    where="apps/api · routes/link.py::upgrade_legacy",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-09-30: ningún enlace de revisión se ha canjeado todavía. "
        "Sale del ACTO: una ronda de App Review son de uno a tres revisores enlazando "
        "uno o dos aparatos cada uno, menos de diez en la hora más cargada; veinte es "
        "el doble. Cuenta por la FILA del enlace, que es lo que se entregó. CORTA "
        "porque un canje negado no deja fuera a nadie: la app se queda con el `aex_` "
        "de siempre. VOLVER A LEERLO con `review_demo_redeemed` tras la primera ronda."
    ),
)

#: 40 bloqueos y desbloqueos por hora y por USUARIO (guideline 1.2, 0121).
#:
#: **Por usuario**, como el general y como `RECLASSIFY_SPOT`, y por el mismo
#: motivo: lo que aprieta el botón es una persona, y juntar a los quince de un
#: estudio haría chocar primero a quien más paga.
#:
#: **De dónde sale el número, el 2026-09-11**: la función se estrenaba con esa
#: oleada, así que no había pico, y sale de lo que ES el acto — bloquear a alguien
#: se hace una vez, se mira la lista y se sigue — y de lo que hay al otro lado: una
#: fila diminuta en `community_blocks` y nuestro propio Postgres, ningún tercero y
#: ningún byte que descomprimir. Cuarenta en una hora ya no es nadie usando el
#: producto.
#:
#: **Medido el 2026-09-13 y el resultado es que NO HAY NADA QUE MEDIR, que es una
#: lectura y no un fracaso.** Sobre los siete días completos de log: las tres rutas
#: de `/v1/spots/blocks` recibieron **UNA petición** en stg y cero en pro, y esa una
#: contestó **401** — o sea que ni llegó al semáforo, porque el tope va después de
#: la autenticación. No existe ni una fila de `rate_limit_excedido` con
#: `comunidad:bloqueo:`. El número se queda en 40 porque la muestra no dice nada
#: sobre él en ninguna dirección; lo que dice, y conviene tenerlo escrito, es que la
#: pantalla que la guideline 1.2 exigía no la ha usado todavía nadie.
#:
#: **Cubre las tres rutas juntas** (alta, baja y lista) a propósito: son la misma
#: pantalla y separarlas daría tres cubos que nadie sabría interpretar. La lista
#: entra porque es la que una app repinta.
#:
#: **CORTA**, y cortar aquí es lo barato: lo que se pierde es un reintento de un
#: botón, no una denuncia — la denuncia es la ruta que la guideline pide que sea
#: inmediata y **no lleva tope**, que es la asimetría deliberada de este par.
BLOCK_A_MEMBER = Limit(
    prefix="comunidad:bloqueo:",
    limit=40,
    window_s=HOUR_S,
    key="usuario",
    where="apps/api · routes/spots.py::block_member, unblock_member, my_blocks",
    al_llegar="corta",
    reason=(
        "Sin pico que medir cuando se escribió: bloquear se estrena con la oleada 76 "
        "y la guideline 1.2 de App Review. Bloquear a alguien se hace una vez y se "
        "mira la lista; al otro lado hay una fila diminuta y nuestro propio Postgres, "
        "ningún tercero. 40/hora cubre las tres rutas de la misma pantalla. MEDIDO el "
        "2026-09-13 sobre siete días enteros: UNA petición a `/v1/spots/blocks` (stg, "
        "401, así que ni alcanzó el semáforo) y cero filas de `rate_limit_excedido` "
        "con este cubo. Techo intacto: la muestra no lo cuestiona, dice que la "
        "pantalla no la ha usado nadie."
    ),
)

#: All of them. If a limit is not here, it does not exist for anybody reading this product.
#: The ASSISTANT's geocoder (wave 91): one paid call to Google per place name the
#: model needs turned into a point. Per TENANT, because that is who the row in
#: `usage_events` is charged to and the number the panel will read; the agent
#: has no IP to count and a user is not who pays.
#:
#: **SIN MEDIR el 2026-09-17, y se dice.** No puede estar medido: hasta esta oleada
#: el asistente no geocodificaba nada, así que no hay ni una línea de la que sacar
#: un pico. El número sale del COSTE del camino — 0,0046 € la llamada
#: (`costs.METERED_PRICES["google_geocoding"]`), o sea un techo de 0,14 €/hora por
#: estudio— y de que una pregunta con lugar gasta UNA llamada, dos si el nombre es
#: ambiguo y el asistente pregunta y vuelve. Treinta por hora son muchas
#: preguntas con lugar; un bucle se nota antes. **DEGRADA y no corta**: pasado el
#: tope la herramienta contesta «no pude resolver el lugar» y el asistente pide
#: coordenadas — hay salida, y cortar dejaría a alguien en el campo sin respuesta.
#: Lo que lo contará es la línea `agent_geocode_lookup` del agente, y hay que
#: VOLVER A LEERLO a la semana de tenerla, como `FAILED_BEARER_PER_HASH`.
GEOCODE_AGENT_PER_TENANT = Limit(
    prefix="geocode:agent:",
    limit=30,
    window_s=HOUR_S,
    key="tenant",
    where="apps/agent · geo.py::hit_the_geocode_cap",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-17: el asistente no geocodificaba hasta esta oleada, "
        "así que no hay pico del que derivarlo. Sale del COSTE del camino — 0,0046 € "
        "por llamada a Google, o sea un techo de 0,14 €/hora por estudio — y de que "
        "una pregunta con lugar gasta una llamada. Degrada: pasado el tope la "
        "herramienta contesta que no pudo resolver el lugar y el asistente pide "
        "coordenadas. Lo cuenta la línea `agent_geocode_lookup`; VOLVER A LEERLO a "
        "la semana de tenerla."
    ),
)


#: 20 calls to the Catastro a minute and per TENANT (issue #280).
#:
#: **What it counts is the call that LEAVES, not the request**, which is
#: `ZONES_ENAIRE_PER_MINUTE`'s ordering copied on purpose: the in-process cache
#: of `aerset_api.cadastre` answers a repeated point first and spends no bucket,
#: so the number bounds what reaches the third party. A miss is one call (the
#: buildings) or two (the buildings came back empty and the parcels are asked to
#: tell «no building» from «no coverage»).
#:
#: **Per tenant**, because that is who the `usage_events` row (`cadastre_lookup`)
#: is charged to: the number that brakes and the number that is measured have to
#: be the same one, `WEATHER_PER_MINUTE`'s rule.
#:
#: **SIN MEDIR el 2026-09-23, and it says so**: the screen is born with this cap,
#: so there is no traffic to derive a peak from. The number comes from what the
#: path COSTS, measured the same day against the real service: over two dense
#: town centres a 100 m box is 245-386 KB and 5,7-8,0 s of somebody else's
#: server, and it is a public service with no published quota. A person opens
#: the buildings page of a shoot, maybe of three or four in a minute; twenty
#: distinct points a minute is a script. **It DEGRADES and does not cut**: past
#: the cap the page still serves the article and the aircraft's distance and
#: says the footprints could not be asked for now, with `Retry-After` — the map
#: is a help, the rule is what matters. VOLVER A LEERLO a la semana de tener la
#: línea `cadastre_upstream`.
CADASTRE_PER_MINUTE = Limit(
    prefix="catastro:min:",
    limit=20,
    window_s=MINUTO_S,
    key="tenant",
    where="apps/api · cadastre.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23: la pantalla nace con este tope y no hay peticiones de las que "
        "sacar un pico. Sale del COSTE del camino, medido ese día contra el servicio real: "
        "una caja de 100 m sobre dos centros urbanos densos son 245-386 KB y 5,7-8,0 s del "
        "servidor de un tercero, público y sin cuota publicada. Cuenta LLAMADAS AL "
        "CATASTRO, no peticiones: la caché en proceso contesta las repetidas. Degrada: la "
        "página sigue sirviendo el artículo y la distancia de la aeronave. Lo cuenta la "
        "línea `cadastre_upstream`; VOLVER A LEERLO a la semana de tenerla."
    ),
)

#: 200 calls to the Catastro an hour and per tenant: ten minutes of the cap
#: above, the middle point `WEATHER_PER_HOUR` and the ENAIRE pair chose, because
#: a burst and a volume have different shapes. SIN MEDIR for the same reason.
CADASTRE_PER_HOUR = Limit(
    prefix="catastro:hora:",
    limit=200,
    window_s=HOUR_S,
    key="tenant",
    where="apps/api · cadastre.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23. Diez minutos del tope por minuto, que acota lo SOSTENIDO: "
        "un guion que se quede justo por debajo de 20/min mandaría 1.200 llamadas por hora "
        "a un servicio público. Doscientos puntos distintos en una hora es mucho más de lo "
        "que mira un estudio. VOLVER A LEERLO con `cadastre_upstream`."
    ),
)

#: 20 calls to AEMET OpenData a minute for the WHOLE platform (issue #287).
#:
#: **Per platform and not per tenant, and that is the one difference with the
#: Catastro's pair.** AEMET counts its quota per API KEY, and this product has
#: ONE key: a per-tenant bucket would let twenty studios together spend what the
#: key has. AEMET's figure is «40 consultas/minuto por usuario», cited from
#: `opendata.aemet.es/centrodedescargas/faqs` by a third party on 2026-09-23 —
#: the page itself answered 200 with an EMPTY body every time it was read that
#: day, so the figure is SECOND-HAND and this cap stays at half of it.
#:
#: **What it counts is the call that LEAVES.** The station table is cached in the
#: process for ten minutes (`aerset_api.aemet`), and a refresh is two calls
#: (the metadata answer, then the `datos` URL it points at), so a pod that is
#: busy spends two calls every ten minutes. Twenty a minute is a pod restarting in
#: a loop, not traffic.
#:
#: **SIN MEDIR el 2026-09-23 and it says so**: there is no key yet (`AEMET_API_KEY`
#: is an owner step), so there is not one real call to read. **It DEGRADES**:
#: past the cap the nowcast block says it could not ask now and the forecast
#: around it is untouched. VOLVER A LEERLO a la semana de tener la línea
#: `aemet_upstream`.
AEMET_PER_MINUTE = Limit(
    prefix="aemet:min",
    limit=20,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · aemet.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23: todavía no hay clave de AEMET y no hay ni una llamada "
        "real que leer. Global porque AEMET cuenta su cuota POR CLAVE y el producto tiene "
        "una: la mitad de las 40 consultas/minuto que su página de preguntas frecuentes "
        "publica (cita de segunda mano: la página contestó vacía ese día). Cuenta LLAMADAS "
        "A AEMET, no peticiones: la tabla de estaciones se guarda diez minutos en el "
        "proceso. Degrada: el bloque «ahora» dice que no pudo preguntar y la previsión no "
        "se toca. Lo cuenta la línea `aemet_upstream`; VOLVER A LEERLO a la semana."
    ),
)

#: 12 calls to adsb.lol a minute for the WHOLE platform (#296, the visible-traffic
#: layer). The third limit that protects somebody else's service, after the ENAIRE
#: pair, and the first whose upstream has a limit we have SEEN and cannot read.
#:
#: **What was measured, on 2026-09-23 (study #290, §1.1 risk 2)**: seven calls
#: with a two-second pause answered **HTTP 429 at the seventh**; retrying eight
#: seconds later, shortly after the first block, answered 429 at the second; the
#: 429 carries no `Retry-After` and no `X-RateLimit-*`, and it lifted on its own in
#: under a minute. So there IS a limit and nobody knows it — AEMET's case in
#: `metar-taf-dossier.md`. Six calls in twelve seconds passed; twelve a minute is
#: one every five seconds, under half of that burst sustained, which is as close
#: as we can honestly get to «polite» before the owner writes to adsb.lol (task
#: t40, a condition of going to production that their own terms state).
#:
#: **What it buys**: the cache (`aerset_api.air_traffic`, TTL 10 s) makes one
#: watched CELL cost at most six calls a minute however many people look at it,
#: so twelve is two cells refreshed at full cadence, and a third one watched at the
#: same time gets its last-known answer —with its age printed— instead of a fresh
#: one. That is the shape the degradation was built for: an older answer that SAYS
#: it is older, never a refusal and never an empty map.
#:
#: **SIN MEDIR against our own traffic**, because the layer is born with it. The
#: log line that measures it is `air_traffic_upstream` (one per call that LEAVES);
#: VOLVER A LEERLO after a week in stg, together with the in-process cooldown that
#: backs off for a minute after an upstream 429 — that one is not a bucket and is
#: not here, because it reacts to adsb.lol's answer rather than counting ours.
ADSB_LOL_PER_MINUTE = Limit(
    prefix="adsblol:min",
    limit=12,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · air_traffic.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23 contra nuestro tráfico: la capa nace con este tope. Sale "
        "de lo MEDIDO contra adsb.lol ese día (estudio #290): siete llamadas con dos "
        "segundos de pausa dieron 429 a la séptima, el 429 no trae Retry-After y se levantó "
        "solo en menos de un minuto. Doce por minuto es una cada cinco segundos, menos de "
        "la mitad de la ráfaga que pasó. Cuenta LLAMADAS A ADSB.LOL, no peticiones: la "
        "caché de 10 s contesta las repetidas, así que una celda vigilada cuesta como mucho "
        "seis por minuto. Degrada: la última respuesta conocida, con su edad. VOLVER A "
        "LEERLO con la línea `air_traffic_upstream`."
    ),
)

#: 600 calls to adsb.lol an hour for the platform. **Not ten minutes of the minute
#: cap, and the difference is the layer's own shape**: every other hour window in
#: this file bounds a SUSTAINED burst that no person produces, but this layer is
#: sustained by design — a map open with the layer on asks every ten seconds for as
#: long as it is on. One cell watched for a whole hour is 360 calls; 600 leaves a
#: second cell most of an hour and refuses the profile of a sweep that rotates cells
#: just under the minute cap (720 an hour, for ever). SIN MEDIR for the same reason
#: as its pair.
ADSB_LOL_PER_HOUR = Limit(
    prefix="adsblol:hour",
    limit=600,
    window_s=HOUR_S,
    key="plataforma",
    where="apps/api · air_traffic.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23. No son diez minutos del tope por minuto porque esta capa "
        "es sostenida por diseño: un mapa con la capa encendida pregunta cada diez segundos "
        "mientras esté encendida, y una celda vigilada una hora entera son 360 llamadas. "
        "600 deja una segunda celda casi toda la hora y corta el perfil de un barrido que "
        "rote celdas justo por debajo del tope por minuto. VOLVER A LEERLO con "
        "`air_traffic_upstream`."
    ),
)

#: 10 calls to adsb.lol a minute per STUDIO. **Per tenant and not per user**, and
#: the reason is the one the platform cap above leaves open: twelve a minute is the
#: whole platform's budget, so without this one a single studio watching three
#: cells —or a script behind one account— would spend every other studio's fresh
#: answers. Ten is one cell at full cadence (six) plus the jitter of two maps of
#: the same page polling out of phase; a second cell from the same studio gets its
#: last-known answer, with its age, like any degradation here. It counts CALLS
#: THAT LEAVE, as the platform one does: a studio reading a cell somebody else
#: already warmed spends nothing. SIN MEDIR.
TRAFFIC_PER_TENANT = Limit(
    prefix="adsblol:tenant:",
    limit=10,
    window_s=MINUTO_S,
    key="tenant",
    where="apps/api · air_traffic.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23: la capa nace con este tope. Sale de la cadencia: una celda "
        "vigilada cuesta como mucho seis llamadas por minuto (caché de 10 s) y diez deja el "
        "desfase de dos mapas de la misma página. Existe porque el tope de plataforma (12 "
        "por minuto) es de todos: sin éste, un estudio que vigile tres celdas gastaría las "
        "respuestas frescas de los demás. Cuenta LLAMADAS A ADSB.LOL, no peticiones. "
        "Degrada a la última respuesta conocida. VOLVER A LEERLO con `air_traffic_upstream`."
    ),
)

#: 12 calls a minute to the Open Glider Network's live gateway for the platform
#: (#304). **The adsb.lol pair's shape and its numbers, for its reasons and one of
#: its own**: the gateway (`live.glidernet.org/lxml.php`, the door the OGN wiki
#: lists for «aggregated data … via various APIs») is run by volunteers and
#: publishes no limit at all, so the budget is set by our own cadence — the cache
#: (`aerset_api.glider_traffic`, TTL 10 s) makes one watched cell cost at most
#: six calls a minute however many people look at it — and not by a measurement of
#: theirs. Past it the layer serves the last known OGN answer with its age, and the
#: other source is not touched: each network degrades on its own.
#:
#: **SIN MEDIR**, twice over: against our traffic (the layer is born with it) and
#: against the gateway (on 2026-09-23 it answered two calls, 0,17 s and 243 bytes
#: for a cell, and nobody tried a burst against a volunteer service to find its
#: edge). The line that measures it is `ogn_traffic_upstream`.
OGN_PER_MINUTE = Limit(
    prefix="ogn:min",
    limit=12,
    window_s=MINUTO_S,
    key="plataforma",
    where="apps/api · glider_traffic.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23, ni contra nuestro tráfico ni contra la pasarela: "
        "live.glidernet.org no publica límite y no se ha probado una ráfaga contra un "
        "servicio de voluntarios para encontrarlo. Sale de la cadencia: la caché de 10 s "
        "hace que una celda vigilada cueste como mucho seis llamadas por minuto, y doce "
        "son dos celdas a cadencia completa, la forma de adsb.lol. Cuenta LLAMADAS A LA "
        "PASARELA, no peticiones. Degrada: la última respuesta conocida de OGN, con su "
        "edad, y adsb.lol sigue a lo suyo. VOLVER A LEERLO con `ogn_traffic_upstream`."
    ),
)

#: 600 calls an hour to the OGN gateway for the platform: the adsb.lol hour cap's
#: argument unchanged — the layer is sustained by design, one cell watched for a
#: whole hour is 360 calls, and 600 leaves a second cell most of the hour while it
#: refuses a sweep that rotates cells under the minute cap. SIN MEDIR.
OGN_PER_HOUR = Limit(
    prefix="ogn:hour",
    limit=600,
    window_s=HOUR_S,
    key="plataforma",
    where="apps/api · glider_traffic.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23. El argumento del tope horario de adsb.lol, sin cambiar: "
        "la capa es sostenida por diseño, una celda vigilada una hora entera son 360 "
        "llamadas y 600 deja una segunda celda casi toda la hora y corta un barrido que "
        "rote celdas por debajo del tope por minuto. VOLVER A LEERLO con "
        "`ogn_traffic_upstream`."
    ),
)

#: 10 calls a minute to the OGN gateway per STUDIO, so one studio watching three
#: cells cannot spend every other studio's fresh OGN answers. Its own bucket and
#: not `TRAFFIC_PER_TENANT`: one look at the map asks BOTH networks, and a shared
#: bucket would halve each one's cadence for the same studio. SIN MEDIR.
OGN_TRAFFIC_PER_TENANT = Limit(
    prefix="ogn:tenant:",
    limit=10,
    window_s=MINUTO_S,
    key="tenant",
    where="apps/api · glider_traffic.py::_brake",
    al_llegar="degrada",
    reason=(
        "SIN MEDIR el 2026-09-23: nace con la capa. Una celda vigilada cuesta como mucho "
        "seis llamadas por minuto (caché de 10 s) y diez deja el desfase de dos mapas de la "
        "misma página. Es un cubo propio y no el de adsb.lol porque cada mirada al mapa "
        "pregunta a las DOS redes: compartido, partiría por la mitad la cadencia de cada "
        "una. Degrada a la última respuesta conocida de OGN. VOLVER A LEERLO con "
        "`ogn_traffic_upstream`."
    ),
)

#: The premium voice of «Rodando» (#341, wave D): how many PHRASES one person may
#: ask ElevenLabs to say in a minute, cache hits included (the cache answers fast,
#: but a loop over it is still a loop).
#:
#: **SIN MEDIR el 2026-10-01**: the voice is born today. The number comes from the
#: shape of a live view: the alerts of a shoot are a handful a minute at the very
#: worst (traffic every 60 s, a periodic report every 10-30 min, a few one-off NOTAM
#: and light phrases), so 30 is several times a bad minute and far below a script.
#: **It cuts, and cutting loses NOTHING**: a 429 makes the client say the same
#: phrase with the browser's own voice, which is what every plan hears anyway.
VOICE_PHRASES_PER_USER = Limit(
    prefix="voice:phrase:user:",
    limit=30,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/live_voice.py::speak",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-01: la voz premium nace hoy. Sale de la forma de la vista en "
        "vivo: un minuto malo son unos pocos avisos (tráfico cada 60 s, un parte cada 10-30 "
        "min, NOTAM y luz sueltos), y 30 son varias veces eso y muy por debajo de un guion. "
        "Corta y no pierde nada: con el 429 el cliente dice la misma frase con la voz del "
        "sistema. VOLVER A LEERLO con la línea `live_voice_spoken`."
    ),
)

#: How many push-to-talk QUESTIONS one person may ask in a minute. Each one is a
#: transcription, an assistant turn and a synthesis — the dearest request of the
#: live view by far.
VOICE_QUESTIONS_PER_USER = Limit(
    prefix="voice:ask:user:",
    limit=6,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/live_voice.py::ask",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-01. Sale del coste: una pregunta es una transcripción, un "
        "turno del asistente y una síntesis, y hablar, escuchar la respuesta y volver a "
        "pulsar lleva más de diez segundos, así que seis por minuto es alguien hablando sin "
        "parar. VOLVER A LEERLO con la línea `live_voice_answered`."
    ),
)

#: How many media UPLOAD SESSIONS one person may open in an hour (ADR-060, #383).
#: Each one reserves bytes for a day and opens a resumable session at GCS, so a
#: loop that opens them without uploading would squat the studio's capacity and
#: spend Class A operations. **It cuts**: the person waits; nothing is lost.
MEDIA_UPLOADS_PER_USER = Limit(
    prefix="media:upload:user:",
    limit=120,
    window_s=60 * MINUTO_S,
    key="usuario",
    where="apps/api · routes/media.py::open_upload",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-02. Sale del uso: volcar una tarjeta de un día de rodaje son "
        "decenas de ficheros, y ciento veinte a la hora deja una tarjeta entera de fotos "
        "subiéndose de golpe. VOLVER A LEERLO con la línea `media_upload_opened`."
    ),
)

#: How many SIGNED DOWNLOAD URLs one person may ask for in an hour (#383). The bytes
#: are bounded by the monthly download cap; this bounds the signatures (an IAM
#: `signBlob` per URL in pro). Two hundred signatures a minute is not watching.
MEDIA_DOWNLOADS_PER_USER = Limit(
    prefix="media:download:user:",
    limit=300,
    window_s=60 * MINUTO_S,
    key="usuario",
    where="apps/api · routes/media.py::download",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-02. Lo que cuesta dinero lo acota el cupo mensual de "
        "descargas (402); esto acota las firmas. Trescientas a la hora es repasar una "
        "biblioteca entera. VOLVER A LEERLO con `media_download_signed`."
    ),
)

#: How many calls to ElevenLabs one STUDIO may make in a minute — syntheses that
#: missed the cache and transcriptions. Per tenant because it is the provider's
#: brake and `usage_events` attributes the call to the tenant.
ELEVENLABS_PER_TENANT = Limit(
    prefix="elevenlabs:tenant:",
    limit=40,
    window_s=MINUTO_S,
    key="tenant",
    where="apps/api · elevenlabs.py::_brake",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-01. Cuenta LLAMADAS A ELEVENLABS (síntesis sin caché y "
        "transcripciones), no peticiones. Deriva de los dos de arriba: una persona no pasa "
        "de 30 frases y 6 preguntas por minuto, y un estudio de Productora son como mucho "
        "unos pocos pilotos en vivo a la vez. Corta hacia la voz del sistema. VOLVER A "
        "LEERLO con `elevenlabs_upstream`."
    ),
)

#: How many CREW ALERTS one person may send in a minute from Rodando's tower (#372).
#: Each one is spoken aloud to every other participant — the premium voice when the
#: studio has minutes — so a stuck button is a crew deafened and a studio's minutes
#: spent. **It cuts**, and what it cuts is a repetition: the call already went out.
CREW_ALERTS_PER_USER = Limit(
    prefix="channel:alert:user:",
    limit=10,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/live_channel.py::send_message",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-01: la torre de Rodando nace hoy. Un minuto malo en el "
        "campo son dos o tres avisos («para», «tráfico al norte», «aterriza»); diez son "
        "varias veces eso y muy por debajo de un botón atascado, que es lo que protege: "
        "cada aviso se DICE en voz alta a toda la tripulación. VOLVER A LEERLO con la "
        "línea `session_message_sent` (kind=alert)."
    ),
)

#: How many CHAT lines one person may send in a minute (#372).
SESSION_MESSAGES_PER_USER = Limit(
    prefix="channel:text:user:",
    limit=30,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/live_channel.py::send_message",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-01. Una línea cada dos segundos durante un minuto es "
        "alguien escribiendo sin parar en un teléfono con guantes; más es un guion. "
        "Corta y no pierde nada que no se pueda reenviar. VOLVER A LEERLO con la línea "
        "`session_message_sent` (kind=text)."
    ),
)

#: How many VOICE NOTES one person may send in a minute (#372). Each one is an object
#: in the bucket for 30 days and, with premium minutes, a transcription.
VOICE_NOTES_PER_USER = Limit(
    prefix="channel:voice:user:",
    limit=12,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/live_channel.py::send_voice_note",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-01. Pulsar, hablar, soltar y escuchar la respuesta son "
        "cinco segundos como poco, así que doce por minuto es alguien hablando sin "
        "parar; más es un bucle subiendo audio y gastando minutos de transcripción. "
        "VOLVER A LEERLO con la línea `session_voice_note_sent`."
    ),
)

#: How many «Preguntar» answers one person may SHARE with the crew in a minute
#: (2026-10-02, migration 0160). Each one is a row in the session's tower log that
#: every participant reads, live; sharing the SAME answer twice is the same row
#: (idempotent), so what this caps is a loop sharing different answers — and each
#: of those already cost a question of the assistant, which the plan caps first.
SHARED_ANSWERS_PER_USER = Limit(
    prefix="channel:ask:user:",
    limit=10,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/live_channel.py::share_answer",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-02: compartir una respuesta nace hoy. Una pregunta con su "
        "respuesta son diez segundos como poco (`VOICE_QUESTIONS_PER_USER` y el cupo del "
        "asistente van antes), así que diez por minuto ya es más de lo que alguien puede "
        "preguntar; más es un bucle llenando la torre. Compartir dos veces la misma es la "
        "misma fila y no cuenta como otra. VOLVER A LEERLO con la línea "
        "`session_answer_shared`."
    ),
)

#: How many TICKETS for Rodando's live socket one person may ask for in a minute
#: (2026-10-02, ADR-059). A ticket opens ONE WebSocket for one minute; a screen asks
#: for one when it opens and again on each reconnection (with backoff: 1 s, 2 s, 4 s…
#: up to 30 s), so a phone in a valley with the signal coming and going asks a few a
#: minute. **It cuts**: a refused ticket is a client that keeps its backup polling
#: and tries again after `Retry-After`, never a lost write.
LIVE_SOCKET_TICKETS_PER_USER = Limit(
    prefix="live:socket:ticket:user:",
    limit=30,
    window_s=MINUTO_S,
    key="usuario",
    where="apps/api · routes/live_socket.py::socket_ticket",
    al_llegar="corta",
    reason=(
        "SIN MEDIR el 2026-10-02: el socket en vivo nace hoy. Un dispositivo pide un "
        "billete al abrir Rodando y otro por reconexión, con espera creciente (1 s, 2 s, "
        "4 s… hasta 30 s): una señal que va y viene son unos pocos por minuto, y treinta "
        "son un bucle. VOLVER A LEERLO con la línea `live_socket_ticket`."
    ),
)

#: The briefing a third party asks for with a studio's read-only API key (#585).
#:
#: **Counted per KEY (`token`), because the key is what was handed out**: the
#: caller is somebody else's server, the API sees no IP and no person, and a
#: per-tenant bucket would let one integration of a studio starve its other one.
#: The monthly cap per studio (`entitlements.drone_briefings_per_month`, a 402)
#: is the volume; this is the RATE, a 429 with the real `Retry-After`.
API_KEY_BRIEFING_PER_MINUTE = Limit(
    prefix="apikey:briefing:min:",
    limit=10,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · auth.py::api_key_principal (routes/drone_briefing.py)",
    al_llegar="corta",
    reason=(
        "Derivado el 2026-12-02 del COSTE del camino, sin pico que medir todavía "
        "(no hay ninguna clave emitida): un briefing hace DOS consultas de zonas a "
        "servAIS (requisitos y espacio aéreo), una de NOTAM y una previsión de "
        "Open-Meteo, y las de ENAIRE gastan el presupuesto COMPARTIDO del mapa "
        "público (`ZONES_ENAIRE_PER_MINUTE`, 60/min). Diez por minuto y clave son "
        "como mucho un tercio de ese cubo por integración, y una persona que planea "
        "un rodaje en Lightwake pide un briefing por localización, no diez por "
        "minuto: el número acota un bucle, no a quien trabaja."
    ),
)


#: The studio's public REST API and its MCP, per KEY (#294, #295): 120 a minute.
#:
#: Per key and not per studio, the reason of `API_KEY_BRIEFING_PER_MINUTE`: one integration that
#: loops must not starve the studio's other one. The reads are indexed, paginated queries over the
#: studio's own rows (no provider is called), so the number is set by what a loop does to the
#: database and not by anybody's invoice: two requests a second is more than a dashboard or an
#: automation that pages through a logbook ever needs, and a runaway client reaches it in a minute.
STUDIO_API_PER_MINUTE = Limit(
    prefix="apikey:studio:min:",
    limit=120,
    window_s=MINUTO_S,
    key="token",
    where="apps/api · auth.py::api_key_principal (routes/studio_api.py)",
    al_llegar="corta",
    reason=(
        "Derivado el 2026-12-04 del COSTE del camino y no de un pico medido (no hay ninguna clave "
        "de este tipo emitida): cada petición es una consulta indexada de una página de 100 filas "
        "como mucho, sin proveedor externo. 120/min son dos por segundo, que no alcanza ni un "
        "panel que refresca ni una automatización que recorre un cuaderno de vuelos, y sí lo "
        "alcanza un bucle descontrolado en menos de un minuto. Se afinará con el primer pico real."
    ),
)


LIMITS: dict[str, Limit] = {
    "api_por_usuario": API_PER_USER,
    "dji_llavero": DJI_KEYCHAIN,
    "meteo_por_minuto": WEATHER_PER_MINUTE,
    "meteo_por_hora": WEATHER_PER_HOUR,
    "webhook_stripe": WEBHOOK_STRIPE,
    "webhook_meta": WEBHOOK_META,
    "places_por_usuario": PLACES_PER_USER,
    "geocode_por_ip": GEOCODE_PER_IP,
    "geocode_global": GEOCODE_GLOBAL,
    "waitlist_global": WAITLIST_GLOBAL,
    "recaptcha_comprobaciones": RECAPTCHA_ASSESSMENTS,
    "waitlist_por_ip": WAITLIST_PER_IP,
    "contacto_global": CONTACT_GLOBAL,
    "contacto_por_ip": CONTACT_PER_IP,
    "reclassify_spot": RECLASSIFY_SPOT,
    "bloqueo_de_comunidad": BLOCK_A_MEMBER,
    "public_replay_por_token": PUBLIC_REPLAY_PER_TOKEN,
    "public_replay_miniaturas_por_token": PUBLIC_REPLAY_MEDIA_PER_TOKEN,
    "lightwake_brief_por_codigo": LIGHTWAKE_BRIEF_PER_CODE,
    "bearer_fallido_por_huella": FAILED_BEARER_PER_HASH,
    "bearer_fallido_global": FAILED_BEARER_GLOBAL,
    "zonas_enaire_por_minuto": ZONES_ENAIRE_PER_MINUTE,
    "zonas_enaire_por_hora": ZONES_ENAIRE_PER_HOUR,
    "busqueda_normativa_por_minuto": REGULATION_SEARCH_PER_MINUTE,
    "busqueda_normativa_por_hora": REGULATION_SEARCH_PER_HOUR,
    "canje_de_enlace_por_codigo": LINK_EXCHANGE_PER_CODE,
    "canje_de_enlace_global": LINK_EXCHANGE_GLOBAL,
    "reto_de_atestacion_por_codigo": LINK_CHALLENGE_PER_CODE,
    "reto_de_atestacion_global": LINK_CHALLENGE_GLOBAL,
    "canje_de_enlace_de_revision": REVIEW_DEMO_UPGRADES_PER_HOUR,
    "geocode_agente_por_tenant": GEOCODE_AGENT_PER_TENANT,
    "catastro_por_minuto": CADASTRE_PER_MINUTE,
    "catastro_por_hora": CADASTRE_PER_HOUR,
    "aemet_por_minuto": AEMET_PER_MINUTE,
    "adsblol_por_minuto": ADSB_LOL_PER_MINUTE,
    "adsblol_por_hora": ADSB_LOL_PER_HOUR,
    "trafico_por_tenant": TRAFFIC_PER_TENANT,
    "ogn_por_minuto": OGN_PER_MINUTE,
    "ogn_por_hora": OGN_PER_HOUR,
    "ogn_por_tenant": OGN_TRAFFIC_PER_TENANT,
    "voz_frase_por_usuario": VOICE_PHRASES_PER_USER,
    "voz_pregunta_por_usuario": VOICE_QUESTIONS_PER_USER,
    "elevenlabs_por_tenant": ELEVENLABS_PER_TENANT,
    "torre_aviso_por_usuario": CREW_ALERTS_PER_USER,
    "torre_texto_por_usuario": SESSION_MESSAGES_PER_USER,
    "torre_nota_por_usuario": VOICE_NOTES_PER_USER,
    "torre_respuesta_compartida_por_usuario": SHARED_ANSWERS_PER_USER,
    "socket_en_vivo_billete_por_usuario": LIVE_SOCKET_TICKETS_PER_USER,
    "media_subida_por_usuario": MEDIA_UPLOADS_PER_USER,
    "media_descarga_por_usuario": MEDIA_DOWNLOADS_PER_USER,
    "briefing_por_clave_de_api": API_KEY_BRIEFING_PER_MINUTE,
    "api_del_estudio_por_clave": STUDIO_API_PER_MINUTE,
}

#: The ones that already existed before #88 and live in the file that enforces
#: them. Here they are MIRRORS, and a test crosses them against their source.
#: **It may only shrink**: a new limit is written here, not there.
MIRRORS: frozenset[str] = frozenset(
    {"geocode_por_ip", "geocode_global", "waitlist_global", "waitlist_por_ip"}
)

#: What carries NO rate limit, said with its reason, so that the absence is a
#: decision and not an oversight. **It may only shrink.**
NO_LIMIT_WITH_REASON: dict[str, str] = {
    "/v1/public/* (portada, mapa, portafolio, spots) — MENOS `/public/replay/{token}`": (
        "La API es interna: estas rutas solo se alcanzan a través del renderizado "
        "de la web, que es el único lado que ve la IP. Un cubo por IP en la API "
        "sería un cubo global —todas las peticiones vienen del pod de la web— y "
        "un tope global sobre la portada es el interruptor del producto regalado. "
        "Y un tope por IP en la web tendría que estar por encima de 60 "
        "renderizados por minuto (el prefetch, medido), donde ya no protege de "
        "nada que nuestro Postgres no aguantara igual. Entra el día que una ruta "
        "pública llame a un tercero de pago, o el día que se publique la API. "
        "**Enmienda del 2026-09-09 (#248)**: `/v1/public/replay/{token}` SÍ lleva "
        "tope (`PUBLIC_REPLAY_PER_TOKEN`) y por eso está excluida en el nombre de "
        "esta entrada. El razonamiento de arriba sigue siendo correcto sobre lo "
        "que argumentó —no hay IP que contar y un cubo global regala el "
        "interruptor— y no cubría lo que esa ruta hace: descomprimir un blob por "
        "llamada. Una frase que dice «todas» y ya no las cubre a todas no se "
        "queda desactualizada, sigue contestando la pregunta. "
        "**Enmienda del 2026-09-11 (#261, carril D1)**: la frase «entra el día que "
        "una ruta pública llame a un tercero de pago, o el día que se publique la "
        "API» ya se ha cumplido una vez. `GET /v1/geo/public/zones` —que NUNCA "
        "estuvo bajo este nombre, vive bajo `/v1/geo/` y por eso no hay nada que "
        "quitar de aquí— llamaba a servAIS de ENAIRE una vez por petición y ahora "
        "lleva caché y dos cubos (`ZONES_ENAIRE_PER_MINUTE` y `ZONES_ENAIRE_PER_HOUR`). Queda "
        "escrito aquí porque es esta entrada la que anticipó el disparo, y una "
        "condición que se cumple y no se anota se lee como si siguiera pendiente. "
        "**Enmienda del 2026-09-11 (#87, carril 73a)**: la OTRA mitad de la "
        "condición —«el día que se publique la API»— también se ha cumplido: "
        "`api.lowlevel.studio` es una `HTTPRoute` de producción desde hoy "
        "(`infra/kustomize/overlays/pro/httproute-api.yaml`, ADR-055). Y aun así "
        "AQUÍ no entra ningún tope, a propósito y con la paridad medida: todo "
        "`/v1/public/*` de esta entrada ya lo servía la web SSR a un anónimo antes "
        "de publicar el nombre, sin tope por IP en la API, así que el hostname no "
        "abre una clase nueva de exposición sino un camino más corto. La IP de "
        "cliente que ahora existe en el borde se cuenta EN EL GATEWAY (carril D2, "
        "un `EnvoyFilter` del gateway compartido, entregado como diff en el repo de "
        "infraestructura), NUNCA leyendo "
        "`x-forwarded-for` aquí —es la capa suplantable que la #216 quitó de tres "
        "cupos—. Una condición que se cumple y no se anota se lee como si siguiera "
        "pendiente; ésta se anota para decir que la respuesta NO fue añadir un tope "
        "en la API. "
        "**Enmienda del 2026-09-13 (ADR-056, oleada 83 carril c)**: el nombre de "
        "esta entrada dice «portada, mapa, portafolio, spots», y desde hoy hay una "
        "ruta más bajo `/v1/public/` que NO es ninguna de las cuatro y que SÍ lleva "
        "tope: `GET /v1/public/regulation/search`, con "
        "`REGULATION_SEARCH_PER_MINUTE` y `REGULATION_SEARCH_PER_HOUR`. Entra por la "
        "condición que esta entrada escribió la primera vez —«el día que una ruta "
        "pública llame a un tercero de pago»— y esta vez el tercero es el "
        "proveedor de embeddings: una consulta sin caché es una llamada facturada a "
        "`gemini-embedding-2`. El razonamiento de arriba sigue siendo correcto sobre "
        "las cuatro que enumera, que solo tocan nuestro Postgres; lo que no puede "
        "seguir es leerse como si cubriera todo lo que empieza por `/v1/public/`, "
        "que es la tercera vez que esta entrada paga el precio de una enumeración "
        "tomada por una regla. Y va con la parte que NO cambia: el servidor MCP "
        "(`apps/mcp`) no añade ningún tope propio, porque habla con esta API por "
        "HTTP y lo que se acota es la llamada al proveedor, que ocurre aquí. "
        "**Enmienda del 2026-09-23 (#299)**: `GET /v1/public/spots/map` entra bajo "
        "este nombre —es el «mapa» y los «spots» de la lista— y es la primera ruta "
        "de aquí cuyo coste por llamada CRECE con los datos: sin el tope de 500 "
        "contesta toda la caja hasta `MAP_CEILING` (20.000). Sigue sin cubo, por "
        "lo mismo de arriba (sin IP que contar, y un cubo global es el "
        "interruptor), y lo que acota cada llamada es ese techo, medido: con "
        "50.000 spots sintéticos la caja de España entera son 54 ms de base y "
        "284 KB comprimidos en el techo. Más la caché: `max-age=30` en la API, "
        "`s-maxage=60` en la web, y la caja se ajusta a una rejilla en el cliente "
        "para que un paneo repita la dirección. "
        "**Enmienda del 2026-09-30 (App Review 1.2)**: las lecturas públicas de "
        "spots aceptan un `Authorization: Bearer` OPCIONAL para aplicar los "
        "bloqueos de quien mira (0121). Una petición que lo trae se resuelve por "
        "`current_principal` y por tanto SÍ cuenta en `API_PER_USER`: trae una "
        "identidad y eso es lo que ese cubo cuenta. Lo de esta entrada sigue "
        "siendo cierto para la petición anónima, que es la que no tiene a quién "
        "contar."
    ),
    "/healthz": "La sonda del clúster. Limitarla es limitar quien comprueba si estamos vivos.",
}


# --- CONCURRENCY caps ---------------------------------------------------------------------
#
# Not rates: how many of something may be OPEN at once. A window counter cannot say
# «you already hold eight sockets», so these are counted where the thing lives — the
# open sockets of a person in the fresh presence rows (`shoot_live_watchers`), the
# sockets of a process in its own memory — and refused with a WebSocket close code,
# never a 429 (a socket has no HTTP response to carry one). They are here because this
# file is where somebody looks for «what may a person do how often/how much», and a
# cap written only in the module that enforces it is a cap nobody finds.


@dataclass(frozen=True)
class Cap:
    """A concurrency ceiling, with everything needed to argue about it."""

    limit: int
    #: What it is counted against: `usuario` or `proceso`.
    key: str
    where: str
    #: What the client gets: a close code and what it does next.
    al_llegar: str
    reason: str


def _live_socket_caps() -> dict[str, Cap]:
    # Imported here: `live_socket` is the source of the numbers (the socket reads
    # them from there), and this registry only names and argues them.
    from aerset_domain import live_socket

    return {
        "socket_en_vivo_por_usuario": Cap(
            limit=live_socket.MAX_SOCKETS_PER_USER,
            key="usuario",
            where="apps/api · routes/live_socket.py::live_socket",
            al_llegar=(
                f"cierre {int(live_socket.Close.TOO_MANY)}: el cliente no reintenta solo "
                "durante un rato y sigue con el sondeo de respaldo"
            ),
            reason=(
                "SIN MEDIR el 2026-10-02. Un teléfono, una tableta, un portátil y unas "
                "pestañas son cinco o seis sockets de una persona en un estudio; ocho deja "
                "holgura y corta un bucle que abre sockets. Se cuenta sobre las filas de "
                "presencia frescas (`shoot_live_watchers`, TTL `WATCHER_TTL_S`), así que "
                "cruza réplicas. VOLVER A LEERLO con `live_socket_refused` (reason=too_many)."
            ),
        ),
        "socket_en_vivo_por_proceso": Cap(
            limit=live_socket.MAX_SOCKETS_PER_PROCESS,
            key="proceso",
            where="apps/api · routes/live_socket.py::live_socket",
            al_llegar=(
                f"cierre {int(live_socket.Close.TRY_LATER)}: el cliente reintenta con "
                "espera creciente y el balanceador lo puede llevar a otro proceso"
            ),
            reason=(
                "SIN MEDIR el 2026-10-02. Un socket cuesta una corrutina y unas pocas "
                "transacciones cortas por minuto (latido, revalidación, lo que suene); el "
                "techo existe para que una avalancha no deje sin conexiones del pool al "
                "resto de la API. VOLVER A LEERLO con `live_socket_opened` (sockets=)."
            ),
        ),
    }


#: Every concurrency cap, by name. **It may only grow with a reason.**
CAPS: dict[str, Cap] = _live_socket_caps()
