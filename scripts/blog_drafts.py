# SPDX-License-Identifier: AGPL-3.0-or-later
"""Push the `docs/blog/*.md` sources to Sanity AS DRAFTS (issues #234 and #262).

    uv run python scripts/blog_drafts.py                    # dry run: writes nothing
    uv run python scripts/blog_drafts.py --apply            # writes the drafts
    uv run python scripts/blog_drafts.py --apply --only importar-registro-dji

**Without `--apply` it writes nothing.** Same default as
`scripts/sync_catalog_images.py`, and for the same reason: the mistake that
matters here —a text reaching the archive before a person read it— is not
undone by deleting the document, because the archive is public while it is up.

## It can only ever write a draft

Every document id this script composes is `drafts.post-<slug>`, and
`_check_only_drafts()` refuses the whole run if any id lacks that prefix. There
is no flag, no environment variable and no argument that publishes: publishing
is a click a person makes in the Studio. That is issue #234's rule («borradores
primero, siempre») turned into something the script cannot get around.

The draft overlay is what stg already shows and production never does — the web
only sees drafts where there is a read token (`apps/web/src/lib/sanity.ts`), and
production carries none.

## Idempotent by slug

The mutation is `createOrReplace` over `drafts.post-<slug>`, and every `_key`
inside the body is derived from its position (`b3`, `b3s1`, `b3l0`), never
random. So running this twice with the same file produces the same document
byte for byte and Sanity records no new revision. Re-running after editing a
paragraph replaces the draft in place; it does not pile up a second one.

`--only` takes slugs and narrows the run. It is there for the second pass, when
one article changed and re-uploading the other nine would put ten of them back
under review.

## What it refuses to upload

The #223 sweep runs FIRST, over the same `CONSTRUCTIONS` catalogue that guards
the product (`packages/shared-domain/tests/test_no_promises.py`), imported and
not transcribed. A hit stops the run for every file, not just the guilty one:
a catalogue of promises is the kind of thing that gets skipped once and then
always.

It also refuses italic. `*a*` is painted exactly like normal text on the
article page —the brand ships no italic cut, and `[slug].astro` writes down why
at length— so an emphasis that only exists in the Markdown is emphasis nobody
will ever see.

## The screenshots do NOT go up, and that was measured

`docs/blog/*.md` name their captures in `screens:`, and this script leaves them
on disk. The reason is in `apps/web/src/pages/blog/[slug].astro`: the body is
rendered by `<PortableText>` with no `components` prop, so a block of a type the
library does not know —an `image`— falls to `astro-portabletext`'s
`UnknownType.astro`, which emits `<div style="display:none">` with a warning
inside. **An illustrated article would come out with its pictures missing and
nothing anywhere would go red.** Every one of the nineteen documents in the
dataset confirms the same shape from the other side: 491 body blocks, all of
them `_type: "block"`, and the only image any article carries is its
`featuredImage`.

So today an article holds one image, its cover, and the captures live beside
the source. Changing that is two edits in two places —an `image` block in the
Studio's schema, which is not in this repository, and a `components.types.image`
in `[slug].astro`— and it is the owner's call, not this script's.

## The token

`SANITY_WRITE_TOKEN` is read from the process environment and **not from
`.env`**, the same rule `sync_catalog_images.py` writes down: `.env` is loaded
by the three local services, and a token that can write to the public archive
should not be sitting in the environment of every one of them. It goes in front
of the command, for one run:

    SANITY_WRITE_TOKEN="$(grep '^SANITY_WRITE_TOKEN=' .env | cut -d= -f2-)" \
      uv run python scripts/blog_drafts.py --apply

`SANITY_PROJECT_ID` and `SANITY_DATASET` are read the same way and fall back to
the values the web already uses.

## What this script does NOT do

- It does not publish, and it cannot. See above.
- It does not delete. A `docs/blog/` file that disappears leaves its draft in
  the Studio; removing it there is a person's decision.
- It does not upload images, set `featuredImage`, or create categories and
  authors. It references `category-*` and `author-*` by id and fails loudly if
  the id does not exist, instead of inventing a taxonomy from a frontmatter
  typo.
- It does not touch `docs/blog-drafts/`, which is the earlier batch and has its
  own sweep in `scripts/blog_check_no_promises.py`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
SOURCES = REPO / "docs/blog"
API_VERSION = "2026-01-01"

#: The id prefix every document this script writes must carry. It is checked and
#: not merely composed: a prefix that is only ever built is a prefix that a later
#: edit can drop without anybody noticing.
DRAFT_PREFIX = "drafts."

#: Ids that exist in the dataset. They are not created here; a slug that names
#: something else is a typo and has to fail, not seed a second taxonomy.
CATEGORIES = {
    "meteorologia": "category-meteo",
    "normativa": "category-normativa",
    "oficio": "category-oficio",
    "operacion": "category-operacion",
}
AUTHORS = {"equipo": "author-equipo", "martin": "author-martin"}
SEVERITIES = ("info", "note", "warn")

#: Single-asterisk emphasis. The brand has no italic cut and the article page
#: paints `*a*` exactly like plain text, so this is emphasis that disappears.
ITALIC = re.compile(r"(?<![\*\w])\*(?!\*)([^\*\n]+)\*(?!\*)")

INLINE = re.compile(
    r"\*\*(?P<strong>[^*]+)\*\*"
    r"|`(?P<code>[^`]+)`"
    r"|\[(?P<text>[^\]]+)\]\((?P<href>[^)]+)\)"
)


# --------------------------------------------------------------------------- #
# The sources
# --------------------------------------------------------------------------- #


@dataclass
class Article:
    path: Path
    front: dict[str, Any]
    body: str
    warnings: list[str] = field(default_factory=list)

    @property
    def slug(self) -> str:
        return str(self.front["slug"])

    @property
    def draft_id(self) -> str:
        return f"{DRAFT_PREFIX}post-{self.slug}"

    @property
    def words(self) -> int:
        prose = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", self.body)
        return len(re.sub(r"[#>*`|\-]", " ", prose).split())


def _scalar(raw: str) -> Any:
    """One frontmatter value: a quoted string, a bare string, or a `[a, b]` list."""
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        return [p.strip().strip("\"'") for p in inner.split(",") if p.strip()] if inner else []
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    if raw.isdigit():
        return int(raw)
    return raw


def read_article(path: Path) -> Article:
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---\n"):
        raise SystemExit(f"{path.name}: no frontmatter")
    _, front_raw, body = raw.split("---\n", 2)

    front: dict[str, Any] = {}
    key: str | None = None
    for line in front_raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith((" ", "\t")) and key:  # a `- item` under a list key
            item = line.strip().lstrip("-").strip().strip("\"'")
            if item:
                front.setdefault(key, [])
                front[key].append(item) if isinstance(front[key], list) else None
            continue
        if ":" not in line:
            raise SystemExit(f"{path.name}: frontmatter line without a key: {line!r}")
        key, value = line.split(":", 1)
        key = key.strip()
        front[key] = [] if not value.strip() else _scalar(value)

    return Article(path=path, front=front, body=body.strip())


# --------------------------------------------------------------------------- #
# Markdown -> Portable Text
# --------------------------------------------------------------------------- #


def _spans(text: str, block_key: str) -> tuple[list[dict], list[dict]]:
    """The children and the `markDefs` of one block.

    Keys are positional (`b3s0`, `b3l0`) so that two runs over the same text
    produce the same document and Sanity records no revision.
    """
    children: list[dict] = []
    defs: list[dict] = []
    cursor = 0

    def push(chunk: str, marks: list[str]) -> None:
        if not chunk:
            return
        children.append(
            {
                "_key": f"{block_key}s{len(children)}",
                "_type": "span",
                "marks": marks,
                "text": chunk,
            }
        )

    for m in INLINE.finditer(text):
        push(text[cursor : m.start()], [])
        if m.group("strong"):
            push(m.group("strong"), ["strong"])
        elif m.group("code"):
            push(m.group("code"), ["code"])
        else:
            link_key = f"{block_key}l{len(defs)}"
            defs.append({"_key": link_key, "_type": "link", "href": m.group("href")})
            push(m.group("text"), [link_key])
        cursor = m.end()
    push(text[cursor:], [])

    if not children:  # an empty block still needs one span, or the Studio chokes
        push("", [])
    return children, defs


def to_portable_text(body: str, where: str) -> list[dict]:
    blocks: list[dict] = []

    def add(text: str, style: str = "normal", list_item: str | None = None) -> None:
        key = f"b{len(blocks)}"
        children, defs = _spans(text, key)
        block: dict[str, Any] = {
            "_key": key,
            "_type": "block",
            "style": style,
            "children": children,
            "markDefs": defs,
        }
        if list_item:
            block["listItem"] = list_item
            block["level"] = 1
        blocks.append(block)

    for chunk in re.split(r"\n\s*\n", body.strip()):
        chunk = chunk.strip()
        if not chunk or chunk.startswith("<!--") or set(chunk) <= {"-"}:
            continue
        lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]

        if all(ln.startswith("- ") for ln in lines):
            for ln in lines:
                add(ln[2:], list_item="bullet")
        elif all(re.match(r"^\d+\.\s", ln) for ln in lines):
            for ln in lines:
                add(re.sub(r"^\d+\.\s+", "", ln), list_item="number")
        elif lines[0].startswith("> "):
            add(" ".join(ln.lstrip("> ").strip() for ln in lines), style="blockquote")
        elif lines[0].startswith("### "):
            add(lines[0][4:], style="h3")
        elif lines[0].startswith("## "):
            add(lines[0][3:], style="h2")
        elif lines[0].startswith("# "):
            raise SystemExit(f"{where}: an `#` in the body — the title is the frontmatter's")
        else:
            add(" ".join(lines))

    return blocks


# --------------------------------------------------------------------------- #
# The checks
# --------------------------------------------------------------------------- #


def sweep_no_promises(articles: list[Article]) -> int:
    """The #223 catalogue, over the copy that would be published."""
    sys.path.insert(0, str(REPO / "packages/shared-domain/tests"))
    try:
        from test_no_promises import CONSTRUCTIONS
    except ImportError as e:  # pragma: no cover - a moved test file has to be loud
        print(f"! no se pudo importar el catálogo de #223: {e}")
        return 1

    hits = 0
    for art in articles:
        published = "\n".join(
            [
                str(art.front.get("title", "")),
                str(art.front.get("summary", "")),
                str(art.front.get("lede", "")),
                art.body,
            ]
        )
        for name, (pattern, destino) in CONSTRUCTIONS.items():
            for m in re.finditer(pattern, published, re.IGNORECASE):
                start = max(0, m.start() - 60)
                print(f"  {art.path.name}: «{name}» → {destino}")
                print(f"    …{published[start : m.end() + 60]}…")
                hits += 1
    print(f"  {len(CONSTRUCTIONS)} construcciones comprobadas · {hits} hallazgo(s)")
    return hits


