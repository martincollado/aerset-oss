# SPDX-License-Identifier: AGPL-3.0-or-later
"""The house operational checklists, and what backs every line of them.

Three moments, and they are the OPERATIONAL layer — never the paperwork one.
`permit_rules` + `evaluate_shoot` answer "what does the administration require of
this flight, and by when"; this module answers "what do I check the day before, on
the spot, and when I get back". Keeping them apart is what makes both usable, and
the database keeps them apart with `checklist_items.origin` rather than with a
convention (migration 0011).

## Where they hang, and why it is the SHOOT

Measured against the schema instead of assumed. `checklist_items` carries
`shoot_id` and there is nothing else it could carry today: `flights` — the logbook
— has no checklist relation at all and is written AFTER the fact, so a postflight
list hanging off a flight row could only be ticked once the flight it is closing
had already been written down, which is backwards. And the day-before list is by
definition earlier than any flight row exists.

The shoot is also where the DATE lives (`shoots.scheduled_date`), which is what
turns "the day before" into a moment rather than a label, and it is the screen a
pilot already has open. So the three moments hang off the shoot, exactly like the
paperwork checklist, and the postflight one POINTS AT the logbook instead of
writing it: see `SUGGESTS_THE_LOGBOOK` below.

## What backs each line, as an explicit class

Every item declares its `ChecklistBacking`, and the two values are not degrees of
the same thing:

- `OPERATIONAL` — our operating criterion, or the tenant's. It is good practice
  and it is presented as such. «8 satélites como mínimo» is exactly this: a number
  somebody chose because it works, not one any norm publishes.
- `SOURCED` — anchored on a published text, and then it carries `source_url` and
  `reviewed_at`, the discipline of `permit_rules`. A claim with no vintage is a
  claim.

**The three checklists the owner handed over enter entirely as `OPERATIONAL`**,
and that is the honest reading of what they are: one operator's field practice,
worth shipping as a starting point and worth nobody presenting as regulation.
`SOURCED` exists because the day a line does come from a published text it must
not look identical to the ones that do not — the lesson of `lead_time_verified`
(migration 0064), where a rule citing a source and a rule nobody had ever checked
looked the same on screen.

A tenant's own items are **always** `OPERATIONAL`, derived server-side and never
accepted from a request body: `reviewed_at` asserts something about OUR review
work, so letting a tenant declare its own line sourced is the `specs_source` bug
one floor down.

## What was generalised from the owner's copy, and why

Two lines named one manufacturer's ecosystem, so they were widened to name the
thing instead of the brand:

- «revisar que el RC esté en modo de vuelo N» → «el modo de vuelo normal del
  fabricante». `N` is DJI's label for it; a pilot on another airframe reads the
  original as an instruction they cannot follow, and the check itself is the same.
- «extraer LOG y analizarlo con Airdata» → «extraer el LOG del vuelo y
  analizarlo». Airdata is one service among several, we have no relationship with
  it, and naming a paid third party inside a checklist we ship reads as a
  recommendation we never made.

Nothing else was touched. The figures stay as the owner wrote them —8 satellites,
14 as the target— because they are declared operating criteria, and rewriting
somebody's criterion to look more official is the failure this module exists
against.

## Three classes of text on one screen, and they are NOT treated the same

A checklist a pilot reads mixes three kinds of line, and issue **#248** is the
decision about which of them speak the account's language:

1. **The house points** — `origin = OPERATIONAL`, keys `preshoot.` / `preflight.`
   / `postflight.`, backing `OPERATIONAL`. OUR operating criterion, stored as
   data. **They are TRANSLATED**, curated by us, and the English lives beside the
   Spanish rather than replacing it: `HouseItem.label` and `HouseItem.label_en`,
   and in the database `items[*].label_i18n` (migration **0119**).
2. **The engine-derived points** — `origin = ENGINE`, whose text is
   `permit_rules.checklist_label`. **They are NEVER translated**, and that is the
   normative frontier of issue #226, not an omission: German regulation is
   ANOTHER regulation, not a translation of this one, and a catalogue served in
   English is the fastest way for somebody to fly in Bavaria on AESA's deadlines.
   `packages/shared-domain/tests/test_i18n_frontier.py` holds that line, and this
   module never touches an ENGINE row.
3. **The tenant's own points** — `own.*`, and lines typed straight into a shoot
   (`item_key IS NULL`). **Shown exactly as typed**, in whatever language their
   author wrote them. Translating somebody's own checklist would be editing it.

## How a house label is RESOLVED, and why by KEY

The stable `key` of 0094 is what makes this cheap. Two readers and two rules,
and each rule is decided by what the reader actually has in its hand:

- **A template row** (`/studio/normativa`) carries its own `label_i18n`, so
  `label_from_item` reads the row it is already serving. A tenant's own item has
  no `label_i18n` and falls through to its stored text, which is the third class
  above with no special case written for it.
- **An instantiated `checklist_items` row** has no template to join to — the copy
  is detached ON PURPOSE, so that editing a template cannot rewrite a list
  somebody already ran. So it resolves BY KEY against `HOUSE_LABELS` here, which
  has two consequences worth stating: a shoot instantiated months ago reads in
  English without being rewritten, and a house point we RE-WORD reads current.
  The Spanish stored on the row is the fallback, so a key we no longer publish
  keeps saying what the pilot ticked.

`test_house_checklists.py` crosses this module against migration 0119 in both
directions, which is what stops the two rules disagreeing about a word.

**No column is added to `checklist_items`, and that is the decision.** A frozen
translation on the row would say the opposite of the rule above — the row would
keep the wording of the day it was copied — and the label the row already carries
is the fallback, so the copy loses nothing.

## Voice

A ticked checklist does not say "ready to fly" and it does not say anybody
complies with anything. It says the ticked lines are ticked, by the person who
ticked them. `ChecklistSummary.sentence_in` is the one place that is written,
in every language it exists in, so no screen can invent a better-sounding
version of it (issue #223).
"""

