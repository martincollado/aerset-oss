# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tell Bing, Copilot and DuckDuckGo that something changed — IndexNow. Wave 83.

Google does NOT participate in IndexNow and this does not reach it; that half is
Search Console, which is a manual step for the owner (see
`docs/decisiones/geo-dossier.md`). What this reaches is Microsoft's index, which
is what Copilot and DuckDuckGo read, so it is the cheapest way to close the gap
between «a rule was corrected» and «an assistant stops quoting the old one».

## DRY RUN BY DEFAULT, and the dry run makes no request to a search engine

The discipline of `sync_catalog_images.py` and `sync_corpus_files.py`: the safe
mode is the default, `--submit` is the one that leaves the machine, and it prints
the destination out loud first. A submission is not destructive — the worst case
is a crawl of URLs that are already correct — but it is a third party being told
something on our behalf, and those are the calls this repository makes on purpose
rather than by accident.

## THE KEY NEVER TOUCHES GIT AND NEVER TOUCHES `argv`

`INDEXNOW_KEY` from the environment, and if it is absent the script says what to
do instead of inventing one. **Not a command-line argument**, and that is a rule
this repository has already paid for: a `subprocess(capture_output=True)` dumps
the whole `argv` — the key with it — into a task's output and into a
transcript. It is not a secret in the «protects data» sense (whoever has it can
ask Bing to re-crawl our own pages) but it is a credential, it is bound to a file
we publish, and rotating it means editing the site.

## The key FILE is served by the site and is not in this script's hands

IndexNow proves ownership by asking for `https://<host>/<key>.txt` whose body is
the key. In this repository that is
`apps/web/src/pages/[indexnowKey].txt.ts`, which serves it from the same
environment variable — so there is ONE value and a rotation is one ConfigMap key,
never a file to remember to replace. This script only checks that the file
answers before submitting anything: submitting against a host that cannot prove
ownership is how a key gets marked invalid for everybody.

## What is submitted is the SITEMAPS, read live

Not a hand-written list. `--from-sitemap` (the default) fetches
`<origin>/sitemap-index.xml`, then each child, and submits every `<loc>` — so the
set is exactly what the site publishes, including the rule pages and the posts,
and it cannot drift. The alternative, a list in this file, would be the fourth
copy of the address list that `lib/seo.ts` exists to avoid.

## It is NOT run against production from here, and that is deliberate

There is no scheduled job and the worker does not call it. IndexNow is worth a
submission when something actually changed — a rule corrected, a post published —
and that is an act with a person behind it. A nightly ping of forty unchanged
URLs teaches the endpoint to ignore us. The commands the owner runs are in the
dossier.

Usage
-----
    export INDEXNOW_KEY=<the key, 8-128 hex chars>
    uv run python scripts/indexnow_ping.py --origin https://aerset.com
    uv run python scripts/indexnow_ping.py --origin https://aerset.com --submit
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from xml.etree import ElementTree

#: Where a submission goes. `api.indexnow.org` fans out to every participant, so
#: one call reaches Bing, Yandex, Seznam and Naver; Microsoft's own endpoint is
#: kept as the fallback because it is the one that matters for Copilot and
#: DuckDuckGo, and a shared endpoint having a bad minute must not mean no
#: submission at all.
ENDPOINTS = (
    "https://api.indexnow.org/indexnow",
    "https://www.bing.com/indexnow",
)

#: IndexNow's own constraint on the key: 8 to 128 characters, `a-z A-Z 0-9 -`.
#: Checked here rather than discovered as a 422 from a third party, and checked
#: on the KEY and never printed with it.
KEY_SHAPE = re.compile(r"^[A-Za-z0-9-]{8,128}$")

#: Ten thousand URLs per POST is the documented ceiling. This site is nowhere
#: near it; the constant exists so that the day it is, the failure is a second
#: batch and not a silently truncated one.
MAX_URLS_PER_POST = 10_000

