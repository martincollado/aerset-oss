# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lleva los PDF del corpus de un entorno al siguiente (issue #172).

    uv run python scripts/sync_corpus_files.py local-a-stg              # modo de prueba
    uv run python scripts/sync_corpus_files.py local-a-stg --ejecutar   # de verdad
    uv run python scripts/sync_corpus_files.py stg-a-pro --ejecutar
    uv run python scripts/sync_corpus_files.py local-a-banco            # ensayo en tu portátil

**Sin `--ejecutar` no escribe nada.** Ése es el modo por defecto porque el error
que importa —escribir en el entorno equivocado— no se deshace, y la única forma
de no cometerlo es verlo escrito antes.

## Por qué hace falta esto y no un `gsutil cp`

Los 21 PDF son 85 MB que el repositorio no lleva a propósito, así que ni la
imagen ni un despliegue los mueven. Un `gsutil -m cp -r` haría el trabajo y no
haría las tres cosas por las que existe este fichero: el bucket de cada entorno
está ESCRITO EN EL CÓDIGO (`aerset_worker/corpus/sync.py`) y no en una variable
que se pueda equivocar; las rutas van en un solo sentido y la inversa no se puede
ni nombrar; y lo que sube es lo que el MANIFIESTO declara, no lo que haya en un
directorio — un fichero suelto en `corpus/files/` no acaba en producción por
estar ahí.

## Lo que hace falta tener puesto

| Ruta | Qué necesitas |
|---|---|
| `local-a-stg`   | credenciales de GCS con lectura/escritura en el bucket de stg |
| `stg-a-pro`     | credenciales de GCS con lectura en stg y escritura en pro |
| `local-a-banco` | nada: los dos lados son disco |

Son **tus** credenciales, no las del worker: `gcloud auth application-default
login` con la cuenta que administra el proyecto. La cuenta del worker tiene
`storage.objects.get` y nada más sobre estos buckets — no puede subir, y eso es
deliberado (ver `infra/gcp/storage.sh`).

## Lo que este script NO hace

- **No borra nada en el destino.** Un objeto que ya no declara ningún documento
  sale por pantalla como NO_DECLARADO y se queda donde está: un documento ya
  ingerido sigue siendo citable aunque su entrada se desactive, y borrarle el
  origen deja una cita que no se puede volver a leer.
- **No escribe en ninguna base de datos.** Subir un fichero no cambia nada hasta
  que alguien ejecuta la ingesta; el manifiesto es el índice y viaja en la imagen.
- **No sube los ficheros de un `[[document]]` desactivado.**
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from aerset_worker.corpus.manifest import load_manifest
from aerset_worker.corpus.store import DEFAULT_MANIFEST
from aerset_worker.corpus.sync import (
    ENVIRONMENTS,
    REPORTS,
    ROUTES,
    SAME,
    WRITES,
    Action,
    Environment,
    Plan,
    bucket_index,
    content_type_for,
    disk_index,
    plan_sync,
)

from aerset_domain.persistence.storage import get_storage


def _directory(env: Environment) -> str:
    assert env.dir_env
    return os.environ.get(env.dir_env, env.dir_default)


def _readable(env: Environment) -> str:
    return f"gs://{env.bucket}" if env.bucket else f"disco {_directory(env)}"


def _index(env: Environment) -> dict[str, str]:
    """Qué hay en ese almacén, sin descargar nada.

    Es una LECTURA de verdad de los dos lados, también en el modo de prueba: un
    plan calculado sobre lo que uno se imagina que hay no vale para decidir.
    """
    return bucket_index(env.bucket) if env.bucket else disk_index(_directory(env))


def _store(env: Environment):
    return get_storage(
        "gcs" if env.bucket else "local",
        local_dir="" if env.bucket else _directory(env),
        gcs_bucket=env.bucket,
    )


def _line(action: Action) -> str:
    partes = [f"  {action.title}"]
    if action.key:
        partes.append(f"      clave  {action.key}")
    if action.note:
        partes.append(f"      · {action.note}")
    return "\n".join(partes)


def _print_plan(plan: Plan) -> None:
    counts = plan.counts
    print()
    print("  qué va a pasar")
    for kind in (*WRITES, SAME, *REPORTS):
        print(f"    {kind:<18} {counts.get(kind, 0):>3}")
    for kind in (*WRITES, *REPORTS):
        actions = plan.of(kind)
        if not actions:
            continue
        print()
        print(f"── {kind} ──")
        for action in actions:
            print(_line(action))


def _confirm(destination: Environment, how_many: int) -> None:
    """El destino se dice en voz alta y hay que teclearlo.

    No es ceremonia: el fallo que ataja es escribir en producción creyendo que se
    está en pruebas, y eso no lo evita un `--sí`, que se teclea igual estés donde
    estés. Teclear el nombre del destino obliga a leerlo.
    """
    print()
    if destination.name == "pro":
        print("  *** PRODUCCIÓN. Lo que suba aquí es lo que cita el asistente. ***")
    print(f"  Vas a ESCRIBIR {how_many} fichero(s) en:")
    print(f"    entorno  {destination.name}")
    print(f"    almacén  {_readable(destination)}")
    print()
    answer = input(f"  Escribe «{destination.name}» para confirmar: ").strip()
    if answer != destination.name:
        sys.exit("  Cancelado: lo que has escrito no es el destino.")


async def _main(route_name: str, execute: bool) -> int:
    source_name, destination_name = ROUTES[route_name]
    source, destination = ENVIRONMENTS[source_name], ENVIRONMENTS[destination_name]

    if _readable(source) == _readable(destination):
        sys.exit("Origen y destino son el mismo sitio.")

    print(f"origen   {source.name}")
    print(f"  almacén  {_readable(source)}")
    print(f"destino  {destination.name}")
    print(f"  almacén  {_readable(destination)}")

    entries = load_manifest(DEFAULT_MANIFEST)
    plan = plan_sync(entries, source=_index(source), destination=_index(destination))
    _print_plan(plan)

    if not execute:
        print()
        print("  MODO DE PRUEBA: no se ha escrito nada. Añade --ejecutar.")
        return 0
    if not plan.writes:
        print()
        print("  No hay nada que escribir.")
        return 0

    _confirm(destination, len(plan.writes))

    origin_store, target_store = _store(source), _store(destination)
    failures: list[tuple[Action, str]] = []
    written = 0
    for action in plan.writes:
        assert action.key
        try:
            data = await origin_store.get(action.key)
            await target_store.put(action.key, data, content_type_for(action.key))
        except Exception as exc:
            failures.append((action, str(exc)))
            print(f"  FALLO  {action.title}: {exc}")
            continue
        written += 1
        print(f"  hecho  {action.title}")

    print()
    print(f"  escritos {written}, fallos {len(failures)}")
    print("  La ingesta NO se ha ejecutado: subir un fichero no cambia el corpus.")
    print("  kubectl -n aerset exec deploy/aerset-worker -- \\")
    print("    python -m aerset_worker.ingest_corpus")
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Sincroniza los PDF del corpus entre entornos.")
    parser.add_argument("ruta", choices=sorted(ROUTES), help="origen-a-destino")
    parser.add_argument(
        "--ejecutar", action="store_true", help="escribe de verdad (por defecto: modo de prueba)"
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(_main(args.ruta, args.ejecutar)))


if __name__ == "__main__":
    main()