from collections.abc import Mapping
from dataclasses import dataclass

from aerset_domain.enums import ChecklistBacking
from aerset_domain.language import DEFAULT_LOCALE, Locale

#: Keys are namespaced by moment, and `checklist_items.item_key` keeps the
#: namespace after a copy. That is how the shoot screen knows a line came from
#: the house postflight list without storing the template's kind on the row.
PREFIX_BY_MOMENT = {
    "PRESHOOT": "preshoot.",
    "PREFLIGHT": "preflight.",
    "POSTFLIGHT": "postflight.",
}

#: The prefix every TENANT-authored template item gets. It cannot collide with a
#: house key, which is what lets the toggle endpoint refuse anything that is not
#: a house line without keeping a list of what is.
TENANT_KEY_PREFIX = "own."


@dataclass(frozen=True)
class HouseItem:
    """One line of a house template, as it is seeded and as it is served.

    `label` is the owner's Spanish and `label_en` is OUR translation of it, side
    by side rather than nested by language: a nested shape would make `label` a
    mapping and every reader of a house line would have to learn a second
    indirection to print one word. Same choice, and for the same measured reason,
    as `VOCABULARY_BY_LOCALE` beside `VOCABULARIES` in the spots vocabulary.

    **`label_en` has no default.** A line added with no translation is a
    `TypeError` at import — the property `Messages extends Pages` buys on the web
    side, brought here — instead of a house point that silently keeps speaking
    Spanish inside an English studio, which is the bug of issue #248 itself.
    """

    key: str
    section: str
    label: str
    label_en: str
    backing: ChecklistBacking = ChecklistBacking.OPERATIONAL
    source_url: str | None = None
    reviewed_at: str | None = None

    def label_in(self, locale: Locale) -> str:
        """This line in that language. Anything we do not serve is the Spanish,
        which is what `language.resolve` already decided for every other
        surface: a point in the wrong language is readable, half a point in each
        is not."""
        return self.label_en if locale == "en" else self.label


@dataclass(frozen=True)
class HouseTemplate:
    kind: str
    title: str
    description: str
    #: The same two in English (migration 0164 writes them as `title_i18n` /
    #: `description_i18n` on the global row; `test_rule_titles_i18n.py` crosses them).
    title_en: str
    description_en: str
    sort: int
    items: tuple[HouseItem, ...]


