# SPDX-License-Identifier: AGPL-3.0-or-later
"""A check that FAILS when a raw parse of a number reappears in a form path
(issue #178).

`Number("12,5")` is `NaN`. The studio's shared helper did that and answered
`null`, so a decimal written the Spanish way —which is how 100% of this
product's audience writes it— **disappeared without a single error and with the
form saying it had been saved**. It came up once in the amount of a repair
(#113), it was fixed there, and the hole was still open in nine more screens.
This is what was missing then: something that warns about the tenth.

It lives here, one floor above the applications, for the same reason as
`test_web_tokens.py`, `test_brand.py` and `test_money_authority.py`: it is the
only place in the repository that has the whole tree in front of it.
`shared-domain` may not IMPORT from `apps/*`, but a test may READ it.

## The four things it asserts, and why each one

1. **Nobody parses a form value with `Number()`.** Not `parseFloat`, not
   `parseInt`, not `valueAsNumber`. The only place in the studio where a number
   is read is `packages/numbers/numbers.ts`.
2. **No form field is `type="number"`.** It is not cosmetic and it is half the
   bug: with a comma that control sends the **empty string**, so the best parser
   put behind it never sees the comma; and `min`/`max`/`step` block the
   submission of the WHOLE form, which is the rule `DESIGN.md` already writes
   three times. The list of the ones that are left **may only shrink**.
3. **`forms.ts` delegates and does not parse.** A `Number(` that reappears there
   is this issue again, in the same file.
4. **`numbers.ts` imports nothing and its suite is plugged into CI.** The first
   is what allows running it with `node --test` with no bundler; the second is
   what stops that suite from becoming an ornament.

## The signals are TEXTUAL

Just as in `test_money_authority.py` and in `test_plan_capabilities_web.py`: a
file that leaves a list has to stop naming the pattern in its prose too. That is
why the comments are stripped before looking — otherwise, explaining the bug next
to the fix would leave the test red for ever. **The one that strips them is
`test_comment_stripping.py`**, a single one for the nine sweeps since #214: the
copy that used to be here treated any `/*` as the opening of a comment, so a path
written in prose blinded half a screen without going red.

And the limit, written down because it is real: this sees `Number(fd.get(...))`
and it sees `type="number"`. **It does not see** a `Number(x)` over a variable
that came from a field three functions further up. What covers that gap is point
2: if the field cannot be `type="number"`, the place where it is read is in plain
sight.
"""

import json
import re
from pathlib import Path

from test_comment_stripping import strip_comments

ROOT = Path(__file__).resolve().parents[3]

#: The two trees with forms —the studio and the panel— **plus the place where
#: what is shared lives**. That third one is in since the authority moved out of
#: `apps/`: without it, the only file that may really call `Number()` would also
#: be the only one nobody sweeps, and an `fd.get(` that appeared inside would be
#: seen by nobody.
ARBOLES = ("apps/web/src", "packages/numbers")

#: The only file that is allowed to call `Number()` over something typed in. It
#: is, literally, this test's reason to exist.
#:
#: **It lives OUTSIDE the two applications since 2026-08-12**, in `packages/`,
#: which is where this repository puts «lo transversal que necesitan todas las
#: aplicaciones y no es de ninguna». It used to be in `apps/web/src/lib`, and
#: while it was there the panel could not use it without copying it. Both webs
#: alias it to `@numbers` in their `tsconfig.json`; it is not a pnpm package and
#: it cannot be one, because they are two different pnpm workspaces. It does not
#: need to be: that file **imports nothing**, so there is nothing to resolve.
AUTORIDAD = "packages/numbers/numbers.ts"


# --- reading the tree without tripping over the prose ------------------------


def _sources() -> dict[str, str]:
    """Every `.astro`, `.ts` and `.tsx` of both webs, already without comments."""
    outside = ("/node_modules/", "/dist/", "/.astro/")
    found_one: dict[str, str] = {}
    for base in ARBOLES:
        for path in (ROOT / base).rglob("*"):
            if path.suffix not in {".astro", ".ts", ".tsx"} or not path.is_file():
                continue
            text = str(path)
            if any(part in text for part in outside):
                continue
            name = str(path.relative_to(ROOT))
            found_one[name] = strip_comments(path.read_text(encoding="utf-8"))
    return found_one


# --- 1. the raw parse of a form value ----------------------------------------

