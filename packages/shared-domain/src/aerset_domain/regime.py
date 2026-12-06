# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the norm SAYS about this flight's open-category regime.

Issue #235. Pure and clockless, like the permit engine: in go the weight, the
unit's class marking and whether somebody has CONFIRMED that the label is
physically on the airframe (#232); out comes the subcategory —the one
`permits.open_category` already calculates, not a second copy of its thresholds—
and the TEXTUAL citations of the articles that define it.

## The citations are CURATED constants, transcribed and verified by hand

The discipline is migration 0064's and it is this module's reason to exist: a
lead time or a legal assertion is not drafted by a model, and here the «model» is
whoever writes the code. Every `Citation` carries its reference, its URL, the date it
was contrasted and **the literal text**, transcribed from the official document.
What cannot be backed by a literal citation does not go in.

They were contrasted one by one on **2026-08-20** against EUR-Lex, over the
consolidated version in force `02019R0947 — ES — 01.05.2025 — 005.001`, read
through that same URI's HTML renderer. **And doing it changed one of them**: the
local corpus PDF (`ue/reg-2019-947-consolidado.pdf`) is consolidation `003.001`
of 05.08.2021 and gives article 20 with «antes del 1 de enero de **2023**»; the
one in force gives it with «**2024**» (amendment M4). Transcribing from the
corpus without opening EUR-Lex would have put an expired date into the paper that
gets shown to an inspector. The corpus is for SEARCHING; the source is the
official document.

## Article 22 is not printed, and that is a decision

It is the other transitional one and its own text closes it: «durante un período
transitorio que finalizará el 31 de diciembre de 2023». It is a closed window, so
printing it in the 2026 flight manual would be noise shaped like a norm. The LIVE
transitional one is article 20, which carries no end date but a condition on the
aircraft (placed on the market before 1 January 2024), and it is the one cited.

## And the GENERAL conditions of article 4 are not in either, yet

Article 4, paragraph 1, is the framework of the open category —visual line of
sight, 120 m, no dangerous goods, safe distance from people— and it is six points
worth having in the manual. They are not here because **they are not the
subcategory's regime**, which is what this issue cites, and because half a
citation of an article is worse than none: either the six points are transcribed
or none is. Of that article only point b) is used, the 25 kg threshold, which
does decide which regime applies. Whoever writes that block has to know one thing
before starting: point c) contains the word «garantiza» —«el piloto a distancia
garantiza que…», i.e. the obligation of whoever flies— and `test_no_promises.py`
chases it as if it were a guarantee of OURS. It is a false positive over a
literal citation, and it has to be resolved by looking at the guard, not by
rewriting the norm.

## What this module does NOT assert

