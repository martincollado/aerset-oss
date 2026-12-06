# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mint, list and revoke the App Review demo link (migration 0148).

    # the link lands in a 0600 file and NEVER on stdout
    uv run python -m aerset_api.scripts.review_demo mint \\
        --tenant <organization id> --user <user id> --out ~/aerset-review-link.txt
    uv run python -m aerset_api.scripts.review_demo list --tenant <organization id>
    uv run python -m aerset_api.scripts.review_demo revoke --id <token id>

## Why an operator's script and not a route

A demo link is a credential that can be redeemed for ever — each redemption gives
a new phone a family of its own — so minting one is an act of the PLATFORM and not
of a studio member. No route of the studio writes `review_demo`, and the database
agrees: migration 0148 took `INSERT`/`UPDATE` on that column away from
`aerset_app`, so even a route written by mistake would be refused by PostgreSQL.
This runs as the OWNER role (`ADMIN_DATABASE_URL`, the one `seed.py` uses), which
is the only role that can set it. Since 2026-10-01 the back office (`/app-review`)
mints, lists and revokes too, as the same owner role and through the same
functions (`aerset_domain.review_demo`); this script is the out-of-band way and
the one that writes the link to a file instead of a screen.

## Where the secret goes

The plaintext exists once: in the file `--out` names, created with `O_EXCL` and
mode `0600`, and nowhere else. It is never printed — a terminal scrollback, a CI
log or a pasted transcript are all places a reusable credential must not end up
— and the file is never overwritten, so a second mint cannot silently replace the
link somebody already pasted into App Store Connect. What IS printed (to stderr)
is the row id, which is what `revoke` and the studio's list need and which opens
nothing.

The link carries no `id=`: the phone only needs the id to unlink a LEGACY
credential through `DELETE /v1/extension-tokens/{id}`, and for a demo that is the
one path that must not work from a phone (`routes/extension.py::revoke_token`).
A reviewer's phone unlinks the family it was given, through `POST /v1/auth/revoke`.

## Revoking

`revoke` sets `revoked_at` on the demo and the trigger of 0148 revokes every
family born from it in the same statement. The studio's list does the same from
the browser (`DELETE /v1/extension-tokens/{id}`); this is the out-of-band way for
when nobody is signed in to the demo studio.

## Running it against a cluster

`ADMIN_DATABASE_URL` is read from the environment of the process (never from an
argument). Against stg or pro that means a port-forward to `aerset-db-rw` and
the owner's URL from the `aerset-secrets` Secret with its host rewritten — the
exact recipe is in `docs/PENDIENTE-DUENO.md`, and it has not been exercised
against a cluster from this repository.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from aerset_api.config import get_settings
from aerset_domain.persistence.database import build_engine, build_session_factory

# The mint, the list and the revoke live in the domain since the back office
# mints too (`/app-review`): one implementation for the two callers. Re-exported
# here under their old names, which this script's tests and its readers speak.
from aerset_domain.review_demo import (  # noqa: F401 — re-exported
    DEFAULT_NAME,
    LINK_SCHEME,
    DemoRow,
    Minted,
    NotAMember,
    NotTheOwner,
    list_review_demos,
    mint_review_demo,
    review_link,
    revoke_review_demo,
)


def write_secret_file(path: Path, content: str) -> None:
    """Create `path` with mode 0600 and write `content`; refuse to overwrite.

    `O_EXCL` is the refusal and `fchmod` is the belt: the mode passed to
    `os.open` is filtered by the umask, which can only REMOVE bits, but a file
    system that ignores it is not something to find out about afterwards.
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, content.encode())
    finally:
        os.close(fd)


def _target(url: str) -> str:
    """Host, port and database of a URL, with the credentials left out."""
    parts = urlsplit(url.replace("+asyncpg", ""))
    return f"{parts.hostname}:{parts.port or 5432}{parts.path}"


async def _run(args: argparse.Namespace) -> int:
    url = get_settings().admin_database_url
    print(f"review_demo: {args.command} against {_target(url)}", file=sys.stderr)
    engine = build_engine(url)
    try:
        async with build_session_factory(engine)() as session:
            if args.command == "mint":
                out = args.out
                minted = await mint_review_demo(
                    session, tenant_id=args.tenant, user_id=args.user, name=args.name
                )
                # The file BEFORE the commit: a file that cannot be written must not
                # leave a live credential behind that nobody holds. `O_EXCL` is also
                # the refusal to overwrite — no `exists()` first, which would be a
                # race that looks like a check.
                try:
                    await asyncio.to_thread(write_secret_file, out, minted.link + "\n")
                except FileExistsError:
                    print(f"review_demo: {out} already exists; not overwritten.", file=sys.stderr)
                    return 2
                try:
                    await session.commit()
                except Exception:
                    await asyncio.to_thread(os.unlink, out)
                    raise
                others = await list_review_demos(session, tenant_id=args.tenant)
                live = sum(1 for d in others if not d.revoked)
                print(
                    f"review_demo: minted {minted.token_id}; link written to {out} (0600). "
                    f"Live demo links in this studio: {live}.",
                    file=sys.stderr,
                )
            elif args.command == "list":
                for demo in await list_review_demos(session, tenant_id=args.tenant):
                    state = "revoked" if demo.revoked else "live"
                    print(
                        f"{demo.token_id}\t{state}\t{demo.live_families} live families\t"
                        f"{demo.user_id}\t{demo.name}"
                    )
            else:
                was_live, families = await revoke_review_demo(session, token_id=uuid.UUID(args.id))
                await session.commit()
                print(
                    f"review_demo: {args.id} "
                    + (
                        f"revoked, and {families} families born from it with it."
                        if was_live
                        else "was already revoked; nothing changed."
                    ),
                    file=sys.stderr,
                )
    except (NotTheOwner, NotAMember, ValueError) as refused:
        print(f"review_demo: {refused}", file=sys.stderr)
        return 2
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="review_demo", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    mint = sub.add_parser("mint", help="mint a demo link and write it to a 0600 file")
    mint.add_argument("--tenant", required=True, help="the organization id of the demo studio")
    mint.add_argument("--user", required=True, help="the user id the credential acts as")
    mint.add_argument("--out", required=True, help="new file to write the link to (0600)")
    mint.add_argument("--name", default=DEFAULT_NAME, help="the name the studio's list shows")
    listing = sub.add_parser("list", help="list a studio's demo links and live families")
    listing.add_argument("--tenant", required=True)
    revoke = sub.add_parser("revoke", help="revoke a demo link and every family born from it")
    revoke.add_argument("--id", required=True, help="the demo row id")
    args = parser.parse_args(argv)
    if args.command == "mint":
        args.out = Path(args.out).expanduser()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
