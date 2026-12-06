# SPDX-License-Identifier: AGPL-3.0-or-later
"""Occurrence reports: the vocabulary, the phases, and what «de-identified» means.

Issue **#239**, phase F1. The whole reasoning lives in
`docs/decisiones/incidencias-376-dossier.md` (1.049 lines); what is here is the
part that has to be CODE, plus the four sentences that stop somebody deducing the
wrong thing from it.

## THE PRODUCT DOES NOT SAY WHETHER A REPORT HAD TO BE FILED

Nothing in this module, in `routes/occurrences.py` or in the copy asserts that an
occurrence was reportable or that it was not. That is issue **#223** applied to
the one surface where getting it wrong is most expensive, and it is not caution:
the dossier's §1.2 establishes that the duty is switched on by the RESULT of the
occurrence and not by the regime — article 3(2) of Regulation (EU) 376/2014 — so
a verdict of ours would be a reading of somebody else's facts. What the product
does is hold the record, name the source, and say who demands what.

`injuries_fatal`, `injuries_serious` and `other_aircraft_involved` are on the row
because they are the two switches article 3(2) names. They are DATA that a person
fills in. They do not produce a verdict here, and
`packages/shared-domain/tests/test_no_promises.py` carries the shapes that must
never appear in this product's copy about them.

## The taxonomy is THREE axes and they are never merged

The dossier's §2 measured this before anything was written, and merging them is
the mistake it exists to prevent:

1. **Type** — the occurrence itself, out of Annex VI of Implementing Regulation
   (EU) 2026/1821. Transcribed below, PRUNED to 74 (see the next section).
2. **Class** — what happened, out of ECCAIRS-ADREP attribute 431, which the norm
   itself transcribes through the accident/serious-incident definitions of
   Regulation (EU) 996/2010. Seven values, and the default is a legitimate one.
3. **Phase** — Annex I of 376/2014 asks for it and there is NO official list for
   UAS, so `FlightPhase` is OURS. It says so at the enum.

The ERCS score (Delegated Regulation (EU) 2020/2034) is deliberately absent from
the v1: scoring it needs the eight-barrier model and a trained person, and a
letter picked off a dropdown is an invented number wearing the shape of a norm.
The dossier's §5.2 keeps its column reserved on paper and not in the table.

## Annex VI, and the FOUR entries that were removed

The list is **74 and not 78**, decided on 2026-09-09 (issue #239, decision 3).
What was removed is the whole of §1.5, «Sucesos adicionales para operaciones de
UAS con ocupantes a bordo» — four entries about crew incapacitation, contaminated
cabin air, unruly passengers and stowaways. None of them can happen to anything
this product will ever hold.

**A pruned official list stops being one unless the pruning is stated**, which is
why `PRUNED_SUBSECTION`, `PRUNED_COUNT` and `ANNEX_VI_FULL_COUNT` are constants
and not prose, and why `test_annex_vi.py` pins 74 AND pins that 74 + 4 = 78. A
list that quietly shrank to 73 next year would otherwise still «be the annex».

**And Observation 2 of the annex leaves us outside its own scope**, which is the
single most important sentence in this file and is transcribed verbatim in
`ANNEX_VI_REMARK_2`. Using this vocabulary does not make anything obligatory for
anybody: it is used because it is the AUTHORITY's nomenclature for this exact
datum, in official Spanish, so that a customer who one day moves to an
operational authorisation already has their report written in the language they
will be asked for. Same discipline as migration 0064 and `volmet.py`: a curated
constant, transcribed, with its source, its vintage and the date it was read.

## What was done to the transcription, so that nobody has to diff it to find out

- The two footnote call-outs of the official text (TMPR in §1.1.2, CMU in §1.4.3)
  are dropped from the sentences and their notes kept whole in
  `ANNEX_VI_FOOTNOTES`. The bracket mismatch of §1.1.2 — the official text opens
  with `(` and closes with `]` — is preserved, because correcting a source is how
  a transcription stops being one.
- Italics (`software`, `geo-caging`, `windshear`) are flattened to plain text.
- The three sub-items of §1.4.11 and of §2.2.3 ride INSIDE their entry's text
  with their letters, exactly as they are numbered in the annex. They are not
  separate codes: the annex numbers them a), b), c) under one occurrence, and
  splitting them would produce 79 «occurrences» out of a list of 78.

## The de-identification is a COLUMN split and never a filter over free text

Decision 1 of #239, ratified 2026-09-08: the author and the designated handler of
article 6(1) see the whole row; the rest of the studio sees the row **without
identification**. The narrative is therefore TWO columns
(`narrative_public` / `narrative_private`) and not one, and the reason is
mechanical rather than cautious: somebody who writes «Juan no vio el cable» has
put a name inside a `TEXT`, and no policy takes it out of there. A regex or a
model that promised to would be exactly the promise this repository does not
make.

`PUBLIC_COLUMNS` and `PRIVATE_COLUMNS` below are that split written ONCE. Two
copies of a frontier part company — the rule migration 0076 already wrote for
`agent_sessions` — and here the two copies would be the list route and the detail
route of the same file.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

# ---------------------------------------------------------------------------
# 1 · Provenance of the transcription
# ---------------------------------------------------------------------------

#: Where the text below comes from. The ELI of the act, which is the address that
#: does not rot; the dossier's §8 records that EUR-Lex answers `202` with a
#: JavaScript challenge to any `curl` and that the readable door is the
#: Publications Office's *cellar* service
#: (`http://publications.europa.eu/resource/celex/32026R1821`).
ANNEX_VI_SOURCE_URL = "http://data.europa.eu/eli/reg_impl/2026/1821/oj"

#: WHICH text this is. Implementing Regulation (EU) 2026/1821 replaced Annexes I
#: to V of 2015/1018 and added this one; OJ L 2026/1821 of 28.7.2026.
ANNEX_VI_VINTAGE = "Reglamento de Ejecución (UE) 2026/1821, DO L 2026/1821 de 28.7.2026"

#: The day a person read the official Spanish text and transcribed it. Not the day
#: the file was written: what ages is the reading.
ANNEX_VI_REVIEWED_AT = "2026-09-09"

#: **Observation 2, verbatim.** It is the sentence that says this annex does not
#: reach our customers, and it is transcribed rather than summarised because a
#: summary of a scope clause is an opinion about a scope clause.
ANNEX_VI_REMARK_2 = (
    "El presente anexo contiene los sucesos y otra información relacionada con la "
    "seguridad que deben notificarse en las operaciones de UAS para los que se "
    "requiera un certificado o una declaración para el diseño con arreglo al "
    "artículo 56, apartados 1 y 5, del Reglamento (UE) 2018/1139."
)

#: Observation 1, also verbatim: it is what stops the section from being read as a
#: filter. An occurrence of §1.1 that happened in flight is still that occurrence.
ANNEX_VI_REMARK_1 = (
    "El presente anexo está estructurado de tal manera que los sucesos pertinentes "
    "están vinculados con las categorías de actividades durante las que, por "
    "experiencia, dichos sucesos se observan normalmente, a fin de facilitar la "
    "notificación de dichos sucesos. No obstante, esta lista no debe ser "
    "interpretada en el sentido de que esos sucesos no deben ser notificados si se "
    "producen fuera de la categoría de actividades a la que están vinculados en la "
    "lista."
)

#: The two footnotes of the annex, kept whole because their call-outs were dropped
#: from the sentences. Without them «TMPR» and «CMU» are two acronyms nobody can
#: resolve from the row.
ANNEX_VI_FOOTNOTES: dict[str, str] = {
    "TMPR": (
        "El TMPR son medidas utilizadas en las evaluaciones del riesgo relativas a "
        "los drones para prevenir colisiones en vuelo en las que se aborda el "
        "riesgo aéreo residual."
    ),
    # `noqa: RUF001` on the transcription and NOT a normalisation of the quotes:
    # the official text nests one typographic quotation inside another and
    # replacing them with ASCII would be editing a source. Same call
    # `waitlist_survey.py` already made for the en dash of a published range.
    "CMU": (
        "De conformidad con el artículo 3, punto 38, del Reglamento Delegado (UE) "
        "2019/945, “‘unidad de control y monitorización (CMU)’: equipo para "  # noqa: RUF001
        "controlar y monitorizar aeronaves no tripuladas de forma remota, tal como "
        "se define en el artículo 3, punto 32, del Reglamento (UE) 2018/1139”."
    ),
}


# ---------------------------------------------------------------------------
# 2 · The eight sections of Annex VI
# ---------------------------------------------------------------------------


class OccurrenceSection(StrEnum):
    """The annex's eight top-level headings, in its own order.

    The section is what a screen can offer as a dropdown; 74 occurrences cannot
    be. The dossier's §2.3 says so in as many words, and that is why the section
    is the mandatory field and the exact code is the optional one.
    """

    #: 1. OPERACIONES AÉREAS
    AIR_OPS = "AIR_OPS"
    #: 2. SUCESOS TÉCNICOS
    TECHNICAL = "TECHNICAL"
    #: 3. INTERACCIÓN CON ATM/ANS
    ATM_ANS = "ATM_ANS"
    #: 4. EMERGENCIAS Y OTRAS SITUACIONES CRÍTICAS
    EMERGENCY = "EMERGENCY"
    #: 5. ENTORNO EXTERIOR Y METEOROLOGÍA
    ENVIRONMENT = "ENVIRONMENT"
    #: 6. SUCESOS RELACIONADOS CON EL U-SPACE
    USPACE = "USPACE"
    #: 7. OTROS SUCESOS
    OTHER = "OTHER"
    #: 8. SEGURIDAD DE LA INFORMACIÓN
    INFOSEC = "INFOSEC"


#: Section number in the annex → our value. Written out so that the CODE of an
#: occurrence (`3.4`, `1.4.11`) resolves to a section without parsing rules
#: scattered around, and so `test_annex_vi.py` can cross the two directions.
SECTION_BY_NUMBER: dict[str, OccurrenceSection] = {
    "1": OccurrenceSection.AIR_OPS,
    "2": OccurrenceSection.TECHNICAL,
    "3": OccurrenceSection.ATM_ANS,
    "4": OccurrenceSection.EMERGENCY,
    "5": OccurrenceSection.ENVIRONMENT,
    "6": OccurrenceSection.USPACE,
    "7": OccurrenceSection.OTHER,
    "8": OccurrenceSection.INFOSEC,
}

#: The eight section headings, as the annex titles them. **Transcription, not
#: copy**: a screen offering «AIR_OPS» offers a value of ours, and a screen
#: offering «Operaciones aéreas» offers the authority's own heading — which is
#: what `GET /v1/occurrences/vocabulary` serves, together with the provenance the
#: annex route already carries. They stay Spanish for the reason the 74 sentences
#: stay Spanish and `test_i18n_frontier.py` writes down: a normative text
#: translated by us has stopped being that text.
SECTION_LABEL: dict[OccurrenceSection, str] = {
    OccurrenceSection.AIR_OPS: "Operaciones aéreas",
    OccurrenceSection.TECHNICAL: "Sucesos técnicos",
    OccurrenceSection.ATM_ANS: "Interacción con ATM/ANS",
    OccurrenceSection.EMERGENCY: "Emergencias y otras situaciones críticas",
    OccurrenceSection.ENVIRONMENT: "Entorno exterior y meteorología",
    OccurrenceSection.USPACE: "Sucesos relacionados con el U-space",
    OccurrenceSection.OTHER: "Otros sucesos",
    OccurrenceSection.INFOSEC: "Seguridad de la información",
}

#: The headings of the sub-sections of §1 and §2, which are the only two sections
#: the annex divides. They are shown beside an occurrence because «1.2» means
#: nothing and «Despegue y aterrizaje en aeródromo» means what it says.
SUBSECTION_LABEL: dict[str, str] = {
    "1.1": "Planificación del vuelo y preparación de UAS",
    "1.2": "Despegue y aterrizaje: operaciones con origen o destino en aeródromos o vertipuertos",
    "1.3": "Despegue y aterrizaje: operaciones fuera de aeródromos o vertipuertos",
    "1.4": "Cualquier fase de vuelo",
    "2.1": "Estructura y sistemas",
    "2.2": (
        "Propulsión (incluidos motores, hélices y sistemas rotores) y unidades de "
        "potencia auxiliar (APU)"
    ),
}


# ---------------------------------------------------------------------------
# 3 · The 74 occurrences
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AnnexOccurrence:
    """One numbered entry of Annex VI, as the official Spanish text has it.

    `code` is the annex's own numbering and it is what gets STORED
    (`occurrences.occurrence_code`), never the position in this tuple: a list that
    grows or is re-ordered must not silently re-label rows that are already
    written. `text` is copy and stays Spanish — it is a transcription of a
    normative source, which is DATA, and the rule `test_code_is_english.py`
    writes down for every literal a guard compares against.
    """

    code: str
    section: OccurrenceSection
    text: str

    @property
    def subsection(self) -> str | None:
        """`"1.4"` for `1.4.11`; `None` for a section the annex does not divide."""
        parts = self.code.split(".")
        return ".".join(parts[:2]) if len(parts) == 3 else None


def _entry(code: str, text: str) -> AnnexOccurrence:
    return AnnexOccurrence(code=code, section=SECTION_BY_NUMBER[code.split(".")[0]], text=text)


#: The sub-section that was REMOVED, and how many entries it had. Constants and
#: not prose so that `test_annex_vi.py` can assert 74 + 4 == 78 rather than
#: assert 74 and hope somebody reads the header.
PRUNED_SUBSECTION = "1.5"
PRUNED_SUBSECTION_LABEL = "Sucesos adicionales para operaciones de UAS con ocupantes a bordo"
PRUNED_COUNT = 4
#: What the annex has when nothing is removed. Counted over the official Spanish
#: text on 2026-09-09, and it is the number the dossier's §2.3 published.
ANNEX_VI_FULL_COUNT = 78

#: **The list. 74 entries, transcribed.** See the module header for what was done
#: to the transcription and for why §1.5 is not here.
ANNEX_VI: tuple[AnnexOccurrence, ...] = (
    # --- 1.1 · Planificación del vuelo y preparación de UAS (7) --------------
    _entry(
        "1.1.1",
        "La operación de UAS se planifica en un volumen operacional que supera las "
        "limitaciones descritas en las autorizaciones expedidas o las atribuciones del "
        "certificado de operador de UAS ligeros (LUC).",
    ),
    _entry(
        "1.1.2",
        "Planificación inadecuada de la operación de UAS y de las medidas de mitigación "
        "correspondientes, que hayan puesto, o podrían haber puesto, en peligro cualquier "
        "aeronave o a cualquier otra persona (ejemplo: procedimientos de contingencia y "
        "emergencia, volumen operacional, requisito de prestaciones de mitigación táctica "
        "(TMPR)].",
    ),
    _entry(
        "1.1.3",
        "Uso de datos incorrectos o entradas erróneas en el UAS o en los equipos utilizados "
        "para la navegación o los cálculos de performance que den lugar a un malfuncionamiento "
        "o a un fallo del UAS, lo cual haya puesto, o podría haber puesto, en peligro cualquier "
        "aeronave o a cualquier persona.",
    ),
    _entry(
        "1.1.4",
        "Configuración del UAS diferente con respecto a las instrucciones definidas o "
        "autorizadas por el fabricante o por la autoridad competente (ejemplo: carga útil, "
        "configuración de software, etc.), que haya puesto, o podría haber puesto, en peligro "
        "la aeronave no tripulada o cualquier otra aeronave o persona.",
    ),
    _entry(
        "1.1.5",
        "Transporte o intento de transporte de mercancías peligrosas no conforme con las normas "
        "aplicables, incluidos el etiquetado, el embalaje y la manipulación incorrectos de "
        "mercancías peligrosas.",
    ),
    _entry(
        "1.1.6", "Fuente de energía incorrecta, inadecuada o degradada (incluido el combustible)."
    ),
    _entry(
        "1.1.7",
        "Falta de tratamiento de deshielo o antihielo, o tratamiento incorrecto o inadecuado.",
    ),
    # --- 1.2 · Despegue y aterrizaje en aeródromo o vertipuerto (8) ----------
    _entry(
        "1.2.1",
        "Incursiones en la pista, incursión en área de aproximación final y despegue (FATO).",
    ),
    _entry("1.2.2", "Salidas de pista."),
    _entry("1.2.3", "Cualquier despegue abortado."),
    _entry(
        "1.2.4",
        "Despegue, aproximación o aterrizaje, o intento de despegue, aproximación o aterrizaje, "
        "con parámetros de configuración incorrectos.",
    ),
    _entry(
        "1.2.5",
        "Golpe con la cola, palas de la hélice, punta alar o góndola de motor durante el despegue "
        "o el aterrizaje.",
    ),
    _entry(
        "1.2.6",
        "Sucesos relacionados con el chorro de un reactor o la corriente descendente/lateral de un "
        "rotor o una hélice que hayan puesto, o que podrían haber puesto, en peligro cualquier "
        "aeronave o a cualquier persona.",
    ),
    _entry("1.2.7", "Aterrizaje duro, corto o largo."),
    _entry(
        "1.2.8",
        "Daños por objetos extraños/presencia de objetos extraños (FOD) o malas condiciones de la "
        "superficie de despegue y aterrizaje.",
    ),
    # --- 1.3 · Despegue y aterrizaje fuera de aeródromo (2) ------------------
    _entry("1.3.1", "Despegue, aterrizaje fuera de la zona de aterrizaje prevista."),
    _entry(
        "1.3.2",
        "Medidas de seguridad operacional y de seguridad física inadecuadas en la zona en tierra "
        "que hayan puesto, o podrían haber puesto, en peligro a cualquier persona.",
    ),
    # --- 1.4 · Cualquier fase de vuelo (11) ----------------------------------
    _entry("1.4.1", "Pérdida de control de la operación."),
    _entry(
        "1.4.2",
        "Pérdida prolongada de la referencia visual para operaciones dentro del alcance visual "
        "(VLOS) (ejemplo: debido a malas condiciones meteorológicas o a obstáculos).",
    ),
    _entry(
        "1.4.3",
        "Pérdida de conciencia situacional (ejemplo: incluida la conciencia de las condiciones "
        "ambientales, la conciencia del modo y del sistema, la carga de trabajo excesiva, la "
        "desorientación espacial, el horizonte temporal y la interacción inadecuada con los "
        "equipos para controlar la aeronave no tripulada de forma remota [Unidad de Control y "
        "Monitorización (CMU)].",
    ),
    _entry(
        "1.4.4",
        "Gestión incorrecta del combustible o la energía (ejemplo: cantidad críticamente baja de "
        "combustible/energía o cantidad de combustible/energía en destino inferior a la cantidad "
        "de combustible/energía de reserva final exigida).",
    ),
    _entry(
        "1.4.5",
        "Incapacidad o imposibilidad de lograr la performance de la aeronave necesaria que cabría "
        "esperar en condiciones normales durante el despegue, el ascenso o el aterrizaje.",
    ),
    _entry("1.4.6", "Superación de las limitaciones de la aeronave definidas por el fabricante."),
    _entry("1.4.7", "Operación con reglaje incorrecto del altímetro."),
    _entry(
        "1.4.8",
        "Interpretación errónea del modo de funcionamiento de la automatización del UAS o de "
        "cualquier información de la CMU facilitada a la tripulación a distancia que haya puesto, "
        "o podría haber puesto, en peligro cualquier aeronave o a cualquier persona.",
    ),
    _entry(
        "1.4.9",
        "Incapacidad para difundir la identificación a distancia o la identificación de la aeronave.",
    ),
    _entry(
        "1.4.10", "Suelta no intencionada de carga o de otros equipos transportados externamente."
    ),
    _entry(
        "1.4.11",
        "Desviaciones con respecto al volumen operacional autorizado que superen las limitaciones "
        "descritas en las autorizaciones operacionales expedidas o las atribuciones del "
        "certificado de operador de UAS ligeros (LUC) o el plan de vuelo autorizado del UAS, "
        "incluidas, entre otras: a) Operación de UAS no autorizada sobre conjuntos de personas. "
        "b) Violación de espacio aéreo. c) Infracciones de zonas geográficas, donde no se permiten "
        "las operaciones de UAS, o no haber obtenido la autorización de vuelo requerida.",
    ),
    # --- 2.1 · Estructura y sistemas (8) -------------------------------------
    _entry("2.1.1", "Desprendimiento en vuelo de cualquier parte de la aeronave no tripulada."),
    _entry(
        "2.1.2",
        "Fuga de cualquier fluido que haya provocado un riesgo de incendio o la posible "
        "contaminación peligrosa del sistema de aeronave no tripulada, o que haya puesto, o que "
        "podría haber puesto, en peligro la aeronave no tripulada, a sus ocupantes o a cualquier "
        "otra persona.",
    ),
    _entry("2.1.3", "Malfuncionamiento o funcionamiento anormal de los controles de vuelo."),
    _entry(
        "2.1.4",
        "Malfuncionamiento, pérdida o degradación significativa del enlace de mando y control, "
        "incluidos los fallos que afecten a su disponibilidad, prestaciones, continuidad, "
        "integridad o seguridad, que haya puesto, o podría haber puesto, en peligro cualquier "
        "aeronave o a cualquier persona.",
    ),
    _entry("2.1.5", "Malfuncionamiento del sistema anticolisión."),
    _entry(
        "2.1.6",
        "Malfuncionamiento del sistema automático de contingencia o emergencia o del sistema que "
        "impide que la aeronave no tripulada salga del volumen operacional [ejemplo: retorno al "
        "punto de origen, aterrizaje automático, confinamiento geográfico (geo-caging), sistema de "
        "terminación del vuelo].",
    ),
    _entry(
        "2.1.7",
        "Cualquier otro fallo, pérdida, malfuncionamiento o daño de la aeronave no tripulada o de "
        "sus sistemas que haya puesto, o podría haber puesto, en peligro cualquier otra aeronave o "
        "a cualquier persona.",
    ),
    _entry(
        "2.1.8",
        "Cualquier fallo, pérdida, malfuncionamiento o daño de la CMU que haya puesto, o podría "
        "haber puesto, en peligro la aeronave no tripulada o cualquier otra aeronave o persona.",
    ),
    # --- 2.2 · Propulsión y APU (3) ------------------------------------------
    _entry(
        "2.2.1",
        "Apagado de llama, parada en vuelo de cualquier motor, o pérdida de las unidades de "
        "sustentación y empuje o de la APU cuando es necesaria su actuación.",
    ),
    _entry(
        "2.2.2",
        "Superación de la limitación de funcionamiento del motor, incluido el exceso de velocidad "
        "o la incapacidad de controlar la velocidad de cualquier componente rotatorio de alta "
        "velocidad (ejemplo: APU, arrancador neumático, máquina de ciclo de aire, turbina de "
        "motor, hélice o rotor).",
    ),
    _entry(
        "2.2.3",
        "Fallo o malfuncionamiento de cualquier pieza de un motor, de las unidades de sustentación "
        "y empuje, de un APU o de la transmisión que haya provocado uno o más de los sucesos "
        "siguientes: a) Sistema de inversión de empuje que no actúa según lo ordenado; "
        "b) Incapacidad de controlar la potencia, el empuje o las revoluciones por minuto; "
        "c) No contención de componentes o restos.",
    ),
    # --- 3 · Interacción con ATM/ANS (6) -------------------------------------
    _entry("3.1", "Autorización o instrucciones inseguras del control del tránsito aéreo (ATC)."),
    _entry(
        "3.2",
        "Pérdida prolongada de comunicación con la unidad de servicios de tránsito aéreo (ATS).",
    ),
    _entry(
        "3.3",
        "Instrucciones contradictorias de unidades ATS diferentes que puedan dar lugar a una "
        "pérdida de separación.",
    ),
    _entry(
        "3.4",
        "Interpretación errónea de una comunicación por radio que haya puesto, o podría haber "
        "puesto, en peligro la aeronave no tripulada o cualquier otra aeronave o persona.",
    ),
    _entry(
        "3.5",
        "Desviación intencionada de una instrucción ATC que haya puesto, o podría haber puesto, en "
        "peligro la aeronave no tripulada o cualquier otra aeronave o persona.",
    ),
    _entry("3.6", "Desviación de la altitud o del nivel de vuelo."),
    # --- 4 · Emergencias y otras situaciones críticas (8) --------------------
    _entry(
        "4.1",
        "Una colisión o cuasi colisión, en tierra o en el aire, con otra aeronave, el terreno o un "
        "obstáculo.",
    ),
    _entry(
        "4.2",
        "Cualquier maniobra de emergencia realizada por el UAS para evitar una colisión, en tierra "
        "o en el aire, con otra aeronave, el terreno o un obstáculo.",
    ),
    _entry("4.3", "Cualquier incidencia que dé lugar a una declaración de emergencia."),
    _entry("4.4", "Activación de un procedimiento de emergencia para terminar el vuelo."),
    _entry("4.5", "No aplicación de los procedimientos de contingencia o emergencia correctos."),
    _entry(
        "4.6",
        "Cualquier combustión, fusión, humos, emanaciones, arco eléctrico, sobrecalentamiento, "
        "incendio o explosión en el UAS.",
    ),
    _entry(
        "4.7",
        "Cualquier combustión, fusión, humos, emanaciones, arco eléctrico, sobrecalentamiento, "
        "incendio o explosión en la CMU.",
    ),
    _entry(
        "4.8",
        "Situación de incapacidad de la tripulación a distancia que controla la CMU que haya "
        "puesto, o podría haber puesto, en peligro cualquier aeronave o a cualquier persona.",
    ),
    # --- 5 · Entorno exterior y meteorología (9) -----------------------------
    _entry(
        "5.1",
        "Una colisión o cuasi colisión, en tierra o en el aire, con otra aeronave, el terreno o un "
        "obstáculo.",
    ),
    _entry("5.2", "Avisos de resolución del sistema anticolisión de a bordo (ACAS RA)."),
    _entry(
        "5.3",
        "Activación de un “aviso” real de un sistema de prevención de colisión contra el terreno, "
        "como por ejemplo el sistema de aviso de proximidad del terreno (GPWS) o el sistema de "
        "alerta y aviso de proximidad del terreno (TAWS).",
    ),
    _entry(
        "5.4",
        "Colisión con fauna, incluida la colisión con aves, que haya puesto en peligro la aeronave "
        "no tripulada.",
    ),
    _entry("5.5", "Daño por objeto extraño/restos de objeto extraño (FOD)."),
    _entry("5.6", "Encuentro inesperado con malas condiciones de la superficie de la pista."),
    _entry(
        "5.7",
        "Encuentros con turbulencias de estela que hayan puesto, o podrían haber puesto, en "
        "peligro una aeronave o a una persona.",
    ),
    _entry(
        "5.8",
        "Interferencia con la aeronave no tripulada mediante armas de fuego, fuegos artificiales, "
        "cometas, iluminación por láser, luces de alta potencia, láseres, sistemas de aeronaves no "
        "tripuladas (UAS), sistemas anti-UAS o por medios similares.",
    ),
    _entry(
        "5.9",
        "Cualquier condición medioambiental severa que haya provocado daños a la aeronave, "
        "dificultades de manejo o la pérdida o malfuncionamiento de un sistema de la aeronave "
        "(ejemplos: impacto de rayo, turbulencia grave, cizalladura del viento (windshear), "
        "condiciones de engelamiento, cenizas volcánicas, etc.).",
    ),
    # --- 6 · U-Space (10) ----------------------------------------------------
    _entry(
        "6.1",
        "Operaciones de UAS dentro del espacio aéreo U-Space que no cumplan las condiciones "
        "operativas y limitaciones del espacio aéreo aplicables o que se realicen con un sistema "
        "de aeronave no tripulada que no cumpla los requisitos de capacidades y prestaciones de "
        "UAS exigidos.",
    ),
    _entry(
        "6.2",
        "Información, instrucción o servicio omitido, incorrecto, retrasado o engañoso "
        "proporcionado por un proveedor de servicios de U-Space (USSP), que haya puesto, o podría "
        "haber puesto, en peligro la aeronave no tripulada o cualquier otra aeronave o persona.",
    ),
    _entry(
        "6.3",
        "Incumplimiento de la autorización de vuelo (ejemplo: ausencia de autorización de vuelo, "
        "no activación de la autorización de vuelo, desviaciones de la autorización de vuelo en el "
        "espacio o en el tiempo).",
    ),
    _entry("6.4", "Salida no autorizada del espacio aéreo U-Space."),
    _entry(
        "6.5",
        "Uso inadecuado de los servicios de U-Space que dé lugar a una pérdida de conciencia situacional.",
    ),
    _entry(
        "6.6",
        "Incapacidad de ejecutar el procedimiento de reconfiguración dinámica del espacio aéreo (DAR).",
    ),
    _entry(
        "6.7",
        "Separación insuficiente entre la aeronave no tripulada y cualquier aeronave tripulada.",
    ),
    _entry(
        "6.8",
        "Encuentro de aeronaves tripuladas en un espacio aéreo U-Space activo designado en un "
        "espacio aéreo controlado.",
    ),
    _entry(
        "6.9",
        "Encuentro de una aeronave tripulada no detectable en un espacio aéreo U-Space designado "
        "en un espacio aéreo no controlado.",
    ),
    _entry(
        "6.10", "Encuentro de una aeronave no tripulada no cooperativa en el espacio aéreo U-Space."
    ),
    # --- 7 · Otros sucesos (1) -----------------------------------------------
    _entry(
        "7.1",
        "Cualquier suceso en el que la actuación humana, incluida la fatiga, la "
        "formación/cualificación inadecuada del personal del operador y la comunicación inadecuada "
        "entre los miembros de la tripulación, haya contribuido de forma directa, o podría haber "
        "contribuido, a un accidente o a un incidente grave.",
    ),
    # --- 8 · Seguridad de la información (1) ---------------------------------
    _entry(
        "8.1",
        "Comportamiento anormal de un sistema debido a un incidente relacionado con la seguridad "
        "de la información [ejemplo: información o datos comprometidos, infección por programas "
        "maliciosos, ataque distribuido de denegación de servicio (DDoS)].",
    ),
)

#: By code, for the route that validates one. Built once at import: a linear scan
#: per request over 74 entries is nothing, and a dictionary is what makes
#: «unknown code» a lookup rather than a loop somebody forgets to write.
ANNEX_VI_BY_CODE: dict[str, AnnexOccurrence] = {entry.code: entry for entry in ANNEX_VI}


# ---------------------------------------------------------------------------
# 4 · Class of occurrence — ECCAIRS-ADREP, attribute 431
# ---------------------------------------------------------------------------


class OccurrenceClass(StrEnum):
    """What happened, in the standard's own seven values.

    **The default is `NOT_DETERMINED` and that is a legitimate value of the
    standard** (code 500), which is what makes «I do not know yet» expressible
    without inventing anything. A freshly written report is exactly that.

    `ACCIDENT` and `SERIOUS_INCIDENT` are not opinions: they are the definitions
    of Regulation (EU) 996/2010 and they switch on article 9(1) of that
    regulation. The product stores what a person chose; it does not decide it, and
    it does not tell them what follows from it.
    """

    ACCIDENT = "ACCIDENT"
    SERIOUS_INCIDENT = "SERIOUS_INCIDENT"
    INCIDENT = "INCIDENT"
    #: Eurocontrol's refinements of `INCIDENT`, both in the published value list.
    MAJOR_INCIDENT = "MAJOR_INCIDENT"
    SIGNIFICANT_INCIDENT = "SIGNIFICANT_INCIDENT"
    NO_SAFETY_EFFECT = "NO_SAFETY_EFFECT"
    NOT_DETERMINED = "NOT_DETERMINED"


#: The numeric code each value carries in `ECCAIRS Aviation 1.3.0.12 — VL for
#: AttrID: 431`. Kept because it is what an `.e5x` would have to emit one day, and
#: because a value list without its codes is a translation of a value list.
ECCAIRS_431_CODE: dict[OccurrenceClass, int] = {
    OccurrenceClass.ACCIDENT: 100,
    OccurrenceClass.SERIOUS_INCIDENT: 200,
    OccurrenceClass.INCIDENT: 300,
    OccurrenceClass.MAJOR_INCIDENT: 301,
    OccurrenceClass.SIGNIFICANT_INCIDENT: 302,
    OccurrenceClass.NO_SAFETY_EFFECT: 400,
    OccurrenceClass.NOT_DETERMINED: 500,
}

#: What a report is worth when nobody has classified it yet. Written here so the
#: route, the model and the migration all say the same word.
DEFAULT_OCCURRENCE_CLASS = OccurrenceClass.NOT_DETERMINED


# ---------------------------------------------------------------------------
# 5 · Phase of flight — OURS, derived from the annex by section
# ---------------------------------------------------------------------------


class FlightPhase(StrEnum):
    """When it happened. **This list is ours and there is no official one.**

    Annex I of 376/2014 asks for «fase del vuelo» and the phase vocabularies that
    exist —ECCAIRS's, ICAO's— are written for an aircraft with people in it, with
    taxi, cruise, approach and go-around. Decision 5 of #239 (2026-09-09) is to
    DERIVE five phases from the way the annex itself groups its occurrences, and
    to say in the constant that the derivation is ours.

    `POST_FLIGHT` is the one with no annex behind it at all: nothing in Annex VI
    is a post-flight occurrence, and a damage found while packing up has to go
    somewhere other than «en vuelo». Saying that here is what stops the next
    reader concluding the mapping below is incomplete.
    """

    PLANNING = "PLANNING"
    TAKEOFF = "TAKEOFF"
    IN_FLIGHT = "IN_FLIGHT"
    LANDING = "LANDING"
    POST_FLIGHT = "POST_FLIGHT"


#: Annex sub-section (or section, where the annex does not divide) → the phases it
#: SUGGESTS. Plural on purpose: §1.2 and §1.3 are headed «Despegue y aterrizaje»,
#: one heading covering two phases, so a derivation that returned one value would
#: be picking for the person. And Observation 1 of the annex says the grouping is
#: not a filter — an occurrence of §1.1 that happened in flight is still that
#: occurrence — which is exactly why this SUGGESTS and never constrains: nothing
#: in this module refuses a phase because of a code.
PHASES_BY_SECTION: dict[str, tuple[FlightPhase, ...]] = {
    "1.1": (FlightPhase.PLANNING,),
    "1.2": (FlightPhase.TAKEOFF, FlightPhase.LANDING),
    "1.3": (FlightPhase.TAKEOFF, FlightPhase.LANDING),
    "1.4": (FlightPhase.IN_FLIGHT,),
    "2.1": (FlightPhase.IN_FLIGHT,),
    "2.2": (FlightPhase.IN_FLIGHT,),
    "3": (FlightPhase.IN_FLIGHT,),
    "4": (FlightPhase.IN_FLIGHT,),
    "5": (FlightPhase.IN_FLIGHT,),
    "6": (FlightPhase.IN_FLIGHT,),
    "7": (FlightPhase.IN_FLIGHT,),
    "8": (FlightPhase.IN_FLIGHT,),
}


def phases_for(code: str) -> tuple[FlightPhase, ...]:
    """The phases an annex code suggests. Empty for a code that is not in the list.

    It never raises: this feeds a DRAFT, and a draft that 500s because a code was
    mistyped would lose the report somebody was about to write.
    """
    entry = ANNEX_VI_BY_CODE.get(code)
    if entry is None:
        return ()
    return PHASES_BY_SECTION.get(entry.subsection or code.split(".")[0], ())


# ---------------------------------------------------------------------------
# 6 · The three AESA dropdowns, transcribed
# ---------------------------------------------------------------------------
#
# `GSO-SNS-P01-GU03 Ed. 01` asks for a value of these lists to be pasted into the
# `Narrative` field of its own form, verbatim. They are NEITHER ECCAIRS NOR Annex
# VI — they are AESA's, and they are what a Spanish customer is actually going to
# be asked to fill in. Read on 2026-09-08; see the dossier's §2.4.


class ProbableCause(StrEnum):
    """«¿Cuál es la causa probable del suceso?» — AESA's fourteen values."""

    LINK_LOSS = "LINK_LOSS"
    ELECTROMAGNETIC_INTERFERENCE = "ELECTROMAGNETIC_INTERFERENCE"
    INTERFERENCE_FROM_ANOTHER_UAS = "INTERFERENCE_FROM_ANOTHER_UAS"
    DEGRADED_BEHAVIOUR = "DEGRADED_BEHAVIOUR"
    RETURN_HOME_FAILURE = "RETURN_HOME_FAILURE"
    POWER_OR_BATTERY_FAILURE = "POWER_OR_BATTERY_FAILURE"
    FLIGHT_CONTROL_FAILURE = "FLIGHT_CONTROL_FAILURE"
    GROUND_STATION_FAILURE = "GROUND_STATION_FAILURE"
    INADEQUATE_HANDLING = "INADEQUATE_HANDLING"
    INSUFFICIENT_PLANNING = "INSUFFICIENT_PLANNING"
    MAINTENANCE_OR_MANUFACTURING = "MAINTENANCE_OR_MANUFACTURING"
    PILOT_KNOWLEDGE_GAP = "PILOT_KNOWLEDGE_GAP"
    SAFETY_CULTURE_GAP = "SAFETY_CULTURE_GAP"
    BIRD_STRIKE = "BIRD_STRIKE"