def _flatten(
    prefix: str, blocks: list[tuple[str, list[tuple[str, str, str]]]]
) -> tuple[HouseItem, ...]:
    """Flatten (section, [(key suffix, Spanish, English)]) blocks into ordered
    house items."""
    out: list[HouseItem] = []
    for section, lines in blocks:
        for suffix, label, label_en in lines:
            out.append(
                HouseItem(key=f"{prefix}{suffix}", section=section, label=label, label_en=label_en)
            )
    return tuple(out)


# ── 1 · The day before a shoot ───────────────────────────────────────────────
# The owner's list has no blocks and it is given none: inventing headings would
# be editing somebody's checklist so it looks like the other two.
PRESHOOT = _flatten(
    "preshoot.",
    [
        (
            "Preparación de la jornada",
            [
                (
                    "aircraft",
                    "Revisar el dron, encenderlo y configurar los parámetros de vuelo: "
                    "FPS, formato, calidad y sensores",
                    "Check the drone, power it on and set the flight parameters: "
                    "FPS, format, quality and sensors",
                ),
                (
                    "batteries",
                    "Revisar y cargar por completo las baterías y el mando",
                    "Check and fully charge the batteries and the controller",
                ),
                (
                    "cards",
                    "Tarjetas formateadas, insertadas y con repuestos encima",
                    "Cards formatted, inserted, and spares on you",
                ),
                (
                    "accessories",
                    "Comprobar los accesorios: hélices, cables, filtros, landing pad y cargadores",
                    "Check the accessories: propellers, cables, filters, landing pad and chargers",
                ),
                (
                    "device",
                    "Preparar el dispositivo con las apps necesarias, cargado al 100%, "
                    "y llevar uno de emergencia si es posible",
                    "Prepare the device with the apps the day calls for, charged to 100%, "
                    "and take a backup one where possible",
                ),
                (
                    "copies",
                    "Si el rodaje es largo, llevar portátil y almacenamiento externo "
                    "para copiar el material",
                    "If the shoot is a long one, take a laptop and external storage "
                    "to copy the footage",
                ),
                (
                    "paperwork",
                    "Llevar la documentación: permisos, titulación, seguro y manual de operaciones",
                    "Take the paperwork: permits, licence, insurance and operations manual",
                ),
                (
                    "spare",
                    "Tener un dron de reserva con las baterías cargadas",
                    "Have a spare drone with its batteries charged",
                ),
            ],
        )
    ],
)

