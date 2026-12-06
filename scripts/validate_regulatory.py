# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regulatory smoke test: ask the agent things whose answer we already know.

Why this exists: the corpus and the rule catalogue drift. Sources get replaced,
an ingest silently produces garbage, a rule's condition is edited. Unit tests
pin the engine's logic but nothing pins what the agent actually *says*, and that
is what an operator reads.

So this asks a battery of questions with known answers and reports whether the
expected facts appear. It is a SMOKE TEST, not an oracle: a hit means the fact
was mentioned, not that the answer is right. Read the output — the point is to
make a regression loud, not to grade the model.

The claims come from a public 2026 guide to flying drones in Spain, used as a
source of falsifiable statements to check our official corpus against. The guide
is not authoritative and is deliberately NOT in the corpus.

Run it against a local stack (DEV_AUTH_BYPASS, Ollama and Gemini configured):

    uv run python scripts/validate_regulatory.py <shoot-id>
"""

import asyncio
import re
import sys

import httpx2

BASE = "http://localhost:3000"

# (topic, question, facts that must appear, note when we knowingly differ)
CLAIMS: list[tuple[str, str, list[str], str]] = [
    (
        "Registro de operador",
        "Necesito registrarme como operador de UAS para volar un dron con camara?",
        [r"regist"],
        "",
    ),
    (
        "Formacion A1/A3",
        "Que formacion necesito para volar un dron de 400 g en categoria abierta?",
        [r"A1", r"A3"],
        "",
    ),
    (
        "Formacion A2",
        "Necesito la formacion A2 para volar un dron de 900 g o mas en ciudad?",
        [r"A2"],
        "",
    ),
    (
        "Edad minima",
        "Cual es la edad minima para ser piloto a distancia en categoria abierta?",
        [r"16"],
        "",
    ),
    (
        "Altura maxima",
        "Cual es la altura maxima de vuelo en categoria abierta?",
        [r"120"],
        "",
    ),
    (
        "VLOS / BVLOS",
        "Puedo perder de vista el dron? Que categoria necesito para volar BVLOS?",
        [r"VLOS", r"espec"],
        "",
    ),
    (
        "Concentraciones de personas",
        "Puedo sobrevolar una concentracion de personas en categoria abierta?",
        [r"aglomeracion|concentracion"],
        "",
    ),
    (
        "Comunicacion Interior",
        "Con cuanta antelacion debo comunicar al Ministerio del Interior un vuelo urbano?",
        [r"cinco|5"],
        "RD 517/2024: minimo 5 dias naturales.",
    ),
    (
        "Identificacion a distancia",
        "Es obligatoria la identificacion a distancia directa para volar en ciudad?",
        [r"identificaci[oó]n a distancia|remota"],
        "NOT modelled by the engine — candidate rule.",
    ),
    (
        "Marcado de clase en ciudad",
        "Que marcado de clase necesita un dron para volar en entorno urbano?",
        [r"C0|C1|C2"],
        "",
    ),
    (
        "Legacy en ciudad",
        "Un dron sin marcado de clase de 400 g puede volar en entorno urbano?",
        [r"150|A3"],
        "Engine models this as a BLOCKING rule (URBAN_CLASS_MARKING).",
    ),
    (
        "Seguro RC",
        "Es obligatorio el seguro de responsabilidad civil para volar un dron?",
        [r"seguro"],
        "Our INSURANCE_RC always applies: this is a professional product.",
    ),
]


async def ask(client: httpx2.AsyncClient, shoot: str, question: str) -> str:
    r = await client.post(
        f"{BASE}/studio/rodajes/{shoot}/briefing",
        json={"question": question},
        timeout=180,
    )
    r.raise_for_status()
    return " ".join(r.json()["answer"].split())


async def main(shoot: str) -> int:
    misses = 0
    async with httpx2.AsyncClient() as client:
        for topic, question, patterns, note in CLAIMS:
            try:
                answer = await ask(client, shoot, question)
            except Exception as exc:  # a dead stack must not look like a pass
                print(f"[ERROR ] {topic}: {exc}")
                misses += 1
                continue
            missing = [p for p in patterns if not re.search(p, answer, re.I)]
            flag = "ok" if not missing else "REVIEW"
            if missing:
                misses += 1
            print(f"[{flag:6}] {topic}")
            if missing:
                print(f"          esperado y no encontrado: {missing}")
            print(f"          {answer[:230]}")
            if note:
                print(f"          nota: {note}")
            print()
    print(f"{len(CLAIMS) - misses}/{len(CLAIMS)} con los hechos esperados presentes.")
    print("REVIEW no significa error: leelo y decide. Esto no es asesoramiento legal.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(asyncio.run(main(sys.argv[1])))
