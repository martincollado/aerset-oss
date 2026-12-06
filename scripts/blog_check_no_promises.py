# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run the #223 sweep over the blog drafts, with the REAL patterns.

`packages/shared-domain/tests/test_no_promises.py` does not cover Sanity: the
copy lives outside the tree, so the control there is editorial. This borrows
that file's own `PERMISSION` and `COMPLETENESS` dictionaries by importing it,
rather than transcribing them — a transcribed catalogue drifts from the one that
actually guards the product, and then the blog is checked against yesterday's
rules.

Only the BODY is checked, plus the frontmatter fields that get published
(`title`, `excerpt`, `lede`). Everything below the `FIN DEL CUERPO` marker is
review material that never reaches the editor, and it has to be able to name a
forbidden shape in order to explain it — the same exemption the sweep grants to
comments and docstrings.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "packages/shared-domain/tests"))

from test_no_promises import CONSTRUCTIONS  # noqa: E402

DRAFTS = REPO / "docs/blog-drafts"
END = "FIN DEL CUERPO"
PUBLISHED_FIELDS = ("title:", "excerpt:", "lede:")


def published_copy(path: Path) -> tuple[str, int]:
    """(the copy that would be published, word count of the prose body)."""
    raw = path.read_text(encoding="utf-8")
    parts = raw.split("---\n")
    front = parts[1] if len(parts) > 2 else ""
    rest = "---\n".join(parts[2:])
    body = rest.split(END)[0]
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S).strip().rstrip("-").strip()

    fields = "\n".join(
        line for line in front.splitlines() if line.strip().startswith(PUBLISHED_FIELDS)
    )
    prosa = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", body)
    prosa = re.sub(r"<!--.*?-->", " ", prosa, flags=re.S)
    words = len(re.sub(r"[#>*`|]", " ", prosa).split())
    return f"{fields}\n{body}", words


def main() -> int:
    bad = 0
    for path in sorted(DRAFTS.glob("*.md")):
        copy, words = published_copy(path)
        hits = []
        for name, (pattern, destino) in CONSTRUCTIONS.items():
            for m in re.finditer(pattern, copy, re.IGNORECASE):
                start = max(0, m.start() - 60)
                hits.append(f"    «{name}» → {destino}\n      …{copy[start : m.end() + 60]}…")
        estado = "LIMPIO" if not hits else f"{len(hits)} HALLAZGO(S)"
        print(f"{path.name}: {estado} · {words} palabras de cuerpo")
        for h in hits:
            print(h)
        bad += len(hits)
    print(f"\n{len(CONSTRUCTIONS)} construcciones comprobadas · {bad} hallazgo(s) en total")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
