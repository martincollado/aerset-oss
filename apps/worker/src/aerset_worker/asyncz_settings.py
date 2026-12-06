# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asyncz settings module — shared by the dashboard and the `asyncz` CLI.

Activate with:
    ASYNCZ_SETTINGS_MODULE=aerset_worker.asyncz_settings.AsynczSettings

Asyncz loads this via monkay; it is separate from the worker's
pydantic-settings (aerset_worker.settings) and reads the environment directly.
"""

import os
from functools import cached_property
from typing import Any

from asyncz.conf.global_settings import Settings as AsynczBaseSettings
from asyncz.contrib.dashboard.config import DashboardConfig


class AsynczSettings(AsynczBaseSettings):
    debug: bool = False

    @cached_property
    def dashboard_config(self) -> Any:
        return DashboardConfig(
            title="Aerset Worker",
            header_title="Aerset",
            description="corpus ingestion & scheduled jobs",
            # Stable secret → sessions survive restarts. Unset → an ephemeral
            # per-process key (login resets on restart).
            secret_key=os.environ.get("DASHBOARD_SESSION_SECRET") or None,
            # AERSET_ENV, not ENVIRONMENT — see aerset_worker/__init__.py.
            # Reading the deleted name here would always evaluate to "local" and
            # ship the dashboard with `https_only` off in production.
            #
            # The comparison used to be `== "production"`, an environment that
            # does not exist: the overlays set `stg` and `pro`. So the flag read
            # as protection and was never once true, in any environment.
            #
            # The dashboard has no HTTPRoute and is reached by `kubectl
            # port-forward`, i.e. over http://localhost. Browsers treat
            # localhost as a trustworthy origin, so a Secure cookie is still
            # set and sent there — the flag costs nothing and closes the case
            # where the service is ever exposed by other means.
            https_only=os.environ.get("AERSET_ENV", "local") in {"stg", "pro"},
        )
