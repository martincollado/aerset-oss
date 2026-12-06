# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pasted text turned into Portable Text, and back.

This conversion fails IN SILENCE: the article gets published all the same, only
with the wrong structure — one giant paragraph where there were five, or an
italic that eats half a sentence. There is no exception, no log and the public
page paints perfectly. That is why it is tested in detail and why each of the
two ways of pasting prose has its own test.
"""

from aerset_domain.blog import (
    COVER_EXAMPLES,
    COVER_STYLE,
    build_cover_prompt,
    from_portable_text,
    reading_minutes,
    slugify,
    to_portable_text,
)


def text_of(block: dict) -> str:
    return "".join(h["text"] for h in block["children"])


# ──────────────────────────────────────────────────────────── paragraphs ──


def test_blank_lines_separate_and_consecutive_ones_join():
    """What comes out of a text editor: short lines, blank paragraphs."""
    blocks = to_portable_text(
        "Una frase que sigue\nen la línea siguiente.\n\nY este es otro párrafo."
    )
    assert len(blocks) == 2
    assert text_of(blocks[0]) == "Una frase que sigue en la línea siguiente."
    assert text_of(blocks[1]) == "Y este es otro párrafo."


def test_with_no_blank_line_at_all_each_line_is_a_paragraph():
    """What comes out of copying from a page: one long paragraph per line.

    Joining here would give a single block with the whole article inside, which
    is exactly the failure the heuristic exists to avoid.
    """
    blocks = to_portable_text("Primer párrafo entero.\nSegundo párrafo entero.")
    assert len(blocks) == 2
    assert text_of(blocks[1]) == "Segundo párrafo entero."


def test_the_decision_is_taken_over_the_whole_text():
    """A single blank line anywhere in the article changes the criterion, and it
    has to do so uniformly: mixing the two would give a different result
    depending on where you start reading."""
    blocks = to_portable_text("a\nb\n\nc\nd")
    assert [text_of(b) for b in blocks] == ["a b", "c d"]


# ──────────────────────────────────────────────────────────────── blocks ──


def test_headings_lists_and_quotes():
    blocks = to_portable_text(
        "## Un apartado\n"
        "### Un subapartado\n"
        "- Primera viñeta\n"
        "* Segunda viñeta\n"
        "1. Uno\n"
        "2) Dos\n"
        "> Una cita"
    )
    assert [b["style"] for b in blocks] == [
        "h2",
        "h3",
        "normal",
        "normal",
        "normal",
        "normal",
        "blockquote",
    ]
    assert [b.get("listItem") for b in blocks] == [
        None,
        None,
        "bullet",
        "bullet",
        "number",
        "number",
        None,
    ]
    assert text_of(blocks[4]) == "Uno"


def test_h1_falls_to_h2_because_the_h1_is_the_title():
    """An `h1` inside the body would give two level-one titles on the same page:
    bad for a screen reader and worse for Google."""
    assert to_portable_text("# Título pegado sin querer")[0]["style"] == "h2"


def test_the_code_fence_is_dropped_and_the_content_survives():
    blocks = to_portable_text("```python\nprint(1)\n```")
    assert [text_of(b) for b in blocks] == ["print(1)"]


# ───────────────────────────────────────────────────────────────── marks ──


def test_bold_italic_and_code():
    block = to_portable_text("Esto es **fuerte**, esto *suave* y esto `codigo`.")[0]
    marked_with = {h["text"]: h["marks"] for h in block["children"]}
    assert marked_with["fuerte"] == ["strong"]
    assert marked_with["suave"] == ["em"]
    assert marked_with["codigo"] == ["code"]
    assert marked_with["Esto es "] == []


def test_the_underscore_in_an_identifier_is_not_italics():
    """`usage_events` and `tenant_id` in the same sentence used to read as an
    italic starting at the first and ending at the second, eating the text in
    between. It is the classic underscore-as-emphasis failure."""
    block = to_portable_text("La tabla usage_events cruza con tenant_id siempre.")[0]
    assert len(block["children"]) == 1
    assert block["children"][0]["marks"] == []
    assert text_of(block) == "La tabla usage_events cruza con tenant_id siempre."


def test_a_link_is_a_block_definition_plus_a_mark():
    block = to_portable_text("Mira [la orden](https://boe.es/x) del BOE.")[0]
    assert len(block["markDefs"]) == 1
    definition = block["markDefs"][0]
    assert definition["_type"] == "link"
    assert definition["href"] == "https://boe.es/x"
    enlazado = [h for h in block["children"] if h["marks"]]
    assert enlazado[0]["text"] == "la orden"
    assert enlazado[0]["marks"] == [definition["_key"]]


def test_a_single_pass_does_not_mark_a_links_url():
    """Chaining expressions instead of one single alternation made the second one
    look again at what the first had produced: a link with underscores in the URL
    ended up with half the address in italics."""
    block = to_portable_text("[el mir](https://sede.es/a_b_c)")[0]
    assert block["markDefs"][0]["href"] == "https://sede.es/a_b_c"


# ──────────────────────────────────────────────────────────────────── keys ──


def test_the_keys_are_unique_inside_each_list():
    """Sanity rejects a list with repeated `_key`s, and it does so with an error
    that does not say which one is repeated."""
    blocks = to_portable_text(
        "## Uno\nTexto con **marca** y [enlace](https://a.es) y otro [enlace](https://b.es).\n- x\n- y"
    )
    keys = [b["_key"] for b in blocks]
    assert len(keys) == len(set(keys))
    for block in blocks:
        hijas = [h["_key"] for h in block["children"]]
        assert len(hijas) == len(set(hijas))
        definiciones = [d["_key"] for d in block["markDefs"]]
        assert len(definiciones) == len(set(definiciones))


def test_no_block_is_left_without_children():
    """A block with empty `children` blows up when rendering the public page."""
    for block in to_portable_text("##\n-\n>\ntexto"):
        assert block["children"]


# ──────────────────────────────────────────────────────── there and back ──


def test_converting_undoing_and_converting_again_gives_the_same():
    """The property that makes EDITING safe.

    Opening a saved article, touching nothing and saving cannot change the body.
    It is not required that the text comes back identical —there is nothing to
    give back of what was lost in the conversion— but that the structure is
    stable.
    """
    original = (
        "## Un apartado\n\n"
        "Un párrafo con **negrita**, *cursiva*, `codigo` y un [enlace](https://a.es).\n\n"
        "- Primera\n\n"
        "- Segunda\n\n"
        "> Una cita\n\n"
        "### Fin"
    )
    one = to_portable_text(original)
    other = to_portable_text(from_portable_text(one))
    assert [(b["style"], b.get("listItem"), text_of(b)) for b in one] == [
        (b["style"], b.get("listItem"), text_of(b)) for b in other
    ]


def test_a_block_that_is_not_text_is_visible_when_editing():
    """Swallowing it in silence would mean deleting it on save without anybody
    ever having seen that it was there."""
    output = from_portable_text([{"_type": "image", "_key": "x"}])
    assert "no editable" in output


def test_an_empty_body_does_not_blow_up():
    assert from_portable_text(None) == ""
    assert to_portable_text("") == []


# ────────────────────────────────────────────────────── slug and minutes ──


def test_the_slug_folds_accents_and_the_ene():
    assert slugify("Volar en zona controlada: el trámite de verdad") == (
        "volar-en-zona-controlada-el-tramite-de-verdad"
    )
    assert slugify("Diseño de la maniobra") == "diseno-de-la-maniobra"
    assert slugify("  ¡Hola!  ") == "hola"


def test_the_minutes_are_never_zero():
    """A zero on the card reads as missing data, not as a short article."""
    assert reading_minutes("dos palabras") == 1
    assert reading_minutes("palabra " * 600) == 3


# ───────────────────────────────────────────────────────────── the cover ──


def test_the_prompt_is_the_literal_style_plus_the_scene():
    """The seven published covers came out of this exact string. A change here
    does not improve the style: it splits the blog into two eras."""
    assert build_cover_prompt("Un embalse.") == COVER_STYLE + "Un embalse."
    assert COVER_STYLE.startswith("Fotografía aérea cenital")
    assert COVER_STYLE.endswith(" ")


def test_the_scene_examples_are_those_of_the_covers_that_exist():
    assert len(COVER_EXAMPLES) == 7
    assert all(e.endswith(".") for e in COVER_EXAMPLES)