#: AESA's own wording for each cause, which is what has to be pasted into their
#: form. The enum member is the STABLE key and this is the sentence — the same
#: split `errors.Coded` makes, and for the same reason: AESA can reword a dropdown
#: without our stored rows changing meaning.
PROBABLE_CAUSE_LABEL: dict[ProbableCause, str] = {
    ProbableCause.LINK_LOSS: "Pérdida del enlace de comunicación con el UAS",
    ProbableCause.ELECTROMAGNETIC_INTERFERENCE: "Interferencias electromagnéticas",
    ProbableCause.INTERFERENCE_FROM_ANOTHER_UAS: (
        "Interferencias con otro UAS o modelo de aeronave"
    ),
    ProbableCause.DEGRADED_BEHAVIOUR: "Comportamiento degradado del UAS",
    ProbableCause.RETURN_HOME_FAILURE: "Fallo del sistema de vuelta a casa",
    ProbableCause.POWER_OR_BATTERY_FAILURE: "Fallo de potencia eléctrica o fallo de batería",
    ProbableCause.FLIGHT_CONTROL_FAILURE: "Fallo del sistema de control de vuelo",
    ProbableCause.GROUND_STATION_FAILURE: (
        "Fallo de la estación de control en tierra / unidad de control"
    ),
    ProbableCause.INADEQUATE_HANDLING: "Control o manejo inadecuado de vuelo del UAS",
    ProbableCause.INSUFFICIENT_PLANNING: "Insuficiente planificación y preparación del vuelo",
    ProbableCause.MAINTENANCE_OR_MANUFACTURING: "Problemas de mantenimiento o fabricación",
    ProbableCause.PILOT_KNOWLEDGE_GAP: "Falta de conocimientos relevantes del piloto remoto",
    ProbableCause.SAFETY_CULTURE_GAP: "Falta de percepción de la cultura de seguridad o del riesgo",
    ProbableCause.BIRD_STRIKE: "Impacto con aves",
}


