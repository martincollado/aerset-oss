# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each CI job asserts the edition it is meant to run (ADR-065).

`AERSET_TEST_EDITION` is `core` in the job that syncs WITHOUT `aerset-cloud` and `cloud` in the one
that syncs everything. Unset (a laptop), the test derives the expectation from what is installed, so
it still pins that the registry and the installed packages agree.
"""

import importlib.util
import os

import pytest

from aerset_domain.extensions import get_extensions, reset_extensions


def _cloud_installed() -> bool:
    return importlib.util.find_spec("aerset_cloud") is not None


def _loaded() -> list[str]:
    """The plugins the registry applied, without `aerset_ee` (ADR-066): it is a workspace member
    that only the `ee` job and a laptop with `--all-packages` install, and without a valid licence
    it registers and changes nothing, so it is neither core nor Cloud."""
    return [name for name in get_extensions().loaded if name != "entry-point:enterprise"]


def _expected() -> str:
    declared = os.environ.get("AERSET_TEST_EDITION", "").strip()
    return declared or ("cloud" if _cloud_installed() else "core")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.delenv("AERSET_EXTENSIONS", raising=False)
    reset_extensions()
    yield
    reset_extensions()


def test_the_installed_packages_are_the_ones_the_job_declares():
    assert _cloud_installed() == (_expected() == "cloud")


def test_core_edition_has_no_stripe_and_no_plugin():
    if _expected() != "core":
        pytest.skip("this job runs with Cloud")
    with pytest.raises(ModuleNotFoundError):
        __import__("stripe")
    with pytest.raises(ModuleNotFoundError):
        __import__("aerset_cloud")
    ext = get_extensions()
    assert _loaded() == []
    assert ext.edition.name == "community"
    assert ext.billing is None
    assert ext.api_routers == []


def test_cloud_edition_loads_its_plugin_by_entry_point():
    if _expected() != "cloud":
        pytest.skip("this job runs without Cloud")
    ext = get_extensions()
    assert _loaded() == ["entry-point:cloud"]
    assert ext.edition.name == "cloud"
    assert ext.billing is not None and ext.billing.name == "stripe"
    assert len(ext.api_routers) == 2
