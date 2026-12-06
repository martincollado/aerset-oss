# SPDX-License-Identifier: AGPL-3.0-or-later
"""The i18n skeleton: the catalogue is not a second truth, and English is swept.

Issue **#226**, measuring phase. Nothing is translated yet; what exists is one
marketing page served in two locales, and this file is what stops the two
cheapest ways for that to rot.

## 1 · THE ASSERTION IS INVERTED: a migrated surface carries NO copy

It used to read the other way round, and the note that stood here said what
would happen when the page was ported: «the assertion is inverted into *the page
carries no inline copy*, which is the guard the migrated screens need». That day
is this one.

`/extension` and the marketing CHROME — the banner, the navbar and the footer,
34% of the visible text of a translated page (dossier §5.2d) — now read from
`lib/i18n`. So the two copies of the same sentences are gone and there is
nothing left to cross; what has to be checked instead is that nobody writes a
sentence back INTO a migrated file. That failure is the quiet one: the page
still renders, in Spanish, and the other locale silently loses the line.

**The detector is a Spanish MARKER, not a dictionary**: an accented vowel, `ñ`,
`¿`, `¡`, or one of a closed list of function words. It is deliberately
conservative — `Guardar` and `Blog` do not trip it — so it under-reports rather
than accusing a class list. Comments are stripped first with the repository's
shared lexer (#214), because these files explain in Spanish why they are built
the way they are, and a file that describes the rule must not be accused by it.

What this cannot see is a sentence with no accent and no function word. That is
written down rather than pretended away; what covers it is the review of the
diff, and the fact that a page whose copy lives in the catalogue has nowhere
natural to put one.

## 2 · A second language walked straight past `test_no_promises.py` — FIXED

That sweep is the control for issue #223 («el producto ASESORA, jamás AFIRMA»)
and every one of its patterns was a Spanish shape: «puedes volar», «es legal»,
«todo en regla», «sin zonas UAS». **Not one of them can match an English page.**
So the moment `apps/web/src/pages/en/` existed, there was a served surface where
a permission sentence shipped with no error anywhere — failing the worst way, by
passing green.

The stopgap that used to live here — a second copy of the English shapes — is
**gone as of the foundations wave**: two lists of forbidden shapes are two lists
that drift, which is the failure this repository writes down everywhere else.
The catalogue is now `FORBIDDEN_BY_LOCALE` in `test_no_promises.py`, one entry
per language, and that sweep runs all of them over the whole served tree
(`apps/web/src` includes `pages/en/` and `lib/i18n/en.ts`), so the English page
is checked by the same control as the Spanish one.

What is left here is the half that file cannot see: **a locale folder with no
catalogue at all**. `test_every_locale_folder_has_its_forbidden_shapes` is what
makes adding a language a decision rather than a `mkdir`, because a ban list is
criterion and not vocabulary — it needs somebody who speaks the language.

## 3 · The two routing invariants the skeleton depends on

`defaultLocale: 'es'` and `prefixDefaultLocale: false` are what keep `/precios`
at `/precios`. They are three words in a config and nothing else in the tree
would notice them changing, so they are pinned. And `fallback` must stay ABSENT:
with it, every untranslated route would serve Spanish under `/en/…`, indexable,
with nothing saying which pages are really translated.

## THE BLIND SPOT, written because it is real

This file only knows about locales that have a folder under `src/pages/`. A
language served some other way — the `domains` strategy the dossier costed, one
hostname per language — has no folder, so nothing here would notice it. That day
the check to write is against the config, not against the tree.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import test_no_promises
from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps" / "web"
CATALOGUE_ES = WEB / "src" / "lib" / "i18n" / "es.ts"
CATALOGUE_EN = WEB / "src" / "lib" / "i18n" / "en.ts"
LOCALE_PAGES = WEB / "src" / "pages"
ASTRO_CONFIG = WEB / "astro.config.ts"

#: The surfaces whose copy already lives in the catalogue. A file enters this
#: list on the commit that ports it, and **never leaves it**: leaving would mean
#: somebody put the sentences back.
MIGRATED = (
    "apps/web/src/pages/extension/index.astro",
    "apps/web/src/pages/en/extension/index.astro",
    "apps/web/src/components/marketing/ExtensionPage.astro",
    "apps/web/src/components/layout/banner.tsx",
    "apps/web/src/components/layout/navbar.tsx",
    "apps/web/src/components/layout/footer.tsx",
    "apps/web/src/layouts/Marketing.astro",
    # The cookie banner, which reads its words from `chrome.consent`. Its English
    # wording is the owner's to sign, so it entered in its own PR.
    "apps/web/src/components/ConsentBanner.astro",
    # The pages phase, first batch: `/precios` and everything it paints.
    "apps/web/src/pages/precios.astro",
    "apps/web/src/pages/en/precios.astro",
    "apps/web/src/components/marketing/PricingPage.astro",
    "apps/web/src/components/sections/pricing/ledger.tsx",
    "apps/web/src/components/sections/pricing/calculadora.tsx",
    # The pages phase, second batch: `/` and `/producto`, and the three mock-ups
    # they share. The mock-ups are in this list because of the owner's decision
    # of 2026-08-20: they are marketing FICTION, not captures of the studio, so
    # their copy is copy and belongs in the catalogue like any other.
    #
    # Two files that a reader will look for here and will NOT find, each with its
    # reason:
    #
    #   - `lib/quotations.ts` holds the normative passage `/producto` quotes and
    #     the publication names the home page attributes its catalogue to. It is
    #     deliberately NOT catalogue copy — the frontier refuses both — so the
    #     Spanish inside it is correct and must not be accused.
    #   - `sections/home/MapaComunidad.tsx` reads its six strings from a property
    #     now, but the file still carries Spanish PROSE in the comments that
    #     explain its dark-style derivation, and the detector strips comments, so
    #     it would pass — it is listed because it genuinely holds no copy.
    "apps/web/src/pages/index.astro",
    "apps/web/src/pages/en/index.astro",
    "apps/web/src/pages/producto/index.astro",
    "apps/web/src/pages/en/producto/index.astro",
    "apps/web/src/components/marketing/HomePage.astro",
    "apps/web/src/components/marketing/ProductPage.astro",
    "apps/web/src/components/mockups/dashboard.tsx",
    "apps/web/src/components/mockups/log-stream.tsx",
    "apps/web/src/components/mockups/watch-alert.tsx",
    "apps/web/src/components/sections/home/hero.tsx",
    "apps/web/src/components/sections/home/Caminos.astro",
    "apps/web/src/components/sections/home/Capacidades.tsx",
    "apps/web/src/components/sections/home/Avisos.tsx",
    "apps/web/src/components/sections/home/Boletin.tsx",
    "apps/web/src/components/sections/home/Comparativa.tsx",
    "apps/web/src/components/sections/home/Nucleo.astro",
    "apps/web/src/components/sections/home/Comunidad.astro",
    "apps/web/src/components/sections/home/MapaComunidad.tsx",
    "apps/web/src/components/sections/home/CtaFinal.astro",
    # The mobile app's section (wave 69m). It is born reading the catalogue —
    # there was never an inline Spanish version of it — and it is listed for the
    # reason every other file here is: it is painted by `/` and by `/producto`,
    # so a sentence written into it would exist in one language on two pages.
    "apps/web/src/components/sections/home/MobileApp.astro",
    "apps/web/src/components/sections/producto/Superficies.tsx",
    "apps/web/src/components/sections/producto/Asistente.tsx",
    "apps/web/src/components/sections/producto/ParaQuien.astro",
    # The pages phase, third batch: the two ACCESS pages and the shell they
    # share. `Access.astro` is in this list and `Base.astro` is not, and the
    # difference is the whole of the batch: the access shell is painted around a
    # PUBLIC address that can carry a language, while `Base` also serves
    # `/p/<slug>` and the studio, whose language is the tenant's and the
    # person's.
    #
    # Two files a reader will look for here and will NOT find:
    #
    #   - `lib/providers.ts`, which holds «Google», «Apple» and «Facebook».
    #     Proper nouns, and the single list Better Auth registers from — not
    #     copy, and deliberately not in the catalogue.
    #   - **`pages/invitacion/index.astro` and `pages/invitacion/[id].astro` are
    #     BOTH in the list below now** (the second one moved in on the 49c review).
    #     Their language is the ACCOUNT's, read from the session
    #     (`accountLocale(id)` ?? `DEFAULT_LOCALE`), and NEITHER ever carries a
    #     prefix — the address is in `PLATFORM_ONLY`, matched by raw path, which is
    #     what `test_i18n_routing_boundaries.py` exists to make true.
    #
    #     `[id].astro` was the one held back, on the sound half of an argument: a
    #     person may open it with NO session, and then there is no row of migration
    #     0096 to read. But that only governs the signed-out first case, which
    #     stays Spanish; states 2 and 3 (a session is present) DO have a row and are
    #     served in the account's language, exactly as `index.astro` already was.
    #     So the migration localizes the session states and falls to Spanish for
    #     the signed-out one — the same fail-to-default as its sibling.
    #
    #     What the owner ruled on 2026-08-21 is the invitation MAIL, which now
    #     goes out in the language of whoever invites.
    #
    # `pages/acceso-limitado.astro` USED to be in that second bullet and is now
    # in the list below: it is the one page whose language is chosen rather than
    # routed — from the session when there is one, and from `Accept-Language`
    # when there is not, to CHOOSE what is shown and never to redirect (rule A6).
    "apps/web/src/pages/login.astro",
    "apps/web/src/pages/en/login.astro",
    "apps/web/src/pages/signup.astro",
    "apps/web/src/pages/en/signup.astro",
    "apps/web/src/layouts/Access.astro",
    "apps/web/src/components/SignInProviders.astro",
    "apps/web/src/components/access/LoginPanel.astro",
    "apps/web/src/components/access/SignupPanel.astro",
    "apps/web/src/pages/acceso-limitado.astro",
    "apps/web/src/pages/invitacion/index.astro",
    "apps/web/src/pages/invitacion/[id].astro",
    # THE STUDIO, phase 1: the chrome all 38 screens paint, and the two screens
    # that belong to the person rather than to the work. There is no second
    # route under a locale prefix for any of them and there must not be — the
    # studio's language is the account's, and `/en/studio` is what
    # `test_i18n_routing_boundaries.py` exists to make impossible.
    #
    # Files a reader will look for here and will NOT find, each with its reason:
    #
    #   - `lib/capacidades.ts`, `lib/invitaciones.ts`, `lib/membership.ts` and
    #     `lib/planes.ts`. They hold copy on purpose — a capability's name, a
    #     role's, a counter's label, the four forms a limits cell takes — and it
    #     is beside the table that decides what is closed, because it is read by
    #     CODE and both the pricing page and the studio print it. Splitting it
    #     into the catalogue is the #65 failure with a passport.
    #   - `lib/preguntas.ts`. The one-click question of #177 is a research
    #     INSTRUMENT, crossed against migration 0084 in both directions by
    #     `test_one_click_questions.py`; translating it changes what is being
    #     measured. Its frame moved INTO that file for the same reason.
    #   - `pages/studio/**` other than these two. Phase 2.
    "apps/web/src/layouts/Studio.astro",
    "apps/web/src/components/layout/AccountMenu.tsx",
    "apps/web/src/components/layout/SelectorDeEstudio.tsx",
    # The studio's sidebar (#301), which took over the header's rows: its words
    # arrive as a slice (`StudioSidebarMessages`), never written in the file.
    "apps/web/src/components/layout/StudioSidebar.tsx",
    "apps/web/src/components/layout/BorrarCuenta.tsx",
    "apps/web/src/pages/studio/cuenta.astro",
    "apps/web/src/pages/studio/ajustes/index.astro",
    # THE TWO PUBLIC FORMS and the shell they share with their second rounds.
    # `Public.astro` is in this list and `Base.astro` is not, for exactly the
    # line the access batch drew: a shell painted around a PUBLIC address may
    # carry the language inside that address, and `Base` may not, because it
    # also serves `/p/<slug>` and the studio.
    #
    # Files a reader will look for here and will NOT find, each with its reason:
    #
    #   - `components/WaitlistSurveyForm.astro`. It holds the Van Westendorp
    #     study of #176, whose questions, options and product description are
    #     crossed word for word against `aerset_domain/waitlist_survey.py` and
    #     the CHECK of migration 0073 by `test_van_westendorp_survey.py`. That
    #     is a research INSTRUMENT and not interface copy — the same thing the
    #     one-click question of #177 is — so it stays where it is, in Spanish,
    #     in every language.
    #
    #     **Its PAGE is a different question and the owner answered it on
    #     2026-08-21**: `/lista-de-espera/confirmar` is served in English with
    #     the instrument left Spanish and LABELLED, so the page and its component
    #     ARE in the list below and the form is not. That split is the decision:
    #     what a translator may touch is the chrome, never the questions.
    #   - The two consent sentences. They are not in the web catalogue at all:
    #     they are served by the API, because the row FREEZES what was painted.
    #     See `lib/public-policy.ts`.
    "apps/web/src/layouts/Public.astro",
    "apps/web/src/pages/lista-de-espera/index.astro",
    "apps/web/src/pages/en/lista-de-espera/index.astro",
    "apps/web/src/pages/lista-de-espera/baja.astro",
    "apps/web/src/pages/en/lista-de-espera/baja.astro",
    "apps/web/src/pages/contacto/index.astro",
    "apps/web/src/pages/en/contacto/index.astro",
    "apps/web/src/pages/contacto/validar.astro",
    "apps/web/src/pages/en/contacto/validar.astro",
    "apps/web/src/components/public/WaitlistPage.astro",
    "apps/web/src/components/public/UnsubscribePage.astro",
    "apps/web/src/components/public/ContactPage.astro",
    "apps/web/src/components/public/ContactValidatePage.astro",
    "apps/web/src/pages/lista-de-espera/confirmar.astro",
    "apps/web/src/pages/en/lista-de-espera/confirmar.astro",
    "apps/web/src/components/public/WaitlistConfirmPage.astro",
    # THE STUDIO, phase 2: the screens where the WORK is, plus the component
    # that was the dependency of the whole batch. `PlanNotice.astro` composes
    # nothing any more — `capacidades.ts::planNotice` hands it the label, the
    # sentence and the link's wording already built — so a sentence written back
    # into it would be a SECOND author of «no incluido en tu plan X», which is
    # what the navigation badge and the notice drifting apart looks like.
    #
    # Files a reader will look for here and will NOT find, each with its reason:
    #
    #   - `lib/forms.ts`. It holds the eleven vocabularies that mirror
    #     `enums.py`, and four tests read it with a regex anchored on
    #     `export const X = [ ['VALUE', 'Label'] … ]`. Its translations sit
    #     BESIDE those lists, behind `labelIn`/`optionsIn`, for the same reason
    #     `RECUENTOS` and `CUPOS_MENSUALES` were not nested per locale: a guard
    #     that starts reading `en` as a vocabulary value stops seeing.
    #   - `components/WeatherIcon.astro`. Its sky labels left and are a prop
    #     now, and `FACTOR_GLYPH` carries no copy at all: since 2026-08-24 it is
    #     keyed by the engine's factor KEYS (`WIND`, `GUSTS`, `COLD`), which are
    #     identifiers and not words. The six words live in
    #     `WeatherMessages.factors` and the two shoot screens print them from
    #     there; `test_weather_factor_glyphs.py` crosses the three vocabularies.
    #     Until that re-key the same string was the key AND the caption, which is
    #     what kept this file out of the list on the old, weaker argument that it
    #     held «DATA, not ours to translate».
    #
    # `components/Flash.astro` IS in the list, and it is the one file here that
    # is not a screen of this batch: eleven of the twenty screens that mount it
    # are, and a `?ok=` redirect landing in Spanish on an English screen is the
    # same half-translation `PlanNotice` was. Its `locale` defaults to Spanish
    # so the other nine print exactly what they printed before, and the `?ok=`
    # VALUES stay in the component, because they are part of a URL.
    "apps/web/src/components/PlanNotice.astro",
    "apps/web/src/components/Flash.astro",
    "apps/web/src/pages/studio/storyboards.astro",
    "apps/web/src/pages/studio/proyectos/[id]/storyboard.astro",
    "apps/web/src/components/storyboard/Board.tsx",
    "apps/web/src/pages/studio/documentos/index.astro",
    "apps/web/src/pages/studio/normativa/index.astro",
    "apps/web/src/pages/studio/rodajes/[id].astro",
    "apps/web/src/pages/studio/rodajes/[id]/meteo.astro",
    "apps/web/src/pages/studio/rodajes/[id]/operaciones.astro",
    "apps/web/src/pages/studio/spots/[slug].astro",
    "apps/web/src/pages/studio/equipo/reparaciones.astro",
    "apps/web/src/components/ShootWeatherPanel.astro",
    "apps/web/src/components/ForecastHoursTable.astro",
    "apps/web/src/components/agent/AgentPanel.tsx",
    # Issue #520: the studio's own refusals — the team cap, the two removal brakes,
    # Better Auth's codes, a studio's address and an account's name — read the
    # catalogue with the `locale` of whoever will read them. Chapter 048 kept them
    # Spanish; the owner lifted that on 2026-10-31.
    "apps/web/src/lib/refusals.ts",
    "apps/web/src/lib/membership.ts",
    "apps/web/src/lib/miembros.ts",
    "apps/web/src/lib/slug.ts",
    "apps/web/src/lib/reserved-slugs.ts",
    "apps/web/src/lib/account.ts",
    # THE STUDIO, phase 3 · batch A: the fifteen screens where the WORK is kept
    # — the client book, the projects, the shoots and their field checklists,
    # the crew, the locations, the inventory and its maintenance log, the
    # logbook, the portfolio, the catalogue and the MIR filing.
    #
    # Files a reader will look for here and will NOT find, each with its reason:
    #
    #   - `lib/mir.ts`. `MIR_OBLIGATORIOS` and `MIR_RECOMENDADOS` carry the
    #     «lo que falta» list that `/studio/mir` and `/studio` BOTH paint, so it
    #     is a module two lanes of this wave share; and each `etiqueta` is the
    #     ministry form's own field name, which a translation would stop
    #     matching. Same rule as `SPAIN_REGIONS`. Since #520 the `porque` prose
    #     is NOT in the file any more (it is `studioMir.fields[campo].why` in the
    #     catalogue, in both languages) and the English display composes our
    #     label with `etiqueta` beside it; `test_mir_field_labels.py` crosses
    #     the two.
    #   - `lib/api.ts::humanWeight`. It prints a byte size and belongs to the
    #     wire module, not to a screen.
    #   - `lib/forms.ts`, for the reason written in the phase-2 block: the
    #     eleven vocabularies mirror `enums.py` and their translations sit
    #     beside the source lists, behind `labelIn`/`optionsIn`.
    "apps/web/src/pages/studio/vuelos/index.astro",
    # The DJI record (issue #242). Born reading the catalogue rather than ported
    # into it, which is why the page and its island enter this list on the same
    # commit that creates them: a screen whose copy has never been inline has
    # nowhere natural to put a sentence, and this is what keeps it that way.
    "apps/web/src/pages/studio/vuelos/importar/index.astro",
    "apps/web/src/components/flights/FlightLogImporter.tsx",
    "apps/web/src/pages/studio/equipo/index.astro",
    "apps/web/src/pages/studio/equipo/proponer.astro",
    # The printable QR labels (#281), born reading the catalogue.
    "apps/web/src/pages/studio/equipo/etiquetas.astro",
    "apps/web/src/pages/studio/piezas/index.astro",
    "apps/web/src/pages/studio/proyectos/index.astro",
    "apps/web/src/pages/studio/proyectos/[id].astro",
    "apps/web/src/pages/studio/clientes/index.astro",
    "apps/web/src/pages/studio/clientes/[id].astro",
    "apps/web/src/pages/studio/localizaciones/index.astro",
    "apps/web/src/pages/studio/rodajes/index.astro",
    "apps/web/src/pages/studio/rodajes/[id]/checklists.astro",
    "apps/web/src/pages/studio/mir/index.astro",
    "apps/web/src/pages/studio/tripulacion/index.astro",
    "apps/web/src/pages/studio/tripulacion/[id].astro",
    "apps/web/src/pages/studio/catalogo/index.astro",
    # THE STUDIO, phase 3 · batch B: the COMMUNITY, the panel and what you tell
    # us — the dashboard, the five `spots/**` screens, «dónde volar», the
    # sponsored training section, the two support screens and the notice inbox.
    #
    # TWELVE screens and eleven entries: `pages/studio/perfil.astro` and
    # `pages/studio/extension/index.astro` are an `Astro.redirect` and a header
    # comment, with not one sentence between them, and a file with nothing to
    # assert is how a list stops meaning anything.
    #
    # The six ISLANDS are here too. They take their words as a PROPERTY, nested
    # under the block of the page that mounts them, because an island that
    # imports `lib/i18n/messages` drags `es.ts` AND `en.ts` into the browser
    # bundle — the marketing pages' copy included, since the properties of an
    # object are not tree-shaken.
    #
    # Files a reader will look for here and will NOT find, each with its reason:
    #
    #   - `components/spots/difficulty.ts`. It holds the six verdict tones in
    #     BOTH languages on purpose. `test_proven_verdict.py` allows exactly ONE
    #     web file to use three or more of the six verdict values as object
    #     keys, and a catalogue block shaped `libre:`, `sencillo:`… would put
    #     that shape into `es.ts` and into `en.ts` at once — three tone tables
    #     where the guard exists to protect one, and the guard accusing the very
    #     move. Same decision as `capacidades.ts`.
    #   - `lib/niveles.ts`. The community's level ladder, a mirror of
    #     `aerset_domain.spots::LEVELS`. The API serves `level_name` out of
    #     that same tuple, so a translated rung would give one person two names
    #     for one level: the #65 failure, which is why it is data and not copy.
    #     It left `pages/studio/spots/index.astro` on the commit that ported it.
    #   - `lib/mir.ts`, for the reason batch A already wrote: the `etiqueta` of
    #     each field is the ministry form's own name (and see there for what #520
    #     moved out of it).
    #   - `lib/maplibre-comun.ts`. `MAPLIBRE_LOCALE_ES` — the zoom and
    #     attribution controls — is one of the twenty-two names
    #     `test_maplibre_twins.py` holds identical against the back office's
    #     copy, so making it per language is a change to both files and to that
    #     register. It is phase 4 and is deliberately not started here.
    "apps/web/src/components/LocationMap.astro",
    "apps/web/src/pages/studio/index.astro",
    "apps/web/src/pages/studio/spots/index.astro",
    "apps/web/src/pages/studio/spots/mapa.astro",
    "apps/web/src/pages/studio/spots/nuevo.astro",
    "apps/web/src/pages/studio/spots/[slug]/editar.astro",
    "apps/web/src/pages/studio/volar.astro",
    "apps/web/src/pages/studio/formacion.astro",
    "apps/web/src/pages/studio/soporte/index.astro",
    "apps/web/src/pages/studio/soporte/[id].astro",
    "apps/web/src/pages/studio/notificaciones/index.astro",
    # THE JOB BOARD (#231, F2). Five screens BORN bilingual rather than ported
    # afterwards, which is what the catalogue existing before the feature is for.
    #
    # They are also the first screens of the studio behind a runtime flag: with
    # `JOB_BOARD_UI` off `/studio/bolsa/**` answers 404 and they do not exist in
    # that environment at all. That changes nothing here — the flag hides the
    # screen, not the language it would be served in — and it is said because a
    # reader who cannot reach them locally would otherwise assume they are stale.
    "apps/web/src/pages/studio/bolsa/index.astro",
    "apps/web/src/pages/studio/bolsa/[id].astro",
    "apps/web/src/pages/studio/bolsa/candidaturas.astro",
    "apps/web/src/pages/studio/bolsa/anuncios/index.astro",
    "apps/web/src/pages/studio/bolsa/anuncios/[id].astro",
    "apps/web/src/components/spots/SpotsMap.tsx",
    "apps/web/src/components/spots/SpotPanel.tsx",
    "apps/web/src/components/spots/SpotPicker.tsx",
    "apps/web/src/components/spots/VolarMap.tsx",
    "apps/web/src/components/spots/CamposVolar.tsx",
    "apps/web/src/components/spots/BuscadorLugar.tsx",
    # THE STUDIO'S API HANDLERS: the same-origin proxies under `/studio` that
    # answer JSON or a stream, so the session token never leaves the server.
    # They are NOT pages — a handler paints no HTML, which is why the screens
    # phase never reached the few Spanish strings they OWN — and they read the
    # locale the same way every screen does, from `context.locals.session.locale`
    # (`studioApiFor`). Their copy lives in `StudioApiMessages`, so a sentence
    # written back here would ship in ONE language, exactly the quiet failure
    # this list guards against.
    #
    # A file a reader will look for here and its reason:
    #   - `pages/studio/api/organizacion.ts` IS in the list, and it is the one
    #     that reads NOTHING from the catalogue: its only string was a Spanish
    #     `console.error`, now English, because a developer log has no locale
    #     (code and comments in English). It is watched all the same, so no
    #     Spanish copy sneaks back into it either.
    "apps/web/src/pages/studio/api/agent/chat.ts",
    "apps/web/src/pages/studio/api/agent/feedback.ts",
    "apps/web/src/pages/studio/api/agent/messages.ts",
    "apps/web/src/pages/studio/api/agent/sessions.ts",
    "apps/web/src/pages/studio/api/agent/stream.ts",
    "apps/web/src/pages/studio/api/spots/classify.ts",
    "apps/web/src/pages/studio/api/mir/payload.ts",
    "apps/web/src/pages/studio/api/mir/shoots.ts",
    "apps/web/src/pages/studio/api/organizacion.ts",
    "apps/web/src/pages/studio/documentos/[id].ts",
    "apps/web/src/pages/studio/spots/track/[id].ts",
    "apps/web/src/pages/studio/rodajes/[id]/briefing.ts",
    "apps/web/src/pages/studio/rodajes/[id]/dossier.ts",
    # Issue #520. The partner area (`/colaboracion`) and the three place-search
    # proxies whose refusals an island paints. Both had Spanish literals in the
    # code; they read `partnerArea` / `placeSearch` now, in the language the
    # session or the island asks for.
    "apps/web/src/pages/colaboracion/index.astro",
    "apps/web/src/pages/api/geocode.ts",
    "apps/web/src/pages/api/lugares.ts",
    "apps/web/src/pages/api/zonas.ts",
)

#: The source language. It has no folder — that IS the routing decision — so
#: nothing in the tree would remind anybody that it needs sweeping too.
DEFAULT_LOCALE_CODE = "es"


# ---------------------------------------------------------------------------
# Reading the catalogue
# ---------------------------------------------------------------------------

#: A single- or double-quoted TypeScript literal that spans one line. The
#: catalogue is formatted by biome, so every string is on one line.
_LITERAL = re.compile(r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""")


