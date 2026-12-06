# SPDX-License-Identifier: AGPL-3.0-or-later
"""The blog: pasted text to Portable Text, and the style of the covers.

Everything in here is PURE —text goes in, a structure comes out— and that is why
it lives in the domain and not in the back office: it is what allows the
conversion and the prompt to be tested without calling Sanity and without
spending four cents per check.

## Why the body is PASTED instead of being written in an editor

It is what was asked for, and it is also what actually happens: the article gets
written wherever one feels like —an editor, a document, a chat with a model— and
then brought over. A rich editor inside the panel would be a lot of code just to
end up worse than the place where the writing already happens.

The price of that decision is that the structure has to be GUESSED, and guessing
has failures. They are listed in `to_portable_text`, one by one, instead of being
glossed over: what is not converted is lost in silence, which is the worst way to
lose something.

## Portable Text, in two sentences

An article is a list of blocks. A block has a `style` (`normal`, `h2`, `h3`,
`blockquote`), optionally a `listItem` (`bullet` or `number`) with its `level`,
and a list of `children` that are chunks of text with `marks`. A link is not a
loose mark: it is an entry in the block's `markDefs`, and the chunk's mark is its
`_key`. Sanity demands a unique `_key` within each list.
"""

from __future__ import annotations

import re
import unicodedata

# ──────────────────────────────────────────────────────── the vocabulary ──

#: The article's tone, which the web paints as the colour of the notice. The three
#: values are the ones the seven published articles already carry and the ones
#: `apps/web/src/lib/sanity.ts` understands; adding one here without adding it
#: there paints an article with no severity and no error.
SEVERITIES: dict[str, str] = {
    "info": "Info — informativo",
    "note": "Note — apunte de oficio",
    "warn": "Warn — cuidado con esto",
}

#: Words per minute for estimating the read. 200 is the consensus figure for
#: prose in Spanish; it is used to PROPOSE the value, never to impose it — the
#: field is editable because an article with tables and regulation reads slower
#: than an opinion piece and a division does not know that.
WORDS_PER_MINUTE = 200


def slugify(text: str) -> str:
    """A title's slug: lowercase, no accents, hyphens.

    Our own and not `python-slugify` because `aerset-domain` does not declare it
    —bringing in a whole dependency for twelve lines binds the two services that
    import this module— and because what matters here is the exact behaviour with
    the ñ and the Spanish accents, which is the only thing that is going to be
    written.

    The ñ folds to `n` on purpose: it is what the seven slugs that already exist
    do and what anybody typing the URL expects.
    """
    plano = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", plano.lower())).strip("-")


def reading_minutes(text: str) -> int:
    """How long this takes to read, rounded up and never zero.

    A two-sentence article is still «1 min»: a zero on the card reads as a missing
    datum, not as a short article.
    """
    palabras = len(text.split())
    return max(1, round(palabras / WORDS_PER_MINUTE) or 1)


# ───────────────────────────────────────────────── the text into blocks ──