class FlightArea(StrEnum):
    """«¿En qué tipo de área de vuelo tuvo lugar el suceso?» — AESA's seven."""

    CONTROLLED_GROUND_AREA = "CONTROLLED_GROUND_AREA"
    UNPOPULATED = "UNPOPULATED"
    SPARSELY_POPULATED = "SPARSELY_POPULATED"
    OVER_ASSEMBLIES = "OVER_ASSEMBLIES"
    URBAN = "URBAN"
    RURAL = "RURAL"
    PROHIBITED_ZONE = "PROHIBITED_ZONE"


FLIGHT_AREA_LABEL: dict[FlightArea, str] = {
    FlightArea.CONTROLLED_GROUND_AREA: "Zona terrestre controlada",
    FlightArea.UNPOPULATED: "Área no poblada o no congestionada",
    FlightArea.SPARSELY_POPULATED: "Área escasamente poblada",
    FlightArea.OVER_ASSEMBLIES: "Sobre concentraciones de personas",
    FlightArea.URBAN: "Entorno urbano",
    FlightArea.RURAL: "Entorno rural",
    FlightArea.PROHIBITED_ZONE: "Zona prohibida",
}


class VlosMode(StrEnum):
    """AESA asks for this in the narrative. Three values and no default: an
    unfilled one is a gap, and a gap that shows is not the same thing as a lie."""

    VLOS = "VLOS"
    EVLOS = "EVLOS"
    BVLOS = "BVLOS"