#: Where a typed-in value comes from. `fd`/`form` are the names the whole studio
#: uses for a POST's `FormData`.
_ORIGIN = r"(?:fd|form|formData|datos)\.get\(|\.valueAsNumber"
#: What may NOT be done to it.
_RAW = r"\b(?:Number|parseFloat|parseInt)\s*\("

SENAL_PARSEO = re.compile(
    rf"(?:{_RAW}[^\n]*(?:{_ORIGIN}))|(?:(?:{_ORIGIN})[^\n]*{_RAW})|\.valueAsNumber"
)

#: **The places that still read a typed-in number without going through the authority.**
#:
#: **Empty since 2026-08-12**, and that is why the list stays written down: an
#: empty list says the assertion is «ninguno», not «nadie ha mirado». What was
#: inside were the two panel screens that built a JSON body with
#: `Number(form.get(...))` —the campaign coupon and a partner's sign-up—, and
#: both of them decided money: a `Number("")` (which is what a `type="number"`
#: with a comma sends) gave **0**, so a coupon came out at 0 % and an agreement
#: was signed at 0 % commission.
#:
#: This list **may only shrink**.
RAW_PARSING_PENDING: frozenset[str] = frozenset()


def _with_raw_parsing() -> set[str]:
    return {n for n, t in _sources().items() if SENAL_PARSEO.search(t)}


def test_no_form_path_parses_a_number_raw():
    """It falls the day somebody writes `Number(fd.get('peso'))` again.

    It is the exact bug of #178: `Number("0,9")` is `NaN`, the helper turned it
    into `null` and the drone's weight was saved empty without saying anything.
    """
    new_ones = _with_raw_parsing() - RAW_PARSING_PENDING
    assert not new_ones, (
        f"these read a typed number without going through {AUTORIDAD}: {sorted(new_ones)}. "
        "`Number('12,5')` is NaN — use `num()` from `lib/forms` in the studio, or "
        "`readNumber` from `@numbers` in the panel and in the islands, so the comma is "
        "read and what is unreadable is rejected out loud."
    )


# --- 2. the field that eats the comma before anybody sees it ------------------

#: Only the ATTRIBUTE form (`type="number"`, `type={'number'}`, `type: 'number'`).
#: The unquoted `number` is TypeScript's type annotation and has nothing to do
#: with it — without this distinction the sweep accused `meridian-canvas.ts`.
NUMBER_TYPE_SIGNAL = re.compile(r"""type\s*[=:]\s*\{?\s*["']number["']""")

#: **The forms that still use `type="number"`.**
#:
#: **Empty since 2026-08-12.** The four that were left belonged to the panel, and
#: they stayed then because fixing them first required deciding where the panel
#: parses: `apps/backoffice-web` is another pnpm application and did not share a
#: single TypeScript module with `apps/web`. Copying `numbers.ts` was not an
#: option —it would be the second source of truth this repository has spent years
#: removing— and a pnpm package would force merging the two workspaces. The way
#: out was neither of the two: the file **imports nothing**, so it is enough to
#: move it up to `packages/` and have both webs alias it by PATH (`@numbers`),
#: just like `packages/brand-fonts` (issue #146). The property that existed so
#: that it could be run with `node --test` turned out to be the one that makes it
#: shareable too.
#:
#: This list **may only shrink**.
NUMBER_TYPE_PENDING: frozenset[str] = frozenset()


def _es_de_un_input(text: str, posicion: int) -> bool:
    """Does that `type="number"` accuse a field, or is it ANOTHER tag's attribute?

    The signal was only the string, and that accused the product's first chart
    falsely: `recharts` labels its axes with `<XAxis type="number">`, which is not
    a form field, nobody submits it and **it cannot be written any other way** —
    it is the library's API. Second time this has needed refining; the first was
    TypeScript's unquoted `number`, above.

    What the rule is after is a FIELD: the sanitisation that eats the comma and
    the `min`/`max` that block the whole submission belong to the `input` element
    and to no other. So it is discarded only when the attribute belongs **to a tag
    that is not `input`**; outside a tag —`{ type: 'number' }` in a configuration
    object, which is the other form this signal has always accepted— it keeps
    accusing, because there it is not known which element will end up carrying it.
    """
    apertura = text.rfind("<", 0, posicion)
    if apertura == -1 or ">" in text[apertura:posicion]:
        return True  # it is not inside any tag: keep accusing
    label = re.match(r"<([A-Za-z][\w.-]*)", text[apertura:posicion])
    return label is None or label.group(1).lower() == "input"