It does not say this flight may be made. It says which regime corresponds to this
aircraft by its weight and its marking, what that regime demands according to the
norm's text, and since when we have verified it. The airspace, the protected
areas, the night and the operator's paperwork are decided by other modules and
the manual prints them separately.
"""

from dataclasses import dataclass
from datetime import date

from aerset_domain.permits.open_category import open_category_profile

#: Where the text that gets transcribed lives. It is the URL that gets PRINTED,
#: so it is chosen by length too: it fits on one monospaced line of the PDF, and
#: `test_flight_manual.py` checks that with arithmetic — `Sheet._wrap` breaks
#: on spaces and a URL has none, so a long URL runs off the right margin without
#: giving any error.
EURLEX_947 = "https://eur-lex.europa.eu/legal-content/ES/TXT/?uri=CELEX:02019R0947-20250501"

#: The specific consolidation every word comes from. It goes PRINTED beside the
#: source: «Reglamento (UE) 2019/947» on its own does not identify a text, because
#: that regulation carries four amendments and one of them moves precisely the
#: date of article 20.
VINTAGE_947 = "versión consolidada 01.05.2025 (005.001)"

#: When each citation was contrasted against the source. A single date because it
#: was a single reading session; the day one of them is reviewed on its own, that
#: citation takes its own and this constant stops holding for all of them.
REVIEWED = date(2026, 8, 20)


@dataclass(frozen=True)
class Citation:
    """A LITERAL fragment of a norm, with where it comes from and when it was read.

    `text` is transcribed; it is not summarised, not modernised and not
    corrected. If something needs explaining, it is explained OUTSIDE the
    citation: the moment a citation carries a comma of ours it stops being a
    citation.
    """

    #: How it is named in front of a person: «Reg. (UE) 2019/947 · UAS.OPEN.030,
    #: punto 1». It is what somebody will look for if they want to read it whole.
    reference: str
    #: The text, as it is.
    text: str
    source_url: str = EURLEX_947
    reviewed_at: date = REVIEWED
    vintage: str = VINTAGE_947

    @property
    def provenance(self) -> str:
        """The provenance line that gets printed below the citation."""
        return f"EUR-Lex · {self.vintage} · verificado el {self.reviewed_at.strftime('%d/%m/%Y')}"


#: Article 20: the LIVE transitional regime of the open category, and the only
#: regime the norm recognises for an aircraft with no class marking.
ART_20 = Citation(
    reference="Reg. (UE) 2019/947 · artículo 20",
    text=(
        "Los tipos de UAS en el sentido de la Decisión 768/2008/CE del Parlamento Europeo y del "
        "Consejo que no sean conformes con el Reglamento Delegado (UE) 2019/945 y que no sean de "
        "fabricación privada podrán seguir utilizándose en las condiciones indicadas a "
        "continuación si han sido introducidos en el mercado antes del 1 de enero de 2024: "
        "a) en la subcategoría A1, tal como se define en la parte A del anexo, siempre que la masa "
        "máxima de despegue de la aeronave no tripulada sea inferior a 250 g, incluida la carga "
        "útil; b) en la subcategoría A3, tal como se define en la parte A del anexo, siempre que "
        "la masa máxima de despegue de la aeronave no tripulada sea inferior a 25 kg, incluidos el "
        "carburante y la carga útil."
    ),
)

#: UAS.OPEN.020, point 1 — the A1 condition for a class C1 aircraft, which is
#: point 5, letter d), of that same section.
OPEN_020_1 = Citation(
    reference="Reg. (UE) 2019/947 · UAS.OPEN.020, punto 1 (subcategoría A1)",
    text=(
        "en el caso de las aeronaves no tripuladas a las que se hace referencia en el punto 5, "
        "letra d), se realizarán de forma que el piloto a distancia de la aeronave no la haga "
        "volar por encima de concentraciones de personas y prevea razonablemente que no la hará "
        "volar por encima de ninguna persona no participante; en caso de vuelo inesperado por "
        "encima de personas no participantes, el piloto a distancia reducirá al mínimo posible el "
        "tiempo durante el cual la aeronave no tripulada vuele por encima de estas personas"
    ),
)

#: UAS.OPEN.020, point 2 — the A1 condition for point 5, letters a), b) and c):
#: private build below 250 g, aircraft covered by article 20, and C0 marking.
OPEN_020_2 = Citation(
    reference="Reg. (UE) 2019/947 · UAS.OPEN.020, punto 2 (subcategoría A1)",
    text=(
        "en el caso de las aeronaves no tripuladas a las que se hace referencia en el punto 5, "
        "letras a), b) y c), se realizarán de tal manera que el piloto a distancia de la aeronave "
        "pueda hacerla volar por encima de personas no participantes, pero nunca la hará volar por "
        "encima de concentraciones de personas"
    ),
)

#: UAS.OPEN.030, point 1 — the A2 distance, with its low-speed exception and the
#: three things the norm requires assessing before using it.
OPEN_030_1 = Citation(
    reference="Reg. (UE) 2019/947 · UAS.OPEN.030, punto 1 (subcategoría A2)",
    text=(
        "se realizarán de forma que la aeronave no tripulada no vuele por encima de personas no "
        "participantes y las operaciones del UAS se lleven a cabo a una distancia horizontal "
        "segura de al menos 30 m de ellas; el piloto a distancia podrá reducir la distancia de "
        "seguridad horizontal hasta un mínimo de 5 m de una persona no participante cuando utilice "
        "una aeronave no tripulada con una función activa de modo de baja velocidad y tras evaluar "
        "la situación en lo que concierne a: a) las condiciones meteorológicas; b) las prestaciones "
        "de la aeronave no tripulada; c) el aislamiento de la zona sobrevolada"
    ),
)

#: UAS.OPEN.040, point 1 — the condition about people in A3.
OPEN_040_1 = Citation(
    reference="Reg. (UE) 2019/947 · UAS.OPEN.040, punto 1 (subcategoría A3)",
    text=(
        "se realizarán en una zona en la que el piloto a distancia prevea razonablemente que no se "
        "pondrá en peligro a ninguna persona no participante dentro del espacio en el que vuele la "
        "aeronave no tripulada durante todo el período de la operación de UAS"
    ),
)

#: UAS.OPEN.040, point 2 — the 150 m, which is the number somebody is going to
#: transcribe from this sheet.
OPEN_040_2 = Citation(
    reference="Reg. (UE) 2019/947 · UAS.OPEN.040, punto 2 (subcategoría A3)",
    text=(
        "se realizarán a una distancia horizontal segura, de un mínimo de 150 m, de zonas "
        "residenciales, comerciales, industriales o recreativas"
    ),
)

#: Article 4, paragraph 1, letter b) — the ceiling of the open category. It is the
#: only letter of that paragraph that decides a REGIME; see the module header.
ART_4_1_B = Citation(
    reference="Reg. (UE) 2019/947 · artículo 4, apartado 1, letra b)",
    text=("la masa máxima de despegue de la aeronave no tripulada es inferior a 25 kg"),
)

#: Article 5, paragraph 1 — what the norm says when the flight falls outside the
#: open category.
ART_5_1 = Citation(
    reference="Reg. (UE) 2019/947 · artículo 5, apartado 1 (categoría específica)",
    text=(
        "Cuando no se cumpla uno de los requisitos establecidos en el artículo 4 o en la parte A "
        "del anexo, el operador de UAS deberá solicitar una autorización operacional, de "
        "conformidad con el artículo 12, a la autoridad competente del Estado miembro en el que "
        "esté registrado"
    ),
)

#: Article 4, paragraph 1, point e): the open category's 120 m. Transcribed for the
#: shoot's 3D view (#292), which draws that ceiling as a reference plane and serves
#: this text beside it — read on 2026-09-23 from the same consolidation as the
#: rest (01.05.2025, the Publications Office's cellar in Spanish), so the module's
#: single `REVIEWED` date would not be true of it and it carries its own.
#: `scene3d.OPEN_CATEGORY_CEILING_M` is the NUMBER the drawing uses, and
#: `test_scene3d.py` checks that this text says the same one.
ART_4_1_E = Citation(
    reference="Reg. (UE) 2019/947 · artículo 4, apartado 1, letra e)",
    text=(
        "durante el vuelo, la aeronave no tripulada no se alejará más de 120 m del punto más "
        "próximo de la superficie terrestre, salvo cuando sobrevuele un obstáculo, tal como se "
        "especifica en la parte A del anexo"
    ),
    reviewed_at=date(2026, 9, 23),
)

#: All the curated ones, so that a test can walk them without anybody having to
#: remember to add the new one to a list separate from the one above.
CITATIONS: tuple[Citation, ...] = (
    ART_20,
    OPEN_020_1,
    OPEN_020_2,
    OPEN_030_1,
    OPEN_040_1,
    OPEN_040_2,
    ART_4_1_B,
    ART_4_1_E,
    ART_5_1,
)


@dataclass(frozen=True)
class CitedRegime:
    """The flight manual's regime block, already decided and already cited."""

    #: What `open_category_profile` returns, unrewritten: «Por marcado C2, el
    #: régimen que aplica es A2 o A3 · 30 m de personas en A2».
    summary: str
    #: `("A1",)`, `("A2", "A3")`… Empty = the flight falls outside the open category.
    subcategories: tuple[str, ...]
    #: The marking exactly as recorded in the inventory. `None` = none noted.
    class_marking: str | None
    #: Whether somebody has confirmed the label is on the airframe (#232).
    marking_confirmed: bool
    #: `False` when the regime does NOT rest on a class: no marking, or one noted
    #: and unconfirmed. Then article 20's transitional regime rules and the manual
    #: says so instead of asserting a class regime.
    rests_on_the_class: bool
    #: The articles, in the order they are read.
    citations: tuple[Citation, ...]
    #: The adviser line that accompanies the block: what falls outside this.
    note: str