def validate(art: Article) -> list[str]:
    problems: list[str] = []
    for needed in ("title", "slug", "summary", "date", "feature"):
        if not art.front.get(needed):
            problems.append(f"falta `{needed}`")

    slug = str(art.front.get("slug", ""))
    if slug and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        problems.append(f"`slug` no es una dirección: {slug!r}")
    if slug and art.path.stem != slug:
        problems.append(f"el fichero se llama {art.path.stem!r} y el slug es {slug!r}")

    cat = str(art.front.get("categoria", "oficio"))
    if cat not in CATEGORIES:
        problems.append(f"`categoria` desconocida: {cat!r} (hay {', '.join(CATEGORIES)})")
    if str(art.front.get("severity", "note")) not in SEVERITIES:
        problems.append(f"`severity` desconocida: {art.front.get('severity')!r}")
    if str(art.front.get("autor", "equipo")) not in AUTHORS:
        problems.append(f"`autor` desconocido: {art.front.get('autor')!r}")

    date = str(art.front.get("date", ""))
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        problems.append(f"`date` no es AAAA-MM-DD: {date!r}")

    for m in ITALIC.finditer(art.body):
        problems.append(f"cursiva, que la marca no tiene: {m.group(0)!r}")

    if not (300 <= art.words <= 600):
        art.warnings.append(f"{art.words} palabras (el encargo pide 300-600)")

    for shot in art.front.get("screens", []) or []:
        if not (REPO / "docs/blog" / shot).exists() and not Path(str(shot)).exists():
            art.warnings.append(f"captura que no está en el disco: {shot}")

    return problems


