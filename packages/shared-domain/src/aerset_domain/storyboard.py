# SPDX-License-Identifier: AGPL-3.0-or-later
"""The storyboard: what gets filmed in each shot, and how the sketch is asked of a model.

## Why this is not a generic storyboard

A storyboard in any tool has a frame, a description and an order. This one also
carries **where it is filmed from, the shot size and the camera movement**, and
that is not decoration: they are the fields that turn a pretty drawing into a
shooting instruction. «Órbita a 80 m» tells the pilot what to do, tells the model
how to frame it, and —the day it crosses with the flight plan— says how much
battery it costs.

And a shoot is not only aerial shots: there are shots from a car, handheld and
with a mounted action camera. The first version of this put «AERIAL DRONE SHOT»
in every prompt, so «somebody turns off the alarm clock at 6 in the morning» came
out seen from eighty metres.

The vocabularies live here for the same reason as `spots.py`'s: the web renders
them, the API validates them and the generator reads them. One single list,
imported by all three, is the only way they do not come apart.

## The prompt is domain, it is not I/O

`build_sketch_prompt` is a pure function: the frame goes in, the text comes out.
It is here and not inside the Gemini client so it can be tested without spending
money — every real call costs about four cents, so a change of prompt cannot need
a card in order to be verified.

## What was learnt by actually calling the model (2026-08-05)

- **It is asked in English even though the product speaks Spanish.** The person's
  text travels inside as it is, but the style and framing instructions go in
  English because that is where these models are best trained.
- **The text has to be forbidden explicitly.** Without `no text, no lettering`,
  invented captions appear inside the drawing, and a storyboard with fake
  lettering reads as if it said something.
- **The result comes out better asking for pencil and black and white.** It is
  not an aesthetic preference: a sketch that looks like a finished render invites
  showing it to the client as if it were the photograph, and this is working
  material.
"""

from __future__ import annotations

# ────────────────────────────────────────────────────────── vocabularies ──
# Stable slug on the left, what a person reads on the right. Renaming the label
# is copy; renaming the slug is a migration.

#: The shot size. The scale is the one of the audiovisual language of always,
#: because whoever hires a shoot already speaks it and we are not going to invent
#: another.
SHOT_TYPES: dict[str, str] = {
    "gran_plano_general": "Gran plano general",
    "plano_general": "Plano general",
    "plano_conjunto": "Plano conjunto",
    "plano_entero": "Plano entero",
    "plano_medio": "Plano medio",
    "primer_plano": "Primer plano",
    "plano_detalle": "Plano detalle",
}

#: How each shot size translates into the model's request. Kept apart from the
#: label because they are two languages and two audiences: one is read by a
#: person on screen and the other is given to a model trained in English.
_SHOT_IN_ENGLISH: dict[str, str] = {
    "gran_plano_general": "extreme wide establishing shot, subject tiny in a vast landscape",
    "plano_general": "wide shot, full landscape with the subject clearly placed",
    "plano_conjunto": "medium wide shot framing a group and its surroundings",
    "plano_entero": "full shot, subject head to toe",
    "plano_medio": "medium shot, subject from the waist up",
    "primer_plano": "close-up",
    "plano_detalle": "extreme close-up on a single detail",
}

#: WHERE IT IS FILMED FROM. It is the field that decides the drawing's whole
#: point of view, and it exists because the first version put «AERIAL DRONE SHOT»
#: in EVERY prompt — a drone product, yes, but a shoot is not only aerial shots.
#: «A car along the road while we chase it» is filmed from another car, and
#: «somebody turns off the alarm clock at 6 in the morning» is filmed a hand's
#: breadth from a bedside table. With the aerial one fixed, those two came out
#: seen from 80 m.
#:
#: It is independent of the GEAR on purpose: the storyboard is made before
#: deciding whether that shot is filmed by the Action or the Pocket, and forcing
#: a camera to be chosen in order to draw would put the cart before the horse.
SHOT_SOURCES: dict[str, str] = {
    "dron": "Dron (aéreo)",
    "mano": "Cámara en mano",
    "gimbal": "Gimbal / estabilizador",
    "tripode": "Trípode (fijo)",
    "vehiculo": "Desde vehículo en movimiento",
    "accion": "Cámara de acción montada",
}

_SOURCE_IN_ENGLISH: dict[str, str] = {
    "dron": "AERIAL DRONE SHOT",
    "mano": "handheld camera shot at eye level, subtle natural shake",
    "gimbal": "gimbal-stabilised shot at eye level, smooth glide",
    "tripode": "locked-off tripod shot, perfectly still frame",
    "vehiculo": "shot from a moving vehicle travelling alongside the subject",
    "accion": "wide-angle action camera mounted on the subject, immersive point of view",
}


#: Only the drone flies, so only there does an altitude make sense. It is used by
#: the API —so an absurd altitude is not stored— and by the web, which hides the
#: field.
def flies(shot_source: str | None) -> bool:
    """Does this point of view have a flight altitude?"""
    return shot_source == "dron"