class OperationCategory(StrEnum):
    """«La categoría en la que se opera», which AESA asks for expressly.

    It is NOT derived from anything the permit engine computes, and that is the
    point: the engine decides what a flight would require, and this says what the
    operator declares they were operating under. Deriving it would turn a person's
    statement about their own operation into a verdict of ours.
    """

    OPEN = "OPEN"
    SPECIFIC = "SPECIFIC"
    CERTIFIED = "CERTIFIED"


class AircraftDamage(StrEnum):
    """Annex I, «daños más importantes»."""

    NONE = "NONE"
    MINOR = "MINOR"
    SUBSTANTIAL = "SUBSTANTIAL"
    DESTROYED = "DESTROYED"


class OccurrenceStatus(StrEnum):
    """Annex I, «estatus del suceso». The operator's own workflow, not a verdict."""

    DRAFT = "DRAFT"
    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    CLOSED = "CLOSED"


class ReportedToAuthority(StrEnum):
    """Whether this went to an authority. **A person marks it and nobody else.**

    We do not know and cannot deduce it: there is no integration with AESA's
    system (dossier §4) and there is not going to be one in this phase.
    `NOT_REQUIRED` is a statement by the operator about their own case, never a
    conclusion of ours — see the module header.
    """

    NOT_REPORTED = "NOT_REPORTED"
    NOT_REQUIRED = "NOT_REQUIRED"
    REPORTED_AESA = "REPORTED_AESA"
    REPORTED_CIAIAC = "REPORTED_CIAIAC"
    REPORTED_BOTH = "REPORTED_BOTH"


