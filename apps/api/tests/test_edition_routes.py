# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's route table follows the edition (ADR-065): Cloud mounts billing, Community has none.

The webhook is the route that matters: a Cloud image built without `aerset_cloud` would 404 it in
silence, and Stripe would stop telling us who paid.
"""

import importlib.util
import os

import pytest

from aerset_api import main
from aerset_api.main import EDITION_EXPECTED_ENV, app
from aerset_domain.extensions import get_extensions


def _paths() -> set[str]:
    found: set[str] = set()
    for route in app.routes:
        inner = getattr(route, "original_router", None)
        prefix = getattr(getattr(route, "include_context", None), "prefix", "") or ""
        for r in inner.routes if inner is not None else [route]:
            found.add(f"{prefix}{getattr(r, 'path', '')}")
    return found


def test_billing_routes_exist_exactly_when_cloud_is_installed():
    cloud = importlib.util.find_spec("aerset_cloud") is not None
    billing = {p for p in _paths() if p.startswith("/v1/billing")}
    if cloud:
        assert "/v1/billing/webhook" in billing
        assert "/v1/billing/checkout" in billing
        assert "/v1/billing/storage-addon" in billing
    else:
        assert billing == set()


def test_a_deployment_that_expects_cloud_refuses_to_start_as_community(monkeypatch):
    monkeypatch.setenv(EDITION_EXPECTED_ENV, "cloud")
    if get_extensions().edition.name == "cloud":
        main._check_edition_is_the_one_expected()  # the expectation is met: nothing happens
    else:
        with pytest.raises(RuntimeError, match="aerset_cloud"):
            main._check_edition_is_the_one_expected()


def test_an_unset_expectation_accepts_either_edition(monkeypatch):
    monkeypatch.delenv(EDITION_EXPECTED_ENV, raising=False)
    main._check_edition_is_the_one_expected()
    assert os.environ.get(EDITION_EXPECTED_ENV) is None
