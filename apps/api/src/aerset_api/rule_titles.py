# SPDX-License-Identifier: AGPL-3.0-or-later
"""The TITLE of a global permit rule in the reader's language (issue #521).

The owner's decision of 2026-10-31 (#2): **a rule's title is interface and is
translated; its text, its checklist line, its notes, its authority and its
citations are the regulation and are not.** The translation lives in
`permit_rules.title_i18n` (migration 0164, the shape of 0119's `label_i18n`:
`{"en": "…"}`, the language inside the row), is written by the seed beside the
Spanish title, and is read HERE, at the edge, for the screens a studio reads.

## What this deliberately does NOT touch

`Rule.title` stays Spanish. The permit engine, the flight manual, the flight
sheet, the dossier PDFs and the authority mails all read it (or the
`permit_requests.title` copy of it), and they are Spanish documents for Spanish
authorities. This module is called only where a response is built for a person
reading a screen, and it changes nothing that is stored.

## Why a stored title is compared before it is replaced

`permit_requests.title` is a COPY frozen when the requirement was computed, and a
tenant may have overridden a global rule with a title of its own (same `code`,
`tenant_id` set — `services.resolve_rules` lets the tenant's win). Replacing by
`code` alone would turn a title somebody typed into the platform's, so a title
is translated only when the stored text IS the global rule's current Spanish
title. A request frozen under an older wording (0163 renamed one) therefore keeps
its Spanish until the shoot is re-evaluated — the same healing 0163 documents —
which is the safe direction: a screen in Spanish, never a wrong one in English.
"""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.language import DEFAULT_LOCALE, Locale

#: `rule code -> (the global rule's Spanish title, the same title in this language)`.
Titles = Mapping[str, tuple[str, str]]


async def translations(session: AsyncSession, locale: Locale) -> Titles:
    """The global rules' titles in this language. Empty for the default language.

    One query, no tenant context needed: `permit_rules` is `ENABLE`d and not
    `FORCE`d and its policy lets every tenant read the global rows.
    """
    if locale == DEFAULT_LOCALE:
        return {}
    rows = await session.execute(
        text(
            "SELECT code, title, title_i18n ->> :locale FROM permit_rules "
            "WHERE tenant_id IS NULL AND title_i18n ->> :locale IS NOT NULL"
        ),
        {"locale": locale},
    )
    return {code: (spanish, translated) for code, spanish, translated in rows.all()}


def title_for(code: str, stored: str, titles: Titles) -> str:
    """`stored`, or its translation when it is exactly the global rule's Spanish title."""
    known = titles.get(code)
    if known is not None and known[0] == stored:
        return known[1]
    return stored
