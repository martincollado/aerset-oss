# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which services ENAIRE publishes next to the one we read, and which of them are NEW.

Pure: a listing in, services out, nothing fetched and nothing read from a clock. The
weekly job of the worker (`aerset_worker/jobs/enaire_services.py`) does the asking.

## Why this exists (2026-10-19)

ENAIRE relabelled all 1.814 natural spaces and all 1.321 ZEPA as an *informative zone,
Datos NO AIP* (`ENP/ENP_APP_Local_V4`), and published next to them a TEST service,
`ENP/ZGUAS_Medioambiental_pruebas` (109 zones with conditions per space, four
communities): the draft of the environmental UAS zones that art. 37 of RD 517/2024
foresees and that are not in the AIP yet. The day the DEFINITIVE service appears the
rule `PROTECTED_AREA_AUTH` (a consultation since migration 0163) and the whole product
copy about natural spaces should be reread — and nobody is going to open an ArcGIS
directory every Monday to find out. So the product asks, once a week, and mails the
owner ONCE per new name.

## What counts as «known»

`KNOWN` is the set written here as of `KNOWN_AS_OF`, recorded with `curl` from the two
directories the product depends on:

- `https://servais.enaire.es/insignias/rest/services/ENP` — the natural spaces (and the
  test service for the future zones).
- `https://servais.enaire.es/insigniads/rest/services/NSF_SRV` — where the layer we READ
  lives (`SRV_UAS_ZG_data_V2`); a new `SRV_UAS_ZG_V3` is as relevant as a new
  environmental service.

A service is identified by its **name AND its type**: `NSF_SRV/SRV_UAS_ZG_data_V2` is
published twice, as `FeatureServer` and as `MapServer`, and comparing names only would
hide a new type of an old name. A new FOLDER is a novelty too (key type `folder`).

## What is NOT a novelty

A listing that cannot be read — an HTTP error, a body that is not JSON, ArcGIS's `200`
with an `error` object (it answers that way when a service is missing), no `services`
list, or an EMPTY listing — is `UnreadableListing`, never «every known service is gone»
and never «nothing new». A service that disappears is reported in the run's detail and
mails nobody: this job exists to hear about what is added.

## The one that matters

A name with «medioambient» and WITHOUT «prueba» is the likely definitive service
(`is_definitive_environmental`). It is a name heuristic and it only decides the severity
of the mail and the sentence in it; ANY new service is mailed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

#: The directories, as ArcGIS publishes them. The key is also the folder prefix every
#: service name in that listing carries.
ROOTS: dict[str, str] = {
    "ENP": "https://servais.enaire.es/insignias/rest/services/ENP",
    "NSF_SRV": "https://servais.enaire.es/insigniads/rest/services/NSF_SRV",
}

#: When `KNOWN` was recorded.
KNOWN_AS_OF = date(2026, 10, 19)

#: Type under which a sub-folder of a root is keyed.
FOLDER = "folder"


class UnreadableListing(ValueError):
    """The directory did not answer in a way that says what is published."""


@dataclass(frozen=True, order=True)
class ServiceKey:
    """One published service: its full name (folder included) and its type."""

    name: str
    type: str

    @property
    def token(self) -> str:
        """The form that travels in `job_runs.detail`."""
        return f"{self.name}|{self.type}"

    @classmethod
    def from_token(cls, token: str) -> ServiceKey | None:
        name, sep, kind = token.rpartition("|")
        return cls(name, kind) if sep and name and kind else None


KNOWN: frozenset[ServiceKey] = frozenset(
    {
        ServiceKey("ENP/ENP_APP_Local_V4", "MapServer"),
        ServiceKey("ENP/ZGUAS_Medioambiental_pruebas", "MapServer"),
        ServiceKey("NSF_SRV/SRV_UAS_ZG_data_V2", "FeatureServer"),
        ServiceKey("NSF_SRV/SRV_UAS_ZG_data_V2", "MapServer"),
        ServiceKey("NSF_SRV/SRV_UAS_ZG_V1", "FeatureServer"),
        ServiceKey("NSF_SRV/SRV_UAS_ZG_V1", "MapServer"),
    }
)


def listing_url(root: str) -> str:
    """The directory request for a root (`?f=json`, no credential)."""
    return f"{ROOTS[root]}?f=json"


def service_url(root: str, key: ServiceKey) -> str:
    """Where a person looks at a service (the ArcGIS page, not the JSON)."""
    base = ROOTS[root].rsplit("/", 1)[0]
    if key.type == FOLDER:
        return f"{base}/{key.name}"
    return f"{base}/{key.name}/{key.type}"


def parse_listing(root: str, payload: Any) -> list[ServiceKey]:
    """Services and folders of a directory listing, or `UnreadableListing`.

    Strict on purpose: a shape we do not recognise is something for a person to look
    at, not a listing to compare.
    """
    if not isinstance(payload, dict):
        raise UnreadableListing("the listing is not a JSON object")
    if "error" in payload:
        raise UnreadableListing("ArcGIS answered with an error object")
    services = payload.get("services")
    folders = payload.get("folders", [])
    if not isinstance(services, list) or not isinstance(folders, list):
        raise UnreadableListing("the listing carries no `services` list")
    found: list[ServiceKey] = []
    for entry in services:
        if not isinstance(entry, dict):
            raise UnreadableListing("a service entry is not an object")
        name, kind = entry.get("name"), entry.get("type")
        if not isinstance(name, str) or not isinstance(kind, str) or not name or not kind:
            raise UnreadableListing("a service entry has no name or no type")
        found.append(ServiceKey(name, kind))
    for folder in folders:
        if not isinstance(folder, str) or not folder:
            raise UnreadableListing("a folder entry is not a name")
        found.append(ServiceKey(f"{root}/{folder}", FOLDER))
    if not found:
        # Empty is not «everything was removed»: ENAIRE's directories never are.
        raise UnreadableListing("the listing is empty")
    return sorted(set(found))


def new_services(
    found: list[ServiceKey],
    *,
    known: frozenset[ServiceKey] = KNOWN,
    already_told: frozenset[ServiceKey] = frozenset(),
) -> list[ServiceKey]:
    """What is published, is not in the code and has not been mailed yet."""
    return sorted(set(found) - known - already_told)


def disappeared(
    found: list[ServiceKey], *, root: str, known: frozenset[ServiceKey] = KNOWN
) -> list[ServiceKey]:
    """Known services of this root that the listing no longer shows (reported, never mailed)."""
    prefix = f"{root}/"
    return sorted(k for k in known if k.name.startswith(prefix) and k not in set(found))


def is_definitive_environmental(key: ServiceKey) -> bool:
    """«medioambient» without «prueba»: the likely final environmental UAS zones."""
    name = key.name.lower()
    return "medioambient" in name and "prueba" not in name