_H3 = re.compile(r"^\s{0,3}###\s+(.*)$")
_H2 = re.compile(r"^\s{0,3}##?\s+(.*)$")
_BULLET = re.compile(r"^\s{0,3}[-*•]\s+(.*)$")
_NUMBER = re.compile(r"^\s{0,3}\d+[.)]\s+(.*)$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_FENCE = re.compile(r"^\s{0,3}```")

#: Everything that is recognised INSIDE a line, in a single left-to-right pass. A
#: single alternation and not four chained expressions: chained, the second one
#: looks again at the text the first already produced and ends up putting a link's
#: URL in bold.
#:
#: The lookbehind and lookahead of `em` exist because of `snake_case`: without
#: them, `usage_events` and `tenant_id` in the same sentence read as an italic
#: that starts at the first word and ends at the second, eating the text in
#: between. It is the classic underscore-as-emphasis bug.
_INLINE = re.compile(
    r"\[(?P<ltext>[^\]\n]+)\]\((?P<lhref>[^)\s]+)\)"
    r"|\*\*(?P<strong>[^*\n]+)\*\*"
    r"|(?<![\w*])\*(?P<em>[^*\n]+)\*(?![\w*])"
    r"|(?<![\w_])_(?P<em2>[^_\n]+)_(?![\w_])"
    r"|`(?P<code>[^`\n]+)`"
)


def _spans(text: str, key: str) -> tuple[list[dict], list[dict]]:
    """A line's chunks with their marks, and the links they declare.

    Returns `(children, markDefs)`. A chunk with no marks is also a span: in
    Portable Text there is no loose text outside a `children`.
    """
    hijos: list[dict] = []
    definiciones: list[dict] = []
    cursor = 0

    def add(fragmento: str, markers: list[str]) -> None:
        if not fragmento:
            return
        hijos.append(
            {
                "_key": f"{key}s{len(hijos)}",
                "_type": "span",
                "marks": markers,
                "text": fragmento,
            }
        )

    for m in _INLINE.finditer(text):
        add(text[cursor : m.start()], [])
        if m.group("ltext") is not None:
            # A link is a definition on the block plus a mark that references it.
            # It does not nest: the link's text goes in literally, so a bold
            # inside a link loses the bold and keeps the link, which is the right
            # order of priorities.
            ref = f"{key}l{len(definiciones)}"
            definiciones.append({"_key": ref, "_type": "link", "href": m.group("lhref")})
            add(m.group("ltext"), [ref])
        elif m.group("strong") is not None:
            add(m.group("strong"), ["strong"])
        elif m.group("em") is not None:
            add(m.group("em"), ["em"])
        elif m.group("em2") is not None:
            add(m.group("em2"), ["em"])
        else:
            add(m.group("code"), ["code"])
        cursor = m.end()

    add(text[cursor:], [])
    if not hijos:
        # A block with no children blows up when the public page is rendered, and
        # getting here is easy: a «>» alone on a line is an empty quote and `add`
        # discards empty strings. The span is put in by hand.
        hijos.append({"_key": f"{key}s0", "_type": "span", "marks": [], "text": ""})
    return hijos, definiciones


def _block(key: str, text: str, *, style: str = "normal", list_item: str = "") -> dict:
    hijos, definiciones = _spans(text, key)
    block: dict = {
        "_key": key,
        "_type": "block",
        "style": style,
        "children": hijos,
        "markDefs": definiciones,
    }
    if list_item:
        block["listItem"] = list_item
        # A single level on purpose. See the list of losses in
        # `to_portable_text`: the indentation of a nested list does not survive
        # copy-and-paste reliably, and guessing it wrong is worse than flattening.
        block["level"] = 1
    return block


def to_portable_text(text: str) -> list[dict]:
    """The pasted text, converted into the blocks Sanity stores.

    A deliberately small Markdown is understood, which is the one that comes out
    of writing anywhere and bringing it over:

    | What gets written        | What comes out                    |
    |--------------------------|-----------------------------------|
    | `# t` and `## t`         | `h2` (the `h1` is the title)      |
    | `### t`                  | `h3`                              |
    | `- t`, `* t`, `• t`      | bullet                            |
    | `1. t`                   | numbered list                     |
    | `> t`                    | quote                             |
    | `**t**`                  | bold                              |
    | `*t*`, `_t_`             | italic                            |
    | `` `t` ``                | code                              |
    | `[t](url)`               | link                              |

    ## The paragraphs, and the only heuristic in all of this

    There are two ways of pasting prose and they are incompatible: from a text
    editor come short lines separated by a blank line (the breaks inside are line
    wrapping, not paragraphs), and from a rendered page comes one long line per
    paragraph with no blank line at all.

    Treating both the same breaks one of the two: always joining turns a text
    copied from the browser into a single giant paragraph, and always splitting
    turns every sentence of a wrapped text into a paragraph of its own.

    So the WHOLE text is looked at first: **if there is any blank line, the blank
    line rules** and consecutive lines are joined; if there is none, each line is
    its own paragraph. It is a rule that can be explained in one sentence, which
    is the bar for a heuristic.

    ## What is lost, and really is lost

    - **Images inside the body.** `![alt](url)` is not converted: a Portable Text
      image is a reference to an asset that has to be uploaded first, and somebody
      else's URL dropped into the article falls over the day that server
      disappears. The cover, which is the image that matters, is generated apart.
    - **Tables.** Sanity has no table type in this schema; the lines of a Markdown
      table stay as paragraphs with their pipes.
    - **Code blocks with ``` .** The fence line is ignored and the ones inside
      stay as normal paragraphs. Inline code IS marked.
    - **Nested lists.** Everything drops to `level: 1`.
    - **Headings below `###`** (`####` and beyond) — they drop to `h3`.
    - **HTML pasted as-is.** It goes in literally, as text.

    None of this is a `TODO`: they are decisions. What does matter is that they
    are written down, because the symptom of all of them is the same —the article
    comes out published and slightly different from what was pasted— and without
    this list it gets investigated as if it were a bug.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # The paragraph decision is taken ONCE over the whole text, not line by line:
    # mixing the two criteria inside the same article would give a result that
    # depends on where you look from.
    join_lines = any(not line.strip() for line in lines)

    blocks: list[dict] = []
    parrafo: list[str] = []

    def close() -> None:
        if parrafo:
            blocks.append(_block(f"b{len(blocks)}", " ".join(parrafo)))
            parrafo.clear()

    for line in lines:
        raw = line.rstrip()
        if not raw.strip():
            close()
            continue
        if _FENCE.match(raw):
            # The fence is discarded and what is inside follows the normal path.
            # See the losses: there is no code block type in this schema.
            close()
            continue

        if m := _H3.match(raw):
            close()
            blocks.append(_block(f"b{len(blocks)}", m.group(1).strip(), style="h3"))
        elif m := _H2.match(raw):
            close()
            blocks.append(_block(f"b{len(blocks)}", m.group(1).strip(), style="h2"))
        elif m := _QUOTE.match(raw):
            close()
            blocks.append(_block(f"b{len(blocks)}", m.group(1).strip(), style="blockquote"))
        elif m := _BULLET.match(raw):
            close()
            blocks.append(_block(f"b{len(blocks)}", m.group(1).strip(), list_item="bullet"))
        elif m := _NUMBER.match(raw):
            close()
            blocks.append(_block(f"b{len(blocks)}", m.group(1).strip(), list_item="number"))
        elif join_lines:
            parrafo.append(raw.strip())
        else:
            blocks.append(_block(f"b{len(blocks)}", raw.strip()))

    close()
    return blocks


def from_portable_text(blocks: list[dict] | None) -> str:
    """The way back, so that an already-stored article can be EDITED.

    Without this, opening a published article would show an empty body and saving
    would wipe it entirely. It is not a perfect reconstruction of the original —of
    what was lost in the conversion there is no trace left to give back— but it is
    stable: converting, undoing and converting again gives the same blocks, which
    is the property that makes editing safe.

    It is separated with a blank line on purpose: that way the text that comes out
    enters `to_portable_text`'s «join lines» branch and the round trip does not
    change where the paragraphs begin.
    """
    if not blocks:
        return ""

    parts: list[str] = []
    for block in blocks:
        if block.get("_type") != "block":
            # A block that is not text (an embedded image, an embed) cannot be
            # represented as plain text. It is skipped and recorded in the body
            # itself instead of being swallowed: if somebody saves over it, at
            # least what disappeared is visible.
            parts.append(f"[bloque «{block.get('_type', '?')}» no editable desde aquí]")
            continue

        text = "".join(
            _text_of(hijo, block.get("markDefs") or []) for hijo in block.get("children") or []
        )
        estilo = block.get("style") or "normal"
        item = block.get("listItem")
        if item == "bullet":
            parts.append(f"- {text}")
        elif item == "number":
            parts.append(f"1. {text}")
        elif estilo == "h3":
            parts.append(f"### {text}")
        elif estilo in ("h1", "h2", "h4", "h5", "h6"):
            parts.append(f"## {text}")
        elif estilo == "blockquote":
            parts.append(f"> {text}")
        else:
            parts.append(text)

    return "\n\n".join(parts)


def _text_of(hijo: dict, definiciones: list[dict]) -> str:
    """A span turned back into Markdown, with its marks."""
    text = hijo.get("text") or ""
    markers = hijo.get("marks") or []
    enlaces = {d.get("_key"): d.get("href") for d in definiciones if d.get("_type") == "link"}
    # The order matters: what is inside first, the link last, so that it comes out
    # `[**t**](url)` and not `**[t](url)**` — which reads the same but does not
    # survive the round trip.
    if "code" in markers:
        text = f"`{text}`"
    if "strong" in markers:
        text = f"**{text}**"
    if "em" in markers:
        text = f"*{text}*"
    for marker in markers:
        if href := enlaces.get(marker):
            text = f"[{text}]({href})"
    return text


# ──────────────────────────────────────────────────────── editorial line ──

#: **How an article gets written here. Fixed on 2026-08-10.**
#:
#: THE TRAP THAT MOTIVATES THIS, and that cost rewriting the whole first article:
#: the article template carries `[&>h2]:hidden` (see `blog/[slug].astro`).
#: **Headings are NOT seen in the body.** They feed the chapter index in the left
#: column and nothing else. An article structured around `h2`, which is the
#: natural thing to do, reads on screen as a wall of consecutive paragraphs —
#: exactly the «texto plano» that was spotted while writing the first one.
#:
#: The rhythm has to come from what the layout DOES paint inside the body:
#:
#: - **`blockquote`** — the line you would remember from the article. It comes out
#:   with a rule on the left and in a muted tone, and NOT in italics. It is the
#:   only device that really breaks the block of text. One every 3-4 paragraphs;
#:   more than five in an article and they stop standing out at all.
#: - **Lists** — they are painted with a dash (`—`) instead of a bullet. They work
#:   well for enumerating what something does. With the first sentence in
#:   `strong`, the eye finds the item without reading the whole list.
#: - **`strong`** — for the turn of the sentence, not for decoration. If there is
#:   one bold per paragraph, there is none.
#: - **`h2`** — they are still written, and they matter: they are the navigation.
#:   They have to be short and say what the stretch is about, because they are
#:   read out of context.
#:
#: And two things about the layout that condition the text:
#:
#: - **The first paragraph carries a drop cap** of 6-8rem. It has to start with a
#:   sentence that can take that letter in front of it: no starting with quotation
#:   marks, figures or a long subordinate clause.
#: - **`lede`** is the large paragraph under the headline and ONLY the featured
#:   article of the blog's front page uses it. One sentence, the thesis. If it is
#:   missing, the featured card comes out lame.
#:
#: IN THE BACKGROUND, and this holds for everything that gets published:
#:
#: - What the product DOES is what gets asserted. The future goes in its own
#:   section and labelled.
#: - No legal advice. The rules carry their source and their date.
#: - Spanish of Spain, direct, with no brochure enthusiasm.
EDITORIAL_NOTE = "Ver el comentario de arriba: el ritmo va en citas y listas, no en h2."


# ─────────────────────────────────────────────────────────── the cover ──

#: **The covers' shared style. Literal, and not touched per article.**
#:
#: It is what makes the blog's covers read as a collection and not as loose
#: images: real aerial photography, dawn light, cold colour, no text. The seven
#: that are already published came out of exactly this string, so changing it does
#: not «improve the style» — it splits the blog into two eras, the ones before and
#: the ones after, and that is visible at a glance on the blog's front page.
#:
#: What varies per article is the SCENE, and only that.
COVER_STYLE = (
    "Fotografía aérea cenital o casi cenital tomada con dron, calidad editorial, "
    "luz natural de amanecer o de tarde, color desaturado y frío, grano fino de "
    "película, sin texto, sin marcas de agua, sin personas reconocibles, "
    "composición limpia con mucho aire. Paisaje del norte de España. "
)

#: Scenes of the seven covers that already exist, to show as an example when
#: writing a new article's. They are not used to generate anything: they are here
#: because «describe a scene» is an empty instruction until you have seen three,
#: and because they set the register —landscape and geometry, never an object nor
#: a metaphor of the article's subject.
COVER_EXAMPLES: tuple[str, ...] = (
    "Un aeródromo pequeño entre campos verdes, la pista cruzando el encuadre en diagonal.",
    "Una carretera de montaña serpenteando entre niebla baja, vista desde muy alto.",
    "Un mosaico de parcelas agrícolas con lindes marcadas, casi abstracto, visto en vertical.",
    "Un acantilado del Cantábrico con el mar rompiendo abajo y el viento peinando la hierba.",
    "Un embalse de agua oscura con la sombra de las nubes moviéndose por encima.",
    "Un pueblo costero al amanecer con las sombras largas de los tejados.",
    "Un puerto industrial con contenedores alineados, geometría pura desde arriba.",
)


def build_cover_prompt(scene: str) -> str:
    """The collection's style plus this article's scene.

    Concatenation and not a template: `COVER_STYLE` already ends in a space, and
    that way the text that gets sent is character for character the one that
    produced the seven current covers. A template with an `f-string` would have
    changed the prompt without anybody noticing.
    """
    return COVER_STYLE + scene.strip()
