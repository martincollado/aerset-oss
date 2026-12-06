# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SHAPE of the catalog of external services: the types and how an entry is shown.

The entries themselves (which services THIS deployment depends on, who pays, which
Secret holds each key) live in `aerset_domain/services_inventory.py`. The public core
ships that module empty: an operator fills in their own.


The owner (2026-10-01): «tener el catálogo completo de los servicios que
consumimos y cómo dependemos de ellos». Until this file the answer lived in
`docs/DEPENDENCIAS-EXTERNAS.md`, written by hand and reviewed on dates, and by the
day it was read again it was missing SES sending, OpenAI, ElevenLabs, adsb.lol,
OGN, CelesTrak, NOAA, Stripe, Sanity, LangSmith and the MCP. A list in prose ages
in silence; a list in code can be checked.

## What reads this, and what keeps it honest

- **The worker** probes every service with a `probe` (`jobs/service_health.py`).
- **The panel** paints it in `/estado` (with each light) and `/consumo` (with each
  provider's own usage figure, where one can be read).
- **The docs**: the summary table of `docs/DEPENDENCIAS-EXTERNAS.md` is GENERATED
  from here (`scripts/gen_services_doc.py`); the analysis around it stays prose.
- **`packages/shared-domain/tests/test_services_catalog.py`** is what keeps it
  whole: a NEW host in the code, a NEW key in a Kubernetes Secret or a NEW
  `usage_events` kind that this file does not name puts the suite red. That is the
  whole point — the catalog cannot fall behind the code again without a test
  saying which line it is missing.

## How to read an entry

- `uses` — which surface calls it and WHEN: on each request (`peticion`), from a
  scheduled worker job (`trabajo`), once to import (`importacion`), from the
  person's browser or phone (`cliente`), at build/CI time (`build`), or it is
  infrastructure we stand on (`plataforma`).
- `severity` — what the product loses if it goes: `alta` (a core promise or the
  way in), `media` (one function degrades and says so), `baja` (a complement),
  `nula` (imported once: nothing in hot).
- `degradation` — what the code ALREADY does when it falls. Written from the code,
  not from intentions; where nothing degrades, it says so.
- `cost` — where the truth about consumption and money lives, and whether the
  panel reads it (`api`/`export`) or a person has to open a console.
- `probe` — how the worker checks it (`service_health.py`), or `probe_none_reason`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from aerset_domain.service_health import Probe, verdict_source


class Severity(StrEnum):
    HIGH = "alta"
    MEDIUM = "media"
    LOW = "baja"
    NONE = "nula"


class When(StrEnum):
    REQUEST = "peticion"
    JOB = "trabajo"
    IMPORT = "importacion"
    CLIENT = "cliente"
    BUILD = "build"
    PLATFORM = "plataforma"
    INBOUND = "entrante"


WHEN_LABELS: Mapping[When, str] = MappingProxyType(
    {
        When.REQUEST: "en cada petición",
        When.JOB: "trabajo programado del worker",
        When.IMPORT: "importación puntual",
        When.CLIENT: "desde el navegador o el teléfono",
        When.BUILD: "al construir o desplegar",
        When.PLATFORM: "infraestructura sobre la que corre",
        When.INBOUND: "nos llama él a nosotros",
    }
)


class Category(StrEnum):
    MODELS = "modelos"
    AERO_DATA = "datos aeronáuticos y meteo"
    MAPS = "mapas"
    PAYMENTS = "pagos"
    MAIL = "correo y avisos"
    IDENTITY = "identidad"
    CONTENT = "contenido"
    OBSERVABILITY = "observabilidad"
    INFRA = "infraestructura"
    DISTRIBUTION = "distribución"
    DEVELOPMENT = "desarrollo"


class CostKind(StrEnum):
    #: The panel reads it from the provider's API (`/consumo`).
    API = "api"
    #: The panel reads it from an export (the GCP billing export in BigQuery).
    EXPORT = "export"
    #: Only a person can read it, in the provider's console.
    CONSOLE = "consola"
    #: It costs nothing (public data, a free tier by courtesy).
    FREE = "gratis"
    #: Somebody else pays (borrowed infrastructure).
    BORROWED = "ajeno"


@dataclass(frozen=True)
class Use:
    surface: str
    when: When
    what: str


@dataclass(frozen=True)
class SecretRef:
    """A key in a Kubernetes Secret. `secret` is the Secret's name."""

    key: str
    secret: str
    optional: bool
    note: str = ""


@dataclass(frozen=True)
class CostSource:
    kind: CostKind
    #: Where the truth lives: a console URL, an API, a table.
    where: str
    note: str = ""
    #: When the panel cannot read it yet: `{"what": …, "who": …, "how": …}`.
    missing: Mapping[str, str] | None = None


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    category: Category
    purpose: str
    uses: tuple[Use, ...]
    hosts: tuple[str, ...]
    secrets: tuple[SecretRef, ...]
    plan: str
    payer: str
    severity: Severity
    degradation: str
    terms: str
    cost: CostSource
    probe: Probe | None = None
    probe_none_reason: str = ""
    status_page: str = ""
    usage_kinds: tuple[str, ...] = ()
    #: Whether a SUSTAINED bad reading mails (`jobs/service_health.py`). Defaults
    #: to the services whose fall a person must hear about.
    alert: bool | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if (self.probe is None) == (not self.probe_none_reason):
            raise ValueError(f"{self.id}: a probe, or the reason there is none — exactly one")
        if self.alert is None:
            object.__setattr__(self, "alert", self.severity in (Severity.HIGH, Severity.MEDIUM))
        for host in self.hosts:
            if "/" in host or host != host.lower():
                raise ValueError(f"{self.id}: a host is a bare lower-case name, not {host!r}")


def service_card(service: Service) -> dict[str, Any]:
    """The catalog entry as plain data, for the panel and the docs generator."""
    probe = service.probe
    return {
        "id": service.id,
        "name": service.name,
        "category": service.category.value,
        "purpose": service.purpose,
        "uses": [
            {
                "surface": u.surface,
                "when": u.when.value,
                "when_label": WHEN_LABELS[u.when],
                "what": u.what,
            }
            for u in service.uses
        ],
        "hosts": list(service.hosts),
        "secrets": [
            {"key": s.key, "secret": s.secret, "optional": s.optional, "note": s.note}
            for s in service.secrets
        ],
        "plan": service.plan,
        "payer": service.payer,
        "severity": service.severity.value,
        "degradation": service.degradation,
        "terms": service.terms,
        "cost": {
            "kind": service.cost.kind.value,
            "where": service.cost.where,
            "note": service.cost.note,
            "missing": dict(service.cost.missing) if service.cost.missing else None,
        },
        "probe": None
        if probe is None
        else {
            "kind": probe.kind.value,
            "url": probe.url,
            "method": probe.method,
            "interval_s": probe.interval_s,
            "job_id": probe.job_id,
            # Whose word the light is («según su página de estado» vs our own call).
            "source": verdict_source(probe.kind).value,
        },
        "probe_none_reason": service.probe_none_reason,
        "status_page": service.status_page,
        "usage_kinds": list(service.usage_kinds),
        "alert": bool(service.alert),
        "notes": list(service.notes),
    }