def _with_a_number_input() -> set[str]:
    return {
        n
        for n, t in _sources().items()
        if any(_es_de_un_input(t, m.start()) for m in NUMBER_TYPE_SIGNAL.finditer(t))
    }


def test_no_new_field_is_type_number():
    """A `type="number"` is the comma lost BEFORE reaching the server.

    Its value sanitisation algorithm only admits a number with a dot, so on
    submission `""` arrives and there is nothing to parse. And `min`/`max` block
    the whole form, which is `DESIGN.md`'s rule. The substitute is `type="text"`
    with `inputmode="decimal"` or `"numeric"`, and the range travels in `num()`'s
    `formato`.
    """
    new_ones = _with_a_number_input() - NUMBER_TYPE_PENDING
    assert not new_ones, (
        f'these fields are `type="number"`: {sorted(new_ones)}. With a comma they send the '
        'empty string and their `min`/`max` block the whole form: use `type="text"` '
        'with `inputmode="decimal"` (or `"numeric"`) and put the range in the `formato` of '
        "`num()` / `readNumber`."
    )


def test_the_list_does_not_lie():
    """A fixed file has to LEAVE the list.

    Otherwise the debt turns into the permanent exception nobody reviews and then
    it protects the wrong way round. Same rule as in `test_money_authority.py`.
    """
    arreglados = NUMBER_TYPE_PENDING - _with_a_number_input()
    assert not arreglados, (
        f'these no longer use type="number": drop them from NUMBER_TYPE_PENDING {sorted(arreglados)}'
    )
    resueltos = RAW_PARSING_PENDING - _with_raw_parsing()
    assert not resueltos, (
        f"these no longer parse by hand: drop them from RAW_PARSING_PENDING {sorted(resueltos)}"
    )


# --- 3. the path that IS right, pinned so it cannot fall away silently -------


def test_the_form_helper_delegates_and_does_not_parse():
    """`forms.ts::num` may not call `Number()` again.

    It is where the bug was. A `Number(` that reappears in that file is the same
    issue in the same place.
    """
    source = (ROOT / "apps/web/src/lib/forms.ts").read_text(encoding="utf-8")
    clean = strip_comments(source)
    assert "readNumber" in clean, "forms.ts::num has to delegate to packages/numbers"
    assert not re.search(_RAW, clean), (
        f"forms.ts parses numbers on its own again; the only place for that is {AUTORIDAD}"
    )


def test_the_authority_imports_nothing():
    """`numbers.ts` with no `import` is what lets it run with `node --test`.

    With no bundler there is nobody to resolve the `@/` alias, so an import here
    leaves the behaviour suite unable to load — and a suite that does not run
    pins nothing.
    """
    source = (ROOT / AUTORIDAD).read_text(encoding="utf-8")
    clean = strip_comments(source)
    assert not re.search(r"^\s*import\s", clean, flags=re.M), (
        f"{AUTORIDAD} has gained an import: `node --test` can no longer load it without a "
        "bundler. See the header of numbers.test.ts"
    )


def test_the_behaviour_suite_is_plugged_in():
    """The sweep above looks at the tree; the `node --test` looks at the function.

    Both are needed and neither replaces the other, so the `script` and the CI
    step are checked here: a suite nobody runs is decoration.
    """
    assert (ROOT / "packages/numbers/numbers.test.ts").exists()
    package = json.loads((ROOT / "apps/web/package.json").read_text(encoding="utf-8"))
    assert "node --test" in package["scripts"].get("test", ""), (
        "apps/web has lost its `test` script"
    )
    ci = (ROOT / ".github/workflows/ci.yaml").read_text(encoding="utf-8")
    assert "pnpm run test" in ci, "the `node --test` step has left CI"


def test_it_is_not_formatted_with_toLocaleString():
    """The other half of the journey, and the rule this file actually enforces.

    `formatNumber` is arithmetic by hand because a format a library decides is a
    format that changes with the version of the runtime, and because
    `formatDecimals` has to FIX the decimals of a column — a column where the
    comma moves is a column nobody can read.

    **Amendment of 2026-08-20 (issue #226, the owner's decision), and it is a
    reason and not an assertion.** This docstring used to justify the ban with
    «the web's container does not install ICU, so `toLocaleString('es-ES')`
    returns rubbish without giving any error». That premise was measured against
    the image the two webs actually run and is false: `node:26-alpine` carries
    ICU 78.3 on both architectures (i18n dossier §2.1). The check below has not
    moved a character — this is the guard that keeps the rule alive, and a guard
    justified by a premise its own repository has declared false is a guard the
    next reader deletes.

    **The Python side is a different image and its premise still holds**
    (dossier §2.7: no locale installed at all), which is why `stripe_money.py`
    and its test were deliberately left alone.
    """
    source = (ROOT / AUTORIDAD).read_text(encoding="utf-8")
    assert "toLocaleString" not in strip_comments(source)


