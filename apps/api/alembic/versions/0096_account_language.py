# SPDX-License-Identifier: AGPL-3.0-or-later
"""In which language we speak to a PERSON: `user."preferredLanguage"`.

Issue **#226**, the phase the foundations wave designed and could not build
(appendix A6 of `docs/decisiones/i18n-dossier.md` — «exige migración y esta
oleada no tiene ninguna asignada»). This is that column, and it is the only
thing that unblocks the fifth phase of the dossier's order: a message written by
the SERVER needs to know who it is written for, so a catalogue in Python before
this column could only ever answer in Spanish.

## In `user`, and NOT in `tenant_settings`

The argument is already written in this repository for `user_survey` (#177) and
it is the same one, fact for fact: a studio can hold two people (#60), and
whoever belongs to two studios (#185) does not change language when they switch
studio. The language is each person's. `tenant_settings` answers «what is this
organisation like»; this answers «how is this human addressed», and the two stop
being the same line the moment a studio has a second member — which, since #60,
it can.

The corollary that has to be read with it: **there is no organisation-level
language and there must not be one**. A studio that could impose a language on
its members would be an organisation deciding how one of its people is written
to in a mail that reaches their personal inbox.

## SOLO Node writes it — like the active-studio memory of #185 (migration 0082)

`user`, `session`, `organization` and `member` belong to Better Auth's plugin.
Alembic owns them because in this repository **a migration is the only path to
the schema**, but the process that WRITES them is Node. This column follows the
same rule, and the guard is
`packages/shared-domain/tests/test_account_language_web.py`.

**And the rule here is one notch weaker than 0082's on purpose, so read the
difference rather than copying it.** That column may be neither written NOR read
from Python — its own guard is textual, so this file does not even spell its
name — because it decides which tenant a request acts as and a second reader is
the first half of a second writer of the RLS context. This one is
READ from Python — `recipients.py` has to know the language of the person a mail
is going to, and the mail is built in Python. What may not exist is a second
WRITER: that would be a second place deciding in which language somebody is
spoken to, and the two would drift with no error anywhere. So the guard forbids
the WRITE shapes and keeps an exception list — which may only shrink — of the
Python files allowed to name the column at all.

## Nullable, and NULL is «nobody has chosen»

Every row is born `NULL`, which is the honest state of every account today: no
one has been asked yet. Filling them all with `'es'` would be recording a choice
nobody made, and it would make «has this person chosen?» unanswerable ever
after — the same reason `equipment.class_label_confirmed_at` is a date and not a
default (#232).

`NULL` resolves to Spanish at read time (`aerset_domain.language.resolve`),
which is the fail-closed direction: a mail in the wrong language is recoverable,
half a mail in each language is not.

## The `CHECK`, and why it is here rather than only in the front door

The vocabulary is small, closed, and lives in three places that cannot import
each other — `apps/web/src/lib/i18n/index.ts::LOCALES` (TypeScript),
`aerset_domain/language.py::LOCALES` (Python) and `_VOCABULARY` below (a
migration imports from neither). That is exactly the shape of migration 0084,
and it is crossed the same way, from a test that has all three in front of it.

Why a constraint at all when there is one writer: because «only the front door
writes it» is an intention until the database enforces it, and this repository
has measured the ending twice — `documents.category` was a free `varchar(30)`
for two years and the row that broke a screen came from a script (0089), and
`documents.kind` was the same (0066). A hand-written `UPDATE` here would put a
language nobody serves in front of somebody, and the only symptom would be a
Spanish mail.

**Validated, not `NOT VALID`.** The column is created in this same migration, so
every row is `NULL` and the validation is trivially true — there is nothing to
count and nothing to repair. `NOT_VALIDATED_WITH_REASON` in
`test_validated_constraints.py` stays empty (#174).

**And the reader still fails closed anyway, which is not redundancy.** A
constraint cannot un-write a row: the day a locale is RETIRED from `LOCALES`,
every account that had chosen it keeps its value, and the reader is the only
thing that can turn that into Spanish plus a line at ERROR.

## No index, no foreign key, no default

Read by primary key, one row, while resolving a session — an index on this
column would be used by nobody, exactly as 0082 argued. And in PostgreSQL 11+ an
`ADD COLUMN` that is nullable and has no default does not rewrite the table: it
takes an `ACCESS EXCLUSIVE` on the catalogue and nothing else. Measured against
the local database before writing this: `user` has no RLS at all
(`relrowsecurity = f`), so none of the `FORCE` traps this file documents twelve
times applies here — which is written down so nobody adds a decorative
`app_platform_read()` looking for one.

The `GRANT` does not have to be touched either: the privileges on `user` are
TABLE privileges (0026), so a new column arrives with them.
"""

import sqlalchemy as sa
from alembic import op

revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None

COLUMN = "preferredLanguage"
CONSTRAINT = "ck_user_preferred_language"

#: The locales the product can address somebody in. THE SAME LIST as
#: `LOCALES` in `apps/web/src/lib/i18n/index.ts` and in
#: `aerset_domain/language.py`, and the three are crossed by
#: `packages/shared-domain/tests/test_account_language_web.py` — a migration can
#: import neither of the other two, so the copy is the price and the test is
#: what keeps it honest. Read as a literal by that test, so it stays a plain
#: tuple.
_VOCABULARY = ("es", "en")


def _check() -> str:
    values = ", ".join(f"'{code}'" for code in _VOCABULARY)
    return f'"{COLUMN}" IS NULL OR "{COLUMN}" IN ({values})'


def upgrade() -> None:
    op.add_column("user", sa.Column(COLUMN, sa.Text))
    op.create_check_constraint(CONSTRAINT, "user", _check())

    # Printed where it runs, which is the only place the numbers of stg and of
    # production can be read: the migration Job's log. Here they are trivially
    # (n, 0, n) because the column was created three lines up — the value is
    # that a future reader can tell «nobody had chosen» from «nobody was asked».
    bind = op.get_bind()
    total = bind.execute(sa.text('SELECT count(*) FROM "user"')).scalar_one()
    chosen = bind.execute(sa.text(f'SELECT count("{COLUMN}") FROM "user"')).scalar_one()
    print(
        f"0096 · accounts: {total} · with a language of their own: {chosen} · "
        f"defaulting to «{_VOCABULARY[0]}»: {total - chosen}"
    )


def downgrade() -> None:
    # Going down loses the preference and nothing else: every reader resolves a
    # missing value to Spanish, which is what the product does today anyway. It
    # is noisy in the right direction — somebody notices «I am being written to
    # in Spanish again» — and it cannot leave anybody locked out of anything.
    op.drop_constraint(CONSTRAINT, "user", type_="check")
    op.drop_column("user", COLUMN)
