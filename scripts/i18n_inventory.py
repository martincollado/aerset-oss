# SPDX-License-Identifier: AGPL-3.0-or-later
"""How much Spanish copy there is and WHERE — the measurement behind issue #226.

    uv run python scripts/i18n_inventory.py            # the three sections
    uv run python scripts/i18n_inventory.py surfaces   # 1 · the table
    uv run python scripts/i18n_inventory.py detail     # 2 · mails and error codes
    uv run python scripts/i18n_inventory.py guards     # 3 · guards anchored to Spanish

It lives here and not in a scratchpad because `docs/decisiones/i18n-dossier.md`
quotes its numbers, and a figure that cannot be recomputed is a claim. Same
discipline as `scripts/gen_docs_spots.py`: prose explains WHY, the tool produces
the number.

## The counting method, written so it can be argued with

- **Comments are stripped first**, with this repository's own shared lexer
  (`packages/shared-domain/tests/test_comment_stripping.py`, issue #214). A
  prose comment is not copy, and the naive `/\\*.*?\\*/` swallows real markup.
- **A "segment" is what a translator would receive as one unit**: in markup a
  text node or a translatable attribute (`title`, `alt`, `placeholder`,
  `aria-label`, `label`); in script a string literal; in Python a string literal
  read with `ast`, **docstrings excluded** — a docstring is documentation, not
  served copy.
- **A segment counts as Spanish only if it carries a marker**: an accented
  vowel, `ñ`, `¿`, `¡`, or one of a closed list of function words. Deliberately
  conservative: `Guardar`, `Cancelar` and `Nombre` do NOT count, so every figure
  is a FLOOR and never a ceiling.
- Tailwind class lists, paths, URLs and bare identifiers are dropped.
- Deduplicated **per surface**: a string repeated on two screens counts once,
  because a translator translates it once.

## What it does NOT see, said because it is real

Copy that arrives from the API at runtime and is painted without a literal
(counted separately in section 2), the Sanity content (which lives in a third
party) and short strings with no language marker.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "shared-domain" / "tests"))

from test_comment_stripping import strip_comments  # noqa: E402

# ---------------------------------------------------------------------------
# Is this Spanish?
# ---------------------------------------------------------------------------

#: Closed-class Spanish function words. Chosen because they are impossible in a
#: class list, a path or an identifier, and near-impossible in English.
FUNCTION_WORDS = {
    "de",
    "del",
    "la",
    "el",
    "los",
    "las",
    "un",
    "una",
    "unos",
    "unas",
    "y",
    "o",
    "que",
    "con",
    "sin",
    "para",
    "por",
    "en",
    "no",
    "se",
    "su",
    "sus",
    "tu",
    "tus",
    "es",
    "son",
    "al",
    "lo",
    "ya",
    "este",
    "esta",
    "estos",
    "estas",
    "ese",
    "esa",
    "cuando",
    "si",
    "hay",
    "ha",
    "han",
    "te",
    "le",
    "les",
    "nos",
    "cada",
    "todo",
    "toda",
    "todos",
    "todas",
    "entre",
    "sobre",
    "desde",
    "hasta",
    "pero",
    "aunque",
    "mientras",
    "porque",
    "eres",
    "está",
    "están",
    "puedes",
    "puede",
    "tienes",
    "tiene",
    "hemos",
    "vas",
    "va",
    "ni",
    "ser",
    "haber",
    "muy",
    "más",
    "menos",
    "otro",
    "otra",
    "otros",
    "otras",
    "vuelo",
    "vuelos",
    "rodaje",
    "estudio",
}

ACCENTS = re.compile(r"[áéíóúÁÉÍÓÚñÑ¿¡üÜ]")
WORD = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+")


def is_spanish(text: str) -> bool:
    if ACCENTS.search(text):
        return True
    return bool({w.lower() for w in WORD.findall(text)} & FUNCTION_WORDS)


CLASSES = re.compile(
    r"\b(?:flex|grid|hidden|block|inline|absolute|relative|text-|bg-|border-"
    r"|px-|py-|pt-|pb-|pl-|pr-|mt-|mb-|ml-|mr-|mx-|my-|gap-|w-|h-|min-|max-"
    r"|rounded|shadow|hover:|md:|lg:|sm:|font-|items-|justify-|space-|col-"
    r"|row-|overflow|z-|opacity-|transition|leading-|tracking-)"
)


def is_noise(text: str) -> bool:
    t = text.strip()
    if len(t) < 3 or not WORD.search(t) or CLASSES.search(t):
        return True
    if t.startswith(("http://", "https://", "/", "./", "../", "#", "@")):
        return True
    if re.fullmatch(r"[\w./\-]+", t) and (
        "/" in t or t.endswith((".astro", ".ts", ".tsx", ".py", ".svg", ".png"))
    ):
        return True
    # A single identifier-looking token with no space is not a sentence.
    return " " not in t and not ACCENTS.search(t)


def keep(raw: list[str]) -> set[str]:
    out = set()
    for s in raw:
        s = re.sub(r"\s+", " ", s).strip()
        if not is_noise(s) and is_spanish(s):
            out.add(s)
    return out


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

ATTRIBUTES = ("title", "alt", "placeholder", "aria-label", "label", "descripcion")
RE_ATTR = re.compile(
    r"\b(?:" + "|".join(ATTRIBUTES) + r')\s*=\s*(?:"([^"]{3,400})"|\'([^\']{3,400})\')'
)
RE_LITERAL = re.compile(r"""(?:'((?:[^'\\\n]|\\.){3,400})'|"((?:[^"\\\n]|\\.){3,400})")""")
RE_TAG = re.compile(r"<[^>]*>", re.S)
RE_SCRIPT = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)


