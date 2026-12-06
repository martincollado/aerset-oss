# SPDX-License-Identifier: AGPL-3.0-or-later
"""Refuses to start the stack on a weak, example or inconsistent configuration.

Run by the one-shot `preflight` service of compose.yml (no network, read-only, standard library only);
postgres, migrate and every other service wait for it. It exists because the first start of an empty
Postgres volume fixes the database passwords for good: a stack that comes up with a placeholder cannot
be repaired by editing .env afterwards.

It prints the NAME of every variable it rejects and why, and never a value. Exit 0 = go, 1 = refused.
"""

import base64
import binascii
import os
import re
import sys

problems: list[str] = []


def env(name: str) -> str:
    return os.environ.get(name, "").strip()


def bad(name: str, why: str) -> None:
    problems.append(f"{name}: {why}")


#: Anything that reads as a value copied from documentation, a template or the development compose.
PLACEHOLDER = re.compile(
    r"changeme|change-me|change_me|example|password|passwd|replace|your[-_]|todo|xxxx|"
    r"not[-_]for[-_]production|^dev[-_]|^local[-_]|^test|secret123|aerset",
    re.IGNORECASE,
)

OAUTH_PLACEHOLDER = re.compile(
    r"changeme|change-me|example|your[-_]|xxxx|todo|replace", re.IGNORECASE
)

SECRETS = {
    # name: minimum length
    "POSTGRES_ADMIN_PASSWORD": 24,
    "POSTGRES_OWNER_PASSWORD": 24,
    "POSTGRES_APP_PASSWORD": 24,
    "POSTGRES_AGENT_PASSWORD": 24,
    "BETTER_AUTH_SECRET": 32,
    "NOTICE_LINK_SECRET": 24,
    "AGENT_TURN_SECRET": 24,
    "BYOK_KEK": 32,
}
#: These travel inside connection URLs: only characters that need no escaping there.
URL_SAFE = {n for n in SECRETS if n.startswith("POSTGRES_")}

seen: dict[str, str] = {}
for name, minimum in SECRETS.items():
    value = env(name)
    if not value:
        bad(name, "is empty")
        continue
    if len(value) < minimum:
        bad(name, f"is shorter than {minimum} characters")
    if PLACEHOLDER.search(value):
        bad(name, "looks like an example or default value")
    if len(set(value)) < 8:
        bad(name, "has fewer than 8 distinct characters")
    if name in URL_SAFE and not re.fullmatch(r"[A-Za-z0-9._~-]+", value):
        bad(
            name,
            "has characters that break a connection URL (generate it with `openssl rand -hex 24`)",
        )
    if value in seen:
        bad(name, f"repeats the value of {seen[value]} (every secret must be different)")
    seen[value] = name

kek = env("BYOK_KEK")
if kek:
    try:
        if len(base64.b64decode(kek, validate=True)) != 32:
            bad(
                "BYOK_KEK",
                "must be the base64 of exactly 32 random bytes (`openssl rand -base64 32`)",
            )
    except binascii.Error, ValueError:
        bad("BYOK_KEK", "is not valid base64 (`openssl rand -base64 32`)")

relaxed = env("AERSET_PREFLIGHT_RELAXED") == "1"  # set by compose.smoke.yml only
host = env("PUBLIC_HOST").lower()
if not host:
    bad("PUBLIC_HOST", "is empty")
else:
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", host):
        bad(
            "PUBLIC_HOST",
            "must be a bare hostname such as aerset.mycompany.org (no scheme, port or path)",
        )
    elif not relaxed and re.search(
        r"(^|\.)(example(\.(com|org|net))?|test|invalid|localhost|local)$", host
    ):
        bad("PUBLIC_HOST", "is an example or reserved name that no certificate can be issued for")

mail = env("OWNER_EMAIL")
if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail):
    bad("OWNER_EMAIL", "must be an email address")
elif not relaxed and re.search(
    r"@([^@]*\.)?(example\.(com|org|net)|[^.@]*\.?test|invalid|localhost)$", mail.lower()
):
    bad("OWNER_EMAIL", "is an example address")

acme = env("ACME_EMAIL")
if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", acme):
    bad("ACME_EMAIL", "must be an email address (Let's Encrypt writes to it)")
elif not relaxed and re.search(
    r"@([^@]*\.)?(example\.(com|org|net)|invalid|localhost)$", acme.lower()
):
    bad("ACME_EMAIL", "is an example address")

# Studios sign in through an external identity provider only (email and password is off): at least one
# complete pair is needed or nobody can ever sign in.
providers = {
    "Google": ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"),
    "Meta": ("META_CLIENT_ID", "META_CLIENT_SECRET"),
}
complete = 0
for label, (cid, csecret) in providers.items():
    a, b = env(cid), env(csecret)
    if a and b:
        complete += 1
        if OAUTH_PLACEHOLDER.search(a) or OAUTH_PLACEHOLDER.search(b):
            bad(cid, f"{label} credentials look like an example value")
    elif a or b:
        bad(cid if not a else csecret, f"{label} needs both the client id and the client secret")
if not complete:
    bad(
        "GOOGLE_CLIENT_ID",
        "no sign-in provider is configured: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (or the Meta pair)",
    )

if problems:
    print(
        "preflight: refused. Fix these in deploy/.env (values are never printed):", file=sys.stderr
    )
    for line in problems:
        print(f"  - {line}", file=sys.stderr)
    sys.exit(1)
print("preflight: ok (secrets present, distinct and not example values)")
