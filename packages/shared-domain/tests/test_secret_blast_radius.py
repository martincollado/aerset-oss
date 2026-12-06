# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many secrets a pod touches, and why that gets counted.

It reads the whole of `infra/kustomize/`, the way `test_brand.py` reads the CSS
and `test_money_authority.py` reads the tree: it is the only place that has the
manifests in front of it.

## The failure this exists so it does not go unnoticed again

`envFrom: secretRef` puts the WHOLE Secret into the process. With one Secret per
group of services, that means every pod takes its neighbours' credentials with
it. Measured in production on 2026-08-11, reading each pod's environment (only
presence and length, never the value):

- `aerset-web`, which is the internet-facing Astro SSR, carries
  `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `ADMIN_DATABASE_URL` (the OWNER
  role), `AWS_SECRET_ACCESS_KEY`, `LANGSMITH_API_KEY` and `DASHBOARD_PASSWORD`.
  It reads none of them.
- `aerset-backoffice-web`, the pod that answers on `admin.lowlevel.studio`,
  carries `SANITY_WRITE_TOKEN` — when the comment in
  `infra/kustomize/base/backoffice/configmap.yaml` says, verbatim, that two
  different names exist «so a write token never lands in a pod that faces the
  internet».
- `aerset-worker` carries `STRIPE_SECRET_KEY`, and issue #143's written
  decision —not to publish revenue in the worker's report— rests on the fact
  that «el worker no tiene el paquete `stripe` ni la credencial». The second
  half of that sentence is not true in production.

None of that gets exploited on its own; what it does is multiply by five what
any failure in any of the five processes takes away. And no check was looking at
it, because there is nothing that fails: the manifest is valid and the pod
starts.

## What this test pins

The repository ALREADY has the right pattern and uses it in exactly one place:
`infra/kustomize/base/api/migrate-job.yaml` enumerates the single key it needs
with `secretKeyRef`, and its own comment argues exactly this. So the test does
not invent a rule: it extends the one that is already written.

`envFrom.secretRef` is forbidden, with an exception list that **may only
shrink**. A new service cannot be born with this problem, and each one that gets
fixed has to leave the list — which is what turns the debt into something you
watch shrink in a diff instead of a sentence in a report.
"""

from pathlib import Path

import pytest
import yaml

KUSTOMIZE = Path(__file__).resolve().parents[3] / "infra" / "kustomize"

#: Workloads that today take a whole Secret. It may only SHRINK.
#:
#: **EMPTY since 2026-08-11**, and all five went at once because the fix is the
#: same one: the list of `secretKeyRef` the service really reads, taken from the
#: CONTRACT —the `Settings` class in the Python apps, the `env.schema` in the
#: Astro ones— and not from a grep, which would attribute to all three Python
#: apps everything only one of them uses, because they share `shared-domain`.
#:
#: What it cost to learn is written in the manifests themselves and boils down
#: to one sentence: **`envFrom` silently tolerated a key not existing and an
#: explicit reference does not**. Two deliberate differences between
#: environments —`SANITY_TOKEN` is not in pro, the SES credentials are not in
#: stg— would have left the public production web in
#: `CreateContainerConfigError`. Those four were the only keys with
#: `optional: true` **until issue #228**, which added four more of a different
#: kind: Apple's and Meta's credentials are not an asymmetry between
#: environments but a *not yet*, because they are issued in a third party's
#: console after this manifest exists. Eight in all today; the rest are
#: mandatory on purpose. The four of #228 are crossed with the owner's console
#: guide in `test_apple_meta_console.py`.
#:
#: And the SES one is the one you do not see coming: **boto3 reads them from the
#: ENVIRONMENT, not from `Settings`**, so the contract does not name them.
#: Without them `build_mailer` falls back to the console with no error at all
#: and the mail stops going out.
STILL_TAKE_THE_WHOLE_SECRET: dict[str, str] = {
    # If something comes back here, it is because a new service was born with
    # the problem —and then this entry carries its reason, not just its name.
}


def _workloads() -> list[tuple[Path, dict]]:
    """Every Deployment/Job/CronJob in the manifests, with its file."""
    if not KUSTOMIZE.is_dir():
        pytest.skip(f"no están los manifiestos en {KUSTOMIZE}")
    found_ones = []
    for file in sorted(KUSTOMIZE.rglob("*.yaml")):
        try:
            documents = list(yaml.safe_load_all(file.read_text(encoding="utf-8")))
        except yaml.YAMLError:
            # A kustomize overlay is not always plain YAML (strategic patches,
            # `$patch`). What cannot be read is not accused.
            continue
        for doc in documents:
            if isinstance(doc, dict) and doc.get("kind") in {"Deployment", "Job", "CronJob"}:
                found_ones.append((file, doc))
    assert found_ones, "no workload was found at all: has the path changed?"
    return found_ones


def _name(doc: dict) -> str:
    return (doc.get("metadata") or {}).get("name", "<sin nombre>")


def _contenedores(doc: dict) -> list[dict]:
    if doc["kind"] == "CronJob":
        plantilla = doc["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    else:
        plantilla = doc["spec"]["template"]["spec"]
    return list(plantilla.get("containers") or []) + list(plantilla.get("initContainers") or [])


def test_no_new_workload_takes_a_whole_secret() -> None:
    culprits = {}
    for file, doc in _workloads():
        name = _name(doc)
        if name in STILL_TAKE_THE_WHOLE_SECRET:
            continue
        for contenedor in _contenedores(doc):
            secretos = [
                e["secretRef"]["name"]
                for e in (contenedor.get("envFrom") or [])
                if "secretRef" in e
            ]
            if secretos:
                culprits[name] = (file.relative_to(KUSTOMIZE), secretos)

    assert not culprits, (
        "These workloads take an ENTIRE Secret with `envFrom.secretRef`:\n"
        + "\n".join(f"  {n}: {s} ({f})" for n, (f, s) in sorted(culprits.items()))
        + "\n\nList with `secretKeyRef` the keys their code actually reads — the "
        "pattern is in infra/kustomize/base/api/migrate-job.yaml, with its why right "
        "beside it. A pod can only leak what it holds."
    )


def test_the_debt_list_may_only_shrink() -> None:
    """A workload that has already been fixed has to leave the list.

    Without this the list stays written for ever and stops measuring anything,
    which is what happened to `PENDING` in `test_web_tokens.py` until this
    same test was put next to it.
    """
    seen_ones = {}
    for _, doc in _workloads():
        name = _name(doc)
        if name not in STILL_TAKE_THE_WHOLE_SECRET:
            continue
        seen_ones[name] = seen_ones.get(name, False) or any(
            "secretRef" in e for c in _contenedores(doc) for e in (c.get("envFrom") or [])
        )

    ghosts = sorted(set(STILL_TAKE_THE_WHOLE_SECRET) - set(seen_ones))
    assert not ghosts, f"Exceptions for workloads that no longer exist: {ghosts}. Remove them."
    arregladas = sorted(n for n, has_it in seen_ones.items() if not has_it)
    assert not arregladas, (
        f"{arregladas} no longer use `envFrom.secretRef`: take them out of "
        "STILL_TAKE_THE_WHOLE_SECRET. A paid debt still written down "
        "stops being counted."
    )


def test_the_migration_job_is_still_the_example() -> None:
    """The good pattern has to keep existing so it can be pointed at.

    If somebody «simplifies» the migration Job into an `envFrom`, this test
    fails — and with it would go the only place in the repository where the
    argument is written next to the code that honours it.
    """
    for _, doc in _workloads():
        if _name(doc) != "aerset-migrate":
            continue
        for contenedor in _contenedores(doc):
            assert not any("secretRef" in e for e in (contenedor.get("envFrom") or [])), (
                "aerset-migrate has moved to `envFrom.secretRef`; it was the example."
            )
            keys = [
                e["valueFrom"]["secretKeyRef"]["key"]
                for e in (contenedor.get("env") or [])
                if "secretKeyRef" in (e.get("valueFrom") or {})
            ]
            assert keys == ["ADMIN_DATABASE_URL"], (
                f"The migration Job asks for {keys}; it only needs ADMIN_DATABASE_URL."
            )
        return
    pytest.fail("the aerset-migrate Job was not found")
