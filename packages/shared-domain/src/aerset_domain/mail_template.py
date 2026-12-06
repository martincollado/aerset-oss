# SPDX-License-Identifier: AGPL-3.0-or-later
"""The mail with Aerset's face on it.

## Why there are hexadecimals here, if the repo's rule forbids them

In the application the colours come from CSS tokens and are never written by
hand. In a mail there are no tokens: Gmail strips `<style>` in some clients,
`oklch()` does not exist in the Word engine Outlook uses and CSS variables do not
resolve almost anywhere. The only thing that reliably survives is inline style
with hexadecimals.

So there are hexadecimals here, but **they are no longer written by hand**:
`aerset_domain.brand` computes them from the oklch tokens of
`apps/web/src/styles/global.css`, and `test_brand.py` compares those tokens
against the real CSS. Changing a token in the web and not here no longer repaints
a mail in silence: it leaves the suite red. The measured contrasts stay noted
beside each one, because that IS a human check and no conversion performs it.

**This came broken.** Until 2026-08-11 the header said the colours came from
`global.css` and it was not true: `#f5f4ef`, `#c7f23d` and `#4a6a14` are the
mc-theme that died on 2026-08-03 and that was still alive in
`apps/web/src/styles/tokens.css`, a file nobody imported and from which they were
copied here. Which means the one branded mail —the invitation, which is
somebody's first contact with Aerset— was dressed in the previous identity. The
brand is the Meridian system; see `DESIGN.md`.

That file no longer exists: it was deleted on 2026-08-11 (issue #112) right after
cutting this copy, because a dead file does no harm until somebody copies it, and
here it already did. The three hexadecimals stay written above on purpose —they
are the only clue as to what had to be searched for— and
`test_mail_template.py` watches them so they do not come back.

## Why the LIGHT theme as the base

The product has light by default on purpose (`global.css`: `:root` is light,
`.dark` is a choice). A mail is also opened inside somebody else's inbox, almost
always over white. Dark is served on top, not underneath.

## Dark mode: survive the inversion, do not depend on the query

Apple Mail and Outlook.com respect `prefers-color-scheme`; **Gmail does not**.
Gmail inverts on its own with its own algorithm, and the classic failure —grey
text on a grey background— appears when an element carries a text colour but no
background: the client inverts one of the two and the pair is left unbalanced.
Hence this file's three measures, in order of importance:

1. **Every element that carries text also carries its `background` inline.** That
   way the client always has the complete pair and inverts it together.
2. `color-scheme` / `supported-color-schemes` declared in the `<meta>` and in the
   `<style>`, which is what tells Apple Mail and Outlook.com «this mail paints
   itself, do not touch it».
3. A `@media (prefers-color-scheme: dark)` with classes, which improves the
   result where it is respected and is not needed where it is not.

## Tables and not divs

It is not nostalgia: Outlook uses the Word engine and implements neither flexbox
nor grid. A table with a maximum width is what looks the same in both places. No
remote images (many clients do not load them and the wordmark would disappear),
no web fonts and no emoji.
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from aerset_domain.brand import CLARO, OSCURO, RADIO_REM, Oklch, a_hex
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import mail_messages

# --- Light theme: `:root` of apps/web/src/styles/global.css, oklch → sRGB ---
CANVAS = a_hex(CLARO["muted"])  # the canvas under the card
CARD = a_hex(CLARO["card"])
LINE = a_hex(CLARO["border"])
FG = a_hex(CLARO["foreground"])  # 19,80:1 over the card
FG_MUTED = a_hex(CLARO["muted-foreground"])  # 5,04:1 (was 4,74:1 before #200)
PRIMARY = a_hex(CLARO["primary"])
PRIMARY_INK = a_hex(CLARO["primary-foreground"])  # 17,18:1
DANGER = a_hex(CLARO["destructive"])  # 5,15:1 (was 4,77:1 before #200)
#: The warning block, which is `--muted` and not the card: that is why the two
#: tokens above were measured against it TOO on 2026-08-13 (issue #200). Over this
#: background the grey gave 4,34:1 and the red 4,37:1 —both below AA— and today
#: they give **4,62:1** and **4,72:1**. It is the same pair that was failing on
#: screen with `hover:bg-accent`, here printed in a mail nobody can re-tune.
PANEL = a_hex(CLARO["muted"])

# --- Dark theme: `.dark` of the same file. Only used inside the @media ------
D_CANVAS = a_hex(OSCURO["background"])
D_CARD = a_hex(OSCURO["card"])
#: `--border` in dark is `oklch(1 0 0 / 10%)`, and an alpha is no good in a mail
#: (Outlook paints it opaque). Really flattening it against `--card` would give
#: #2e2e2e, which cannot be seen; it is raised to neutral-700, which is the same
#: value as `--chart-4`.
D_LINE = a_hex(Oklch(0.371))
D_FG = a_hex(OSCURO["foreground"])  # 18,97:1 over the canvas
D_FG_MUTED = a_hex(OSCURO["muted-foreground"])  # 6,94:1
D_PRIMARY = a_hex(OSCURO["primary"])
D_PRIMARY_INK = a_hex(OSCURO["primary-foreground"])  # 14,23:1
D_DANGER = a_hex(OSCURO["destructive"])  # 6,21:1
D_PANEL = a_hex(OSCURO["secondary"])

#: `--radius: 0.625rem` in `global.css` = 10px with the default root. Outlook
#: ignores it and paints the corner square; that is the degradation there is, and
#: it breaks nothing.
RADIUS = f"{round(RADIO_REM * 16)}px"

#: The system stack. Loading Space Grotesk or DM Sans in a mail is throwing money
#: away: almost no client applies a web font and the ones that do not are left
#: with whatever is there. The brand here is carried by the rhythm and the
#: tracking.
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

#: Severities `callout` understands. The same scale as `notifications`.
SEVERITIES = ("INFO", "WARN", "CRITICAL")


def _t(value: object) -> str:
    """Anything into escaped text, with no way to raise.

    A `None` where a date was expected has to produce an ugly mail, never an
    exception inside the job that fires it: the in-app notice is already written
    by then, and losing it over an odd datum would be swapping the secondary
    channel for the primary one.
    """
    if value is None:
        return ""
    try:
        return escape(str(value))
    except Exception:  # pragma: no cover — str() of a hostile object
        return ""


def shell(
    *, preheader: str, kicker: str, title: str, content: str, locale: Locale = DEFAULT_LOCALE
) -> str:
    """The brand shell around an already assembled block of content.

    `preheader` is the text the inbox shows next to the subject. It goes hidden at
    the start of the body: without it the client takes the first visible sentence,
    and for a mail with a header that is usually the word Aerset repeated.

    `kicker` is the system's meta-label (`DESIGN.md`: `// 01 · Sección`). The `//`
    is put there by the template so that no caller writes it differently.

    `content` goes in as it is: it is assembled by the blocks below, which already
    escape whatever comes from outside.

    `locale` is **the language this mail is WRITTEN in**, not the one whoever
    receives it asked for (issue #226): it comes from `mail_locale()`, which knows
    which languages the catalogue actually holds. It goes into the document's
    `lang`, which is what a screen reader reads to pick a voice — and a `lang`
    that does not describe the text is worse than none, because it cannot be
    corrected from the other side. **It also picks the footer**, which was the one
    piece of Spanish baked into this file: a translated mail with «Gestión de
    rodaje aéreo» under it is a mail in two languages, and it is the line every
    single mail carries.
    """
    footer = mail_messages(locale).shell
    return f"""\
<!doctype html>
<html lang="{_t(locale)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{_t(title)}</title>
<style>
:root {{ color-scheme: light dark; supported-color-schemes: light dark; }}
@media (max-width: 620px) {{
  .ll-pad {{ padding: 24px 20px !important; }}
  .ll-title {{ font-size: 26px !important; }}
}}
@media (prefers-color-scheme: dark) {{
  .ll-canvas {{ background: {D_CANVAS} !important; }}
  .ll-card, .ll-cell {{ background: {D_CARD} !important; border-color: {D_LINE} !important; }}
  .ll-fg {{ color: {D_FG} !important; }}
  .ll-muted {{ color: {D_FG_MUTED} !important; }}
  .ll-rule {{ border-color: {D_LINE} !important; }}
  .ll-btn {{ background: {D_PRIMARY} !important; }}
  .ll-btn a {{ color: {D_PRIMARY_INK} !important; }}
  .ll-panel {{ background: {D_PANEL} !important; }}
  .ll-danger {{ color: {D_DANGER} !important; }}
  .ll-bar-danger {{ background: {D_DANGER} !important; }}
  .ll-bar-fg {{ background: {D_FG} !important; }}
}}
/* Outlook.com marca el cuerpo con estos atributos al invertir; sin esto pisa
   nuestros fondos y deja el texto donde estaba. */
[data-ogsc] .ll-canvas {{ background: {D_CANVAS} !important; }}
[data-ogsc] .ll-card, [data-ogsc] .ll-cell {{ background: {D_CARD} !important; }}
[data-ogsc] .ll-fg {{ color: {D_FG} !important; }}
[data-ogsc] .ll-muted {{ color: {D_FG_MUTED} !important; }}
[data-ogsc] .ll-panel {{ background: {D_PANEL} !important; }}
</style>
</head>
<body class="ll-canvas" style="margin:0;padding:0;background:{CANVAS};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{_t(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
       class="ll-canvas" style="background:{CANVAS};padding:32px 16px;">
  <tr><td align="center">
    <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0"
           class="ll-card"
           style="width:100%;max-width:600px;background:{CARD};border:1px solid {LINE};
                  border-radius:{RADIUS};">

      <tr><td class="ll-cell ll-rule"
              style="padding:20px 32px;background:{CARD};border-bottom:1px solid {LINE};">
        <span class="ll-fg"
              style="font-family:{MONO};font-size:14px;font-weight:500;
                     letter-spacing:0.2em;color:{FG};">AERSET</span>
      </td></tr>

      <tr><td class="ll-cell ll-pad" style="padding:32px;background:{CARD};">
        <p class="ll-muted"
           style="margin:0 0 14px;font-family:{MONO};font-size:11px;
                  text-transform:uppercase;letter-spacing:0.12em;color:{FG_MUTED};">
          // {_t(kicker)}
        </p>
        <h1 class="ll-fg ll-title"
            style="margin:0 0 24px;font-family:{SANS};font-size:30px;line-height:1.1;
                   font-weight:600;letter-spacing:-0.03em;color:{FG};">{_t(title)}</h1>
        {content}
      </td></tr>

      <tr><td class="ll-cell ll-rule ll-pad"
              style="padding:20px 32px;background:{CARD};border-top:1px solid {LINE};">
        <p class="ll-muted"
           style="margin:0;font-family:{MONO};font-size:10px;line-height:1.7;
                  text-transform:uppercase;letter-spacing:0.1em;color:{FG_MUTED};">
          Aerset · {_t(footer.footer_tagline)}<br>
          {_t(footer.footer_disclaimer)}
        </p>
      </td></tr>

    </table>
  </td></tr>
</table>
</body>
</html>"""


def paragraph(html: str) -> str:
    """A paragraph of copy.

    **It receives HTML as it is**, because the copy carries markup of its own
    (`<strong>`, a link). Whatever comes from outside is escaped by whoever passes
    it — see `build_invite_email`, which escapes the invitee's address.

    The body goes in `--foreground` and not in `--muted-foreground`, the other way
    round from the application. On screen the mid grey is the workhorse; in a mail
    it is exactly the tone Gmail's automatic inversion leaves where it was while
    it moves the background. The grey is kept for the kicker, the labels and the
    small print.
    """
    return (
        f'<p class="ll-fg" style="margin:0 0 16px;font-family:{SANS};font-size:15px;'
        f'line-height:1.65;color:{FG};">{html}</p>'
    )


def button(*, href: str, label: str) -> str:
    """The mail's only action.

    A table and not an `<a>` with padding: Outlook ignores the padding of a block
    link and the button comes out the size of the text. The radius comes from
    `--radius`.
    """
    return f"""\
<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 24px;">
  <tr><td class="ll-btn" style="background:{PRIMARY};border-radius:{RADIUS};">
    <a href="{escape(str(href or ""), quote=True)}"
       style="display:inline-block;padding:13px 26px;font-family:{SANS};font-size:15px;
              font-weight:600;color:{PRIMARY_INK};text-decoration:none;">{_t(label)}</a>
  </td></tr>
</table>"""


def data_rows(rows: Sequence[tuple[object, object]]) -> str:
    """Label/value rows: «Caduca el · 14/08/2026».

    The data comes from the database (a document title, a date) and is escaped
    here, not in the caller. One-pixel separators and not a table with a grid,
    which is how the system composes (`DESIGN.md`: hairline dividers).

    An empty list returns the empty string instead of a hollow table.
    """
    if not rows:
        return ""
    cells = []
    for i, (label, value) in enumerate(rows):
        top = "" if i == 0 else f"border-top:1px solid {LINE};"
        cells.append(
            f"""\
  <tr>
    <td class="ll-muted ll-rule" width="40%"
        style="padding:10px 12px 10px 0;{top}font-family:{MONO};font-size:11px;
               text-transform:uppercase;letter-spacing:0.1em;color:{FG_MUTED};
               vertical-align:top;">{_t(label)}</td>
    <td class="ll-fg ll-rule"
        style="padding:10px 0;{top}font-family:{SANS};font-size:14px;line-height:1.5;
               color:{FG};vertical-align:top;">{_t(value)}</td>
  </tr>"""
        )
    body = "\n".join(cells)
    return f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
       class="ll-cell"
       style="width:100%;margin:0 0 24px;background:{CARD};border-top:1px solid {LINE};
              border-bottom:1px solid {LINE};">
{body}
</table>"""


def bullet_list(items: Sequence[object]) -> str:
    """A list, for when the mail brings several things of the same kind.

    A table and not `<ul>`: the margins and the indent of a native list change in
    every client and in Outlook they go out of square. The bullet is a character,
    not an image nor an emoji.
    """
    if not items:
        return ""
    rows = "\n".join(
        f"""\
  <tr>
    <td class="ll-muted" width="16" valign="top"
        style="padding:0 8px 8px 0;font-family:{SANS};font-size:15px;line-height:1.6;
               color:{FG_MUTED};">·</td>
    <td class="ll-fg" style="padding:0 0 8px;font-family:{SANS};font-size:15px;
               line-height:1.6;color:{FG};">{_t(item)}</td>
  </tr>"""
        for item in items
    )
    return f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
       class="ll-cell" style="width:100%;margin:0 0 20px;background:{CARD};">
{rows}
</table>"""


def callout(*, severity: str, title: str, text: str) -> str:
    """A highlighted warning, with the left-hand bar painted by severity.

    The bar is a CELL of colour, not a `border-left`: the Word engine applies
    borders unevenly and a 4px cell is always painted.

    There are only two colours because there are only two in the system:
    `--destructive` for CRITICAL —the only warm colour `DESIGN.md` allows on
    screen— and `--foreground` for the rest. No invented amber and no icons:
    without remote images an icon would be an emoji, and emoji are out.
    """
    danger = severity == "CRITICAL"
    bar = DANGER if danger else FG
    bar_class = "ll-bar-danger" if danger else "ll-bar-fg"
    title_color = DANGER if danger else FG
    title_class = "ll-danger" if danger else "ll-fg"
    return f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
       style="width:100%;margin:0 0 24px;">
  <tr>
    <td class="{bar_class}" width="4" style="width:4px;background:{bar};font-size:0;
           line-height:0;">&nbsp;</td>
    <td class="ll-panel" style="padding:14px 16px;background:{PANEL};">
      <p class="{title_class}"
         style="margin:0 0 6px;font-family:{MONO};font-size:11px;text-transform:uppercase;
                letter-spacing:0.1em;color:{title_color};">{_t(title)}</p>
      <p class="ll-fg" style="margin:0;font-family:{SANS};font-size:14px;line-height:1.6;
                color:{FG};">{_t(text)}</p>
    </td>
  </tr>
</table>"""


def note(html: str) -> str:
    """Small print: the notice of why you are receiving this, which avoids the
    «spam».

    Like `paragraph`, it receives HTML as it is.
    """
    return (
        f'<p class="ll-muted ll-rule" style="margin:24px 0 0;padding-top:16px;'
        f"border-top:1px solid {LINE};font-family:{SANS};font-size:13px;line-height:1.6;"
        f'color:{FG_MUTED};">{html}</p>'
    )