# ---------------------------------------------------------------------------
# 7 · The de-identification, written ONCE
# ---------------------------------------------------------------------------

#: What EVERY member of the studio sees. Article 16(2) of 376/2014: «la
#: información sin identificación se divulgará dentro de la organización según
#: proceda».
#:
#: Reading this list as «the safe columns» is the correct reading and it has one
#: trap in it, which is why `flight_id` is NOT here: a linked flight carries
#: `pilot_name`, which the whole studio can read on the screen next door, so
#: publishing the id would undo the whole of this list from one click away.
#: Decision 2 of #239 is option (ii) — the rest of the team sees the flight's DATE
#: and PLACE and nothing else — and those travel as `flight_date` / `flight_place`
#: computed by the route, never as a foreign key somebody can follow.
PUBLIC_COLUMNS: tuple[str, ...] = (
    "id",
    "occurred_at",
    "place",
    "section",
    "occurrence_code",
    "occurrence_class",
    "flight_phase",
    "flight_area",
    "probable_cause",
    "aircraft_damage",
    "weather_relevant",
    "vlos",
    "operation_category",
    "status",
    "narrative_public",
    "created_at",
    "updated_at",
)

#: What ONLY the author and the designated handler see. Every one of these is
#: either a person, a pointer to a person, or free text that can contain one.
#:
#: `injuries_*` and `other_aircraft_involved` are in here and the choice is
#: deliberate: on a studio of four people, «un herido grave el martes» identifies
#: the flight and therefore whoever flew it, whatever the rest of the row says.
PRIVATE_COLUMNS: tuple[str, ...] = (
    "created_by",
    "handler_user_id",
    "narrative_private",
    "follow_up",
    "flight_id",
    "equipment_id",
    "injuries_fatal",
    "injuries_serious",
    "injuries_minor",
    "other_aircraft_involved",
    "reported_to_authority",
    "reported_at",
    "lat",
    "lon",
    "weather_notes",
    "airspace_class",
    "uspace_sector",
    "title",
)


