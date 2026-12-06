# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aerset worker.

## `ENVIRONMENT` is removed here, on purpose, before anything else imports

Lilya — which Asyncz's dashboard is built on — populates its global settings by
walking its own type hints, uppercasing each attribute name and reading the
environment variable that matches. One of those attributes is `environment`,
annotated `Annotated[...]`, and Lilya's caster does not unwrap `Annotated`:

    ValueError: Cannot cast value 'stg' to type 'Annotated'

The value is irrelevant — ANY `ENVIRONMENT` in the environment kills the
process while the dashboard app is being constructed. It never showed up
locally because docker-compose does not pass the variable to the worker; it
appeared the first time the worker ran in a cluster, where the shared
`aerset-config` ConfigMap sets `ENVIRONMENT` for every service via `envFrom`,
and `envFrom` cannot exclude a single key.

So the worker reads `AERSET_ENV` instead — the deployment maps it from that
same ConfigMap key — and `ENVIRONMENT` is deleted before it can be seen. This
lives in the package `__init__` rather than in `main()` because it has to happen
before `aerset_worker.settings` and before anything pulls in Lilya, and this
is the only place where that ordering is guaranteed rather than hoped for.

Nothing in this package reads `ENVIRONMENT` any more — `settings.py` and
`asyncz_settings.py` both read `AERSET_ENV`. Keep it that way: reintroducing a
read here would find nothing and silently fall back to the default, and in
`asyncz_settings` that default turns OFF secure cookies on the dashboard.
"""

import os

os.environ.pop("ENVIRONMENT", None)