#: What this block does NOT look at, said where it is read and not in a comment.
#: It always goes, including when the marking is confirmed: the subcategory's
#: regime is one of the four things that decide a flight, and the other three have
#: their own section in the manual.
SCOPE_NOTE = (
    "Este bloque solo mira el peso y el marcado de clase de la aeronave. No mira el espacio "
    "aéreo sobre el punto, ni los espacios protegidos, ni la noche, ni el papeleo del operador: "
    "eso va en sus propias secciones. Contrasta el régimen con la norma antes de volar."
)

#: And the one that replaces the previous one when the class cannot be asserted.
#: It names the gap and the action that closes it, instead of leaving the block
#: silent.
UNCONFIRMED_MARKING_NOTE = (
    "El marcado de clase que consta en el inventario no lo ha confirmado nadie sobre el aparato, "
    "así que el manual no afirma un régimen de clase: describe el que la norma prevé para un UAS "
    "no conforme, que es el del artículo 20 y lleva su propia condición sobre la fecha de "
    "introducción en el mercado. Confirma la etiqueta desde la ficha del aparato, o comprueba esa "
    "condición. " + SCOPE_NOTE
)

#: And the one for the aircraft that simply carries no label. Same regime and a
#: different action: here there is nothing to confirm, there is a condition to
#: check.
NO_MARKING_NOTE = (
    "Este aparato consta sin marcado de clase, así que el régimen que la norma le reconoce es el "
    "transitorio del artículo 20, con su condición sobre la fecha de introducción en el mercado. "
    "Comprueba esa condición contra la documentación del fabricante. " + SCOPE_NOTE
)


