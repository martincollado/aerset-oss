# SPDX-License-Identifier: AGPL-3.0-or-later
"""A studio form never sends what it could not see, and never paints a raw 422.

Production, 2026-10-02: «Mover el rodaje» posted `project_id=""` and
`location_id=""` — its two selects had no options, because the panel had been
opened in place without the render that reads the lists — and the handler
spread them over the shoot's current values. The API answered FastAPI's own
422 and the screen printed it as it came: «Input should be a valid UUID,
invalid length: expected length 32 for simple format, found 0», twice, in
English, on a Spanish screen.

Two textual sweeps with their probes, in the style of `test_no_promises.py`:

1. **A raw id field.** `<x>_id: str(fd, '<x>_id')` sends `""` the moment the
   field is missing or its select is empty. Every one left in the studio is in
   `RAW_ID_FIELDS_WITH_REASON`, saying why it cannot arrive empty; a new one
   is red until somebody writes that reason — or uses `keepIfBlank` /
   `optStr` / `keepCurrentOption`, which is the fix. The registry may only
   shrink, and an entry that no longer matches is red too.
2. **A raw API detail.** `e.detail` printed on a screen is Pydantic's English
   the day the API answers its own 422. The ONE door is `errorMessage`
   (`lib/forms.ts`), which composes the sentence per field from the catalogue
   (`formErrors`). `RAW_DETAIL_WITH_REASON` names the two reads left and why
   they are safe; it may only shrink.

What these do NOT see, said out loud: a select whose options come from a list
that can fail is not a textual shape — those were swept by hand on the same
day (`keepCurrentOption`), and the field sentences themselves are pinned by
`apps/web/src/lib/validation-issues.test.ts`.
"""

from __future__ import annotations

import re
from pathlib import Path

from test_comment_stripping import strip_comments

ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "apps" / "web" / "src"
STUDIO_PAGES = WEB / "pages" / "studio"

RAW_ID = re.compile(r"\b(\w+_id)\s*:\s*str\(\s*fd\s*,\s*'(\w+)'\s*\)")
RAW_DETAIL = re.compile(r"\b(?:e|err|error)\.detail\b")

#: `(path under apps/web/src, field)` → why that read cannot send `""`.
RAW_ID_FIELDS_WITH_REASON: dict[tuple[str, str], str] = {
    ("pages/studio/vuelos/index.astro", "equipment_id"): (
        "a `required` select over an equipment list read WITHOUT a catch (the page "
        "fails whole if it fails), and on an edit `keepCurrentOption` keeps the "
        "flight's own aircraft"
    ),
    ("pages/studio/equipo/reparaciones.astro", "equipment_id"): (
        "the form is not drawn without equipment (EmptyState), and the select is `required`"
    ),
    ("pages/studio/equipo/index.astro", "equipment_id"): (
        "a hidden input written from the row's own id (`d.id`)"
    ),
    ("pages/studio/incidencias/nuevo.astro", "flight_id"): (
        "the repaint snapshot of what was typed; the body sent to the API reads it with `optStr`"
    ),
    ("pages/studio/rodajes/index.astro", "project_id"): (
        "a creation: `required` selects over lists read WITHOUT a catch, and the form "
        "is only offered when the studio has projects and locations (`canCreate`)"
    ),
    ("pages/studio/rodajes/index.astro", "location_id"): ("same as `project_id` on the same form"),
    ("pages/studio/rodajes/[id]/checklists.astro", "template_id"): (
        "a hidden input on each template's own button"
    ),
    ("pages/studio/rodajes/[id]/equipo.astro", "crew_member_id"): (
        "the add-crew form is drawn only when somebody is available to add, and its "
        "select has no empty option"
    ),
}

#: path under apps/web/src → why its `.detail` read never paints a raw 422.
RAW_DETAIL_WITH_REASON: dict[str, str] = {
    "lib/forms.ts": "it IS the door: the raw detail is returned only when the API sent a sentence",
    "pages/studio/rodajes/[id]/meteo.astro": (
        "read only on a 429, whose detail is the rate limiter's own Spanish sentence"
    ),
    "components/agent/AgentPanel.tsx": (
        "its three routes (`chat`, `feedback`, `sessions`) answer `errorMessage`, and "
        "`stream` replaces a 422 list with the catalogue sentence before passing it on"
    ),
}


def _sources(root: Path) -> list[Path]:
    return sorted(
        p
        for p in root.rglob("*")
        if p.suffix in {".astro", ".ts", ".tsx"}
        and not p.name.endswith(".test.ts")
        and "/i18n/" not in p.as_posix()
    )