# ── 2 · Before take-off ──────────────────────────────────────────────────────
PREFLIGHT = _flatten(
    "preflight.",
    [
        (
            "Meteorología",
            [
                (
                    "weather.on-site",
                    "Comprobar que la meteorología in situ es la adecuada para el vuelo: "
                    "vientos, posibles tormentas y visibilidad",
                    "Check that the weather on site suits the flight: wind, possible storms "
                    "and visibility",
                )
            ],
        ),
        (
            "Preparativos",
            [
                (
                    "setup.pad",
                    "Preparar el landing pad o la zona de despegue",
                    "Set up the landing pad or the take-off area",
                ),
                (
                    "setup.gimbal",
                    "Quitar el protector del gimbal y desplegar el dron",
                    "Remove the gimbal guard and unfold the drone",
                ),
                (
                    "setup.props",
                    "Revisar el estado y la colocación de las hélices",
                    "Check the condition and the fitting of the propellers",
                ),
                (
                    "setup.airframe",
                    "Revisar el estado general del dron",
                    "Check the general condition of the drone",
                ),
                (
                    "setup.controller",
                    "Preparar el mando: colocar joysticks, antenas y el dispositivo "
                    "de monitorización",
                    "Set up the controller: fit the sticks, the antennas and the monitoring device",
                ),
                ("setup.controller-on", "Encender el mando", "Power on the controller"),
                ("setup.aircraft-on", "Encender el dron", "Power on the drone"),
            ],
        ),
        (
            "Revisiones de seguridad",
            [
                (
                    "safety.alerts",
                    "Leer los avisos o alertas de la app y darles solución",
                    "Read the app's notices or alerts and resolve them",
                ),
                (
                    "safety.battery",
                    "Comprobar la carga de la batería del dron y la del mando",
                    "Check the charge of the drone's battery and of the controller's",
                ),
                # The owner's own figures, and they stay his — see this module's
                # header. A translation that rounded «8 como mínimo, 14 o más» to
                # «plenty of satellites» would be rewriting somebody's criterion.
                (
                    "safety.satellites",
                    "Comprobar la señal de satélites: 8 como mínimo, 14 o más es lo deseable",
                    "Check the satellite signal: 8 as a minimum, 14 or more is what to aim for",
                ),
                (
                    "safety.link",
                    "Comprobar la calidad de la señal de transmisión",
                    "Check the quality of the transmission signal",
                ),
                (
                    "safety.limits",
                    "Configurar las distancias y alturas máximas de vuelo",
                    "Set the maximum flight distances and heights",
                ),
                (
                    "safety.rth",
                    "Configurar la acción y la altura de RTH según el entorno",
                    "Set the RTH action and height to suit the surroundings",
                ),
                # «modo N» generalised — see this module's header. The English
                # keeps the generalisation rather than reintroducing the brand.
                (
                    "safety.flight-mode",
                    "Comprobar que el mando está en el modo de vuelo normal del fabricante",
                    "Check that the controller is in the manufacturer's normal flight mode",
                ),
                (
                    "safety.sensors",
                    "Comprobar que los sensores de obstáculos están activados, si los tiene",
                    "Check that the obstacle sensors are switched on, where the aircraft has them",
                ),
            ],
        ),
        (
            "Revisiones de filmación",
            [
                (
                    "camera.gimbal",
                    "Comprobar que el gimbal está libre y funciona correctamente",
                    "Check that the gimbal moves freely and works properly",
                ),
                (
                    "camera.recording",
                    "Comprobar el modo de grabación deseado: resolución, FPS y modos",
                    "Check the recording mode the shoot calls for: resolution, FPS and modes",
                ),
                (
                    "camera.storage",
                    "Comprobar que queda espacio de almacenamiento",
                    "Check that there is storage space left",
                ),
            ],
        ),
        (
            "Entorno",
            [
                (
                    "around.ground",
                    "Asegurarse de que los alrededores de la zona de despegue y aterrizaje "
                    "están libres de personas y animales",
                    "Make sure the surroundings of the take-off and landing area are clear "
                    "of people and animals",
                ),
                (
                    "around.air",
                    "Observar posibles aves u otros peligros en el aire",
                    "Watch for birds or other hazards in the air",
                ),
                (
                    "around.hazards",
                    "Buscar y localizar los peligros en tierra: cables, torres eléctricas, "
                    "obstáculos y ramas",
                    "Look for and locate the hazards on the ground: cables, pylons, "
                    "obstacles and branches",
                ),
            ],
        ),
    ],
)

# ── 3 · After flying ─────────────────────────────────────────────────────────
POSTFLIGHT = _flatten(
    "postflight.",
    [
        (
            "En campo",
            [
                (
                    "field.power-down",
                    "Apagar el dron y después el mando; retirar la batería y dejarla enfriar "
                    "antes de cargarla",
                    "Power off the drone and then the controller; remove the battery and let "
                    "it cool before charging it",
                ),
                (
                    "field.inspection",
                    "Inspección general del dron: limpieza y firmeza, con atención a hélices, "
                    "gimbal y cámara",
                    "General inspection of the drone: cleanliness and tightness, with an eye "
                    "on propellers, gimbal and camera",
                ),
                (
                    "field.motors",
                    "Comprobar la temperatura de los motores y girarlos; limpiar con soplador "
                    "si rozan",
                    "Check the temperature of the motors and turn them by hand; blow them out "
                    "if they rub",
                ),
                (
                    "field.stow",
                    "Colocar seguros y protector del gimbal y guardar todo el equipo",
                    "Fit the locks and the gimbal guard and stow the whole kit",
                ),
            ],
        ),
        (
            "A la vuelta a casa",
            [
                (
                    "home.batteries",
                    "Almacenar las baterías a media carga y en lugar fresco",
                    "Store the batteries at half charge and in a cool place",
                ),
                (
                    "home.card",
                    "Retirar la tarjeta de memoria, hacer copia y formatear",
                    "Remove the memory card, make a copy and format it",
                ),
                # Airdata generalised — see this module's header, and the English
                # names no service either.
                (
                    "home.log",
                    "Si hubo anomalías, extraer el LOG del vuelo y analizarlo",
                    "If anything was off, extract the flight LOG and analyse it",
                ),
                (
                    "home.logbook",
                    "Si es una operación profesional, registrar los datos en el libro de vuelo",
                    "If this is a professional operation, record the data in the logbook",
                ),
            ],
        ),
    ],
)

