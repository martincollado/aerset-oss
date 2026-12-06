# SPDX-License-Identifier: AGPL-3.0-or-later
"""The vocabulary that crosses the corpus's two languages (issue #218, phase 1).

Since issue #36 the corpus is MIXED: the Spanish sources and the EU regulations
are in Spanish, and the specific category's AMC/GM guidance —the SORA, the PDRAs
and the "how an operation is authorised"— comes in ENGLISH, because EASA
publishes nothing else and translating it ourselves would be inventing a source.

A multilingual embedding crosses languages, but not for free: against a corpus
that is almost all Spanish, a Spanish query has a lower distance floor than the
same content in English, so the English passages fall systematically below.
Measured on 2026-08-14 against the local database (26 documents, 3.142 chunks):
«obligatoriedad SORA categoria especifica autorizacion operacional» returns
**zero of the three EASA documents** in the top 6, and a real turn answered «no
tengo información» about when a SORA applies with the answer inside.

## The rule that decides what gets in here, and it is what keeps this out of the way

**Only a term whose AUTHORITATIVE source in THIS corpus is in English gets in.**
It is not a list of useful translations: it is the list of the concepts asking
about which in Spanish does not reach the document that explains them.

From that follows, with no `if` at all, the property that makes the change
cheap: on a question about operator registration, A2 training, the distance to
an aerodrome, night flight or third-party liability insurance —all of them with
a Spanish or European source in Spanish— **the dictionary does not fire and
nothing is touched**. Not one more token, not one more millisecond, not one
different result. Measured: over the bench's seven control queries, the first
six positions come out byte for byte identical.

What does NOT get in, with its reason, because the temptation to widen this is
the only way to break it:

- **Generic vocabulary** («seguro», «formación», «registro», «requisitos»). It
  has a Spanish source and putting it here only puts English noise into
  questions that were already being answered well. Tried: with a wide
  dictionary, «¿qué seguro de responsabilidad civil necesito?» lost its best
  passage.
- **The acronyms that are already English** (SORA, PDRA, STS, LUC, ConOps, OSO,
  SAIL, VLOS, BVLOS). They travel the same in both languages, so translating
  them is spending tokens on repeating the query. They do appear as CONTEXT
  attached to a term that IS translated (`riesgo predefinido` → `predefined risk
  assessment PDRA`), which is where they help.

## How the lookup works, and why NEVER by substring

Accents and case are folded, and it matches by **word boundary** and from
longest to shortest. By substring, `evaluacion de riesgo` would eat half of
`evaluacion de riesgo predefinida` and the query would come out asking for the
wrong document — it is the lesson `spots.py` and `test_slug_impersonation.py`
already paid for on the other side, where `travesaesa` was a false positive over
a real company.

The substitution is PROGRESSIVE over the same string, so a long term consumes
its text and the short one never sees it again: `riesgo predefinido` does not
leave a stray `riesgo` behind that would also emit `risk assessment`.

## What is returned are the TERMS, not the translated query

Both shapes were measured against the same bench. Translating the query in place
—leaving the words that are not in the dictionary in Spanish— produces a mongrel
string that costs more (19,38 tokens per call against 14,44) and **on top of
that scores worse**: on «¿qué es el escenario estándar STS-01 y qué límites
tiene?» it went from finding two EASA documents to finding one. The loose terms
are the query one actually wants to run against the English half of the corpus,
and they drag no noise.
"""

from __future__ import annotations

import re
import unicodedata

