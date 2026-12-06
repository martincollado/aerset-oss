# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who I am and what I chose — `GET /v1/me` and `PATCH /v1/me/preferences`.

Wave **70**. The phone's account screen painted a grey placeholder where a name
goes and could not offer the language or the notice-mail switch at all, because
this contract carried neither. What is pinned here is the half that a screen
cannot check for itself.

## The writer decision this file measures, and the one it does NOT

`"user"` is Better Auth's table and Node is its only writer by house rule
(`CLAUDE.md`). This route is a **second** writer, deliberately, and the reasons
are in `routes/account.py`. Two of them are FACTS about the tree rather than
opinions, so they are asserted here instead of being argued in prose: the sign-up
seed and the unsubscribe page write these columns with no principal at all, so no
arrangement of this API reaches one writer. That is `TestOneWriterIsNotReachable`,
and it is the test that stops somebody «finishing the job» by routing
`/studio/cuenta` through here — which would move the front door and leave the
count at two.

**What a guard CAN cover is the drift**, and the sharpest one is `updatedAt`: both
Node writers stamp it, so a second writer that skipped it would leave the same
column meaning two different things about when the row was last touched, with no
error anywhere. It is measured by DIFFERENCE, before and after, and not by
asserting that a column is non-null.

Through the real ASGI stack with the `aerset_app` role, because the assertion is
about what the route answers and about what lands in the row — a double would
prove that a double returns what it was told.
"""

from __future__ import annotations

import pathlib

import pytest
from black_box import as_
from sqlalchemy import text

pytestmark = pytest.mark.asyncio

ROOT = pathlib.Path(__file__).resolve().parents[3]


async def _row(owner, user_id: str) -> dict:
    async with owner.connect() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        'SELECT name, "preferredLanguage", notices_by_email, "updatedAt" '
                        'FROM "user" WHERE id = :u'
                    ),
                    {"u": user_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(row)


class TestWhoIsCalling:
    async def test_me_carries_the_name_the_phone_was_painting_grey(
        self, wave70_app_engine, wave70_studio
    ):
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            body = (await client.get("/me")).json()
        assert body["name"] == "Ana Ruiz"
        # The four fields the web has read since this route existed are still
        # there, by name: a rename here leaves the web with no email, and with no
        # email the closed beta fails closed.
        assert {"user_id", "email", "tenant_id", "role"} <= set(body)

    async def test_a_chosen_language_comes_back_and_an_unasked_one_resolves(
        self, wave70_app_engine, wave70_studio
    ):
        """The two accounts of the same studio answer differently, which is the
        only shape in which «it is the PERSON's» is not vacuous."""
        async with as_(
            wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"], locale="en"
        ) as client:
            ana = (await client.get("/me")).json()
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["luis"]) as client:
            luis = (await client.get("/me")).json()

        assert ana["preferred_language"] == "en"
        # **Never `null`.** The column is nullable and this field is not: `NULL`
        # means «nobody has ever been asked», and the resolved value is what every
        # reader gets, so nobody re-implements the fallback.
        assert luis["preferred_language"] == "es"
        # **And since contract 1.14.0 the `NULL` is SAID, next to the resolved
        # value.** That is the half wave 81 needed: the phone has a second answer
        # the web has never had — the handset's own language — so «nobody chose»
        # became a fact a screen can act on, and the two have to be tellable apart
        # on the wire. Luis and Ana are the two sides of it in one studio.
        assert ana["language_chosen"] is True
        assert luis["language_chosen"] is False

    async def test_the_notice_mail_switch_defaults_to_ON(self, wave70_app_engine, wave70_studio):
        """`NOT NULL DEFAULT true` (0117): «everybody minus whoever turned it
        off», not «whoever asked»."""
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["luis"]) as client:
            assert (await client.get("/me")).json()["notices_by_email"] is True