# ---------------------------------------------------------------------------
# 8 · The bridge from the black box (issue #249)
# ---------------------------------------------------------------------------

#: A `flight_events.code` → the Annex VI code it SUGGESTS. It is nearly empty and
#: that is the finding, not a stub.
#:
#: A suggestion that is wrong is worse than none: it puts an official label on
#: somebody's report that they did not choose and may not re-read. So an entry
#: only exists where the record's own event and the annex's own sentence say the
#: same thing, and there is exactly one such pair — a command-and-control link
#: loss is §2.1.4, word for word.
#:
#: What was considered and left OUT, so nobody adds it back without the argument:
#: `rth` (a return-to-home that fires as designed is the system WORKING, not
#: §2.1.6), `app_serious_warn` (the record says DJI called it serious and never
#: says what about), `limit_reached` (a geofence stop is likewise the system
#: working), `imu` / `compass` (a calibration warning is not §2.1.7 without
#: somebody reading it), and `flight_action` (its codes are the aircraft's
#: automatic actions, whose meaning depends on why they fired).
SUGGESTED_CODE_BY_EVENT: dict[str, str] = {
    "link_loss": "2.1.4",
}


#: DJI flight-mode labels, folded, → the phase they suggest. Substring matching on
#: purpose: `flycState` is an enum of the manufacturer's, its labels change
#: between firmwares, and a fixed table would go silently blank on a new one.
#: Anything not recognised falls to `IN_FLIGHT`, which is where a drone spends
#: almost all of its record.
_PHASE_BY_MODE_FRAGMENT: tuple[tuple[str, FlightPhase], ...] = (
    ("takeoff", FlightPhase.TAKEOFF),
    ("land", FlightPhase.LANDING),
)


def phase_from_flight_mode(mode: str | None) -> FlightPhase:
    """The phase a DJI flight mode suggests. Never raises, never refuses.

    It answers `IN_FLIGHT` for an unknown mode and for no mode at all, which is
    the honest default: this fills a DRAFT that a person then corrects, and the
    alternative — leaving it empty — is a form that looks broken.
    """
    folded = (mode or "").lower()
    for fragment, phase in _PHASE_BY_MODE_FRAGMENT:
        if fragment in folded:
            return phase
    return FlightPhase.IN_FLIGHT


# ---------------------------------------------------------------------------
# 9 · The handler's workflow: four states and three acts
# ---------------------------------------------------------------------------
#
# `OccurrenceStatus` is Annex I's «estatus del suceso» and it says WHERE a report
# is; this section says HOW it gets there and WHO may move it. The two are
# separated because the states are the annex's and the moves are ours: an operator
# reading `CLOSED` on a form reads the norm's word, and an operator pressing
# «Cerrar el parte» is using this studio's procedure.
#
# **Reopening is not here and that is the decision, not an omission.** A closed
# report is the record of what was concluded on a day, and a state machine that
# walks backwards makes «cerrado» mean «cerrado por ahora» — which is precisely
# the word an operator would show an inspector. What a reopening would be for —
# something turned up afterwards — is what `follow_up` is for, and it is written
# without moving the state.


class OccurrenceAct(StrEnum):
    """The three moves. **The vocabulary of the PROCEDURE, not of the annex.**

    Named for what a person does and not for the state they land in
    (`SUBMIT` and not `TO_OPEN`), because a button that says «Abrir» on a screen
    where «Abrir el parte» already means «open the page» is a button nobody
    presses twice.
    """

    #: The author says the report is written. `DRAFT` → `OPEN`.
    SUBMIT = "SUBMIT"
    #: The handler says they have it. `OPEN` → `UNDER_REVIEW`.
    TAKE = "TAKE"
    #: The handler writes what was concluded. → `CLOSED`.
    CLOSE = "CLOSE"


@dataclass(frozen=True, slots=True)
class Transition:
    """One move: where from, where to, who may, and what it needs written down."""

    act: OccurrenceAct
    #: Every state the move may START from. A tuple and not one value because
    #: closing is legitimate from `OPEN` — a handler who reads a report, decides
    #: nothing follows from it and closes it never «takes» it first, and forcing
    #: them through `UNDER_REVIEW` would be a click that records a review that did
    #: not happen.
    origins: tuple[OccurrenceStatus, ...]
    destination: OccurrenceStatus
    #: Whether the AUTHOR may do it. The handler always may — that is the whole of
    #: article 6(1) — so the flag says which of the two moves is also the
    #: notifier's. Only `SUBMIT` is: a report is finished by whoever wrote it, and
    #: an author who could close their own report would be the one arrangement the
    #: independence of 6(1) exists to prevent.
    author_may: bool
    #: Whether a sentence has to travel with it. Only `CLOSE`: a report closed with
    #: nothing written down is a report nobody can tell from one that was forgotten
    #: about, and six months later that difference is the whole value of the file.
    needs_conclusion: bool


#: The table. Written as data rather than as `if` branches in the route for the
#: reason `PUBLIC_COLUMNS` is data: a frontier that lives in control flow is a
#: frontier that gets a fourth branch added to it without anybody re-reading the
#: first three.
TRANSITIONS: dict[OccurrenceAct, Transition] = {
    OccurrenceAct.SUBMIT: Transition(
        act=OccurrenceAct.SUBMIT,
        origins=(OccurrenceStatus.DRAFT,),
        destination=OccurrenceStatus.OPEN,
        author_may=True,
        needs_conclusion=False,
    ),
    OccurrenceAct.TAKE: Transition(
        act=OccurrenceAct.TAKE,
        origins=(OccurrenceStatus.OPEN,),
        destination=OccurrenceStatus.UNDER_REVIEW,
        author_may=False,
        needs_conclusion=False,
    ),
    OccurrenceAct.CLOSE: Transition(
        act=OccurrenceAct.CLOSE,
        origins=(OccurrenceStatus.OPEN, OccurrenceStatus.UNDER_REVIEW),
        destination=OccurrenceStatus.CLOSED,
        author_may=False,
        needs_conclusion=True,
    ),
}


def acts_from(status: OccurrenceStatus | str) -> tuple[OccurrenceAct, ...]:
    """Which moves are available from a state, in the table's own order.

    Served to the screen so the buttons come from ONE table rather than from a
    second reading of it in TypeScript — the `/modelos` rule applied to a state
    machine, where the cost of two readings is a button that 422s.

    It never raises: a status this build does not know about answers «no moves»,
    which is the honest painting of a row written by a newer version.
    """
    return tuple(
        act for act, move in TRANSITIONS.items() if status in {o.value for o in move.origins}
    )


# ---------------------------------------------------------------------------
# 10 · The history as a CSV
# ---------------------------------------------------------------------------