def cited_regime(
    weight_g: int | None,
    eas_class: str | None,
    *,
    marking_confirmed: bool,
    has_camera: bool = True,
) -> CitedRegime | None:
    """This aircraft's regime, with the articles that say it.

    Returns `None` when there is no weight: without that number there is no
    subcategory to name, and the manual prints the gap instead of an invented
    regime.

    **An unconfirmed class does NOT assert a class regime.** It is #232's rule
    carried all the way to the paper: `equipment.eas_class` may carry a `C0`
    inherited from the catalogue, which describes that model's current production
    and not this unit. Without `class_label_confirmed_at` the class is dropped and
    the regime is calculated as that of an unmarked aircraft — which is the
    transitional one, and which **fails closed in both directions**: below 250 g
    article 20 enables the same as a C0, and above it falls to A3.

    The subcategory is not calculated here: it is calculated by
    `open_category_profile`, which is where the thresholds have lived since before
    this issue. What this module decides is WHICH CLASS gets passed to it and
    which articles accompany the answer.
    """
    marking = (eas_class or "").upper()
    # `LEGACY` and `None` are the same fact written twice (see `catalog.py`);
    # here both mean «no label» and therefore article 20's regime.
    unmarked = marking in {"", "LEGACY"}
    rests_on_the_class = not unmarked and marking_confirmed

    profile = open_category_profile(
        weight_g,
        eas_class if rests_on_the_class else None,
        has_camera=has_camera,
    )
    if profile is None:
        return None

    citations: list[Citation] = []
    if not profile.subcategories:
        # Outside the open category by weight. What the norm says is where the
        # ceiling is and what applies on the other side, and neither of the two is
        # a verdict about this flight.
        citations = [ART_4_1_B, ART_5_1]
    else:
        if not rests_on_the_class:
            # The transitional one goes FIRST: it is what places this aircraft in
            # a subcategory, and without it the conditions below do not apply.
            citations.append(ART_20)
        if "A1" in profile.subcategories:
            # C1 is point 5, letter d), and its condition is point 1; everything
            # else that lands in A1 —C0, private build and article 20, letter a)—
            # are letters a), b) and c), i.e. point 2.
            citations.append(OPEN_020_1 if marking == "C1" and rests_on_the_class else OPEN_020_2)
        if "A2" in profile.subcategories:
            citations.append(OPEN_030_1)
        if "A3" in profile.subcategories:
            citations.extend((OPEN_040_1, OPEN_040_2))

    if rests_on_the_class:
        note = SCOPE_NOTE
    elif unmarked:
        note = NO_MARKING_NOTE
    else:
        note = UNCONFIRMED_MARKING_NOTE

    return CitedRegime(
        summary=profile.summary,
        subcategories=tuple(profile.subcategories),
        class_marking=eas_class or None,
        marking_confirmed=marking_confirmed,
        rests_on_the_class=rests_on_the_class,
        citations=tuple(citations),
        note=note,
    )
