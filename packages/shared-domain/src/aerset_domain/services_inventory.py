# SPDX-License-Identifier: AGPL-3.0-or-later
"""The external services THIS deployment depends on: empty in the public core.

The shape of an entry, and what reads the catalog, is `aerset_domain/services_catalog.py`.
Fill these in for your own deployment: the worker's `service_health` job probes every
service that has a `probe`, and alerts on the ones marked to alert. Left empty, the job
runs and checks nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from aerset_domain.services_catalog import Service

#: When this inventory was last walked against the code and the providers.
CATALOG_REVIEWED_AT = ""

SERVICES: tuple[Service, ...] = ()

SERVICES_BY_ID: Mapping[str, Service] = MappingProxyType({s.id: s for s in SERVICES})

#: Hosts in the code that are not a dependency, each with why.
REFERENCE_HOSTS: Mapping[str, str] = MappingProxyType({})

#: Your own domain names, and names that never leave the cluster.
OWN_HOST_SUFFIXES: tuple[str, ...] = ("localhost", "svc", "internal")

#: Keys of your Kubernetes Secrets that are yours (connection strings, signing secrets)
#: and not a third party's credential, each with why.
INTERNAL_SECRETS: Mapping[str, str] = MappingProxyType({})
