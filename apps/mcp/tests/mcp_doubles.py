# SPDX-License-Identifier: AGPL-3.0-or-later
"""The payloads and the transport double. **Named so no other tree can shadow it.**

It is NOT `conftest.py`, and that is the whole reason this file exists: constants and
helpers imported with `from conftest import …` resolve to whichever `conftest` is first on
`sys.path`, and running `pytest apps/mcp apps/api` at once puts the API's there. Measured:
`ImportError: cannot import name 'HAPPY' from 'conftest'
(.../apps/api/tests/conftest.py)`, on a suite that was green when each tree ran alone.

So the split is by how pytest finds things. **Fixtures stay in `conftest.py`**, which is
discovered per directory and never imported by name. **Everything a test has to `import`
lives here**, under a name that belongs to this app.

## The payloads are copied from real answers, not invented

Each body below is the shape its route really returns, field names included, because those
names are the contract between two apps. A fixture that renames one is a test that stays
green while the tool serves nulls — which is the failure `test_tools.py::TestWhatGoesOnTheWire`
exists to catch from the other side.
"""

from __future__ import annotations

import json
from typing import Any

import httpx2

#: One passage, in the shape `GET /v1/public/regulation/search` really returns.
#: Copied from a real answer rather than invented: the field names are the contract
#: between the two apps, and a fixture that renames one is a test that passes while
#: the tool serves nulls.
PASSAGE = {
    "title": "Real Decreto 517/2024",
    "source": "BOE",
    "url": "https://www.boe.es/eli/es/rd/2024/06/04/517",
    "doc_type": "REGULATION",
    "vintage": "2024-06-04",
    "text": "Sin respuesta afirmativa expresa no se puede volar (artículo 43.1).",
    "distance": 0.2137,
}

SEARCH_BODY = {
    "query": "vuelo nocturno",
    "passages": [PASSAGE],
    "available": True,
    "corpus_documents": 25,
    "disclaimer": "Orientación con fuentes, no autorización. La última palabra es de AESA.",
    "checked_at": "2026-09-13T12:00:00Z",
}

REQUIREMENTS_BODY = {
    "lat": 43.4623,
    "lon": -3.8099,
    "for_date": "2026-10-01",
    "covered": True,
    "covered_country": "ES",
    "requirements": [
        {
            "code": "CTR_COORDINATION",
            "title": "Coordinación con la dependencia ATS del CTR",
            "authority": "ENAIRE",
            "lead_time_days": 30,
            "deadline": "2026-09-01",
            "blocking": False,
            "checklist_label": "Coordinación ATS solicitada",
            "source_url": "https://www.boe.es/eli/es/rd/2024/06/04/517",
            "reviewed_at": "2026-08-20",
            "lead_time_verified": True,
            "lead_time_note": None,
        }
    ],
    "regime": {
        "summary": "Por marcado C2, el régimen que aplica es A2 o A3",
        "subcategories": ["A2", "A3"],
        "near_people": "Cerca de personas: A2, a 30 m de personas ajenas.",
        "open_country": "Campo: A3, a 150 m de zonas residenciales.",
        "demands": ["Registro de operador AESA", "Certificado de piloto A2"],
    },
    "zones": [
        {
            "name": "CTR SANTANDER",
            "identifier": "LEXJ_CT",
            "kind": "REQ_AUTHORIZATION",
            "reasons": "AIR_TRAFFIC",
            "message": None,
            "lower_limit": "60",
            "upper_limit": "305",
            "applies_at_height": True,
            "updated_at": "2026-06-08T10:30:47",
        }
    ],
    "zones_available": True,
    "protected_areas": [],
    "protected_available": True,
    "nearest_aerodrome_km": 4.2,
    "judged_at_height_m": 120,
    "not_covered": ["NOTAM: no se consultan aquí."],
    "attribution": "Zonas y NOTAM: ENAIRE.",
    "viewer_url": "https://drones.enaire.es/",
    "disclaimer": "Orientación con fuentes, no autorización.",
    "checked_at": "2026-09-13T12:00:00Z",
}