def _check_only_drafts(docs: list[dict]) -> None:
    """The one thing this script must never get wrong."""
    for doc in docs:
        if not doc["_id"].startswith(DRAFT_PREFIX):
            raise SystemExit(f"! {doc['_id']} no es un borrador. Nada se ha escrito.")


# --------------------------------------------------------------------------- #
# The document, and the writing
# --------------------------------------------------------------------------- #


def to_document(art: Article) -> dict:
    front = art.front
    return {
        "_id": art.draft_id,
        "_type": "post",
        "title": front["title"],
        "slug": {"_type": "slug", "current": art.slug},
        "excerpt": front["summary"],
        **({"lede": front["lede"]} if front.get("lede") else {}),
        "publishedAt": f"{front['date']}T09:00:00Z",
        "readingMinutes": int(front.get("readingMinutes", 3)),
        "severity": str(front.get("severity", "note")),
        "categories": [
            {
                "_key": "c0",
                "_type": "reference",
                "_ref": CATEGORIES[str(front.get("categoria", "oficio"))],
            }
        ],
        "author": {"_type": "reference", "_ref": AUTHORS[str(front.get("autor", "equipo"))]},
        "body": to_portable_text(art.body, art.path.name),
    }


def write(docs: list[dict], project: str, dataset: str, token: str) -> None:
    _check_only_drafts(docs)
    payload = json.dumps(
        {"mutations": [{"createOrReplace": doc} for doc in docs]}, ensure_ascii=False
    ).encode()
    url = f"https://{project}.api.sanity.io/v{API_VERSION}/data/mutate/{dataset}"
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        answer = json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as e:  # the body says which document and why
        raise SystemExit(f"! Sanity contestó {e.code}: {e.read().decode()[:600]}") from e
    print(
        f"  {len(answer.get('results', []))} borrador(es) escrito(s) · {answer.get('transactionId', '')}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Sube docs/blog/*.md a Sanity como borradores.")
    parser.add_argument("--apply", action="store_true", help="escribe de verdad")
    parser.add_argument("--only", nargs="*", default=None, help="solo estos slugs")
    args = parser.parse_args()

    paths = sorted(SOURCES.glob("*.md"))
    paths = [p for p in paths if p.stem != "README"]
    if args.only:
        paths = [p for p in paths if p.stem in args.only]
    if not paths:
        print("No hay nada que subir en docs/blog/.")
        return 1

    articles = [read_article(p) for p in paths]

    print(f"== {len(articles)} artículo(s) en docs/blog/ ==")
    problems = 0
    for art in articles:
        for bad in validate(art):
            print(f"  {art.path.name}: {bad}")
            problems += 1

    print("== barrido de #223 ==")
    problems += sweep_no_promises(articles)

    if problems:
        print(f"\n{problems} problema(s). No se sube nada.")
        return 1

    print("== lo que se subiría ==")
    docs = [to_document(a) for a in articles]
    for art, doc in zip(articles, docs, strict=True):
        aviso = f"  ⚠ {'; '.join(art.warnings)}" if art.warnings else ""
        # `publicar: no` does NOT stop the upload — everything here is a draft
        # and a draft is invisible in production. It is a note for whoever
        # decides, printed where they will read it.
        retener = " · NO PUBLICAR TODAVÍA" if str(art.front.get("publicar", "")) == "no" else ""
        print(
            f"  {doc['_id']}{retener}\n"
            f"    {art.words} palabras · {len(doc['body'])} bloques · "
            f"{len(art.front.get('screens', []) or [])} captura(s) · "
            f"{doc['severity']} · {art.front.get('categoria', 'oficio')}"
            f"{aviso}"
        )

    if not args.apply:
        print("\nModo de prueba: no se ha escrito nada. Añade --apply.")
        return 0

    project = os.environ.get("SANITY_PROJECT_ID", "1kvxl0ft")
    dataset = os.environ.get("SANITY_DATASET", "production")
    token = os.environ.get("SANITY_WRITE_TOKEN")
    if not token:
        print("\n! Falta SANITY_WRITE_TOKEN en el entorno. Nada se ha escrito.")
        return 1

    print(f"\n== escribiendo en {project}/{dataset} ==")
    write(docs, project, dataset, token)
    print("Son BORRADORES. Publica una persona, desde el Studio.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