def _strings(path: Path) -> list[str]:
    """Every string literal of a catalogue file, comments stripped first."""
    source = strip_comments(path.read_text(encoding="utf-8"), lines="line_openers")
    # Drop the import lines: their paths are literals too and mean nothing here.
    source = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("import ")
    )
    out = []
    for match in _LITERAL.finditer(source):
        value = (match.group(1) or match.group(2) or "").replace("\\'", "'").replace('\\"', '"')
        if value.strip():
            out.append(value)
    return out


def _squash(text: str) -> str:
    """Whitespace normalised, and nothing else. See the header."""
    return re.sub(r"\s+", " ", text).strip()


#: A word that only Spanish writes. The list is closed and short on purpose:
#: this has to under-report rather than accuse a Tailwind class or a path.
_SPANISH_WORD = re.compile(
    r"(?<![\w-])(?:de|del|la|el|los|las|que|con|para|sin|una|por|desde|hasta|"
    r"cuando|donde|tu|tus|se|su|sus|nos|hay|más|pero|como|este|esta|estos|estas)"
    r"(?![\w-])",
    re.I,
)
_SPANISH_MARK = re.compile(r"[áéíóúÁÉÍÓÚñÑ¿¡]")


def _spanish_copy(path: Path) -> list[str]:
    """Fragments of a migrated file that look like a sentence somebody wrote.

    Comments go first — these files explain their own rules in Spanish, and a
    file that describes the rule must not be accused by it. What is left is
    scanned for a Spanish MARK or a function word, because a lone `Blog` or
    `LOWLEVEL` is not copy and must not be treated as such.

    **A `.astro` file is stripped in two halves, and that is not fussiness.**
    In its frontmatter a `//` opens a comment; in its markup a `//` is CONTENT —
    it is the `// NN` numeral of `DESIGN.md`, which `test_screen_numeral.py`
    counts. One rule for the whole file gets one of the two wrong: either the
    numerals are eaten, or every Spanish line comment in a component is read as
    copy.
    """
    raw = path.read_text(encoding="utf-8")
    if path.suffix == ".astro" and raw.startswith("---"):
        head, _, body = raw[3:].partition("\n---")
        source = strip_comments(head, lines="all") + strip_comments(body, lines="none")
    else:
        source = strip_comments(raw, lines="all" if path.suffix != ".astro" else "none")
    # Import paths and CSS class lists are neither copy nor sentences, and they
    # are the only two things in these files that can hold a Spanish word by
    # accident (`class="..."` never does, but `from '@/lib/...'` could).
    source = re.sub(r"""(?:from|import)\s*\(?\s*['"][^'"]+['"]""", " ", source)
    source = re.sub(r"""class(?:Name)?=\{?["'`][^"'`]*["'`]""", " ", source)
    hits = []
    for fragment in re.split(r"[<>{}();,\n]", source):
        text = fragment.strip()
        if len(text) < 4:
            continue
        if _SPANISH_MARK.search(text) or len(_SPANISH_WORD.findall(text)) >= 2:
            hits.append(text[:90])
    return hits