#: The columns of `GET /v1/occurrences/export.csv` that EVERY member gets. It is
#: `PUBLIC_COLUMNS` in the order a person reads a table, plus the two the route
#: computes off the linked flight (decision (ii)) and the heading's own sentence.
#:
#: **The file is the projection, row by row.** A CSV composed once and served to
#: whoever asked would be the one shape that undoes this table: a spreadsheet of
#: every report, with every private narrative in it, mailed on. So the export is
#: not a snapshot of the table — it is a snapshot of what the CALLER may read, and
#: the two column sets below are the same two the screen paints.
CSV_COLUMNS_PUBLIC: tuple[str, ...] = (
    "id",
    "occurred_at",
    "place",
    "section",
    "section_label",
    "occurrence_code",
    "occurrence_code_text",
    "occurrence_class",
    "flight_phase",
    "flight_area",
    "probable_cause",
    "aircraft_damage",
    "weather_relevant",
    "vlos",
    "operation_category",
    "status",
    "narrative_public",
    "flight_date",
    "flight_place",
    "created_at",
    "updated_at",
)

#: What is APPENDED for a row this caller may read whole. Appended and never
#: interleaved so that the file has the same first twenty-one columns whoever asks
#: for it: a spreadsheet whose column 8 means one thing for the author and another
#: for a colleague is a spreadsheet nobody can compare with last month's.
#:
#: A row the caller may not read whole leaves these EMPTY rather than absent —
#: a CSV cannot have a ragged row — and `identified` says which of the two it is,
#: so nobody reads a blank as «nadie escribió nada».
CSV_COLUMNS_IDENTIFIED: tuple[str, ...] = (
    "identified",
    "title",
    "created_by",
    "handler_user_id",
    "narrative_private",
    "follow_up",
    "flight_id",
    "pilot_name",
    "lat",
    "lon",
    "injuries_fatal",
    "injuries_serious",
    "injuries_minor",
    "other_aircraft_involved",
    "reported_to_authority",
    "reported_at",
)

CSV_COLUMNS: tuple[str, ...] = CSV_COLUMNS_PUBLIC + CSV_COLUMNS_IDENTIFIED


# ---------------------------------------------------------------------------
# 11 · Attachments — the table that is NOT there yet
# ---------------------------------------------------------------------------

#: **The DDL an occurrence attachment needs, and the reason `documents` cannot
#: hold one.** Wave 65a could not write a migration (one wave, one migration
#: writer — the shape 0110's header records for wave 59b), so this is the written
#: record the way `routes/flight_export.py::HISTORY_EXPORT_SCHEMA` was, and
#: `routes/occurrences.py` answers «not yet» against `information_schema` until it
#: exists.
#:
#: `documents` was measured first and it is the wrong table three times over, and
#: only the third one is fatal:
#:
#: 1. it has no column to hang a report off — `equipment_id` and `crew_member_id`
#:    are what it has;
#: 2. its `category` CHECK admits `PILOT` and `FLIGHT_PERMIT`, and a photograph of
#:    a broken arm is neither;
#: 3. **its policy is `tenant_id = app_current_tenant()` and nothing else** — so a
#:    photograph of the aircraft at a place, on a day, would be readable by the
#:    whole studio the moment it was uploaded, which is the de-identification of
#:    article 16(2) undone by a file. That is not a column away from being fixed:
#:    the row needs the `created_by OR handler` policy `occurrences_write` already
#:    carries, and `documents` cannot have two policies with two frontiers.
#:
#: The object itself goes in the same bucket through the same `Storage`, under
#: `KIND_DOCUMENTS`, and is NOT ephemeral: it is evidence of the report, so it
#: lives as long as the report does. Which is also why the table has to join
#: `stored_objects` — the view is what `storage_sweep` counts orphans against, and
#: an object no table names is an object the sweep reports every night.
ATTACHMENTS_SCHEMA = """
CREATE TABLE occurrence_attachments (
    id            uuid PRIMARY KEY DEFAULT uuidv7(),
    tenant_id     text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
    -- COMPOSITE, like every other reference of 0109: with a simple one an
    -- attachment of studio A is writable against a report of B.
    occurrence_id uuid NOT NULL,
    -- The person, for the policy below. `SET NULL` and never `CASCADE`: the file
    -- is evidence of the report and outlives whoever left the studio.
    created_by    text REFERENCES "user"(id) ON DELETE SET NULL,
    storage_key   varchar(500) NOT NULL,
    filename      varchar(255) NOT NULL,
    content_type  varchar(120) NOT NULL,
    size_bytes    integer NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_occurrence_attachments_report
        FOREIGN KEY (occurrence_id, tenant_id)
        REFERENCES occurrences (id, tenant_id) ON DELETE CASCADE,
    CONSTRAINT ck_occurrence_attachments_size CHECK (size_bytes > 0)
);
-- `occurrences` needs `UNIQUE (id, tenant_id)` for that composite reference; it
-- has a primary key on `id` alone today, so the migration adds the unique index
-- first (the same pair `flights` carries for 0109's own `fk_occurrences_flight`).
CREATE INDEX ix_occurrence_attachments_report
    ON occurrence_attachments (tenant_id, occurrence_id, created_at);

ALTER TABLE occurrence_attachments ENABLE ROW LEVEL SECURITY;
ALTER TABLE occurrence_attachments FORCE ROW LEVEL SECURITY;
-- **The projection, as a POLICY** — which is the half `occurrences` could not
-- have, and the reason this is a table of its own. A row of `occurrences` is
-- readable by the studio because article 16(2) asks for the de-identified half to
-- circulate; a FILE has no de-identified half, so the frontier is the row itself
-- and PostgreSQL can enforce it. Same `OR` as `occurrences_write`, written once.
CREATE POLICY occurrence_attachments_read ON occurrence_attachments FOR SELECT
    USING (
        tenant_id = app_current_tenant()
        AND (
            created_by = app_current_user()
            OR EXISTS (
                SELECT 1 FROM occurrences o
                 WHERE o.id = occurrence_id AND o.tenant_id = occurrence_attachments.tenant_id
                   AND (o.created_by = app_current_user()
                        OR o.handler_user_id = app_current_user())
            )
            OR app_current_user() = app_occurrence_handler()
        )
    );
CREATE POLICY occurrence_attachments_write ON occurrence_attachments FOR INSERT
    WITH CHECK (tenant_id = app_current_tenant() AND created_by = app_current_user());
CREATE POLICY occurrence_attachments_delete ON occurrence_attachments FOR DELETE
    USING (tenant_id = app_current_tenant() AND created_by = app_current_user());
-- NO platform policy and NO definer, for 0109's own reason: article 15(2)
-- confines this data to safety purposes, so the back office sees zero rows.
REVOKE ALL ON occurrence_attachments FROM aerset_app;
GRANT SELECT, DELETE ON occurrence_attachments TO aerset_app;
GRANT INSERT (tenant_id, occurrence_id, created_by, storage_key, filename,
              content_type, size_bytes) ON occurrence_attachments TO aerset_app;

-- And the sweep's view, or every attachment is reported as an orphan nightly:
--   CREATE OR REPLACE VIEW stored_objects AS ... UNION ALL
--   SELECT tenant_id, 'documentos', storage_key, size_bytes, created_at
--     FROM occurrence_attachments;
"""

#: What may be attached. **Photographs and PDF, and nothing else**, which is the
#: same list `routes/documents.py` accepts and for the same reason: what an
#: attachment IS here is a picture of what happened or a paper somebody was
#: handed, and a format nobody in this product can display is a file that gets
#: uploaded once and opened never.
ATTACHMENT_TYPES: tuple[str, ...] = (
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
)

#: Bytes. Ten megabytes, which is a photograph off a phone with room to spare and
#: is the ceiling `routes/documents.py` already applies to a scanned licence. Said
#: as a constant so the refusal and the form's own limit are one number.
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024


# ---------------------------------------------------------------------------
# 12 · The vocabulary a SCREEN paints, in the reader's language
# ---------------------------------------------------------------------------
#
# `GET /v1/occurrences/vocabulary` serves this and the forms read it. It lives
# here and NOT in `aerset_domain.messages` for the reason `spots.py` gives for
# the same shape: these are labels of STORED VALUES, so the table that holds the
# values is the table that has to hold the words — and this module may not import
# a message catalogue at all (`test_i18n_frontier.py`, first signal), because it
# is a module that transcribes a regulation.
#
# ## THREE of these lists are not translated, and that is the frontier
#
# - **`section`** is Annex VI's own eight headings. Translating them would make
#   this product publish its own version of a normative text, which is exactly
#   what the frontier rule forbids and what the 74 sentences already obey.
# - **`probable_cause`** and **`flight_area`** are AESA's dropdowns, transcribed
#   from `GSO-SNS-P01-GU03`, and the guide asks for one of those values to be
#   pasted into its own form VERBATIM. A translated one is a value their form
#   does not have.
#
# So `VOCABULARY_BY_LOCALE` simply has no entry for them, `vocabularies_in` falls
# back per term, and an English reader gets the authority's Spanish for the three
# lists that belong to the authority and English for the five that are ours.