#: The CAMERA's movement, whether it flies or not.
#:
#: It used to be called `DRONE_MOVES` and that was half a lie: orbit, push in,
#: pull out, lateral and tracking are camera movements of always, and only the
#: top-down one and the vocabulary made them sound like a drone. Renamed and
#: widened with the ones that were missing for the ground.
#:
#: It is still a short list on purpose: it is not the catalogue of everything a
#: camera can do, they are the movements that really get planned. A long list
#: ends up being a dropdown nobody reads.
CAMERA_MOVES: dict[str, str] = {
    "estatico": "Estático (hover)",
    "orbita": "Órbita alrededor del sujeto",
    "revelacion": "Revelación (subir o avanzar y descubrir)",
    "avance": "Avance frontal (dolly in)",
    "retroceso": "Retroceso (dolly out)",
    "lateral": "Travelling lateral",
    "ascenso": "Ascenso vertical",
    "descenso": "Descenso vertical",
    "cenital": "Cenital descendente (top-down)",
    "seguimiento": "Seguimiento del sujeto",
    "paneo": "Paneo horizontal",
    "tilt": "Tilt vertical",
    "hombro": "Travelling a hombro",
    "zoom": "Zoom",
}

_MOVE_IN_ENGLISH: dict[str, str] = {
    "estatico": "static hover, locked-off frame",
    "orbita": "slow orbit around the subject",
    "revelacion": "reveal: rising and pushing forward to uncover the scene",
    "avance": "slow forward dolly toward the subject",
    "retroceso": "slow backward dolly away from the subject",
    "lateral": "lateral tracking move",
    "ascenso": "vertical ascent, camera looking ahead",
    "descenso": "vertical descent toward the subject",
    "cenital": "top-down bird's eye view looking straight down",
    "seguimiento": "tracking the subject from behind",
    "paneo": "horizontal pan",
    "tilt": "vertical tilt",
    "hombro": "shoulder-mounted travelling shot, walking with the subject",
    "zoom": "zoom on the subject",
}

#: The LENS of each kind of gear, which is the only thing about the gear that is
#: seen in the drawing.
#:
#: A shot filmed with an action camera and the same shot with a Pocket do not
#: look alike: the first is ultra wide angle and curves straight lines; the
#: second is stabilised and frames far tighter. And an FPV is not one more drone
#: — it flies right up against obstacles, with an enormous wide angle and a bank
#: a stabilised drone never has.
#:
#: This does NOT decide the point of view, which `shot_source` already decides.
#: It only adds the lens's character.
_LENS_BY_CATEGORY: dict[str, str] = {
    "DRONE_STAB": "shot on a stabilised camera drone, clean level horizon, wide 24mm-equivalent lens",
    "DRONE_FPV": (
        "shot on an FPV racing drone: ultra-wide fisheye lens with barrel distortion, "
        "banked dynamic angle, flying fast and close to obstacles"
    ),
    "CAMERA": "shot on a compact camera, wide lens",
}

#: Refined by MODEL, when the name says it unambiguously.
#:
#: It is a heuristic over the name and it is declared as such: the `CAMERA`
#: category puts an Action and a Pocket in the same bag, and optically they are
#: different things. A model that matches nothing falls back to its category's
#: sentence, which is generic but is not FALSE — which is what matters: better to
#: say less than to say something wrong about the lens.
_LENS_HINTS: tuple[tuple[str, str], ...] = (
    (
        "action",
        "shot on an ultra-wide action camera, 150-degree field of view with visible "
        "barrel distortion, immersive and close to the subject",
    ),
    (
        "pocket",
        "shot on a small gimbal-stabilised pocket camera, smooth glide, natural wide "
        "field of view without distortion",
    ),
    ("avata", _LENS_BY_CATEGORY["DRONE_FPV"]),
)


def lens_phrase(category: str | None, model: str | None) -> str | None:
    """How what that gear films looks, or `None` if it is not known.

    `None` and not a default sentence: with no gear chosen the prompt says
    nothing about the lens, and that is correct. Making up «standard lens» would
    be adding noise to a drawing that did not ask for it.
    """
    if model:
        minuscula = model.lower()
        for clave, frase in _LENS_HINTS:
            if clave in minuscula:
                return frase
    return _LENS_BY_CATEGORY.get(category or "")


#: Time of day, which in aerial filming decides the whole picture.
TIMES_OF_DAY: dict[str, str] = {
    "amanecer": "Amanecer",
    "mañana": "Mañana",
    "mediodia": "Mediodía",
    "tarde": "Tarde",
    "hora_dorada": "Hora dorada",
    "atardecer": "Atardecer",
    "noche": "Noche",
}

_TIME_IN_ENGLISH: dict[str, str] = {
    "amanecer": "at dawn, low warm light",
    "mañana": "in morning light",
    "mediodia": "at midday, hard overhead light",
    "tarde": "in afternoon light",
    "hora_dorada": "during golden hour, long shadows",
    "atardecer": "at sunset",
    "noche": "at night",
}

VOCABULARIES: dict[str, dict[str, str]] = {
    "shot_sources": SHOT_SOURCES,
    "shot_types": SHOT_TYPES,
    "camera_moves": CAMERA_MOVES,
    "times_of_day": TIMES_OF_DAY,
}