HOUSE_TEMPLATES: tuple[HouseTemplate, ...] = (
    HouseTemplate(
        kind="PRESHOOT",
        title="El día antes",
        description="Lo que se prepara en casa, la víspera del rodaje.",
        title_en="The day before",
        description_en="What is prepared at home, on the eve of the shoot.",
        sort=10,
        items=PRESHOOT,
    ),
    HouseTemplate(
        kind="PREFLIGHT",
        title="Antes de despegar",
        description="El repaso en la localización, con el dron delante.",
        title_en="Before take-off",
        description_en="The check at the location, with the drone in front of you.",
        sort=20,
        items=PREFLIGHT,
    ),
    HouseTemplate(
        kind="POSTFLIGHT",
        title="Después de volar",
        description="El cierre del vuelo: en campo y a la vuelta a casa.",
        title_en="After flying",
        description_en="Closing the flight: in the field and back home.",
        sort=30,
        items=POSTFLIGHT,
    ),
)

#: The one house line that points at another screen. Ticking it does NOT write a
#: flight row and must never be read as if it had — the logbook is written by a
#: person on `/studio/vuelos`, and a checklist that filled it in would be a
#: checklist deciding what an aircraft's maintenance counter says.
SUGGESTS_THE_LOGBOOK = "postflight.home.logbook"


# ---------------------------------------------------------------------------
# Resolving a label into the reader's language (issue #248)
# ---------------------------------------------------------------------------

#: The JSON key that carries the translations of a template item, inside each
#: element of `checklist_templates.items`. Migration **0119** writes it on the
#: three global rows and on nothing else.
#:
#: The shape is `{"en": "…"}` — the LOCALE inside the item, never a second array
#: of items per language. Measured against the constraint before it was chosen:
#: 0094's jsonpath `CHECK` matches BAD elements (`NOT (items @? …)`) and its
#: three predicates name `key`, `backing`, `source_url` and `reviewed_at`, so an
#: extra key is invisible to it. Verified against PostgreSQL 18 in this
#: repository's own database before 0119 was written, including the probe that
#: the constraint still bites on an item with no key.
LABEL_I18N_KEY = "label_i18n"

#: Every house key against its label in every language we serve. Built from
#: `HOUSE_TEMPLATES`, so there is no second place to keep in step, and flat by
#: KEY because that is what an instantiated row carries — see this module's
#: header for why the resolution is by key and not by a join.
HOUSE_LABELS: dict[str, dict[Locale, str]] = {
    item.key: {"es": item.label, "en": item.label_en}
    for template in HOUSE_TEMPLATES
    for item in template.items
}


