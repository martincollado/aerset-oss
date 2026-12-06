# SPDX-License-Identifier: AGPL-3.0-or-later
"""The mail shell's properties that cannot be looked at in a browser.

A mail is verified by opening it in Gmail, in Apple Mail and in Outlook, and no
test does that. What a test can pin is what breaks in silence and is only
noticed in a customer's inbox:

- that the palette is the LIVE brand and not the dead one (which is exactly what
  happened: the only branded mail carried mc-theme a year after burying it),
- that no `display:flex` or `display:grid` slips in, which Outlook does not
  implement,
- that no remote image shows up, which half the clients do not load,
- that whatever comes from outside goes escaped.
"""

from __future__ import annotations

import re

import pytest
from test_web_tokens import PALETA_MUERTA

from aerset_domain import mail_template as mt

# The list of buried hexadecimals started here, and since 2026-08-11 it is kept
# by `test_web_tokens.py`: mc-theme was not only surviving in the mail, and
# `LocationMap.astro` was painting `#ebe9e0` and `#cfcabd` —two of the ones
# already in this list— over a shoot's map (#127). A list of dead colours that
# only one module looks at is not a net, it is an anecdote.


def render(content: str = "") -> str:
    return mt.shell(
        preheader="Un preheader que la bandeja enseña",
        kicker="01 · Prueba",
        title="Un título",
        content=content,
    )


def test_the_dead_palette_appears_nowhere():
    html = render(
        mt.paragraph("x")
        + mt.button(href="https://x.test", label="y")
        + mt.data_rows([("a", "b")])
        + mt.bullet_list(["c"])
        + mt.callout(severity="CRITICAL", title="t", text="u")
        + mt.note("z")
    )
    for dead_one in PALETA_MUERTA:
        assert dead_one not in html.lower(), dead_one
    # And not as the VALUE of any constant of the module either. The docstring
    # does mention them, and it must: it is where the story of why they went is
    # told.
    values = {v.lower() for k, v in vars(mt).items() if k.isupper() and isinstance(v, str)}
    assert values.isdisjoint(PALETA_MUERTA)


def test_the_colours_are_the_tokens_of_global_css():
    """A hand translation of `apps/web/src/styles/global.css`, oklch → sRGB.

    The values match Tailwind's `neutral` scale, which is where the shadcn
    palette comes from: `oklch(0.145 0 0)` = `neutral-950` = `#0a0a0a`.
    """
    assert mt.FG == "#0a0a0a"  # --foreground
    # The two that issue #200 moved on 2026-08-13 to cross AA's 4,5:1 over
    # `--muted`/`--accent` and over a tint of the red itself. They are NO longer
    # `neutral-500` nor `red-600`: Tailwind's scale is still checked in
    # `test_brand.py`, with the six tokens that have not moved.
    assert mt.FG_MUTED == "#6f6f6f"  # --muted-foreground (was #737373)
    assert mt.LINE == "#e5e5e5"  # --border
    assert mt.CARD == "#ffffff"  # --card
    assert mt.PRIMARY == "#171717"  # --primary
    assert mt.PRIMARY_INK == "#fafafa"  # --primary-foreground
    assert mt.DANGER == "#dd0000"  # --destructive (was #e7000b)
    # `--radius: 0.625rem` = 10px. With a radius, which is today's brand.
    assert mt.RADIUS == "10px"
    assert f"border-radius:{mt.RADIUS}" in render()


def test_the_preheader_goes_inside_and_hidden():
    html = render()
    assert "Un preheader que la bandeja enseña" in html
    assert "display:none" in html


def test_no_flex_and_no_grid():
    html = render(
        mt.paragraph("x")
        + mt.data_rows([("a", "b")])
        + mt.bullet_list(["c"])
        + mt.callout(severity="WARN", title="t", text="u")
    )
    assert "display:flex" not in html
    assert "display:grid" not in html
    assert "display: flex" not in html
    assert "display: grid" not in html


def test_no_remote_image():
    html = render(mt.button(href="https://x.test", label="y"))
    assert "<img" not in html
    # The logotype is text. If somebody puts in a `src=`, they will see it here.
    assert "src=" not in html


def test_it_declares_both_colour_schemes():
    html = render()
    assert 'name="color-scheme" content="light dark"' in html
    assert 'name="supported-color-schemes" content="light dark"' in html
    assert "prefers-color-scheme: dark" in html
    # Outlook.com inverts by marking the body with these attributes.
    assert "[data-ogsc]" in html


def test_everything_that_carries_text_carries_a_background():
    """The measure that really survives Gmail's automatic inversion.

    An element with `color` and no `background` lets the client invert one of
    the two and not the other: it is the grey-on-grey everybody complains
    about. Here it is checked on the shell, which is where the fixed text lives.
    """
    html = render()
    for cell in re.findall(r"<td[^>]*>", html):
        if "color:" in cell:
            assert "background:" in cell, cell


def test_the_blocks_escape_what_comes_from_outside():
    inyeccion = '<script>alert("x")</script>'
    assert "<script>" not in mt.data_rows([("Doc", inyeccion)])
    assert "<script>" not in mt.bullet_list([inyeccion])
    assert "<script>" not in mt.callout(severity="WARN", title=inyeccion, text=inyeccion)
    assert "<script>" not in mt.button(href="https://x.test", label=inyeccion)
    assert "<script>" not in render()  # the title and the kicker too


def test_a_url_with_quotes_does_not_break_the_attribute():
    html = mt.button(href='https://x.test/?a="><b', label="ir")
    assert '"><b' not in html
    assert "&quot;" in html


@pytest.mark.parametrize(
    "call",
    [
        lambda: mt.data_rows([]),
        lambda: mt.bullet_list([]),
    ],
)
def test_an_empty_block_does_not_paint_a_hollow_table(call):
    assert call() == ""


def test_no_block_raises_with_missing_data():
    """Odd data has to give an ugly mail, never an exception.

    These blocks are called by a job and by a webhook, and neither of the two
    has anybody to catch the exception: the in-app notice is already written by
    then, and losing it over an empty date would be swapping the secondary
    channel for the main one.
    """
    assert mt.data_rows([(None, None), ("Caduca", 0)])
    assert mt.bullet_list([None, 3, object()])
    assert mt.callout(severity="", title=None, text=None)
    assert mt.button(href=None, label=None)
    assert mt.shell(preheader=None, kicker=None, title=None, content="")


def test_no_emoji():
    """`DESIGN.md`: a technical-editorial register. And with no images, an icon
    would be an emoji, which each client paints in a different colour."""
    html = render(mt.callout(severity="CRITICAL", title="t", text="u"))
    assert not re.search(r"[\U0001F300-\U0001FAFF☀-➿]", html)