class TestWritingThem:
    async def test_one_field_moves_and_the_other_is_left_alone(
        self, wave70_app_engine, wave70_owner, wave70_studio
    ):
        """A PATCH with one field may not CHANGE the other.

        The statement `COALESCE`s the missing field back over itself, so the
        untouched column is written with its own value — a no-op on the data, and
        the price of keeping the write LITERAL so the one-writer sweep can see it
        (see `write_preferences`). What has to hold is the outcome, which is what
        is asserted: the row ends up saying exactly what it said.
        """
        async with as_(
            wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"], locale="en"
        ) as client:
            answer = await client.patch("/me/preferences", json={"notices_by_email": False})
        assert answer.status_code == 200
        # The answer carries the WHOLE shape, read back from the row: with one
        # field sent, the other has to come from somewhere, and echoing the body
        # would leave a client painting what it hoped it sent.
        assert answer.json() == {
            "preferred_language": "en",
            "language_chosen": True,
            "notices_by_email": False,
        }

        row = await _row(wave70_owner, wave70_studio["ana"])
        assert row["notices_by_email"] is False
        assert row["preferredLanguage"] == "en"

    async def test_the_language_lands_in_the_column_Node_reads(
        self, wave70_app_engine, wave70_owner, wave70_studio
    ):
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["luis"]) as client:
            answer = await client.patch("/me/preferences", json={"preferred_language": "en"})
        assert answer.status_code == 200
        assert (await _row(wave70_owner, wave70_studio["luis"]))["preferredLanguage"] == "en"
        # Luis had never been asked, so the SAME answer that carries the language
        # is what tells the phone it may stop falling back to the handset's. A
        # response that repainted the language and left `language_chosen` behind
        # would have been a client holding a stale «nobody chose» the instant
        # after somebody chose.
        assert answer.json()["language_chosen"] is True

    async def test_it_stamps_updatedAt_exactly_as_Node_does(
        self, wave70_app_engine, wave70_owner, wave70_studio
    ):
        """THE DRIFT THIS FILE EXISTS FOR.

        `rememberLocale` and `setNoticesByEmail` both stamp it, with the reason
        written there: this is a row Better Auth also writes, and leaving its
        timestamp behind the data is how something downstream decides nothing
        changed. A second writer that skipped it is the silent divergence the
        one-writer rule exists to prevent, and no type and no constraint can see
        it — the column is `NOT NULL DEFAULT now()`, so it is never empty and
        never wrong-looking.

        By DIFFERENCE and never by «it is not null», for exactly that reason.
        """
        before = (await _row(wave70_owner, wave70_studio["luis"]))["updatedAt"]
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["luis"]) as client:
            await client.patch("/me/preferences", json={"notices_by_email": False})
        assert (await _row(wave70_owner, wave70_studio["luis"]))["updatedAt"] > before

    async def test_a_body_with_neither_field_is_refused_and_not_a_no_op(
        self, wave70_app_engine, wave70_studio
    ):
        """It can only be a client that meant something; answering 200 would say
        we did it."""
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            answer = await client.patch("/me/preferences", json={})
        assert answer.status_code == 422
        # The KEY and not the sentence: since #226 the sentence exists in two
        # languages, so matching prose is matching the identifier of only one.
        assert answer.json()["code"] == "preferences.nothing_to_change"

    async def test_a_language_we_do_not_serve_is_a_422_from_the_EDGE(
        self, wave70_app_engine, wave70_owner, wave70_studio
    ):
        """`Locale` is a `Literal`, so this never reaches the `CHECK` of 0096.

        The distinction is the whole reason there is no hand-rolled vocabulary
        check in the route: a constraint violation arrives as a **500**, i.e. «we
        are broken» in front of somebody who picked a language from a list.
        """
        before = (await _row(wave70_owner, wave70_studio["ana"]))["preferredLanguage"]
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            answer = await client.patch("/me/preferences", json={"preferred_language": "de"})
        assert answer.status_code == 422
        assert (await _row(wave70_owner, wave70_studio["ana"]))["preferredLanguage"] == before

    async def test_it_writes_the_CALLERS_row_and_nobody_elses(
        self, wave70_app_engine, wave70_owner, wave70_studio
    ):
        """`"user"` carries no RLS of its own, so what keeps this honest is the
        `WHERE id = :u` and nothing else — which is exactly why it is measured
        against the colleague's row rather than argued about."""
        before = await _row(wave70_owner, wave70_studio["luis"])
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            await client.patch("/me/preferences", json={"preferred_language": "es"})
        after = await _row(wave70_owner, wave70_studio["luis"])
        assert after == before


class TestOneWriterIsNotReachable:
    """The measurement behind the writer decision, kept as a test.

    Both are textual and both are about the shape of a call site, not about a
    sentence. They exist so that «make the API the only writer» is refused with a
    fact instead of with an argument somebody can disagree with: routing
    `/studio/cuenta` through this route would move the front door and leave these
    two writing from Node anyway.
    """

    #: These two read the TREE and touch no database. They are `async def`
    #: anyway, because a module-level `asyncio` mark cannot be undone from a
    #: class —pytest applies it to every item of the module— and a synchronous
    #: test under it warns on every run. A warning nobody can act on is one
    #: people learn to scroll past.
    async def test_the_signup_seed_writes_with_no_organisation_yet(self):
        source = (ROOT / "apps/web/src/lib/auth.ts").read_text(encoding="utf-8")
        assert "rememberLocale(user.id, sugerido)" in source, (
            "the sign-up seed no longer writes the preference from the create hook. "
            "If it moved, re-read the writer decision in `routes/account.py`: what "
            "made it impossible to move HERE is that the account has no organisation "
            "at that instant, and `Principal` needs a tenant resolved from `member`."
        )
        # The organisation is created AFTER the seed, in the same hook. That order
        # is the fact: there is no membership for a principal to be built from.
        seed = source.index("rememberLocale(user.id, sugerido)")
        org = source.index("createPersonalOrganization(user.id")
        assert seed < org, (
            "the personal organisation is now created before the language is "
            "seeded. That does not make this route reachable from the hook — there "
            "is still no credential — but the reasoning written in "
            "`routes/account.py` cites this order and has to be re-read."
        )

    async def test_the_unsubscribe_link_writes_with_no_session_at_all(self):
        source = (ROOT / "apps/web/src/lib/account-notices.ts").read_text(encoding="utf-8")
        assert "unsubscribeFromNotices" in source and "readNoticeToken" in source, (
            "the unsubscribe page no longer flips the switch from an HMAC. If it "
            "gained a session, the second half of the writer decision in "
            "`routes/account.py` has to be re-read — and note the link is live for "
            "thirty days and already in people's inboxes."
        )