@pytest.mark.parametrize("relative", MIGRATED)
def test_a_migrated_surface_carries_no_inline_copy(relative: str):
    """The inverted assertion (see §1 of the header).

    A sentence written back into one of these files still renders — in Spanish —
    and the other locale loses that line with no error anywhere. That is the
    failure this whole architecture exists to make loud, so it is checked on the
    files that have already paid the migration.
    """
    path = ROOT / relative
    assert path.exists(), f"{relative} moved: point this list at where it went"
    found = _spanish_copy(path)
    assert not found, (
        f"{relative} carries copy again. It reads from `lib/i18n` now, so a "
        f"sentence written here exists in ONE language and disappears in every "
        f"other one — silently. Put it in the catalogue:\n  - " + "\n  - ".join(found)
    )


def test_the_copy_detector_bites():
    """A sweep whose query finds nothing is green for ever (#196)."""
    assert _spanish_copy(CATALOGUE_ES), (
        "the detector no longer sees the Spanish catalogue itself, which is "
        "nothing but copy: it would pass over a migrated file by vacuity"
    )


def test_the_catalogues_carry_the_same_keys():
    """A missing translation is a BUILD error, and this says so out loud.

    The real enforcement is TypeScript: `CATALOGUE` is a `Record<Locale, Messages>`,
    so `astro check` refuses a locale short of a key. This is the cheap second
    reading — it catches the day somebody widens `Messages` with an optional
    field to make a language compile."""
    keys = re.compile(r"^\s{2,}([a-zA-Z][a-zA-Z0-9]*):", re.M)
    es_keys = set(keys.findall(CATALOGUE_ES.read_text(encoding="utf-8")))
    en_keys = set(keys.findall(CATALOGUE_EN.read_text(encoding="utf-8")))
    assert es_keys == en_keys, (
        f"only in es.ts: {sorted(es_keys - en_keys)} · only in en.ts: {sorted(en_keys - es_keys)}"
    )