#: A sitemap namespace. Hard-coded because it is part of the format and not a
#: value: a document that declares another namespace is not a sitemap.
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

USER_AGENT = "Aerset-indexnow/1.0 (+https://aerset.com)"


def _get(url: str, *, timeout: int = 20) -> bytes:
    """A plain GET with our own user agent, raising on anything but success."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def urls_from_sitemaps(origin: str) -> list[str]:
    """Every `<loc>` the site publishes, read from its own sitemap index.

    A sub-sitemap that cannot be read is REPORTED and skipped rather than making
    the whole run fail: the three sets degrade separately by design
    (`lib/seo.ts::sitemapIndexXml`), and submitting the rule pages is still worth
    doing on a day Sanity is unreachable.

    An EMPTY result is not a success. It is what a misspelled origin looks like,
    and submitting nothing while reporting «done» is the shape of failure this
    whole wave exists to remove — so the caller refuses to submit on zero.
    """
    index_url = f"{origin}/sitemap-index.xml"
    print(f"· leyendo {index_url}")
    root = ElementTree.fromstring(_get(index_url))
    children = [
        element.text.strip()
        for element in root.iter(f"{SITEMAP_NS}loc")
        if element.text and element.text.strip()
    ]
    if not children:
        raise SystemExit(f"{index_url} no lista ningún sitemap: ¿es el origen correcto?")

    urls: list[str] = []
    for child in children:
        try:
            document = ElementTree.fromstring(_get(child))
        except (urllib.error.URLError, ElementTree.ParseError, OSError) as error:
            print(f"  ! {child} no se pudo leer ({error}); se salta")
            continue
        found = [
            element.text.strip()
            for element in document.iter(f"{SITEMAP_NS}loc")
            if element.text and element.text.strip()
        ]
        print(f"  · {child}: {len(found)} direcciones")
        urls.extend(found)

    # Deduplicated preserving order: `dict.fromkeys` and not `set()`, because the
    # order is what puts the freshest pages first and a set would randomise it.
    return list(dict.fromkeys(urls))


def key_file_answers(origin: str, key: str) -> bool:
    """Does `<origin>/<key>.txt` serve the key?

    Checked BEFORE submitting, because a submission against a host that cannot
    prove ownership is how a key gets marked invalid — for every host that uses
    it, not just this one.

    The comparison is on the BODY and the key is never printed: what gets logged
    is whether it matched.
    """
    url = f"{origin}/{key}.txt"
    try:
        body = _get(url).decode("utf-8", "replace").strip()
    except (urllib.error.URLError, OSError) as error:
        print(f"  ! {url} no contesta ({error})")
        return False
    if body != key:
        print(f"  ! {url} contesta, y su cuerpo NO es la clave")
        return False
    print(f"  · {url} sirve la clave")
    return True


def submit(origin: str, key: str, urls: list[str], *, execute: bool) -> int:
    """POST the batch to each endpoint, or say what would be sent.

    Returns the process exit code. A rejection from every endpoint is a failure;
    one endpoint out of two is enough — the second exists precisely so a bad
    minute at the shared one is not a missed submission.
    """
    host = origin.split("://", 1)[-1]
    payload = {
        "host": host,
        "key": key,
        "keyLocation": f"{origin}/{key}.txt",
        "urlList": urls[:MAX_URLS_PER_POST],
    }
    if len(urls) > MAX_URLS_PER_POST:
        print(
            f"  ! {len(urls)} direcciones exceden el tope de {MAX_URLS_PER_POST}; se envía el primer lote"
        )

    if not execute:
        print()
        print(f"MODO DE PRUEBA. Se enviarían {len(payload['urlList'])} direcciones a:")
        for endpoint in ENDPOINTS:
            print(f"  · {endpoint}")
        print(f"  host: {host}")
        print(f"  keyLocation: {origin}/<clave>.txt")
        print("  clave: (no se imprime)")
        print()
        print("Las primeras diez direcciones:")
        for url in payload["urlList"][:10]:
            print(f"  {url}")
        print()
        print("Para enviarlo de verdad, repite el comando con --submit")
        return 0

    body = json.dumps(payload).encode("utf-8")
    accepted = 0
    for endpoint in ENDPOINTS:
        request = urllib.request.Request(
            endpoint,
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": USER_AGENT},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                # 200 «submitted», 202 «accepted, key validation pending». Both are
                # a yes, and the difference is worth printing: a 202 that never
                # becomes a 200 is the key file not being reachable.
                print(f"  · {endpoint} → {response.status}")
                accepted += 1
        except urllib.error.HTTPError as error:
            # The body carries WHY (403 invalid key, 422 URLs not of that host),
            # and it is worth more than the code on its own.
            detail = error.read().decode("utf-8", "replace").strip()[:300]
            print(f"  ! {endpoint} → {error.code} {detail}")
        except (urllib.error.URLError, OSError) as error:
            print(f"  ! {endpoint} → {error}")

    if accepted == 0:
        print("\nNingún endpoint aceptó el envío.")
        return 1
    print(
        f"\n{accepted} de {len(ENDPOINTS)} endpoints aceptaron {len(payload['urlList'])} direcciones."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--origin",
        required=True,
        help="El origen del sitio, con esquema y sin barra final. Ej.: https://lowlevel.studio",
    )
    parser.add_argument(
        "--submit",
        action="store_true",
        help="Enviar de verdad. Sin esto no sale ninguna petición hacia un buscador.",
    )
    parser.add_argument(
        "--url",
        action="append",
        default=[],
        help="Una dirección concreta, repetible. Sin ninguna se leen los sitemaps.",
    )
    args = parser.parse_args()

    origin = args.origin.rstrip("/")
    if not origin.startswith(("http://", "https://")):
        raise SystemExit("--origin tiene que llevar esquema")

    key = os.environ.get("INDEXNOW_KEY", "").strip()
    if not key:
        raise SystemExit(
            "Falta INDEXNOW_KEY en el entorno.\n"
            "  export INDEXNOW_KEY=<clave de 8 a 128 caracteres [A-Za-z0-9-]>\n"
            "La clave NO se pasa por argumento: el argv de un subprocess acaba en "
            "la salida de una tarea y en una transcripción."
        )
    if not KEY_SHAPE.match(key):
        raise SystemExit(
            "INDEXNOW_KEY no tiene la forma que IndexNow acepta: de 8 a 128 "
            "caracteres de [A-Za-z0-9-]. (La clave no se imprime.)"
        )

    print(f"Origen: {origin}")
    print("Comprobando que el sitio puede demostrar su propiedad:")
    if not key_file_answers(origin, key):
        raise SystemExit(
            "El fichero de la clave no contesta con la clave. Enviar así hace que "
            "IndexNow marque la clave como inválida, para todos los hosts que la "
            "usen. Comprueba INDEXNOW_KEY en el ConfigMap del entorno."
        )

    if args.url:
        urls = list(dict.fromkeys(args.url))
        print(f"\n{len(urls)} direcciones dadas a mano.")
    else:
        print()
        urls = urls_from_sitemaps(origin)
        print(f"\n{len(urls)} direcciones en total.")

    foreign = [u for u in urls if not u.startswith(f"{origin}/") and u != f"{origin}/"]
    if foreign:
        # IndexNow refuses a batch whose URLs are not all of that host, and a
        # foreign URL here means the sitemap was built with the wrong origin —
        # exactly the failure `lib/seo.ts` refuses to have by composing from
        # `Astro.url.origin`. Reporting it is more useful than a 422 later.
        raise SystemExit(
            f"{len(foreign)} direcciones no son de {origin}, empezando por {foreign[0]}. "
            "Un lote mixto lo rechaza IndexNow entero."
        )

    if not urls:
        raise SystemExit("Cero direcciones: no se envía nada. Un envío vacío no es un envío.")

    return submit(origin, key, urls, execute=args.submit)


if __name__ == "__main__":
    sys.exit(main())