#: The ten lines every shoot's ENGINE checklist carries after the permits (the GEAR and
#: PREFLIGHT defaults of `services.evaluate_shoot`): `(key, section, Spanish, English)`.
#:
#: **House prose and not regulation** (the i18n audit of 2026-10-31, #521, recommendation
#: O4): «Baterías cargadas» is ours, the way the lines of `HOUSE_TEMPLATES` are, and so
#: it is translated — unlike the line next to it that comes out of a permit rule's
#: `checklist_label`, which is the catalogue and is not. They are stored as
#: `origin = ENGINE` with no `item_key`, regenerated by every evaluation, and the state
#: of a tick is carried by `(section, Spanish label)`; **none of that moves**. The
#: English is resolved at READ time by the exact stored text (`base_line_label`), which
#: also reads the rows of shoots evaluated months ago without touching them. The key is
#: the line's stable name for the day a row carries it.
BASE_LINES: tuple[tuple[str, str, str, str], ...] = (
    (
        "base.gear.batteries",
        "GEAR",
        "Baterías cargadas (dron + mandos + gafas)",
        "Batteries charged (drone + controllers + goggles)",
    ),
    (
        "base.gear.cards",
        "GEAR",
        "Tarjetas SD formateadas y con espacio",
        "SD cards formatted and with free space",
    ),
    (
        "base.gear.nd_filters",
        "GEAR",
        "Filtros ND según previsión de luz",
        "ND filters to suit the light forecast",
    ),
    ("base.gear.propellers", "GEAR", "Hélices de repuesto", "Spare propellers"),
    (
        "base.gear.firmware",
        "GEAR",
        "Firmware del dron actualizado",
        "Drone firmware up to date",
    ),
    (
        "base.preflight.enaire_map",
        "PREFLIGHT",
        "Mapa ENAIRE Drones revisado el día del vuelo",
        "ENAIRE Drones map checked on the day of the flight",
    ),
    (
        "base.preflight.weather",
        "PREFLIGHT",
        "Meteo verificada (viento, Kp, lluvia)",
        "Weather checked (wind, Kp, rain)",
    ),
    (
        "base.preflight.notams",
        "PREFLIGHT",
        "NOTAMs de la zona revisados",
        "NOTAMs for the area checked",
    ),
    (
        "base.preflight.plan",
        "PREFLIGHT",
        "Plan de vuelo y zona de despegue definidos",
        "Flight plan and take-off area defined",
    ),
    (
        "base.preflight.documents",
        "PREFLIGHT",
        "Documentación a mano: registro operador, seguro, permisos",
        "Documents to hand: operator registration, insurance, permits",
    ),
)


def base_line_label(section: str, stored: str, locale: Locale) -> str:
    """An ENGINE row's text in this language, if it is one of OUR ten lines.

    Matched by `(section, exact stored text)` because those rows carry no key (see
    `BASE_LINES`). Anything else — a permit rule's `checklist_label`, with its
    « — antes del …» suffix, or a line a later release re-worded — comes back untouched,
    which is the frontier: the catalogue's lines are never translated.
    """
    if locale == DEFAULT_LOCALE:
        return stored
    for _, line_section, spanish, english in BASE_LINES:
        if line_section == section and spanish == stored:
            return english
    return stored


def is_house_key(item_key: str | None) -> bool:
    """Is this the key of a line WE publish?

    Not «does it look like one»: a key is a house key when it is in the
    catalogue. A tenant cannot mint one — `create_template` prefixes every item
    it writes with `own.` — but a key we RETIRED would still be sitting on the
    rows of shoots that were run with it, and it is not ours to translate any
    more; it says what the pilot ticked.
    """
    return item_key in HOUSE_LABELS


def house_label(item_key: str | None, locale: Locale) -> str | None:
    """The CURRENT house label for a key, in this language, or `None`.

    `None` means «not a line of ours», and the caller falls back to the text
    stored on the row. Three cases arrive here and all three are `None` on
    purpose: a line typed by hand into a shoot (`item_key IS NULL`), a tenant's
    own line (`own.*`), and a house key we no longer publish.
    """
    labels = HOUSE_LABELS.get(item_key or "")
    if labels is None:
        return None
    return labels.get(locale) or labels[DEFAULT_LOCALE]


def label_from_item(item: Mapping[str, object], locale: Locale) -> str:
    """A TEMPLATE item's label in this language, read off the row being served.

    The row is the one thing this reader has and the one thing it should trust:
    a global row carries `label_i18n` (0119) and a tenant's own row does not, so
    the third class of text — somebody else's own checklist — comes out as typed
    without a single line of code naming it.

    Anything that is not a string is ignored rather than printed: `items` is
    JSONB and this is the one place a hand-edited row reaches a screen.
    """
    stored = item.get("label")
    stored = stored if isinstance(stored, str) else ""
    translations = item.get(LABEL_I18N_KEY)
    if isinstance(translations, Mapping):
        translated = translations.get(locale)
        if isinstance(translated, str) and translated:
            return translated
    return stored


