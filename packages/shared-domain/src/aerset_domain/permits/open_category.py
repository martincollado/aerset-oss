# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which *open*-category regime a given drone falls under in Spain/EASA.

Pure and deterministic, derived only from the drone's weight and EASA class
marking — the same facts the permit engine keys on. This is the "which regime
applies to this aircraft (city vs countryside) and what does that regime demand"
summary, computed once per model, never hand-authored per model. It is planning
guidance, NOT legal advice; the AESA sources in the corpus are the authority.

## The copy names the REGIME, it never grants permission (issue #223)

This module used to headline a sub-250 g drone with «puedes volar en ciudad» and
close a C1 with «Campo: sin problema». Both are sentences of *ours* about a
concrete aircraft, printed on the catalogue screen a pilot reads before flying —
and the same screen carries «no es asesoramiento legal» four centimetres below,
so the page contradicted itself in writing.

What the code knows is exactly what its own thresholds say: which subcategory
this weight and this class marking fall into, and what that subcategory demands.
That can be stated whole. What it does not know — and what no rewording can add —
is the airspace over the point, the protected areas, the night, the operator's
paperwork or the operation itself. So the copy says the regime and its demands,
never «sí», never «puedes», never «sin problema»; the screen that prints it says
out loud what the summary does not cover.

Thresholds (EASA open category):
  < 250 g            → A1, may fly over/near people (never crowds)
  C1 (< 900 g)       → A1, but not intentionally over uninvolved people
  C2 (< 4 kg)        → A2 at 30 m from people (5 m low-speed), or A3
  C3/C4/legacy ≥250g → A3 only, 150 m from residential/commercial/industrial/recreational
  ≥ 25 kg            → outside the open category (specific/certified)
