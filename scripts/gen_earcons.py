# SPDX-License-Identifier: AGPL-3.0-or-later
"""The six EARCONS of «Rodando»'s voice, synthesised with ffmpeg (#341, voice intents).

One short sound per intent (`aerset_domain/voice_intents.py`), played BEFORE the
phrase, by the premium voice and by the system one alike. They are OURS: sines and
their harmonics written as `aevalsrc` expressions — no sample, no library, no licence.
Each has a different SHAPE so it can be told apart without looking at the screen:

- `critical` — three quick two-tone pulses (A5 + E6), a softened master warning;
- `caution`  — a descending two-note chime D6 → A5, the «ding-dong»;
- `info`     — one soft bell, C6;
- `report`   — two rising soft notes G5 → C6: «a report», not an alarm;
- `answer`   — a short press-to-talk click and one E6 blip;
- `data`     — two falling triangle tones E5 → A4, a «system» voice, not a bell.

Written to BOTH clients, which carry them as files (~4 to 7 KB each):

    uv run python scripts/gen_earcons.py

`apps/web/public/audio/earcons/<intent>.mp3` and `apps/mobile/assets/earcons/<intent>.mp3`.
`test_voice_intents.py` checks the twelve files exist, are the same bytes in both
places, and stay small.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = (
    ROOT / "apps/web/public/audio/earcons",
    ROOT / "apps/mobile/assets/earcons",
)
SAMPLE_RATE = 44100


def bell(f: float, t0: float, amp: float = 0.5, decay: float = 6.0) -> str:
    partials = ((1, 1.0), (2, 0.28), (3, 0.12), (4.2, 0.05))
    body = "+".join(f"{a}*sin(2*PI*{f * m}*(t-{t0}))" for m, a in partials)
    env = f"{amp}*min(1,(t-{t0})/0.004)*exp(-{decay}*(t-{t0}))"
    return f"gte(t,{t0})*{env}*({body})"


def pulse(f1: float, f2: float, t0: float, dur: float, amp: float = 0.35) -> str:
    env = f"{amp}*min(1,(t-{t0})/0.006)*min(1,({t0}+{dur}-t)/0.02)"
    body = f"sin(2*PI*{f1}*t)+0.8*sin(2*PI*{f2}*t)+0.15*sin(2*PI*{2 * f1}*t)"
    return f"between(t,{t0},{t0}+{dur})*{env}*({body})"


def tri(f: float, t0: float, dur: float, amp: float = 0.4) -> str:
    env = f"{amp}*min(1,(t-{t0})/0.008)*min(1,({t0}+{dur}-t)/0.03)"
    return f"between(t,{t0},{t0}+{dur})*{env}*((2/PI)*asin(sin(2*PI*{f}*t)))"


#: intent → (expression, seconds)
EARCONS: dict[str, tuple[str, float]] = {
    "critical": (" + ".join(pulse(880, 1318.5, i * 0.17, 0.11) for i in range(3)), 0.62),
    "caution": (bell(1174.7, 0.0, 0.45, 7) + " + " + bell(880, 0.24, 0.45, 5), 0.95),
    "info": (bell(1046.5, 0.0, 0.32, 6), 0.7),
    "report": (bell(784, 0.0, 0.3, 9) + " + " + bell(1046.5, 0.16, 0.3, 6), 0.8),
    "answer": (
        "between(t,0,0.012)*0.25*sin(2*PI*2500*t)*exp(-300*t) + " + bell(1318.5, 0.05, 0.25, 14),
        0.35,
    ),
    "data": (tri(659.3, 0.0, 0.17) + " + " + tri(440, 0.22, 0.24), 0.52),
}


def render(name: str, expression: str, seconds: float, out: Path) -> None:
    fade = f"afade=t=out:st={seconds - 0.05:.3f}:d=0.05,loudnorm=I=-22:TP=-3:LRA=7"
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"aevalsrc='{expression}':s={SAMPLE_RATE}:d={seconds}",
            "-af", fade, "-ar", str(SAMPLE_RATE), "-ac", "1",
            "-codec:a", "libmp3lame", "-q:a", "2", str(out),
        ],
        check=True,
    )  # fmt: skip


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for name, (expression, seconds) in EARCONS.items():
            made = Path(tmp) / f"{name}.mp3"
            render(name, expression, seconds, made)
            for target in TARGETS:
                target.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(made, target / f"{name}.mp3")
            print(f"{name}: {made.stat().st_size} B")


if __name__ == "__main__":
    main()