ZONES_BODY = {
    "zones": [
        {
            "name": "CTR SANTANDER",
            "rings": [[[-3.81, 43.46], [-3.80, 43.46], [-3.80, 43.47], [-3.81, 43.46]]],
            "kind": "REQ_AUTHORIZATION",
            "lower_limit": "60 m AGL",
            "upper_limit": "305 m AGL",
            "message": None,
            "updated_at": "2026-06-08T10:30:47",
        }
    ],
    "truncated": False,
    "available": True,
    "attribution": "Zonas y NOTAM: ENAIRE. La última palabra la tiene su visor oficial.",
    "viewer_url": "https://drones.enaire.es/",
}

SPOTS_BODY = [
    {
        "slug": "liencres-dunas",
        "name": "Dunas de Liencres",
        "lat": 43.4429,
        "lon": -3.9581,
        "difficulty": "sencillo",
        "drone_type": "DRONE_STAB",
        "classified_at": "2026-08-04T09:12:00Z",
        "distance_km": 12.4,
    }
]

RULES_BODY = {
    "reviewed_through": "2026-08-20",
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution": "LOWLEVEL",
    "notice": (
        "Este catálogo ORIENTA; no concede permisos y no es asesoramiento legal. "
        "Cita cada regla con su `source_url` y su `reviewed_at`."
    ),
    "rules": [
        {
            "code": "CTR_COORDINATION",
            "title": "Coordinación con la dependencia ATS del CTR",
            "authority": "ENAIRE",
            "description_md": None,
            "blocking": False,
            "lead_time_days": 30,
            "lead_time_verified": True,
            "lead_time_note": None,
            "source_url": "https://www.boe.es/eli/es/rd/2024/06/04/517",
            "reviewed_at": "2026-08-20",
            "conditions": {"in_ctr": True},
            "conditions_text": "cuando el punto está en un CTR",
            "country": "ES",
        }
    ],
}

#: Path → payload, for the handler below. The happy path of all five tools.
HAPPY: dict[str, Any] = {
    "/v1/public/regulation/search": SEARCH_BODY,
    "/v1/public/regulation/requirements": REQUIREMENTS_BODY,
    "/v1/geo/public/zones": ZONES_BODY,
    "/v1/public/spots": SPOTS_BODY,
    "/v1/public/rules": RULES_BODY,
}


def transport_for(
    bodies: dict[str, Any] | None = None,
    *,
    status: int = 200,
    fail: bool = False,
    seen: list[httpx2.Request] | None = None,
) -> httpx2.MockTransport:
    """A transport answering from `bodies`, or failing every call.

    `seen` collects the requests, which is how a test asserts what went ON THE WIRE
    — the parameter names and the values. That matters more here than in most
    clients: this app's whole job is translating a tool's arguments into our API's
    query string, and a mistranslation is silent (FastAPI ignores an unknown
    parameter and uses the default).
    """
    table = HAPPY if bodies is None else bodies

    def handler(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        if fail:
            raise httpx2.ConnectError("nothing is listening", request=request)
        body = table.get(request.url.path)
        if body is None:
            return httpx2.Response(404, json={"detail": "not found"})
        return httpx2.Response(status, json=body)

    return httpx2.MockTransport(handler)


def tool_json(result: Any) -> dict[str, Any]:
    """The tool result as the calling MODEL sees it.

    **It reads `content[0].text` and not `structured_content`**, and the difference is
    the point of this helper. A Pydantic return value produces both, and the text
    block is what lands in a model's context window — so a test that only looked at
    the structured half could pass while the text a model actually reads was missing
    the disclaimer.
    """
    assert result.content, "a tool answered with no content at all"
    block = result.content[0]
    return json.loads(block.text)