#: Spanish term (already folded: lowercase and without accents) -> the
#: vocabulary EASA writes it with in the three documents of issue #36 and in
#: PDRA-S01.
#:
#: **Widening this is a decision, not maintenance.** Every new entry has to pass
#: the header's rule —authoritative source in English— and
#: `test_bilingual_corpus.py` measures that the control queries stay intact. An
#: entry about a topic with a Spanish source raises no error at all: what it
#: does is silently worsen the answers that were already working.
EASA_TERMS: dict[str, str] = {
    # --- Which regime it is, and how it is authorised -------------------------
    "categoria especifica": "specific category",
    "autorizacion operacional": "operational authorisation",
    "autorizacion de la operacion": "operational authorisation",
    "declaracion operacional": "operational declaration",
    "certificado de operador ligero": "light UAS operator certificate LUC",
    # --- SORA y PDRA ----------------------------------------------------------
    "evaluacion de riesgo operacional": "operational risk assessment SORA",
    "evaluacion del riesgo operacional": "operational risk assessment SORA",
    "evaluacion de riesgo predefinida": "predefined risk assessment PDRA",
    "evaluaciones de riesgo predefinidas": "predefined risk assessments PDRA",
    "riesgo predefinido": "predefined risk assessment PDRA",
    "riesgos predefinidos": "predefined risk assessments PDRA",
    "evaluacion de riesgo": "risk assessment",
    "evaluacion del riesgo": "risk assessment",
    # --- The SORA machinery ---------------------------------------------------
    "concepto de operaciones": "concept of operations ConOps",
    "concepto de la operacion": "concept of operations ConOps",
    "riesgo en tierra": "ground risk",
    "riesgo en el aire": "air risk",
    "clase de riesgo en tierra": "ground risk class GRC",
    "clase de riesgo en el aire": "air risk class ARC",
    "clase de riesgo": "risk class",
    "nivel de garantia e integridad": "assurance and integrity level SAIL",
    "nivel de garantia": "assurance level SAIL",
    "objetivo de seguridad operacional": "operational safety objective OSO",
    "objetivos de seguridad operacional": "operational safety objectives OSO",
    "area terrestre controlada": "controlled ground area",
    "zona terrestre controlada": "controlled ground area",
    "zona adyacente": "adjacent area",
    "densidad de poblacion": "population density",
    "poblacion en riesgo": "population at risk",
    "contencion": "containment",
    "mitigacion": "mitigation",
    "mitigaciones": "mitigations",
    "robustez": "robustness",
    # --- Standard scenarios and visual line of sight --------------------------
    # The standard scenario has a Spanish source (Reg. (UE) 2020/639) AND is
    # developed in Part B's English appendix, so it gets in: the question «cómo
    # se presenta» is answered only by the second one.
    "escenario estandar": "standard scenario",
    "escenarios estandar": "standard scenarios",
    "mas alla del alcance visual": "beyond visual line of sight BVLOS",
    "dentro del alcance visual": "visual line of sight VLOS",
    "alcance visual": "visual line of sight VLOS",
    # --- What Part B calls by its name ----------------------------------------
    "medios aceptables de cumplimiento": "acceptable means of compliance AMC",
    "material guia": "guidance material GM",
    "sobrevuelo de personas": "overflight of people",
    "aglomeraciones de personas": "assemblies of people",
}

#: From longest to shortest: `evaluacion de riesgo predefinida` has to beat
#: `evaluacion de riesgo`, or the query asks for the wrong document.
_BY_LENGTH: tuple[str, ...] = tuple(sorted(EASA_TERMS, key=len, reverse=True))


def fold(text: str) -> str:
    """Lowercase and without accents. `Categoría Específica` and `categoria
    especifica` are the same question and whoever types fast puts no accents."""
    normalised = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in normalised if unicodedata.category(c) != "Mn")


def english_terms(query: str) -> str | None:
    """The English vocabulary this query needs, or `None` if none.

    **`None` is the normal answer and it is what makes all of this cheap**: the
    caller has to be able to take exactly the path from before, with no second
    call to the provider and no second search. It does not return an empty
    string for the same reason — `""` gets embedded like anything else and would
    cost money for saying nothing.
    """
    remaining = fold(query)
    found: list[str] = []
    for spanish in _BY_LENGTH:
        pattern = rf"\b{re.escape(spanish)}\b"
        if re.search(pattern, remaining):
            english = EASA_TERMS[spanish]
            remaining = re.sub(pattern, english, remaining)
            if english not in found:
                found.append(english)
    return " ".join(found) if found else None