# ---------------------------------------------------------------------------
# The English half of issue #223 — delegated, not duplicated
# ---------------------------------------------------------------------------


def test_the_english_catalogue_is_actually_swept_by_the_223_control():
    """The English page is checked by the SAME file as the Spanish one.

    This is the assertion that replaced a second copy of the pattern list. Two
    lists drift; what this checks instead is that the surface is inside the sweep
    at all — `test_no_promises.WEB_TREES` has to contain the tree that holds
    `pages/en/` and `lib/i18n/en.ts`, or the English catalogue would be swept by
    nothing while a file called `test_i18n_skeleton` sat here looking reassuring.
    """
    english = [CATALOGUE_EN, *(LOCALE_PAGES / "en").rglob("*.astro")]
    swept = [Path(ROOT / tree) for tree in test_no_promises.WEB_TREES]
    for path in english:
        assert any(path.is_relative_to(tree) for tree in swept), (
            f"{path.relative_to(ROOT)} is outside `test_no_promises.WEB_TREES`: "
            "the English copy is served and nothing looks at it"
        )


def test_every_locale_folder_has_its_forbidden_shapes():
    """Adding a language is a decision, not a `mkdir`.

    A pattern list written for one language sees exactly nothing in another, so a
    locale with no entry in `FORBIDDEN_BY_LOCALE` is a served surface where the
    #223 control passes green over «you can fly» in that language. It fails the
    worst way: silently.
    """
    folders = {
        p.name
        for p in LOCALE_PAGES.iterdir()
        if p.is_dir() and re.fullmatch(r"[a-z]{2}(-[a-z]{2})?", p.name)
    }
    unswept = sorted(folders - set(test_no_promises.FORBIDDEN_BY_LOCALE))
    assert not unswept, (
        f"there are locale folders with no forbidden-shape catalogue: {unswept}. "
        "Write their list in `test_no_promises.FORBIDDEN_BY_LOCALE`, with the "
        "destination form and the probe of each shape — and write it with "
        "somebody who speaks the language, because a ban list is criterion and "
        "not vocabulary"
    )