# --- 4. the round trip carries a LANGUAGE, and the same one on both halves ----
#
# Issue #226 gave `packages/numbers` a `locale`: `NumberSpec.locale` decides the
# one genuinely ambiguous string on the way in (`1.184`) and
# `formatNumber`/`formatDecimals` decide the separator on the way out. What it
# did NOT do is hand it to anybody — the module took the parameter and every
# caller in the tree still used the default.
#
# **The studio is the caller, because the studio is where the language belongs to
# a PERSON** (the account preference of migration 0096, which this file does not
# name: `test_account_language_web.py` keeps the list of Python that may, and
# that list may only shrink — reading it is not this sweep's job) rather than to
# an address. And it is also where the two halves meet: a studio screen paints a
# value into a field and reads that same field back on the next POST.
#
# **Half of it is worse than none, and that is the whole reason this check
# exists.** A field painted `1.184` and read back as `1,184` is issue #178
# again, with the same ending — a number that changes value on being re-saved,
# with no error anywhere and with the form saying it was saved. What is asserted
# is therefore not «the studio is translated» but «no call in the studio decides
# a separator by omission».

#: The studio's tree, plus the components ONLY the studio mounts.
#:
#: The list is written out rather than derived: `apps/web/src/components` also
#: holds what marketing paints, and marketing's language comes from the ADDRESS
#: (`localeFromPath`) — a sweep over the whole folder would demand a session
#: locale from a component that has none. Each of the four is reached from a
#: `/studio/**` page and from nowhere else, and `test_the_studio_components_are_
#: still_the_studio's` re-measures that instead of trusting this comment.
STUDIO_COMPONENTS = (
    "apps/web/src/components/ForecastHoursTable.astro",
    "apps/web/src/components/ShootWeatherPanel.astro",
    "apps/web/src/components/spots/SpotPanel.tsx",
    "apps/web/src/components/spots/SpotsMap.tsx",
    "apps/web/src/components/storyboard/Board.tsx",
    # Wave 65, issue #260. It prints the surface of a shape nobody has saved
    # yet, and it is the studio's alone for the same reason the five above are:
    # its language comes from the SESSION, so a call with no locale here would
    # decide a separator by omission on the one screen where the number is a
    # preview of what is about to be stored.
    "apps/web/src/components/locations/AreaEditor.tsx",
)

#: The four functions that decide a separator, and the studio helper that wraps
#: the first of them.
_DECIDES_A_SEPARATOR = re.compile(r"\b(formatNumber|formatDecimals|readNumber|num)\s*\(")

#: **The fields read WITHOUT a locale, on purpose: the coordinates.**
#:
#: It is a rule about what the field IS and not a list of files, which is why it
#: is written as the two names. A coordinate is not a quantity somebody reads: it
#: is a code that gets transcribed into ENAIRE, into Google Maps and into the
#: Ministry's form, so it is painted back with a DOT in every language — and
#: `SpotPicker`'s map writes that same field from JavaScript with a dot too.
#: Reading it under the default (Spanish) is what keeps both forms working:
#: `43,4623` and `43.4623` come out the same number. See the header of
#: `packages/numbers`.
#: `centre_lat`/`centre_lon` are the CENTRE of a circle (issue #260, wave 65) and
#: the rule is the same one, because it is about what the field IS and not about
#: which screen it is on: that pair is transcribed into ENAIRE and into the
#: Ministry's form exactly like the location's own point, and the editor writes
#: it back from JavaScript with a DOT. A `locale` there would repaint it with a
#: comma in Spanish, which is the one separator those two surfaces cannot read.
COORDINATE_FIELDS = frozenset({"lat", "lon", "centre_lat", "centre_lon"})


def _balanced(text: str, opening: int, brackets: str = "()") -> str:
    """From an opening bracket to the one that matches it.

    A regex cannot do this: every one of these calls carries an object literal
    or a nested call inside, so `[^)]*` stops at the first inner `)` and the
    `locale` that comes after it is never seen. Same for the `{ … }` of a spec
    hoisted into a constant, which is why the pair is a parameter — the first
    version of this counted parentheses over a brace and answered the rest of
    the file, which reads as «it does carry a locale» for every constant.
    """
    left, right = brackets
    depth = 0
    for i in range(opening, len(text)):
        if text[i] == left:
            depth += 1
        elif text[i] == right:
            depth -= 1
            if depth == 0:
                return text[opening : i + 1]
    return text[opening:]


