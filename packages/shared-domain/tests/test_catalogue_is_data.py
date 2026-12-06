# SPDX-License-Identifier: AGPL-3.0-or-later
"""EL CATÁLOGO DE MENSAJES ES DATOS, Y UNA FUNCIÓN AHÍ NO LLEGA A LA PANTALLA.

## Lo que esto existe para impedir, MEDIDO y no supuesto

La oleada 93 añadió al catálogo del estudio un campo `summary: (calls, seconds)
=> string`, para que el plural de «consulta» viviera donde vive la gramática. El
tipo compila, `astro check` sale a cero y el build pasa. **Y en el navegador la
isla del asistente no monta**: `copy.summary is not a function` al hidratar,
medido el 2026-09-17 en `localhost:3000`.

El motivo es que ese catálogo VIAJA COMO PROPIEDAD de una isla de Astro, y las
props de una isla se serializan a JSON — una función no sobrevive a eso. Lo que
se ve en pantalla no es un error: es que **el lanzador del asistente desaparece**,
con una línea en una consola que nadie tiene abierta. Es la familia de fallo que
este repositorio persigue: nada rojo, y media pantalla que deja de existir.

## Por qué es una regla y no «ten cuidado»

Porque la mitad de las superficies no lo enseña. El copiloto del panel declara su
copia DENTRO del módulo de la isla, así que nunca cruza esa frontera y funcionó
perfectamente con la misma función; el estudio la pasa como prop y se cayó. Una
regla que solo falla en una de dos superficies se cumple por suerte.

Medido antes de escribir esto: **el catálogo tenía CERO funciones**, así que la
regla ya existía de hecho y lo que faltaba era que estuviera escrita. Un plural
se escribe como dos cadenas (`{one, many}`) y lo compone quien pinta; un hueco se
escribe como `{n}` y lo rellena quien pinta. Las dos formas son datos.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

ROOT = Path(__file__).resolve().parents[3]

#: El TIPO del catálogo y los dos idiomas. Los tres, porque una función se puede
#: colar por el tipo (y entonces no compila ningún idioma) o por un idioma suelto
#: (y entonces compila y revienta en ese idioma solamente).
CATALOGUE = (
    ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "messages.ts",
    ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "es.ts",
    ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "en.ts",
)

#: Las dos formas en que una función entra: declarada en el tipo (`(x) => string`)
#: o escrita en un idioma (`clave: (x) => …`). El barrido es textual, así que la
#: prosa se quita antes — la cabecera de este fichero nombra las dos y no puede
#: acusarse a sí misma (la lección de `CamposVolar`, #211).
SHAPES = (
    re.compile(r"\)\s*=>\s*(?:string|`|')"),
    re.compile(r"^\s*\w+:\s*\([^)]*\)\s*=>", re.M),
    re.compile(r"^\s*\w+:\s*function\b", re.M),
)

#: Excepciones escritas. VACÍA: hoy no hay ni una, y si algún día hace falta una
#: función en un catálogo tiene que venir con la prueba de que ESE bloque no
#: viaja como prop de ninguna isla — que es justo lo que nadie comprueba.
FUNCTIONS_WITH_REASON: dict[str, str] = {}


@pytest.mark.parametrize("path", CATALOGUE, ids=lambda p: p.name)
def test_no_value_in_the_catalogue_is_a_function(path: Path) -> None:
    assert path.exists(), f"falta {path.relative_to(ROOT)}"
    name = path.name
    if name in FUNCTIONS_WITH_REASON:
        pytest.skip(FUNCTIONS_WITH_REASON[name])
    code = strip_comments(path.read_text(encoding="utf-8"), lines="all")
    for shape in SHAPES:
        found = shape.findall(code)
        assert not found, (
            f"{path.relative_to(ROOT)} declara una FUNCIÓN en el catálogo de "
            f"mensajes ({found[:2]}). Ese catálogo viaja como propiedad de una "
            "isla, o sea que se serializa a JSON y la función no llega: la isla "
            "no monta y la pantalla se queda sin ella, sin nada rojo. Un plural "
            "son dos cadenas (`{one, many}`); un hueco es `{n}` y lo rellena "
            "quien pinta."
        )


def test_the_exception_list_only_shrinks() -> None:
    """Una entrada que ya no tapa una función tiene que borrarse."""
    for name, reason in FUNCTIONS_WITH_REASON.items():
        path = next((p for p in CATALOGUE if p.name == name), None)
        assert path is not None, f"{name} no es un fichero del catálogo"
        code = strip_comments(path.read_text(encoding="utf-8"), lines="all")
        assert any(shape.search(code) for shape in SHAPES), (
            f"{name} ya NO declara ninguna función ({reason}): bórralo de la lista"
        )


def test_the_probe_bites() -> None:
    """Un guardia que no puede ponerse rojo no prueba nada — la vacuidad de #196.

    Las tres formas se disparan sobre el caso REAL que se cayó en el navegador, y
    lo que NO puede acusar es un dato que se le parezca — una flecha dentro de una
    cadena es copy, y este producto escribe flechas en copy.
    """
    culprit = "    summary: (calls: number, seconds: string) => string;\n"
    assert any(shape.search(culprit) for shape in SHAPES), (
        "el detector no ve la declaración que tumbó la isla el 2026-09-17"
    )
    written = "      summary: (calls, seconds) => `${calls} consultas`,\n"
    assert any(shape.search(written) for shape in SHAPES)
    innocent = "      examples: '«¿qué me caduca?» → mira Documentos',\n"
    assert not any(shape.search(innocent) for shape in SHAPES), (
        "una flecha dentro de una cadena es COPY y no puede acusarse"
    )
