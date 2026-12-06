# SPDX-License-Identifier: AGPL-3.0-or-later
"""Render «what the video says» beside «what the agent answered», per model.

Usage:
    python video_compare.py apps/api/evals/probes_video.json \
        gemini-3.5-flash-lite=out/lite.json gemini-3.6-flash=out/36.json > compare.md

Each answers file is what `scripts/probe_agent.py --output` writes. Probes are
crossed by `id`. A video is never the source of truth (CLAUDE.md): the `expected`
column is the curated answer, `video_says` is what the creator claimed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _short(s: str, n: int = 900) -> str:
    s = (s or "").strip().replace("\n", " ⏎ ")
    return s if len(s) <= n else s[: n - 1] + "…"


def main() -> int:
    probes = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    runs: dict[str, dict[str, dict]] = {}
    for spec in sys.argv[2:]:
        model, path = spec.split("=", 1)
        answers = json.loads(Path(path).read_text(encoding="utf-8"))
        runs[model] = {a["id"]: a for a in answers}
    models = list(runs)

    print("# Sondas de vídeo · lo que dice el vídeo contra lo que contesta el agente\n")
    print(f"{len(probes)} preguntas · modelos: {', '.join(models)}\n")
    by_family: dict[str, list[dict]] = {}
    for p in probes:
        by_family.setdefault(p.get("family", ""), []).append(p)

    for family, items in by_family.items():
        print(f"\n## {family} ({len(items)})\n")
        for p in items:
            print(f"### `{p['id']}` — {p['question']}\n")
            print(f"- **Vídeo** ({p.get('video', '')}): {_short(p.get('video_says', ''), 600)}")
            print(f"- **Esperado (curado)**: {_short(p.get('expected', ''), 600)}")
            for m in models:
                a = runs[m].get(p["id"])
                if a is None:
                    print(f"- **{m}**: _(sin respuesta)_")
                    continue
                if a.get("error"):
                    print(f"- **{m}**: ❌ error `{_short(a['error'], 200)}`")
                    continue
                tools = ", ".join(a.get("tools") or []) or "ninguna"
                ms = a.get("latency_ms") or a.get("ms") or ""
                print(
                    f"- **{m}** [{tools}{' · ' + str(ms) + ' ms' if ms else ''}]: {_short(a.get('answer', ''))}"
                )
            print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