def web_segments(path: Path) -> list[str]:
    clean = strip_comments(path.read_text(encoding="utf-8", errors="replace"), lines="line_openers")
    if path.suffix == ".astro":
        parts = clean.split("---")
        front, markup = (
            (parts[1], "---".join(parts[2:]))
            if (len(parts) >= 3 and not parts[0].strip())
            else ("", clean)
        )
    else:
        front, markup = "", clean

    out: list[str] = []
    for m in RE_LITERAL.finditer(front):
        out.append(m.group(1) or m.group(2) or "")

    markup = RE_SCRIPT.sub(" ", markup)
    for rx in (RE_ATTR, RE_LITERAL):
        for m in rx.finditer(markup):
            out.append(m.group(1) or m.group(2) or "")

    text = re.sub(r"\{[^{}]*\}", " ", RE_TAG.sub("\n", markup))
    out.extend(text.split("\n"))
    return out


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return ids


def literals(node: ast.AST, skip: set[int] | None = None) -> list[str]:
    skip = skip or set()
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
            out.append(n.value)
        if isinstance(n, ast.JoinedStr):
            chunks = [
                v.value
                for v in n.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
            ]
            if chunks:
                out.append(" ".join(chunks))
    return out


def python_segments(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    return literals(tree, _docstring_ids(tree))


# ---------------------------------------------------------------------------
# 1 · Surfaces
# ---------------------------------------------------------------------------

#: (name, globs, suffixes kept, path fragments excluded)
SURFACES: list[tuple[str, list[str], tuple[str, ...], tuple[str, ...]]] = [
    (
        "web · marketing público",
        [
            "apps/web/src/pages",
            "apps/web/src/components/layout",
            "apps/web/src/components/marketing",
            "apps/web/src/components/home",
            "apps/web/src/layouts",
        ],
        (".astro",),
        (
            "/pages/studio/",
            "/pages/p/",
            "/pages/dev/",
            "/pages/legal/",
            "extension/privacidad.astro",
        ),
    ),
    (
        "web · legal (las firma una persona)",
        ["apps/web/src/pages/legal", "apps/web/src/pages/extension/privacidad.astro"],
        (".astro",),
        (),
    ),
    (
        "web · /studio",
        ["apps/web/src/pages/studio", "apps/web/src/components/studio"],
        (".astro", ".tsx", ".ts"),
        (),
    ),
    (
        "web · /p/ portafolio",
        ["apps/web/src/pages/p", "apps/web/src/components/portfolio"],
        (".astro", ".tsx"),
        (),
    ),
    (
        "web · componentes e islas (resto)",
        ["apps/web/src/components"],
        (".astro", ".tsx"),
        (
            "/components/studio/",
            "/components/portfolio/",
            "/components/layout/",
            "/components/marketing/",
            "/components/home/",
            "/components/ui/",
        ),
    ),
    ("web · components/ui (vendorizado)", ["apps/web/src/components/ui"], (".tsx", ".astro"), ()),
    # `reserved-slugs.ts` is a reserved-hostname list, i.e. DATA and not copy;
    # `*.test.ts` is a bench; `lib/i18n/` is issue #226's own skeleton and
    # measuring it would be measuring the ruler.
    (
        "web · src/lib",
        ["apps/web/src/lib"],
        (".ts",),
        ("reserved-slugs.ts", ".test.ts", "lib/i18n/"),
    ),
    # `evals/` is an evaluation bench, not served copy: its Spanish sentences are
    # bait for the guards, so counting them would inflate what a translator gets.
    (
        "api · mensajes (402/422/409/404…)",
        ["apps/api/src/aerset_api"],
        (".py",),
        ("/tests/", "/evals/"),
    ),
    (
        "correos · plantilla y envoltorio",
        [
            "packages/shared-domain/src/aerset_domain/mail.py",
            "packages/shared-domain/src/aerset_domain/mail_template.py",
        ],
        (".py",),
        (),
    ),
    (
        "dossier PDF",
        [
            "packages/shared-domain/src/aerset_domain/dossier.py",
            "apps/api/src/aerset_api/dossier.py",
        ],
        (".py",),
        (),
    ),
    (
        "dominio compartido (entitlements, spots, permits…)",
        ["packages/shared-domain/src/aerset_domain"],
        (".py",),
        ("mail.py", "mail_template.py", "dossier.py"),
    ),
    ("worker (avisos, correos)", ["apps/worker/src/aerset_worker"], (".py",), ()),
    (
        "extensión de Chrome",
        ["apps/extension"],
        (".js", ".json", ".html"),
        ("/store/", "node_modules"),
    ),
]


def files_of(globs: list[str], suffixes: tuple[str, ...], excluded: tuple[str, ...]):
    seen = set()
    for g in globs:
        base = ROOT / g
        candidates = (
            [base]
            if base.is_file()
            else (sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else [])
        )
        for p in candidates:
            if p.suffix not in suffixes:
                continue
            rel = str(p.relative_to(ROOT))
            if any(e.strip("/") in rel for e in excluded if e) or rel in seen:
                continue
            seen.add(rel)
            yield p


def section_surfaces() -> None:
    rows, detail = [], {}
    for name, globs, suffixes, excluded in SURFACES:
        unique: set[str] = set()
        n_files = n_with = 0
        per_file = []
        for p in files_of(globs, suffixes, excluded):
            n_files += 1
            here = keep(python_segments(p) if p.suffix == ".py" else web_segments(p))
            if here:
                n_with += 1
                per_file.append((str(p.relative_to(ROOT)), len(here)))
            unique |= here
        rows.append((name, n_files, n_with, len(unique), sum(len(s) for s in unique)))
        detail[name] = sorted(per_file, key=lambda x: -x[1])[:8]

    width = max(len(r[0]) for r in rows)
    print(f"{'SUPERFICIE'.ljust(width)} | ficheros | con copia | cadenas | caracteres")
    print("-" * (width + 47))
    for name, nf, nw, ns, nc in rows:
        print(f"{name.ljust(width)} | {nf:8d} | {nw:9d} | {ns:7d} | {nc:10d}")
    print("-" * (width + 47))
    print(
        f"{'TOTAL'.ljust(width)} | {'':8} | {'':9} | "
        f"{sum(r[3] for r in rows):7d} | {sum(r[4] for r in rows):10d}"
    )
    print("\nLos ficheros con más copia de cada superficie\n")
    for name, top in detail.items():
        if top:
            print(f"- {name}")
            for path, n in top:
                print(f"    {n:5d}  {path}")


# ---------------------------------------------------------------------------
# 2 · The mails, and the error messages by status
# ---------------------------------------------------------------------------

MAIL_MODULES = [
    "apps/api/src/aerset_api/routes/waitlist.py",
    "packages/aerset-cloud/src/aerset_cloud/routes/billing.py",
    "apps/api/src/aerset_api/routes/contacto.py",
    "apps/api/src/aerset_api/routes/invitations.py",
    "apps/worker/src/aerset_worker/jobs/watchdog.py",
    "apps/worker/src/aerset_worker/jobs/document_expiry.py",
]

REJECTIONS = {
    "HTTPException",
    "QuotaExceeded",
    "ConflictError",
    "NotFound",
    "FeatureNotInPlan",
    "ValidationError",
}


def status_of(call: ast.Call) -> str | None:
    func = call.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
    if name not in REJECTIONS:
        return None
    if name != "HTTPException":
        return name
    for kw in call.keywords:
        if kw.arg == "status_code" and isinstance(kw.value, ast.Constant):
            return str(kw.value.value)
    if call.args and isinstance(call.args[0], ast.Constant):
        return str(call.args[0].value)
    return "HTTPException(?)"


def section_detail() -> None:
    print("=" * 78)
    print("LOS CORREOS, uno a uno")
    print("=" * 78)
    total = count = 0
    for rel in MAIL_MODULES:
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and re.match(
                r"build_.*(email|mail)$", node.name
            ):
                found = keep(literals(node, _docstring_ids(node)))
                count += 1
                total += len(found)
                print(f"  {len(found):4d} cadenas · {node.name:34s} {rel}")
    shell = ROOT / "packages/shared-domain/src/aerset_domain/mail_template.py"
    tree = ast.parse(shell.read_text(encoding="utf-8"))
    found = keep(literals(tree, _docstring_ids(tree)))
    total += len(found)
    print(f"  {len(found):4d} cadenas · (envoltorio) {' ':22s}{shell.relative_to(ROOT)}")
    print(f"\n  {count} correos · {total} cadenas en castellano\n")

    print("=" * 78)
    print("LOS MENSAJES DE ERROR DE LA API, por código")
    print("=" * 78)
    by_status: dict[str, set[str]] = {}
    for p in sorted((ROOT / "apps/api/src/aerset_api").rglob("*.py")):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        skip = _docstring_ids(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                status = status_of(node)
                if status:
                    by_status.setdefault(status, set()).update(keep(literals(node, skip)))
    total = 0
    for status, strings in sorted(by_status.items(), key=lambda x: -len(x[1])):
        print(f"  {len(strings):4d} cadenas · {status}")
        total += len(strings)
    print(f"\n  {total} cadenas de rechazo con frase en apps/api\n")


# ---------------------------------------------------------------------------
# 3 · The guards anchored to Spanish copy
# ---------------------------------------------------------------------------

COPY_TREES = [
    "apps/web/src",
    "apps/api/src/aerset_api",
    "apps/worker/src/aerset_worker",
    "packages/shared-domain/src/aerset_domain",
]

TEST_TREES = [
    "packages/shared-domain/tests",
    "apps/api/tests",
    "apps/worker/tests",
]


def section_guards() -> None:
    print("=" * 78)
    print("GUARDIAS ANCLADOS A COPY EN CASTELLANO")
    print("=" * 78)
    print(
        "\nUn guardia está ANCLADO cuando un literal suyo (a) lleva marca de\n"
        "castellano y (b) aparece VERBATIM en la copia servida. Eso separa «el\n"
        "test tiene un mensaje en castellano» de «la aguja del test ES la copia».\n"
    )
    corpus = "\n".join(
        p.read_text(encoding="utf-8", errors="replace")
        for tree in COPY_TREES
        for p in (ROOT / tree).rglob("*")
        if p.is_file() and p.suffix in {".astro", ".tsx", ".ts", ".py"}
    )
    results = []
    for tree in TEST_TREES:
        base = ROOT / tree
        if not base.is_dir():
            continue
        for p in sorted(base.glob("test_*.py")):
            try:
                parsed = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            anchors = {
                s.strip()
                for s in literals(parsed, _docstring_ids(parsed))
                if len(s.strip()) >= 5 and is_spanish(s) and s.strip() in corpus
            }
            if anchors:
                results.append((p.relative_to(ROOT), sorted(anchors, key=len, reverse=True)))
    results.sort(key=lambda r: -len(r[1]))
    total = 0
    for path, anchors in results:
        total += len(anchors)
        if len(anchors) >= 3:
            print(f"\n{len(anchors):3d} anclas · {path}")
            for a in anchors[:4]:
                print(f"         «{a[:92]}»")
    strong = sum(1 for _, a in results if len(a) >= 3)
    print(
        f"\n{len(results)} ficheros de test con anclas, {total} anclas en total; "
        f"{strong} con tres o más (los de arriba)."
    )


def main() -> None:
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "surfaces"):
        section_surfaces()
        print()
    if which in ("all", "detail"):
        section_detail()
    if which in ("all", "guards"):
        section_guards()


if __name__ == "__main__":
    main()