def text_from_i18n(stored: str, translations: object, locale: Locale) -> str:
    """A ROW's own text (a template's title or description) in this language.

    Same rule as `label_from_item` for the columns of migration 0164: a global row
    carries `{"en": "…"}`, a tenant's own row carries `{}`, and so the third class of
    text comes out as typed with no branch naming it. Anything that is not a string
    is ignored: the column is JSONB.
    """
    if isinstance(translations, Mapping):
        translated = translations.get(locale)
        if isinstance(translated, str) and translated:
            return translated
    return stored


@dataclass(frozen=True)
class ChecklistSummary:
    """The state of one shoot's operational checklists.

    Pure: rows in, numbers and one sentence out, so anything that can read
    `checklist_items` prints the same thing — the flight manual (issue #226)
    included, without importing a route.
    """

    total: int
    ticked: int
    pending: int
    moments: tuple[str, ...]

    @property
    def percent(self) -> int:
        return round(self.ticked / self.total * 100) if self.total else 0

    def sentence_in(self, locale: Locale = DEFAULT_LOCALE) -> str:
        """What a completed checklist is allowed to say, and no screen may improve.

        It states a fact about the ticks, never about the flight: nothing here
        knows whether the aircraft is airworthy, whether the paperwork is in, or
        what the airspace over that point looks like. Issue #223.

        **The English is written HERE and not in a message catalogue**, beside
        the Spanish and under the same guard. This is the only sentence the
        operational layer composes and it is a #223 promise: the whole reason it
        lives in one function is that no screen may write a better-sounding
        version of it, and moving one language of it into `messages/en.py` would
        put the two halves of a single promise in two files that nothing crosses.
        `test_house_checklists.py` runs BOTH against the constructions imported
        from `test_no_promises.py`, whose catalogue is per language and whose
        sweep runs every language over every string — so an English sentence that
        granted permission goes red exactly like the Spanish one would.

        It is a method and no longer a property because the answer now depends on
        who is reading. Anything we do not serve falls to Spanish, which is the
        direction `language.resolve` takes on every other surface.
        """
        if locale == "en":
            if self.total == 0:
                return "This shoot has no operational checklist."
            if self.pending == 0:
                return (
                    f"The {self.total} points of this list are recorded as ticked by you. "
                    "That is what it says, and it says nothing else."
                )
            return (
                f"{self.ticked} of {self.total} points are recorded as ticked by you; "
                f"{self.pending} are left unticked."
            )
        if self.total == 0:
            return "Este rodaje no tiene ninguna checklist operativa."
        if self.pending == 0:
            return (
                f"Constan marcados por ti los {self.total} puntos de esta lista. "
                "Es lo que dice, y no dice nada más."
            )
        return (
            f"Constan marcados por ti {self.ticked} de {self.total} puntos; "
            f"quedan {self.pending} sin marcar."
        )


def moment_of(item_key: str | None) -> str | None:
    """Which of the three moments a copied line came from, or None when it was
    written by hand in the shoot (`item_key IS NULL`) or came from a tenant
    template."""
    if not item_key:
        return None
    for kind, prefix in PREFIX_BY_MOMENT.items():
        if item_key.startswith(prefix):
            return kind
    return None


def summarise(items) -> ChecklistSummary:
    """Summarise the OPERATIONAL rows of one shoot.

    Takes anything with `.state` and `.item_key`, so it serves ORM rows and the
    API's own output without either side importing the other.
    """
    rows = list(items)
    ticked = sum(1 for i in rows if str(getattr(i, "state", "")) == "DONE")
    moments = [
        kind
        for kind in PREFIX_BY_MOMENT
        if any(moment_of(getattr(i, "item_key", None)) == kind for i in rows)
    ]
    return ChecklistSummary(
        total=len(rows),
        ticked=ticked,
        pending=len(rows) - ticked,
        moments=tuple(moments),
    )