def test_the_default_locale_is_swept_too():
    """The one that has no folder, and therefore no reminder."""
    assert DEFAULT_LOCALE_CODE in test_no_promises.FORBIDDEN_BY_LOCALE, (
        f"«{DEFAULT_LOCALE_CODE}» is the source language and has no catalogue"
    )


# ---------------------------------------------------------------------------
# The routing invariants
# ---------------------------------------------------------------------------


def test_spanish_has_no_prefix_and_is_the_default():
    """This is what keeps `/precios` at `/precios`. Measured: the route list of
    the build is the same 100 routes plus `/en/extension`."""
    config = strip_comments(ASTRO_CONFIG.read_text(encoding="utf-8"), lines="line_openers")
    assert "defaultLocale: 'es'" in config, "the source language stopped being the default"
    assert "prefixDefaultLocale: false" in config, (
        "with `prefixDefaultLocale: true` EVERY Spanish URL moves to "
        "`/es/…` and every published link of the product breaks"
    )


def test_there_is_no_fallback_locale():
    """With `fallback`, an untranslated route serves Spanish under `/en/…`.

    That publishes indexable English URLs holding Spanish copy, with no error
    and with nothing left to count what is actually translated. A 404 is the
    honest answer and the only reliable counter of what is missing."""
    config = strip_comments(ASTRO_CONFIG.read_text(encoding="utf-8"), lines="line_openers")
    i18n_block = config.split("i18n:", 1)[-1].split("vite:", 1)[0]
    assert "fallback" not in i18n_block, (
        "a `fallback` has appeared in the i18n block: read why in this test's "
        "header before leaving it there"
    )


