# SPDX-License-Identifier: AGPL-3.0-or-later
"""Avisa cuando los tests de red fallan DOS veces seguidas, y deja de avisar cuando pasan.

Lo llama el último paso de `.github/workflows/network-tests.yaml`. Los tests de red
(`-m network`) llaman a ENAIRE, MITECO, el Catastro y CartoCiudad DE VERDAD; desde el
2026-10-21 no van en el CI obligatorio, porque un tercero que no contestaba un minuto
ponía en rojo una PR que no tocaba nada suyo (#499). Corren cada 6 h y este guion
decide si eso merece una persona:

* un fallo SUELTO no avisa: es lo que veíamos en las PR, un servicio que parpadea;
* el SEGUNDO seguido abre una issue con la etiqueta `tests-de-red` (GitHub manda el
  correo de una issue nueva a quien vigila el repositorio);
* mientras la issue está abierta, más fallos no escriben nada: una issue que recibe un
  comentario cada 6 h se acaba silenciando;
* el primer verde la comenta y la cierra.

«Seguido» es contra la ejecución COMPLETADA anterior de este mismo workflow en `main`
que terminó en éxito o fallo; una cancelada o saltada no cuenta ni a favor ni en contra.

Sin `gh` ni `jq`: el runner propio no garantiza ninguno de los dos, así que habla con
la API REST con httpx2 —el único cliente HTTP de este repositorio— y el
`GITHUB_TOKEN` del propio workflow.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Literal

import httpx2

WORKFLOW_FILE = "network-tests.yaml"
LABEL = "tests-de-red"
TITLE = "Los tests de red fallan dos veces seguidas"

Action = Literal["open", "close", "wait", "keep", "nothing"]


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str


def decide(*, result: str, previous: str | None, issue_open: bool) -> Decision:
    """Qué hacer con esta ejecución. Pura: lo que se prueba es esto.

    `result` es la conclusión de ESTA ejecución (`success` o `failure`; cualquier otra
    cosa, p. ej. una cancelada, no mueve nada). `previous` es la de la anterior que
    contó, o `None` si no hay ninguna.
    """
    if result == "success":
        if issue_open:
            return Decision("close", "vuelven a pasar")
        return Decision("nothing", "pasan")
    if result != "failure":
        return Decision("nothing", f"conclusión «{result}»: no cuenta")
    if issue_open:
        return Decision("keep", "siguen fallando y el aviso ya está abierto")
    if previous == "failure":
        return Decision("open", "segundo fallo seguido")
    return Decision("wait", "primer fallo: se avisa si el siguiente también falla")


class GitHub:
    def __init__(self, token: str, repository: str, api: str = "https://api.github.com") -> None:
        self._token = token
        self._base = f"{api}/repos/{repository}"

    def call(self, method: str, path: str, body: dict | None = None) -> object:
        response = httpx2.request(
            method,
            self._base + path,
            content=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
            },
            timeout=30,
        )
        response.raise_for_status()
        return response.json() if response.content else None


def previous_conclusion(gh: GitHub, current_run_id: int) -> tuple[str | None, str | None]:
    """La conclusión y la URL de la ejecución anterior que cuenta."""
    page = gh.call(
        "GET",
        f"/actions/workflows/{WORKFLOW_FILE}/runs?branch=main&status=completed&per_page=20",
    )
    assert isinstance(page, dict)
    for run in page.get("workflow_runs", []):
        if run.get("id") == current_run_id:
            continue
        if run.get("conclusion") in ("success", "failure"):
            return run["conclusion"], run.get("html_url")
    return None, None


def open_issue(gh: GitHub) -> dict | None:
    issues = gh.call("GET", f"/issues?labels={LABEL}&state=open&per_page=5")
    assert isinstance(issues, list)
    # La API de issues devuelve también PR; una PR con esta etiqueta no es el aviso.
    for issue in issues:
        if "pull_request" not in issue:
            return issue
    return None


def ensure_label(gh: GitHub) -> None:
    try:
        gh.call(
            "POST",
            "/labels",
            {
                "name": LABEL,
                "color": "b60205",
                "description": "Los tests que llaman a terceros fallan en la ejecución programada",
            },
        )
    except httpx2.HTTPStatusError as exc:
        if exc.response.status_code != 422:  # 422 = ya existe
            raise


def main() -> int:
    token = os.environ["GITHUB_TOKEN"]
    repository = os.environ["GITHUB_REPOSITORY"]
    run_id = int(os.environ["GITHUB_RUN_ID"])
    result = os.environ["TESTS_RESULT"]
    run_url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repository}/actions/runs/{run_id}"
    branch = os.environ.get("GITHUB_REF_NAME", "")
    if branch != "main":
        # Un lanzamiento a mano sobre otra rama mide esa rama: ni abre ni cierra el aviso de `main`.
        print(f"rama «{branch}»: el aviso solo lo mueve una ejecución sobre main")
        return 0

    gh = GitHub(token, repository)
    previous, previous_url = previous_conclusion(gh, run_id)
    issue = open_issue(gh)
    decision = decide(result=result, previous=previous, issue_open=issue is not None)
    print(
        f"resultado={result} anterior={previous} aviso_abierto={issue is not None} → {decision.action}: {decision.reason}"
    )

    if decision.action == "open":
        ensure_label(gh)
        body = (
            "Los tests que llaman a terceros (`uv run pytest -m network`: ENAIRE, MITECO, "
            "el Catastro, CartoCiudad) han fallado (o no han llegado a correr) en dos ejecuciones programadas seguidas.\n\n"
            f"- Esta: {run_url}\n"
            f"- La anterior: {previous_url}\n\n"
            "Un fallo suelto suele ser un servicio que no contesta un rato; dos seguidos "
            "pueden ser un cambio en lo que publica el servicio, que es justo lo que estos "
            "tests existen para ver. Mira el log del paso `pytest (network)`.\n\n"
            "Esta issue se cierra sola con la siguiente ejecución en verde."
        )
        gh.call("POST", "/issues", {"title": TITLE, "body": body, "labels": [LABEL]})
    elif decision.action == "close" and issue is not None:
        number = issue["number"]
        gh.call("POST", f"/issues/{number}/comments", {"body": f"Vuelven a pasar: {run_url}"})
        gh.call("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (httpx2.HTTPError, OSError, ValueError, KeyError, AssertionError) as exc:
        # El aviso no puede poner en rojo una ejecución cuyos tests pasaron: si la API
        # de GitHub no contesta, se dice en el log y el resultado lo sigue dando pytest.
        print(f"::warning::no se pudo decidir el aviso de los tests de red: {exc!r}")
        sys.exit(0)