def unknown_terms(field: str, values: list[str] | str | None) -> list[str]:
    """The slugs that do not exist in their vocabulary. Empty if all is well.

    An invented term breaks nothing visible: it is stored, it matches no filter
    and it disappears from the searches that ought to find it. That is why it is
    rejected on the way in instead of being discovered months later.
    """
    if values is None:
        return []
    lista = [values] if isinstance(values, str) else values
    catalogo = VOCABULARIES.get(field, {})
    return [v for v in lista if v not in catalogo]


# ─────────────────────────────────────────────────────────── the prompt ──

#: The style, and why it is ALWAYS the same.
#:
#: Twelve frames have to look like the same film. Leaving the style at the mercy
#: of whatever each person writes in their description would give a storyboard
#: where the first is an oil painting and the fourth a 3D render, and then the
#: storyboard stops telling a story and becomes a gallery.
#:
#: Black and white in pencil is not a preference: a sketch that looks like a
#: finished photograph ends up being shown to the client as if it were one, and
#: this is working material. Looking like a drawing is part of telling the truth.
_STYLE = (
    "Black and white pencil storyboard sketch on paper, cinematic 16:9 frame "
    "with a drawn border, loose confident lines, tonal shading, "
    "no colour, no text, no lettering, no logos, no watermarks"
)


def build_sketch_prompt(
    *,
    description: str,
    shot_source: str | None = None,
    shot_type: str | None = None,
    camera_move: str | None = None,
    time_of_day: str | None = None,
    altitude_m: int | None = None,
    location: str | None = None,
    gear_category: str | None = None,
    gear_model: str | None = None,
) -> str:
    """The text sent to the model for one frame.

    The person's description goes in as it is and in their language: it is what
    they want to see, and translating or rewriting it would be deciding for them.
    Everything around it —framing, movement, light, style— is added in English,
    which is where these models understand composition instructions best.

    The order matters: first that it is an AERIAL shot, because that is what
    radically changes the point of view and the first thing the model has to fix.
    """
    partes: list[str] = [_STYLE + "."]

    # The point of view goes FIRST because it is what changes the drawing most:
    # the same scene seen from a drone at 80 m and from a hand's breadth away
    # from a bedside table look nothing alike. With no source chosen nothing is
    # said instead of assuming it flies — assuming aerial is precisely the
    # failure this field came to fix.
    if shot_source and (vista := _SOURCE_IN_ENGLISH.get(shot_source)):
        if flies(shot_source) and altitude_m:
            vista += f" from {altitude_m} metres altitude"
        partes.append(vista + ".")

    if shot_type and (ingles := _SHOT_IN_ENGLISH.get(shot_type)):
        partes.append(f"Framing: {ingles}.")
    if camera_move and (ingles := _MOVE_IN_ENGLISH.get(camera_move)):
        partes.append(f"Camera movement: {ingles}.")
    if time_of_day and (ingles := _TIME_IN_ENGLISH.get(time_of_day)):
        partes.append(f"Lighting: {ingles}.")
    # The lens goes AFTER the framing and the movement: it qualifies how what is
    # already decided looks, it decides nothing on its own.
    if lente := lens_phrase(gear_category, gear_model):
        partes.append(lente + ".")
    if location:
        partes.append(f"Location: {location}.")

    partes.append(f"Scene: {description.strip()}")
    return " ".join(partes)


#: How many frames the banner reads (#311). Enough to say what the film is about;
#: past that the prompt is a list the model averages into mush.
BANNER_SCENES = 6

_BANNER_STYLE = (
    "Black and white pencil storyboard illustration on paper, a single wide "
    "panoramic banner in landscape orientation (21:9), cinematic composition, "
    "loose confident lines, tonal shading, no colour, no text, no lettering, "
    "no logos, no watermarks, no frame borders, no split panels"
)


def build_banner_prompt(
    *,
    title: str,
    logline: str | None = None,
    scenes: list[str] | None = None,
    locations: list[str] | None = None,
) -> str:
    """The text for ONE image that sums a whole storyboard up (issue #311).

    The same pencil style as the frames, so the banner reads as part of the
    board, but a single panoramic scene and not a grid of panels — the model
    draws a contact sheet when it is handed several scenes and not told
    otherwise. «Landscape orientation» is said in those words: the blog covers
    learned that «vertical» in a scene description turns the image round.
    The person's words go in as they are and in their language.
    """
    parts: list[str] = [_BANNER_STYLE + "."]
    parts.append(f"The film: {title.strip()}.")
    if logline and logline.strip():
        parts.append(f"In one line: {logline.strip()}")
    wanted = [s.strip() for s in (scenes or []) if s and s.strip()][:BANNER_SCENES]
    if wanted:
        parts.append(
            "Compose ONE scene that evokes these moments of the film, without "
            "splitting the image: " + " | ".join(wanted)
        )
    places = list(dict.fromkeys(p.strip() for p in (locations or []) if p and p.strip()))
    if places:
        parts.append(f"Location: {', '.join(places[:3])}.")
    return " ".join(parts)