def _raw_ids(text: str) -> set[str]:
    return {field for field, key in RAW_ID.findall(strip_comments(text)) if field == key}


def _found_raw_ids() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path in _sources(STUDIO_PAGES):
        rel = path.relative_to(WEB).as_posix()
        for field in _raw_ids(path.read_text(encoding="utf-8")):
            found.add((rel, field))
    return found


def _found_raw_details() -> set[str]:
    return {
        path.relative_to(WEB).as_posix()
        for path in _sources(WEB)
        if RAW_DETAIL.search(strip_comments(path.read_text(encoding="utf-8")))
    }


def test_the_raw_id_probe_bites():
    assert _raw_ids("const body = { project_id: str(fd, 'project_id') };") == {"project_id"}
    assert _raw_ids("project_id: keepIfBlank(str(fd, 'project_id'), current.project_id)") == set()
    assert _raw_ids("client_id: optStr(fd, 'client_id')") == set()
    # Said in a comment it is prose, not a read.
    assert _raw_ids("// project_id: str(fd, 'project_id') wiped the shoot") == set()


def test_no_new_handler_sends_a_raw_id_field():
    unexplained = _found_raw_ids() - RAW_ID_FIELDS_WITH_REASON.keys()
    assert not unexplained, (
        "these handlers send an id field straight from the form, so an empty or "
        'missing field reaches the API as `""` (a raw 422) or overwrites what is '
        "stored. Use `keepIfBlank` on an update, `optStr` for an optional link, and "
        "`keepCurrentOption` on the select — or write why it cannot be empty:\n  - "
        + "\n  - ".join(f"{p} · {f}" for p, f in sorted(unexplained))
    )


def test_every_raw_id_exception_still_protects_something():
    stale = RAW_ID_FIELDS_WITH_REASON.keys() - _found_raw_ids()
    assert not stale, f"no longer read raw, take them out of the registry: {sorted(stale)}"


def test_the_raw_detail_probe_bites():
    assert RAW_DETAIL.search("error = e instanceof ApiError ? e.detail : copy.unexpectedError;")
    assert not RAW_DETAIL.search("const next = (event as CustomEvent).detail?.value;")
    assert not RAW_DETAIL.search("error = errorMessage(e, locale, copy.unexpectedError);")


def test_no_screen_paints_a_raw_api_detail():
    unexplained = _found_raw_details() - RAW_DETAIL_WITH_REASON.keys()
    assert not unexplained, (
        "these files print an API error's `detail` as it came, and the day the API "
        "answers its own 422 that is Pydantic's English. Use `errorMessage(e, locale, "
        "fallback)` from `lib/forms.ts`:\n  - " + "\n  - ".join(sorted(unexplained))
    )


def test_every_raw_detail_exception_still_protects_something():
    stale = RAW_DETAIL_WITH_REASON.keys() - _found_raw_details()
    assert not stale, f"no longer read raw, take them out of the registry: {sorted(stale)}"


def test_the_one_door_composes_a_422_from_the_catalogue():
    forms = (WEB / "lib" / "forms.ts").read_text(encoding="utf-8")
    body = forms[forms.index("export function errorMessage(") :]
    body = body[: body.index("\n}\n")]
    assert "validationSentence(" in body and "formErrorsFor(locale)" in body
    # And `ApiError` carries the fields from every place that builds one from a body.
    api = (WEB / "lib" / "api.ts").read_text(encoding="utf-8")
    from_a_body = re.findall(r"new ApiError\(res\.status, detail[^)]*\)", api)
    assert from_a_body and all(call.endswith("issues)") for call in from_a_body), from_a_body


def _field_keys(locale_file: str) -> set[str]:
    text = (WEB / "lib" / "i18n" / locale_file).read_text(encoding="utf-8")
    block = text[text.index("  formErrors: {") :]
    fields = block[block.index("fields: {") : block.index("},")]
    return set(re.findall(r"^\s+(\w+):", fields, re.M))


def test_both_languages_name_the_same_fields():
    # `fields` is a `Record<string, string>`, so the compiler does NOT catch a
    # field one language forgot: the reader would get the generic sentence in
    # one language and the precise one in the other.
    es, en = _field_keys("es.ts"), _field_keys("en.ts")
    assert es and es == en, {"only_es": es - en, "only_en": en - es}
    assert {"project_id", "location_id", "scheduled_date"} <= es