def test_the_layout_no_longer_hardcodes_the_language():
    """`<html lang>` was `es` on every layout, which is correct with one
    language and a lie with two: a screen reader picks its voice from there."""
    layout = (WEB / "src" / "layouts" / "Marketing.astro").read_text(encoding="utf-8")
    assert "<html lang={lang}" in layout, (
        "Marketing.astro has hard-coded the language again: an English page "
        "would announce itself as Spanish to the screen reader and to the search engine"
    )


def test_english_left_the_drafts_by_the_owners_decision():
    """English was a courtesy translation served with a «draft» mark until
    2026-09-22, when the owner promoted it for production («no podemos tener
    english draft… ya tiene que estar todo perfecto en cuanto a idiomas») after
    a full review of `en.ts` against `es.ts`.

    What this pins is that the decision is WRITTEN where the list lives: an
    emptied `DRAFT_LOCALES` with no name and no date next to it reads the same as
    an accident, and the next language has to know it starts in that list."""
    index = (WEB / "src" / "lib" / "i18n" / "index.ts").read_text(encoding="utf-8")
    assert re.search(r"DRAFT_LOCALES[^=]*=\s*\[\s*\]", index), (
        "DRAFT_LOCALES is no longer empty: a language went back to draft — say who "
        "decided it and when, and update this test"
    )
    assert "2026-09-22" in index and "owner" in index, (
        "the owner's decision that took English out of DRAFT_LOCALES is no longer "
        "written next to the list"
    )
    en = CATALOGUE_EN.read_text(encoding="utf-8")
    assert "draftNotice: ''" in en, (
        "en.ts carries a draft notice again: if English went back to draft, put it "
        "back in DRAFT_LOCALES too — a notice with no list behind it is never shown"
    )


def test_no_word_was_glued_by_the_forever_sweep():
    """The English review of 2026-09-22 unified «for ever» into «forever» with a
    plain substring replace, and all nine hits were «for every…» — so production
    served «foreverybody», «foreveryone» and «foreverything» for a day. A glued
    word passes every other guard: it is valid TypeScript, it is inside a string
    and no pattern of `test_no_promises` reads it."""
    en = CATALOGUE_EN.read_text(encoding="utf-8")
    glued = sorted(set(re.findall(r"\bforever[a-z]+", en)))
    assert not glued, f"en.ts glues «for» onto the next word: {glued}"