"""

from dataclasses import dataclass

from aerset_domain.enums import Environment

_OPEN_CATEGORY_MAX_G = 25_000

#: The three open-category subcategories, and the word for «the open category
#: does not reach this operation» — which is what RD 517/2024 art. 8.2 calls
#: «específica» and what an urban flight with an A3-only aircraft falls into.
SUBCATEGORY_A1 = "A1"
SUBCATEGORY_A2 = "A2"
SUBCATEGORY_A3 = "A3"
OUTSIDE_OPEN_CATEGORY = "SPECIFIC"


@dataclass(frozen=True)
class OpenCategoryProfile:
    summary: str  # one-line headline
    subcategories: list[str]  # e.g. ["A2", "A3"]
    city: str  # near people / built-up areas
    field: str  # open countryside
    requirements: list[str]  # human-readable, Spanish


_REG = "Registro de operador AESA"
_CERT_A1A3 = "Certificado de piloto A1/A3"
_CERT_A2 = "Certificado de piloto A2"
_DRI = "Identificación remota directa (DRI)"
#: Only where RD 517/2024 art. 8.2 puts it: «a) En la categoría “abierta”, dentro
#: de subcategoría A2; b) En la categoría “específica”, en cualquier modalidad; o
#: c) En la categoría “certificada”». Until wave 92 this line said «(uso
#: comercial)» and hung off the C1 and the A3-only profiles too, i.e. off
#: subcategories the article exempts — the same error the catalogue rule made.
_RC = "Seguro de responsabilidad civil (obligatorio en A2, art. 8 del RD 517/2024)"


def open_category_profile(
    weight_g: int | None, eas_class: str | None, *, has_camera: bool = True
) -> OpenCategoryProfile | None:
    """Return the open-category profile for a drone, or None if weight unknown."""
    if weight_g is None:
        return None

    cls = (eas_class or "").upper()
    # Registration is required at ≥250 g or when it carries a camera/sensor.
    reg = [_REG] if (weight_g >= 250 or has_camera) else []

    if weight_g >= _OPEN_CATEGORY_MAX_G:
        return OpenCategoryProfile(
            summary="Por encima de 25 kg el régimen ya no es el de categoría abierta",
            subcategories=[],
            city="Ciudad: la categoría abierta no alcanza a este peso, así que sus subcategorías "
            "no describen este vuelo.",
            field="Requiere categoría específica (autorización o STS) o certificada.",
            requirements=[_REG, "Autorización operacional (categoría específica)"],
        )

    if weight_g < 250:
        return OpenCategoryProfile(
            summary="Por peso, el régimen que aplica es la subcategoría A1",
            subcategories=["A1"],
            city="Ciudad: el régimen es A1, que no ampara sobrevolar a personas ajenas y prohíbe "
            "las aglomeraciones.",
            field="Campo: A1 no añade distancias mínimas a zonas urbanizadas.",
            requirements=[
                *reg,
                "Certificado de piloto: A1 por debajo de 250 g no lo exige; la referencia es el "
                "manual del fabricante",
            ],
        )

    if cls == "C1":
        return OpenCategoryProfile(
            summary="Por peso y marcado C1, el régimen que aplica es la subcategoría A1",
            subcategories=["A1"],
            city="Ciudad: el régimen es A1, que no ampara sobrevolar intencionadamente a personas "
            "ajenas ni acercarse a aglomeraciones.",
            field="Campo: A1 no añade distancias mínimas a zonas urbanizadas.",
            # No insurance line: a C1 flies A1, and art. 8.2 names A2, the
            # specific and the certified categories — not A1.
            requirements=[*reg, _CERT_A1A3, _DRI],
        )

    if cls == "C2":
        return OpenCategoryProfile(
            summary="Por marcado C2, el régimen que aplica es A2 o A3 · 30 m de personas en A2",
            subcategories=["A2", "A3"],
            city="Cerca de personas: A2, a 30 m de personas ajenas (5 m en modo baja velocidad).",
            field="Campo: A3, a 150 m de zonas residenciales, comerciales, industriales o "
            "recreativas.",
            requirements=[*reg, f"{_CERT_A2} (para A2) o {_CERT_A1A3} (para A3)", _DRI, _RC],
        )

    # C3, C4 or legacy ≥250 g without a class marking: A3 only.
    dri = [_DRI] if cls in {"C3"} else []
    return OpenCategoryProfile(
        summary="El régimen que aplica es la subcategoría A3 · a 150 m de zonas urbanizadas",
        subcategories=["A3"],
        city="Ciudad: A3 no ampara el vuelo en zona urbanizada — exige 150 m de separación y "
        "ninguna persona ajena cerca.",
        field="Campo: A3, a 150 m de zonas residenciales, comerciales, industriales o recreativas.",
        # No insurance line in A3 (art. 8.2 again); the urban flight this profile
        # does not cover is a specific-category one, and THAT carries it.
        requirements=[*reg, _CERT_A1A3, *dri],
    )


def operation_subcategories(
    weight_g: int | None, eas_class: str | None, environment: Environment | str | None
) -> tuple[str, ...] | None:
    """The subcategories THIS OPERATION may fall under, for the engine's `subcategory` key.

    Pure. `None` when the aircraft is unknown (weight `None`), and then the engine
    fails closed: every rule conditioned on the subcategory applies. It is the
    answer to the owner's screenshot of 2026-09-17 — a 249 g C0 in A1 being told it
    needs the insurance that RD 517/2024 art. 8.2 reserves for A2, the specific and
    the certified categories — so it is the PROFILE's subcategories and one step
    more, the environment:

    * Outside the open category (≥ 25 kg): `("SPECIFIC",)`. Art. 8.2 says
      «específica, en cualquier modalidad», and the certified category is the same
      obligation, so one word carries both here.
    * URBAN: A1 stays A1 (it never covered crowds, but it covers a built-up area);
      a C2 can only be A2 there (A3 demands 150 m from residential, commercial,
      industrial or recreational areas, which is what «urban» means); and an
      A3-only aircraft — C3, C4 or an unmarked one over 250 g — cannot fly the open
      category there at all, so the operation is `("SPECIFIC",)`. This is the
      reading `SPECIFIC_CATEGORY_DECL` already writes in its own description.
    * Anywhere else: the profile's subcategories as they are. A C2 comes out
      `("A2", "A3")` and the engine matches on ANY of them, which is the closed side:
      the operator who keeps 150 m and flies A3 owes no insurance under art. 8.2,
      and is told about it anyway — advising more is the failure mode without a
      downside.

    **What this cannot express, said here instead of discovered**: art. 8.1 insures
    every aircraft of 20 kg or more under Reg. (CE) 785/2004, open category
    included. A 20-25 kg aircraft flying A3 in the countryside comes out `("A3",)`
    and the insurance rule does not fire. No row of the catalogue is in that band
    (the heaviest is well under it and C4's ceiling is 25 kg), so today the gap is
    not reachable from the catalogue; it is reachable from a hand-typed weight, and
    the rule's description quotes 8.1 for exactly that reader.
    """
    profile = open_category_profile(weight_g, eas_class)
    if profile is None:
        return None
    if not profile.subcategories:
        return (OUTSIDE_OPEN_CATEGORY,)
    env = environment.value if isinstance(environment, Environment) else environment
    if env == Environment.URBAN.value:
        if SUBCATEGORY_A1 in profile.subcategories:
            return (SUBCATEGORY_A1,)
        if SUBCATEGORY_A2 in profile.subcategories:
            return (SUBCATEGORY_A2,)
        return (OUTSIDE_OPEN_CATEGORY,)
    return tuple(profile.subcategories)