def _studio_sources() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in (ROOT / "apps/web/src/pages/studio").rglob("*"):
        if path.suffix in {".astro", ".ts", ".tsx"} and path.is_file():
            found[str(path.relative_to(ROOT))] = strip_comments(path.read_text(encoding="utf-8"))
    for name in STUDIO_COMPONENTS:
        found[name] = strip_comments((ROOT / name).read_text(encoding="utf-8"))
    return found


def _spec_of_a_named_constant(text: str, arguments: str) -> str | None:
    """`num(fd, 'weight_g', WEIGHT)` → the body of `const WEIGHT = { … }`.

    Two screens share one spec between the two fields that have to read alike
    —the equipment's weight and the proposal that comes out of it— and hoisting
    it is the RIGHT thing there: one object, one locale, no way for the two to
    drift. Accusing it would push whoever reads this into inlining the object
    twice, which is the drift itself.
    """
    last = arguments.rsplit(",", 1)[-1].strip().rstrip(")").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", last):
        return None
    declaration = re.search(rf"\b(?:const|let|var)\s+{re.escape(last)}\s*=\s*\{{", text)
    return None if declaration is None else _balanced(text, declaration.end() - 1, "{}")


def _decided_by_omission() -> list[str]:
    guilty: list[str] = []
    for name, text in _studio_sources().items():
        for m in _DECIDES_A_SEPARATOR.finditer(text):
            arguments = _balanced(text, m.end() - 1)
            if "locale" in arguments:
                continue
            field = re.match(r"\(\s*fd\s*,\s*['\"]([^'\"]+)['\"]", arguments)
            if field is not None and field.group(1) in COORDINATE_FIELDS:
                continue
            spec = _spec_of_a_named_constant(text, arguments)
            if spec is not None and "locale" in spec:
                continue
            line = text[: m.start()].count("\n") + 1
            guilty.append(f"{name}:{line} {m.group(1)}{arguments[:70]}")
    return guilty


def test_no_studio_call_decides_a_separator_by_omission():
    """Every read and every paint in the studio names the convention it uses.

    The one exception is the coordinates, and it is written above with its
    reason. Everything else takes the locale of the SESSION, so the value a
    field paints is a value the next POST can read back.

    **What this cannot see, written down because it is real**: the signal is the
    identifier `locale` inside the call. It cannot tell that the two halves of
    one screen carry the SAME locale — what makes that true is that there is
    exactly one `locale` in scope per page, resolved once from
    `Astro.locals.session`. And a call that passed a differently named variable
    would slip past. What it does catch is the failure that actually happens:
    somebody adds a field, copies the call next to it, and leaves the separator
    to a default that is only right in one language.
    """
    guilty = _decided_by_omission()
    assert not guilty, (
        "these studio calls leave the decimal separator to the default instead of taking "
        f"the session's locale: {guilty}. Read it once per page —"
        "`const locale = Astro.locals.session.locale;`— and pass it to BOTH halves: to "
        "`num()`/`readNumber` on the way in and to `formatNumber`/`formatDecimals` on the "
        "way out. Half of it is issue #178 again in another language."
    )


def test_the_studio_components_are_still_the_studios():
    """The five named components may not be reachable from marketing.

    A marketing page's language comes from its ADDRESS and not from a session,
    so if one of these ends up being painted there too, the property this check
    is written on stops holding and the list has to be split rather than grown.
    """
    for name in STUDIO_COMPONENTS:
        assert (ROOT / name).exists(), f"{name} has moved; fix STUDIO_COMPONENTS"
    stem = {name: Path(name).stem for name in STUDIO_COMPONENTS}
    for path in (ROOT / "apps/web/src/pages").rglob("*.astro"):
        if "/pages/studio/" in str(path).replace("\\", "/"):
            continue
        text = strip_comments(path.read_text(encoding="utf-8"))
        for name, needle in stem.items():
            assert f"/{needle}'" not in text and f'/{needle}"' not in text, (
                f"{path.relative_to(ROOT)} mounts {name}, which this file assumes is the "
                "studio's alone. A marketing page takes its language from the address, "
                "not from a session."
            )
