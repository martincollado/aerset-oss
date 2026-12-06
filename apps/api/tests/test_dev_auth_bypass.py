# SPDX-License-Identifier: AGPL-3.0-or-later
"""The development shortcut, and why its guard lives in the code.

`DEV_AUTH_BYPASS` defines a FIXED, published token that turns whoever presents
it into the OWNER of `dev-tenant`. Until now everything that stopped that from
reaching a cluster was OUTSIDE the process: both overlays set it to `false` and
`.github/workflows/ci.yaml` renders each overlay and fails if it does not come
out that way. That is fine and it is still there, but it does not cover editing
a ConfigMap by hand, a `kubectl set env`, a new overlay copied from the wrong
one, or a fifth environment nobody adds to the CI's list.

These tests pin the half that was missing: the process itself looks at which
environment it is in before opening the door.
"""

import pytest

from aerset_api.auth import DEV_BYPASS_TOKEN
from aerset_api.config import Settings


def _settings(**kwargs: object) -> Settings:
    return Settings(_env_file=None, **kwargs)  # pyright: ignore[reportCallIssue]  # ty: ignore[invalid-argument-type]


def test_in_local_with_the_flag_on_the_shortcut_works() -> None:
    assert _settings(dev_auth_bypass=True, environment="local").dev_auth_bypass_active is True


@pytest.mark.parametrize("environment", ["stg", "pro"])
def test_outside_local_the_flag_being_on_opens_nothing(environment: str) -> None:
    settings = _settings(dev_auth_bypass=True, environment=environment)
    assert settings.dev_auth_bypass is True, "the variable is still read exactly as it comes"
    assert settings.dev_auth_bypass_active is False, (
        f"with ENVIRONMENT={environment} the shortcut has to be off whatever the variable says"
    )


def test_an_unknown_environment_does_not_open_either() -> None:
    """The condition is `== local`, not `not in (stg, pro)`.

    The second form fails OPEN as soon as a fourth environment exists —an `sbx`,
    a demo, an ephemeral review—, which is exactly the gap these things slip
    through. An environment nobody has taught this code about is treated as if
    it were production.
    """
    for environment in ("sbx", "demo", "preview", "PRO", "Local", ""):
        assert (
            _settings(dev_auth_bypass=True, environment=environment).dev_auth_bypass_active is False
        )


def test_with_the_flag_off_the_environment_does_not_matter() -> None:
    for environment in ("local", "stg", "pro"):
        assert (
            _settings(dev_auth_bypass=False, environment=environment).dev_auth_bypass_active
            is False
        )


def test_the_default_value_is_off() -> None:
    """A deployment that forgets the variable cannot end up with no authentication."""
    settings = _settings()
    assert settings.dev_auth_bypass is False
    assert settings.dev_auth_bypass_active is False


def test_the_shortcuts_token_is_still_a_published_constant() -> None:
    """The reason the guard is needed, written as an assertion.

    It is not a secret that can be rotated and it has no expiry: it is in the
    repository. If one day it stopped being a constant, this test falls and
    whoever fixes it will have to re-read why the guard existed.
    """
    assert DEV_BYPASS_TOKEN == "dev-bypass-token"


def test_the_auth_code_does_not_read_the_raw_variable() -> None:
    """The decision is taken in ONE place, and that place is not the route.

    Checking `settings.dev_auth_bypass` in `current_principal` is the state we
    came from: the guard sits one `and` away from somebody deleting it without
    noticing while touching the line next to it.
    """
    from pathlib import Path

    import aerset_api.auth as modulo

    source = Path(modulo.__file__).read_text(encoding="utf-8")
    assert "dev_auth_bypass_active" in source
    assert "settings.dev_auth_bypass and" not in source, (
        "auth.py is reading the raw variable again; it has to read "
        "`dev_auth_bypass_active`, which is where the environment is checked"
    )