#: The source language's, which is Spanish. Keyed by the WIRE field name — the
#: name the row travels under — so the screen looks a value up by the column it
#: came in, and never by a second name it would have to keep in step.
VOCABULARIES: dict[str, dict[str, str]] = {
    "section": {section.value: label for section, label in SECTION_LABEL.items()},
    "occurrence_class": {
        OccurrenceClass.ACCIDENT: "Accidente",
        OccurrenceClass.SERIOUS_INCIDENT: "Incidente grave",
        OccurrenceClass.INCIDENT: "Incidente",
        OccurrenceClass.MAJOR_INCIDENT: "Incidente mayor",
        OccurrenceClass.SIGNIFICANT_INCIDENT: "Incidente significativo",
        OccurrenceClass.NO_SAFETY_EFFECT: "Sin efecto sobre la seguridad",
        OccurrenceClass.NOT_DETERMINED: "Sin determinar",
    },
    "flight_phase": {
        FlightPhase.PLANNING: "Planificación",
        FlightPhase.TAKEOFF: "Despegue",
        FlightPhase.IN_FLIGHT: "En vuelo",
        FlightPhase.LANDING: "Aterrizaje",
        FlightPhase.POST_FLIGHT: "Después del vuelo",
    },
    "status": {
        OccurrenceStatus.DRAFT: "Borrador",
        OccurrenceStatus.OPEN: "Abierto",
        OccurrenceStatus.UNDER_REVIEW: "En estudio",
        OccurrenceStatus.CLOSED: "Cerrado",
    },
    "aircraft_damage": {
        AircraftDamage.NONE: "Ninguno",
        AircraftDamage.MINOR: "Leve",
        AircraftDamage.SUBSTANTIAL: "Importante",
        AircraftDamage.DESTROYED: "Destruida",
    },
    "vlos": {
        VlosMode.VLOS: "VLOS",
        VlosMode.EVLOS: "EVLOS",
        VlosMode.BVLOS: "BVLOS",
    },
    "operation_category": {
        OperationCategory.OPEN: "Abierta",
        OperationCategory.SPECIFIC: "Específica",
        OperationCategory.CERTIFIED: "Certificada",
    },
    "reported_to_authority": {
        ReportedToAuthority.NOT_REPORTED: "Sin notificar",
        ReportedToAuthority.NOT_REQUIRED: "El operador considera que no procede",
        ReportedToAuthority.REPORTED_AESA: "Notificado a AESA",
        ReportedToAuthority.REPORTED_CIAIAC: "Notificado a la CIAIAC",
        ReportedToAuthority.REPORTED_BOTH: "Notificado a AESA y a la CIAIAC",
    },
    # AESA's, verbatim. See the section header: they are not translated below.
    "probable_cause": {cause.value: label for cause, label in PROBABLE_CAUSE_LABEL.items()},
    "flight_area": {area.value: label for area, label in FLIGHT_AREA_LABEL.items()},
}

#: The five lists that ARE ours, in the other languages. The three that are not
#: are absent on purpose — see the section header.
VOCABULARY_BY_LOCALE: dict[str, dict[str, dict[str, str]]] = {
    "en": {
        "occurrence_class": {
            OccurrenceClass.ACCIDENT: "Accident",
            OccurrenceClass.SERIOUS_INCIDENT: "Serious incident",
            OccurrenceClass.INCIDENT: "Incident",
            OccurrenceClass.MAJOR_INCIDENT: "Major incident",
            OccurrenceClass.SIGNIFICANT_INCIDENT: "Significant incident",
            OccurrenceClass.NO_SAFETY_EFFECT: "No safety effect",
            OccurrenceClass.NOT_DETERMINED: "Not determined",
        },
        "flight_phase": {
            FlightPhase.PLANNING: "Planning",
            FlightPhase.TAKEOFF: "Take-off",
            FlightPhase.IN_FLIGHT: "In flight",
            FlightPhase.LANDING: "Landing",
            FlightPhase.POST_FLIGHT: "After the flight",
        },
        "status": {
            OccurrenceStatus.DRAFT: "Draft",
            OccurrenceStatus.OPEN: "Open",
            OccurrenceStatus.UNDER_REVIEW: "Under review",
            OccurrenceStatus.CLOSED: "Closed",
        },
        "aircraft_damage": {
            AircraftDamage.NONE: "None",
            AircraftDamage.MINOR: "Minor",
            AircraftDamage.SUBSTANTIAL: "Substantial",
            AircraftDamage.DESTROYED: "Destroyed",
        },
        "operation_category": {
            OperationCategory.OPEN: "Open",
            OperationCategory.SPECIFIC: "Specific",
            OperationCategory.CERTIFIED: "Certified",
        },
        "reported_to_authority": {
            ReportedToAuthority.NOT_REPORTED: "Not reported",
            ReportedToAuthority.NOT_REQUIRED: "The operator considers it does not apply",
            ReportedToAuthority.REPORTED_AESA: "Reported to AESA",
            ReportedToAuthority.REPORTED_CIAIAC: "Reported to the CIAIAC",
            ReportedToAuthority.REPORTED_BOTH: "Reported to AESA and to the CIAIAC",
        },
    }
}


def vocabularies_in(locale: str) -> dict[str, dict[str, str]]:
    """The nine lists in one language, the source language's as the floor.

    `spots.py::vocabularies_in`'s twin, term by term for the same reason: a gap in
    a translated table is one dropdown entry in the wrong language and never a
    dropdown with nothing in it. The three lists that belong to an authority have
    no translated table at all, so they fall through whole.
    """
    table = VOCABULARY_BY_LOCALE.get(locale)
    if table is None:
        return VOCABULARIES
    return {
        field: {value: table.get(field, {}).get(value, label) for value, label in terms.items()}
        for field, terms in VOCABULARIES.items()
    }


def label_in(field_name: str, value: str | None, locale: str) -> str | None:
    """One stored value turned into what a person reads. `None` stays `None`.

    An unknown value comes back AS IT IS STORED and is never dropped: a value
    written by a newer build has to paint as something, and the raw word is louder
    than a blank — the rule the event timeline already follows.
    """
    if value is None:
        return None
    return vocabularies_in(locale).get(field_name, {}).get(value, value)


__all__ = [
    "ANNEX_VI",
    "ANNEX_VI_BY_CODE",
    "ANNEX_VI_FOOTNOTES",
    "ANNEX_VI_FULL_COUNT",
    "ANNEX_VI_REMARK_1",
    "ANNEX_VI_REMARK_2",
    "ANNEX_VI_REVIEWED_AT",
    "ANNEX_VI_SOURCE_URL",
    "ANNEX_VI_VINTAGE",
    "ATTACHMENTS_SCHEMA",
    "ATTACHMENT_MAX_BYTES",
    "ATTACHMENT_TYPES",
    "CSV_COLUMNS",
    "CSV_COLUMNS_IDENTIFIED",
    "CSV_COLUMNS_PUBLIC",
    "DEFAULT_OCCURRENCE_CLASS",
    "ECCAIRS_431_CODE",
    "FLIGHT_AREA_LABEL",
    "PHASES_BY_SECTION",
    "PRIVATE_COLUMNS",
    "PROBABLE_CAUSE_LABEL",
    "PRUNED_COUNT",
    "PRUNED_SUBSECTION",
    "PRUNED_SUBSECTION_LABEL",
    "PUBLIC_COLUMNS",
    "SECTION_BY_NUMBER",
    "SECTION_LABEL",
    "SUBSECTION_LABEL",
    "SUGGESTED_CODE_BY_EVENT",
    "TRANSITIONS",
    "VOCABULARIES",
    "VOCABULARY_BY_LOCALE",
    "AircraftDamage",
    "AnnexOccurrence",
    "FlightArea",
    "FlightPhase",
    "OccurrenceAct",
    "OccurrenceClass",
    "OccurrenceSection",
    "OccurrenceStatus",
    "OperationCategory",
    "ProbableCause",
    "ReportedToAuthority",
    "Transition",
    "VlosMode",
    "acts_from",
    "label_in",
    "phase_from_flight_mode",
    "phases_for",
    "vocabularies_in",
]
