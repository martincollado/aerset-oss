# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SHAPE of the mail catalogue: what a language has to say, in full.

Issue **#226**, the Python message catalogue — the second half of the order
appendix A6 of `docs/decisiones/i18n-dossier.md` wrote in capitals: *first the
column, then the catalogue*. The column landed with migration 0096; this is the
catalogue.

## Why dataclasses and not a dictionary

The web catalogue gets this property from the type system: `Record<Locale,
Messages>` will not compile until every locale has every block, so **a half
translated language cannot ship** (`apps/web/src/lib/i18n/messages.ts`). A
`dict[str, str]` in Python gives none of that — a missing key is a `KeyError` on
the day somebody's certificate expires, and a key that is *there but empty* is a
mail with a blank paragraph and no error anywhere.

A frozen, keyword-only dataclass with **no defaults** is the closest Python has
to that guarantee, and it is enforced by the interpreter rather than by a test:

  - a locale that forgets a field raises `TypeError` **at import time**, which
    means the service does not start rather than sending half a mail;
  - a locale that invents a field raises `TypeError` at import time too;
  - `frozen=True` means nothing can patch a translation in at runtime, which is
    how one process would start answering differently from its neighbour.

What the interpreter cannot see is a field that is present and *wrong* — empty,
or a template that dropped a placeholder. That is what
`packages/shared-domain/tests/test_message_catalogue.py` crosses, and it is the
shape of the 0084 test: the copies are the price, and something crossing them is
what keeps them honest.

## Templates are `str.format`, and the placeholders are part of the contract

A template is written with named fields (`{studio}`, `{date}`) and never with
positional ones: a translation reorders a sentence, and `{0} {1}` silently
becomes the wrong sentence in the language that needs the other order. The set of
names per field is crossed between locales, because a translation that **drops** a
placeholder is the failure that never raises: the mail goes out with the date
missing and reads perfectly well.

## What is NOT here, and it is a frontier and not an omission

`build_platform_alert_email` has no entry. It is the one mail that does not go to
a customer: it goes to whoever operates Aerset, at three in the morning, and
its vocabulary is the back room's. It is the same exception the dossier wrote in
A6 and the same line `test_no_promises.py` draws around `apps/backoffice-web`.

And nothing normative can reach this module: the four surfaces of
`test_i18n_frontier.py` may not import a catalogue, and this package is exactly
what that guard was written forward for. German regulation is another regulation,
not a translation of this one.
"""

from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------------------
# The frame every mail is painted in
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class ShellMessages:
    """The brand frame of `mail_template.shell`, and the plain-text signature.

    **There are two signatures and that is not a mistake.** Six of the nine mails
    write their plain-text part WITHOUT accents —each one says so in its own
    comment: it is what a text client and a spam filter read, and there is
    nothing to gain by risking the encoding there— and the two billing ones write
    it with accents. That difference is older than this catalogue; preserving it
    byte for byte is what lets this migration assert that Spanish did not move.
    In English the two fields hold the same string, because English has no
    accents to strip, and that is the honest way to say «this distinction does
    not exist in this language».
    """

    #: The footer's first line, after the wordmark: what Aerset is.
    footer_tagline: str
    #: The footer's second line. Not decoration — issue #223.
    footer_disclaimer: str
    #: The plain-text closing, accented.
    plain_signature: str
    #: The plain-text closing, without accents. See the docstring.
    plain_signature_ascii: str


# ---------------------------------------------------------------------------
# Money: the WORDS around a figure, never the figure
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class MoneyMessages:
    """«al mes», «más IVA» — the words `stripe_money.Charge` hangs off a figure.

    **The figure itself is not here and is not translated**, and that is a
    decision with a measurement behind it: `stripe_money.amount` writes euros the
    Spanish way (`39 €`, `39,50 €`) and moving the separators for an English
    reader would move the meaning of a figure that a person then goes and
    compares against their Stripe invoice. It is the same argument A4 wrote for
    `packages/numbers` and left the Spanish reading unchanged for. Today every
    live plan is a whole number of euros (0/6/29/99), so the ambiguous case —the
    comma— does not arise in production; the day it does, the decision is the
    owner's and it is written up in the wave's report.

    What DOES have to be translated is everything around it, because «39 € al
    mes, más IVA» inside an English sentence is half a mail in each language.
    """

    #: Keyed by Stripe's `interval`. Every key of `_PERIOD` in `stripe_money`.
    period_month: str
    period_year: str
    period_week: str
    period_day: str
    #: «cada 3 meses» — `{count}` and the plural of the unit.
    every_n_months: str
    every_n_years: str
    every_n_weeks: str
    every_n_days: str
    #: Stripe's `tax_behavior`. `unspecified` says nothing and so do we.
    tax_exclusive: str
    tax_inclusive: str


# ---------------------------------------------------------------------------
# 1 · The beta invitation (`aerset_backoffice.invites`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class BetaInviteMessages:
    subject: str
    preheader: str
    kicker: str
    title: str
    #: `{to}` `{login}` `{closing}` — the whole plain-text part.
    plain_body: str
    #: The plain-text closing, only when there is somewhere to reply.
    plain_closing_reply: str
    #: `{to}` — the address, already escaped by the caller.
    html_intro: str
    button: str
    html_google: str
    html_inside: str
    note_reply: str


# ---------------------------------------------------------------------------
# 2 · The document expiry notice (`aerset_worker.jobs.document_expiry`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class ExpiryMessages:
    """The one mail whose main sentence is ALSO a row in `notifications`.

    The job writes a notification per document and the mail repeats its wording,
    so before this catalogue existed the mail simply carried `notice.body` —the
    Spanish string already stored in the database. Translating around that string
    would have produced an English mail with a Spanish sentence in the middle.

    So the sentence is composed HERE, from the facts the notice already carries
    (`expires_on`, `days_left`, `clash`), and the job composes the stored row
    with this same function at the default locale. One wording, two languages,
    and `test_message_catalogue.py` pins that the Spanish one still comes out
    identical to what the database holds.
    """

    #: `{expires}` `{clash}` — the document does not cover a booked shoot.
    notice_clash: str
    #: `{expires}` — it has already lapsed.
    notice_expired: str
    #: `{expires}` `{days}` — it lapses inside the horizon.
    #:
    #: **Two fields where Spanish only ever uses one.** The job has always written
    #: «en 1 días» for a document expiring tomorrow, and that string is already
    #: sitting in `notifications` rows people have read; correcting it inside a
    #: translation diff would be a copy change nobody reviewed (appendix E3). So
    #: Spanish sets both of these to the plural form and English is written
    #: properly from the start — the asymmetry is what will eventually make
    #: somebody fix the Spanish on purpose.
    notice_soon_one: str
    notice_soon_many: str
    #: The «Plazo» row. `{days}` in the two that take a number.
    term_overdue_one: str
    term_overdue_many: str
    term_today: str
    term_left_one: str
    term_left_many: str
    #: `{verb}` `{title}` `{date}` — one document.
    subject_one: str
    #: The verb of `subject_one`, chosen by whether it has already lapsed.
    subject_verb_expired: str
    subject_verb_expires: str
    #: `{count}` — several.
    subject_many: str
    plain_opening_one: str
    #: `{count}`
    plain_opening_many: str
    #: `{title}` `{body}` — one line of the plain-text list.
    plain_line: str
    renew_one: str
    renew_many: str
    #: `{verb}` `{link}`
    plain_closing_link: str
    #: `{verb}`
    plain_closing_no_link: str
    plain_panel_note: str
    callout_uncovered_title: str
    callout_overdue_title: str
    #: `{count}` — several documents do not cover a booked shoot.
    callout_uncovered_many: str
    callout_uncovered_one: str
    callout_some_expired: str
    callout_single_clash_title: str
    #: `{date}`
    callout_single_clash_text: str
    callout_single_expired_title: str
    callout_single_expired_text: str
    #: `{count}`
    html_paragraph_many: str
    html_paragraph_one: str
    #: `{title}` `{body}` — one bullet.
    html_bullet: str
    row_document: str
    row_expires_on: str
    row_term: str
    button: str
    note: str
    #: The section's name. The numeral `// 02` is identity and stays in the code.
    kicker: str
    title_one: str
    title_many: str


# ---------------------------------------------------------------------------
# 3 · The trial-end notice (`aerset_cloud.routes.billing`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class TrialEndMessages:
    """Same shape as the expiry one, and for the same reason.

    `trial_end_copy` writes the text of the in-app notification AND of the mail,
    which is what stops the panel and the inbox saying different things. It now
    takes a locale: the notification is written at the default one —the studio is
    served in Spanish— and the mail at the reader's.
    """

    #: `{plan}`
    title_no_card: str
    #: `{plan}`
    title_ending: str
    #: `{when}`
    body_no_card_dated: str
    body_no_card_undated: str
    #: `{free_plan}`
    body_no_card_tail: str
    #: `{free_plan}` — the «Después» row when there is no card.
    after_back_to_free: str
    #: `{when}` — the opening of every body that is not the cardless one.
    when_prefix_dated: str
    when_prefix_undated: str
    body_unknown_amount: str
    after_check_portal: str
    body_free_with_discount: str
    body_free: str
    #: `{list_price}`
    body_discount_ends_suffix: str
    #: `{charge}`
    body_will_charge: str
    #: `{list_price}`
    body_discounted_expiring_suffix: str
    body_discounted_suffix: str
    #: The mail around that copy.
    kicker_section: str
    callout_no_card_title: str
    row_plan: str
    row_ends_on: str
    row_after: str
    button: str
    note: str
    #: `{title}` `{body}` `{url}` — the plain-text part.
    plain_body: str


# ---------------------------------------------------------------------------
# 4 · The bounced receipt (`aerset_cloud.routes.billing`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class PaymentFailedMessages:
    #: `{plan}`
    title: str
    body: str
    kicker_section: str
    callout_title: str
    row_plan: str
    row_subscription: str
    button: str
    note: str
    #: `{title}` `{body}` `{url}`
    plain_body: str


# ---------------------------------------------------------------------------
# 5 · The support reply (`aerset_backoffice.support`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class SupportReplyMessages:
    #: `{subject}` — already trimmed to 80 characters by the caller.
    subject: str
    preheader: str
    kicker: str
    title: str
    #: `{subject}` `{reply}` `{thread}` `{closing}`
    plain_body: str
    plain_closing_reply: str
    plain_closing_no_reply: str
    #: `{subject}`
    html_intro: str
    button: str
    note_reply: str
    note_no_reply: str


# ---------------------------------------------------------------------------
# 6 · The waiting-list confirmation (`aerset_api.routes.waitlist`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class WaitlistConfirmMessages:
    """The mail with TWO readers, and the second one is what justifies it.

    Anybody can type somebody else's address into a public form, so every string
    here has to work for whoever did nothing as well — which is why the unsubscribe
    sentence is copy and not small print.
    """

    subject: str
    preheader: str
    kicker: str
    title: str
    #: `{to}` `{confirm}` `{unsubscribe}`
    plain_body: str
    #: `{to}`
    html_intro: str
    button: str
    html_nothing_kept: str
    html_once: str
    #: `{unsubscribe}` — carries an `<a>`, so the URL arrives escaped.
    note: str


# ---------------------------------------------------------------------------
# 7 · The team invitation (`aerset_api.routes.invitations`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class TeamInviteMessages:
    """The only mail WE do not send: a studio sends it to its own team.

    Which is why the studio's name comes before our brand everywhere here, and
    why the role has a name a person recognises instead of the string in the
    column.
    """

    #: What a role is called facing whoever receives it.
    role_owner: str
    role_admin: str
    role_member: str
    #: When a studio has no name yet.
    studio_fallback: str
    #: `{studio}` — the studio name, already trimmed to 48 characters.
    subject: str
    #: `{studio}`
    preheader: str
    kicker: str
    #: `{studio}`
    title: str
    #: `{studio}` `{role}` `{to}` `{accept}` `{expiry}` `{signature}` `{closing}`
    plain_body: str
    #: `{expires}`
    plain_expiry_line: str
    #: `{inviter}`
    plain_inviter_line: str
    plain_closing_reply: str
    plain_closing_no_reply: str
    #: `{studio}`
    html_intro: str
    row_studio: str
    row_role: str
    row_expires: str
    row_inviter: str
    button: str
    #: `{to}`
    html_google: str
    note_reply: str
    note_no_reply: str


# ---------------------------------------------------------------------------
# 8 · The contact summary (`aerset_api.routes.contacto`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class ContactSummaryMessages:
    subject: str
    preheader: str
    kicker: str
    title: str
    #: `{to}` `{message}` `{validate}`
    plain_body: str
    #: `{to}`
    html_intro: str
    #: `{name}`
    html_wrote: str
    button: str
    html_nothing_read: str
    note: str


# ---------------------------------------------------------------------------
# 9 · The contact reply (`aerset_backoffice.contact`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class ContactReplyMessages:
    subject: str
    preheader: str
    kicker: str
    title: str
    greeting_fallback: str
    #: `{greeting}` `{reply}` `{message}` `{closing}`
    plain_body: str
    plain_closing_reply: str
    plain_closing_no_reply: str
    #: `{greeting}`
    html_greeting: str
    #: `{message}` `{closing}` — the quoted question, inside the small print.
    note_quoted: str
    note_closing_reply: str
    note_closing_no_reply: str


@dataclass(frozen=True, kw_only=True, slots=True)
class JobAlertMessages:
    """The job-board alert (issue #231, F3). Like the expiry one, its main
    sentence is ALSO a row — here in `user_notifications` rather than
    `notifications`, because the alert is a PERSON's and not a studio's.

    `job_alert_notice` composes the stored bell row at the default locale and the
    mail rebuilds the same sentence at the reader's, one wording in two languages
    — the shape of `expiry_sentence`. `test_message_catalogue.py` pins that the
    Spanish it produces is byte for byte what the sweep stores.

    **What the sentence may say is bounded by rule #223.** An alert announces an
    OFFER —«a studio is looking for a pilot»— and never a verdict about a flight:
    no «you can fly», no «this is legal», nothing the norm demands of anybody.
    Everything that travels is exactly what was published: the region, the date
    and the link. `test_no_promises.py` reads this module.
    """

    #: The section's name. The numeral `// NN` is identity and stays in the code.
    kicker: str
    #: The in-app bell notice, one per matching posting. `{region}`.
    notice_title: str
    #: The bell body AND the mail's per-posting line. `{region}` `{date}`.
    notice_body: str
    #: The mail subject. `{region}` for one, `{count}` for several.
    subject_one: str
    subject_many: str
    title_one: str
    title_many: str
    #: `{count}`
    html_paragraph_many: str
    html_paragraph_one: str
    #: `{body}` — one bullet, the notice sentence of that posting.
    html_bullet: str
    row_region: str
    row_date: str
    plain_opening_one: str
    #: `{count}`
    plain_opening_many: str
    #: `{body}` — one line of the plain-text list.
    plain_line: str
    #: `{link}`
    plain_closing_link: str
    plain_closing_no_link: str
    plain_panel_note: str
    button: str
    note: str


# ---------------------------------------------------------------------------
# 9b · The bell, sent on by mail
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class NoticeKindMessages:
    """What ONE class of bell says in a mail, and it is deliberately very little.

    Three strings and no hole for anything the row holds. **Nothing of the
    notification's own `title` or `body` travels in the mail**, and that is a
    rule with three legs rather than a precaution:

    1. **The row is not written in the reader's language.** A studio's bell is
       stored at the default locale because the panel is Spanish (`document_expiry`,
       `fleet_alerts`, `battery_health_sweep`), so carrying it across would give an
       English reader an English frame around a Spanish sentence — the exact
       failure `build_document_expiry_email` rebuilds its sentence to avoid, and
       one this sweep cannot rebuild because it holds the row and not the facts.
    2. **A title is free text somebody typed**: the name of a document, of an
       aircraft, of a report. The bell is read behind a session; a mail is the one
       channel that leaves the product, and it is read on a phone's lock screen.
    3. **It makes the sensitive case the ordinary one.** An occurrence report may
       carry neither its title nor its narrative (article 16(2), migration 0109,
       `OccurrenceMessages`), and a rule with no exception cannot be forgotten by
       whoever adds the next kind.

    So the mail says WHICH class of thing is waiting, HOW MANY, and links to the
    screen. What it is about is one click away, behind the session that identifies
    the reader.
    """

    #: The subject when the mail carries only this class. Prefixed «Aerset · »
    #: like every other subject in this catalogue.
    subject: str
    #: One notice of this class.
    one: str
    #: Several. `{count}`
    many: str


@dataclass(frozen=True, kw_only=True, slots=True)
class NoticeKinds:
    """The eight classes of bell that leave by mail, one field each.

    The four that are NOT here are not an oversight and the list is crossed
    against the code in `aerset_domain.notices`: `DOCUMENT_EXPIRY`,
    `TRIAL_ENDING`, `PAYMENT_FAILED` and `JOB_ALERT` already send a mail of their
    own, with copy written for what they are about — a second, poorer mail
    beside it is how somebody learns to filter the sender.
    """

    #: PRIMERA porque es la unica que escribe una PERSONA a proposito: las otras
    #: siete las encuentra un trabajo. El orden de este bloque es el orden en que
    #: el correo las lista (`MAILED_KINDS`).
    announcement: NoticeKindMessages
    flight_import: NoticeKindMessages
    history_export: NoticeKindMessages
    fleet_alert: NoticeKindMessages
    battery_health: NoticeKindMessages
    training_currency: NoticeKindMessages
    spot_suggestion: NoticeKindMessages
    occurrence: NoticeKindMessages


@dataclass(frozen=True, kw_only=True, slots=True)
class NoticeMailMessages:
    """The mail that carries a person's unread bells (issue #262).

    One mail per person and per run, listing every notice that is new since the
    last one — never one mail per notice, the rule `document_expiry` and
    `job_alert_sweep` already live by. The frame is written in the RECEIVER's
    language; what each line says comes from `NoticeKinds`, and nothing else of
    the row travels (see there).

    **It carries an unsubscribe link and the other product mails do not**, and
    the asymmetry is the point. A licence about to lapse is part of what somebody
    is paying for; this is a copy of something they can already see in the
    product, so it is the one mail whose reader has a reason to say «show me this
    in the app and nowhere else» — and saying it must not need a session, because
    the person reaching for it is reading a mail, not using the studio.
    """

    #: The section's name. The numeral `// NN` is identity and stays in the code.
    kicker: str
    kinds: NoticeKinds
    #: The subject when the mail carries more than one class. `{count}`
    subject_many: str
    title_one: str
    title_many: str
    html_paragraph_one: str
    #: `{count}`
    html_paragraph_many: str
    #: `{body}` — one bullet, the sentence of that class.
    html_bullet: str
    plain_opening_one: str
    #: `{count}`
    plain_opening_many: str
    #: `{body}` — one line of the plain-text list.
    plain_line: str
    #: `{link}`
    plain_closing_link: str
    plain_closing_no_link: str
    plain_panel_note: str
    button: str
    #: Why this mail arrived, and where the switch is.
    note: str
    #: The unsubscribe sentence of the small print. `{link}`
    unsubscribe_note: str
    #: The same, when no link could be signed. It never blames the reader for a
    #: configuration of ours: it says where the switch is inside the product.
    unsubscribe_note_no_link: str
    #: The plain-text unsubscribe line. `{link}`
    plain_unsubscribe: str
    plain_unsubscribe_no_link: str


# ---------------------------------------------------------------------------
# 10 · The eight sentences of a 402
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class QuotaMessages:
    """What a plan limit says when it refuses. Issue **#226**, appendix F5.

    ## Why these eight and no others

    F5 counted the Spanish sentences the API answers with, by status code, and
    the 402 is the slice that could be done first for a reason that is not its
    size: **its structure is already carried apart from its prose**.
    `QuotaExceeded.upgradable` travels in the problem+json and `AgentPanel.tsx`
    and `storyboard/Board.tsx` read it to decide whether to paint the link to
    `/precios` — so no client behaviour hangs off these words, and translating
    them cannot break a screen. The ≈122 sentences of the 422 are the opposite:
    over half of them come out of `str(e)` on a `ValueError` with no code at all,
    and giving them a stable key is a refactor and not a translation. It is not
    done here, on purpose.

    They live in **three modules** — `entitlements.check_quota` /
    `check_feature`, `tenancy.enforce_storyboard` / `enforce_agent_query`, and
    `job_board.CANNOT_PUBLISH_YET` — and that is why this block is small: the
    eight sentences were already centralised before anybody thought about a
    second language.

    ## What is NOT translated inside them, and each absence is a decision

      - **The plan's name.** `PLAN_INFO[plan]['name']` — «Gratis», «Piloto»,
        «Estudio», «Productora» — is the same word the invoice, the trial-end
        mail and the English `/precios` print (#175, #65). A name translated
        here is a word the customer never meets again.
      - **The figure.** The cap is a number; what is language-dependent is only
        the thousands separator, and that is why `thousands_separator` is a field
        of this block. `5.000` read by an English speaker is five, and that is
        not a matter of taste. The euro amount is a different question and it is
        answered in `MoneyMessages` — there the separators do NOT move, because
        somebody compares that figure against a Stripe invoice.
      - **`{resource}` and `{feature}`.** They are internal column names
        (`portfolio_pieces`, `custom_permit_rules`) and they are already being
        shown to a Spanish customer today. Translating an internal identifier
        would be inventing a vocabulary; what that sentence needs is copy work in
        both languages, which is not a translation diff. Written down rather than
        quietly done — same rule as «cuenta de google» in appendix E3.

    ## Two shapes per cap, and it is not duplication

    The assistant and the storyboard each carry the sentence for a plan that HAS
    a rung above and the sentence for one that does not. That distinction is
    issue #118's and it is the reason `upgradable` exists: telling somebody on
    the top plan to «mejorar de plan» turns a deliberate ceiling into a dead end,
    and a cap that reads as a bug reads as a broken product. Folding the two into
    one template with a conditional clause would be the same lesson lost in a
    format string.
    """

    #: What separates thousands in this language. `.` in Spanish, `,` in English.
    #: One character rather than a formatter because the API image installs
    #: neither ICU nor locales — see `tenancy._thousands`, and the ICU note in
    #: `CLAUDE.md`, which is still true on the Python side even though #226
    #: amended it for the two web images.
    thousands_separator: str
    #: `check_quota`: an absolute cap. `{plan}` `{limit}` `{resource}` — and
    #: `{resource}` is the HUMAN name from `resource_names`, never the field of
    #: `Limits`: «permite 3 (portfolio_pieces)» reached the screen until the
    #: pre-beta review (#168, 2026-09-09) read it as a broken product.
    quota_reached: str
    #: The same cap when there is NO plan to name (Community, or any edition whose `Entitlements`
    #: answers without a plan label, #611). `{limit}` `{resource}`. It never offers an upgrade:
    #: the operator of the instance owns the number, there is no ladder above it.
    instance_cap_reached: str
    #: `check_feature`'s counterpart without a plan: `{feature}`, the human name.
    instance_feature_off: str
    #: `check_feature`: the plan does not include this at all. `{feature}` `{plan}`,
    #: `{feature}` again the human name, capitalised by the caller when it opens
    #: the sentence.
    feature_not_included: str
    #: The human name of every field of `entitlements.Limits`, as (singular,
    #: plural): «1 cliente», «3 clientes», «el asistente». A field without a name
    #: falls back to its identifier, and `test_quota_messages` refuses that.
    resource_names: dict[str, tuple[str, str]]
    #: The job board's publish gate. It names what is OPEN next to what is shut,
    #: which is why it is not `check_feature`'s sentence. No placeholders.
    job_posting_not_in_plan: str
    #: A plan that has the storyboard but not the drawing of it. No placeholders.
    storyboard_no_sketches: str
    #: The monthly sketch cap on a plan with no rung above. `{count}` `{plan}`.
    storyboard_ceiling: str
    #: The monthly sketch cap with somewhere to go. `{count}`.
    storyboard_exhausted: str
    #: The assistant's monthly cap at the top of the ladder. `{count}` `{plan}`.
    agent_ceiling: str
    #: The assistant's monthly cap with somewhere to go. `{count}`.
    agent_exhausted: str


# ---------------------------------------------------------------------------
# 11 · The kit a shoot should not leave with, unlooked at
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class EquipmentWarningMessages:
    """`ShootDetailOut.equipment_warnings` — issue **#113**, translated for #226.

    ## Why this one and not a checklist item beside it

    It is the cleanest thing the server composes for a studio screen, and
    «cleanest» is a frontier statement and not a size one. What these sentences
    say is that a piece of THIS studio's kit has an open repair or a status its
    owner typed in — a fact about the inventory, which is interface. They affirm
    nothing about the regulation, they are not a verdict, and nothing downstream
    joins on their words: `rodajes/[id].astro` prints the list and the payload
    field is `equipment_warnings`, so the wire key does not move.

    That is what tells them apart from the two neighbours that look identical on
    screen. A checklist line with a rule behind it is an AFFIRMATION and stays
    out (`test_i18n_frontier.py`), and `flight_conditions`' factor names are a
    JOIN KEY the browser looks a glyph up by — translating those in place would
    silently blank an icon.

    ## One sentence per item, in every language

    An item with both reasons gets ONE sentence, because whoever reads this is
    deciding whether to put that drone in the van and two lines about the same
    drone read as two problems. That is why `joiner` is a field: the reasons are
    composed here and a language that joins clauses differently has to be able to
    say so. The trailing full stop is in `sentence` for the same reason.

    **The item's own name is never translated.** It is the brand and the model
    its owner typed into the inventory — a datum, and the same frontier the mails
    draw around a document's title.
    """

    #: «tiene una reparación abierta». No placeholders: one is spelled out
    #: because in both languages the singular is a different word and not a `1`.
    open_repairs_one: str
    #: «tiene {count} reparaciones abiertas».
    open_repairs_many: str
    #: `EquipmentStatus.MAINTENANCE`, read out. The two statuses that warn are
    #: fields rather than a mapping so a status added to the enum without its
    #: sentence is a `TypeError` at import, not a silent gap on the screen.
    status_maintenance: str
    #: `EquipmentStatus.RETIRED`. It warns even though it has no repair to
    #: close: retired kit assigned to a shoot is an assignment mistake.
    status_retired: str
    #: What goes between two reasons about the same item. « y » / « and », with
    #: its spaces, because the spacing is part of the join in some languages.
    joiner: str
    #: `{name}` and `{reasons}`, and the full stop. The name is the inventory's
    #: own words and is not translated.
    sentence: str


# ---------------------------------------------------------------------------
# 12 · What a refusal SAYS, looked up by the key it already carries
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class RefusalMessages:
    """The 422s, by `errors.Coded` code. Issue **#226**, appendices F5 and H4.

    ## This is the registry F5 said could not be written yet

    F5 costed a `(code, template)` registry and refused to start one, with the
    reason written down: *«more than half of these messages interpolate a FIELD
    LABEL that is itself Spanish (`campo="El peso"`), so the templates cannot
    move until those labels become keys as well. Doing half of it would leave a
    catalogue whose entries are half Spanish, which is worse than none.»* H4 then
    delivered the keys and repeated the sentence as the next bite. So the two
    mappings below are one bite and not two, and `fields` is why.

    ## Two mappings and not one dataclass field per message

    Everywhere else in this package a locale that forgets a field is a
    `TypeError` at import, which is the whole reason the shapes are dataclasses.
    That guarantee does not reach here and pretending it does would be worse than
    admitting it: a refusal is identified by a code discovered by WALKING the
    source tree (`test_error_codes.py` finds the families rather than listing
    them), so no set of field names written here could know about a
    `code="proposal.brand_required"` added next month. A dataclass field per code
    would look like the guarantee and not be it.

    What replaces it is stronger in the direction that matters and is honest
    about the direction it is weaker in:

      - `test_refusal_catalogue.py` walks the same tree the code sweep walks and
        crosses every discovered code against **every** locale, so a refusal
        added without its copy is red in CI rather than at import — and a
        refusal added without its ENGLISH is red too, which no `TypeError`
        could have caught because the Spanish would have been there;
      - the placeholders of each template are crossed **by name** between
        locales, the same as the mails: a translation that drops `{limit}` reads
        perfectly and has lost the number the sentence exists for;
      - `refusal()` falls back rather than raising, because the alternative is a
        `KeyError` inside the handler for a 422 — a form validation turned into
        a 500 in front of somebody who mistyped a weight.

    ## The field labels are KEYS now, and the wire keys are not these

    `fields` maps a form field's key (`weight`, `source_url`) to the words a
    sentence puts in front of «cannot be longer than…». Spanish carries the
    article with the noun («El peso») because the template does not: an article
    that agrees with a noun cannot live in the template in Spanish, and inventing
    a `{article}` hole would be grammar for one language spilled into every
    other.

    **`campo="doc_number"` and `campo="tax_id"` are NOT these** and are not in
    here. Those are `campo`/`mensaje` — the WIRE keys of `WarningOut` and
    `ClientWarningOut`, read by name in `apps/web/src/lib/api.ts` — and
    `routes/tenant.py` says out loud that the payload's spelling and the domain's
    are kept apart on purpose. A label is copy; a wire key is a contract, and
    they only look alike because Spanish once spelled both.

    ## What the frontier's KEY guard does and does not see here

    `test_i18n_frontier.py` refuses a catalogue key whose segments name a
    normative surface, and it harvests keys from `shapes.py`'s annotations and
    from the keywords each locale passes — so the KEYS OF THESE TWO MAPPINGS are
    outside it, and that is correct rather than a hole. That guard's subject is a
    name somebody CHOSE for a section of copy; these are not chosen here at all,
    they are echoes of identifiers the source tree already emits and that a sweep
    discovers (`test_refusal_catalogue.py`, `test_not_found_nouns.py`). Widening
    the harvest to dictionary keys would accuse `verdict.not_proven` — a code
    that correctly names the thing it refuses — and the way that gets resolved is
    by loosening the guard, which is how a guard stops seeing.
    """

    #: Form field key → the words a refusal names it with. See the docstring for
    #: why Spanish keeps its article in here.
    fields: dict[str, str]
    #: `errors.Coded` code → the sentence, as a `str.format` template. The
    #: placeholders are named and never positional, for the reason the module
    #: header gives: a translation reorders a sentence.
    refusals: dict[str, str]


# ---------------------------------------------------------------------------
# 13 · The 404, whose template was already English and whose nouns were half
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class NotFoundMessages:
    """`NotFoundError` — one template, and the NOUN is all there is to translate.

    F5 measured this family and called it «cheaper than it looks: 43 sites with a
    common template where the only thing to translate is the noun». It also found
    the copy bug and left it written down: **half of those nouns are class names
    in English that are already being shown to a Spanish customer today**
    (`Spot not found: …`), and the other half are Spanish (`Viñeta`,
    `Conversación`). So this block does two things at once, and the second is not
    a translation:

      - it gives the template a second language, and
      - it gives **every** noun a Spanish word, which is the copy fix that was
        waiting there independently of any language.

    ## The noun keys are the RESOURCE, and the resource does not move

    `NotFoundError.resource` is the stable key and it stays exactly as it is
    raised — for most sites a model's `__name__`, because
    `_helpers.get_tenant_owned_or_404` passes `model.__name__` and no list could
    keep up with it. That is the same argument `errors.Coded` makes: the key is
    an identifier and identifiers are English (#222), and translating it at the
    raise site would have moved sixty keys that have already travelled through
    logs.

    So the sentence is composed at the EDGE — where the reader's language is
    known — from a key the exception has carried all along, and `str(exc)` keeps
    saying what it has always said so no log line and no test of a message moves.

    ## What happens to a resource with no entry, and why it is not an error

    It falls back to the raw resource, i.e. to exactly what the product answers
    today, with a line at ERROR. A `KeyError` here would turn «that row is not
    there» into a 500, and a 404 is the one answer a product must always be able
    to give. `test_not_found_nouns.py` walks the tree for both the literals and
    the models handed to the helper, so the gap is red in CI instead.
    """

    #: `{resource}` and `{key}`. The key is a UUID or a slug and is never
    #: translated; what the sentence needs is for the noun to be a word.
    template: str
    #: `NotFoundError.resource` → the noun this language calls it. The keys are
    #: the identifiers the raise sites pass, which is why they are English
    #: CamelCase on both sides of the catalogue.
    nouns: dict[str, str]


# ---------------------------------------------------------------------------
# 14 · The whole thing
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class ConsentMessages:
    """The sentences the public forms show and the database STORES.

    **This block is deliberately outside `MailMessages`, and that is the whole
    point.** Every field of `MailMessages` is compulsory in every locale, which
    is what stops half a translation shipping. These must be able to be ABSENT
    in a locale, because they are not interface copy:

      - `/lista-de-espera` and `/contacto` paint the sentence verbatim and then
        store it with the row (`waitlist.CONSENTIMIENTO`,
        `contacto.CONSENTIMIENTO`, migrations 0067 and 0085). What has to be
        provable years later is what that person said yes to on that day.
      - So a translation of it is **not a translation**: it is a different legal
        text, and somebody has to sign it — the same reason the legal pages are
        out of scope (§1.6 of the dossier, issue #223). Appendix E2 found this
        frontier and E5 formulated it as decision 1 for the owner.
      - Translating it in a catalogue would make the database record that a
        person consented to a text they never read, and nothing anywhere would
        go red.

    **English arrived on 2026-08-21 with the owner's signature and not with a
    translator**, which is the whole procedure this block was shaped to force:
    the registry stayed Spanish-only behind a test worded as an instruction
    until there were two signed sentences to put in it, and the commit that put
    them in is the commit that deleted that test. A third language repeats
    exactly that — a signature first, the entry second — and the registry being
    a plain `dict` rather than a `Record`-shaped mapping is what leaves room for
    a locale the product serves and has no signed consent for.

    ## Why the PURPOSE is a field of this block and not of the page's catalogue

    In Spanish the purpose is not a separate sentence at all: `PROPOSITO` is
    interpolated INTO the consent (`waitlist.py`, `contacto.py`) precisely so
    there is one single written purpose, and the page paints it a second time in
    its own small print («Solo para …»). If the small print could say something
    the consent does not bound, the page would be describing a use nobody agreed
    to — and it would read perfectly well. So the purpose travels signed,
    beside the sentence it was cut from, and
    `test_message_catalogue.py::test_the_purpose_is_bounded_by_the_consent_that_was_signed`
    holds the two together in every language.
    """

    #: The sentence beside the waiting list's checkbox.
    waitlist: str
    #: The bounded purpose inside that sentence, on its own, for the small print
    #: that repeats it. A substring of `waitlist` in every language — see above.
    waitlist_purpose: str
    #: The sentence beside the contact form's send button (no checkbox — see
    #: `aerset_domain.contacto.CONSENTIMIENTO` for why that absence is a
    #: decision). Named `contact_form` and not after the module: code is English
    #: in this repository (#222).
    contact_form: str
    #: The bounded purpose inside that one, for the same reason.
    contact_form_purpose: str


@dataclass(frozen=True, kw_only=True, slots=True)
class NotamMessages:
    """Why a NOTAM is on the operator's list, or why it is not. Issue **#226**.

    ## Why this one is here and the neighbouring verdict is not

    `aerset_domain.notam` decides whether a published NOTAM can reach a planned
    flight, and until this block existed it decided that IN SPANISH: the module
    returned finished sentences. That made it the one place in the engine layer
    where a verdict and a language were welded together, and a translation wave's
    first instinct on a file like that is to edit the strings in place.

    The frontier `test_i18n_frontier.py` draws still holds, and this is what it
    looks like when it is drawn properly rather than by leaving the sentence in
    Spanish: **the engine answers with FACTS and a KEY, and the words are the
    interface's**. Nothing here affirms anything about the regulation — it says
    that item D reads `0800-2100` and that the flight's hours are not inside it,
    which is arithmetic over what ENAIRE published, not an obligation. The NOTAM's
    own text (item E) is never in this catalogue and never will be: that is a
    citation, and a citation is quoted in the language its authority published it
    in (#218).

    ## Seven sentences and two fragments

    Seven, because `NotamReason` has seven members and every one of them has to
    be sayable — `test_notam_notes.py` crosses the two sets in both directions.
    The two fragments exist for the same reason `EquipmentWarningMessages.joiner`
    does: `floor_quoted` and `floor_absent` are the two halves of ONE sentence's
    hole, not two sentences. Item F either exists and gets quoted verbatim, or it
    does not exist and gets named; the sentence around it is the same one, and
    splitting it in two would be two things to keep in step for ever.

    ## What is interpolated is DATA and is not translated

    `{schedule}` is item D verbatim and `{floor}` is item F verbatim: they are
    ENAIRE's characters, the same frontier the mails draw around a document's
    title. `{floor_m}` and `{flight_m}` are whole metres, formatted by the
    composer with `:.0f` — no thousands separator, because these are altitudes in
    the low hundreds and because that is byte for byte what the module printed
    before this catalogue existed.
    """

    #: Item B or C missing. No placeholders.
    period_incomplete: str
    #: The flight lands before it starts. No placeholders.
    period_before: str
    #: It lapses before the flight starts. No placeholders.
    period_after: str
    #: An item D in a shape we do not read. `{schedule}` verbatim.
    schedule_unreadable: str
    #: The flight's hours are outside every window. `{schedule}` verbatim, UTC.
    schedule_outside: str
    #: The floor is not comparable to an AGL height. `{floor}` — and that hole is
    #: filled with one of the two fragments below, never with item F directly.
    floor_unreferenced: str
    #: The floor is above the flight. `{floor_m}` and `{flight_m}`, whole metres.
    floor_above_flight: str
    #: Item F, quoted. `{floor}`. A fragment of `floor_unreferenced`.
    floor_quoted: str
    #: What goes in that hole when the NOTAM publishes no item F at all.
    floor_absent: str


@dataclass(frozen=True, kw_only=True, slots=True)
class ViabilityMessages:
    """Why each layer of a shoot's viability is in its state. Issue **#278**.

    The EDGE of `aerset_domain.viability`, in the shape `NotamMessages` took for
    `notam.py`: the composition answers with a state, a reason KEY and the facts
    that key needs, and these are the words. One field per `ViabilityReason`,
    named after the key without its `viability.` prefix (`paperwork_late`,
    `kp_storm`), so `test_viability.py` can cross the two sets in both directions
    and a reason added to the enum without its sentence is red, not a blank row.

    ## Nothing here affirms anything about the regulation

    Every sentence names WHICH source said it and never predicates a permission
    of the flight (#223): «en nuestras fuentes (ENAIRE) no consta…», never «no
    hay zonas». A catalogue rule's TITLE is interpolated as `{names}` and it is
    data — the rule's text never reaches this block (`test_i18n_frontier.py`).

    ## What is interpolated is DATA

    `{names}` is joined with `joiner` by the composer: zone names as ENAIRE
    published them, protected spaces as MITECO names them, rule titles as the
    catalogue carries them — none of them translated. `{date}` is a date the
    composer formats; `{count}`, `{total}` are whole numbers; `{kp}` is the NOAA
    reading with the reader's decimal separator; `{scale}` is NOAA's own G rung and
    `{sunset}` the provider's clock time; `{metres}` is a whole number of metres
    (#286).
    """

    #: Between two interpolated names.
    joiner: str
    #: The decimal mark of the Kp figure: `2,33` read by an English speaker is
    #: not a number, and `2.33` read by a Spanish one is two thousand.
    decimal_mark: str
    #: The two aircraft facts `permits.engine.unverified_facts` can name.
    fact_weight: str
    fact_class_marking: str
    #: The six `flight_conditions.Factor` keys, as words inside a sentence.
    factor_wind: str
    factor_gusts: str
    factor_rain: str
    factor_visibility: str
    factor_cold: str
    factor_heat: str
    #: The two #287 factors: the wind at the shoot's height, and the shear.
    factor_wind_aloft: str
    factor_shear: str
    #: The six `buildings.AreaUse` values, as words inside a sentence (#286).
    use_residential: str
    use_commercial: str
    use_industrial: str
    use_public_services: str
    use_agriculture: str
    use_unpublished: str

    #: `{names}` — the rule titles the catalogue marks as an impediment.
    paperwork_impediment: str
    #: `{names}` — recorded by the pilot as refused.
    paperwork_refused: str
    #: `{names}` — not filed, and their lead time no longer fits before the date.
    paperwork_late: str
    #: `{names}`, `{date}` — not filed; the first deadline.
    paperwork_pending: str
    #: `{names}` — not filed, and none of them carries a deadline.
    paperwork_pending_undated: str
    #: `{names}` — filed and not answered on record.
    paperwork_awaiting: str
    #: No placeholders — no aircraft assigned, the computation assumes the worst.
    paperwork_no_aircraft: str
    #: `{names}` — the unverified aircraft facts.
    paperwork_unverified: str
    #: `{count}` — every procedure the catalogue asks for is recorded as approved.
    paperwork_on_record: str
    #: No placeholders — with these data the catalogue fires no procedure.
    paperwork_none: str

    airspace_no_point: str
    airspace_unavailable: str
    airspace_areas_unavailable: str
    #: `{names}` — zones ENAIRE publishes as PROHIBITED that reach the flight.
    airspace_prohibited: str
    #: `{names}` — zones that reach the flight.
    airspace_zones: str
    #: `{count}` — zones over the point, every one above the planned height.
    airspace_above_height: str
    airspace_none: str

    #: Issue #286: the infrastructure zones ENAIRE publishes (RD 517/2024 arts.
    #: 38-39). No sentence may say there are none: what ENAIRE does not publish
    #: is most of what those articles protect, and `none_published` says so.
    infrastructure_no_point: str
    infrastructure_unavailable: str
    #: `{names}` — the published zones that contain the point.
    infrastructure_inside: str
    #: `{count}`, `{metres}` — zones within the radius, and the nearest one.
    infrastructure_nearby: str
    infrastructure_none_published: str

    #: Issue #286: A3's 150 m, ESTIMATED from the Catastro's use codes.
    a3_not_a3: str
    a3_no_point: str
    a3_no_aircraft: str
    a3_not_consulted: str
    a3_no_coverage: str
    a3_unavailable: str
    #: `{names}` — the uses (already words), `{metres}` — the nearest counted building.
    a3_areas: str
    a3_incomplete: str
    #: `{count}` — buildings whose use the Catastro does not publish.
    a3_unpublished_use: str
    a3_none: str

    protected_no_point: str
    protected_unavailable: str
    #: `{names}` — MITECO's protected spaces over the point or the areas.
    protected_inside: str
    protected_none: str

    notam_no_point: str
    notam_unavailable: str
    #: `{count}`, `{total}` — NOTAM that can reach the window, of all published.
    notam_applying: str
    #: `{total}` — every published NOTAM set aside for the window or height.
    notam_set_aside: str
    notam_none: str

    weather_no_point: str
    weather_unavailable: str
    weather_rate_limited: str
    weather_past: str
    #: `{count}` — how many days ahead the provider publishes.
    weather_not_published: str
    #: `{names}` — the factors (already words) past a generic threshold.
    weather_concerns: str
    #: `{sunset}` — the window ends after it.
    weather_after_sunset: str
    #: `{names}` — the factors (already words) the forecast did not carry for the
    #: window, so they could not be judged (#287). Never read as calm.
    weather_partial: str
    weather_none: str

    kp_unavailable: str
    #: `{kp}` — the reading of now, which does not speak for another date.
    kp_not_the_day: str
    #: `{scale}`, `{kp}` — NOAA's own storm rung.
    kp_storm: str
    #: `{kp}` — below where NOAA's storm scale starts.
    kp_no_storm: str

    #: GNSS satellites and DOP (issue #288). `{time}` is a local HH:MM, `{pdop}`
    #: a PDOP with the reader's decimal mark, `{threshold}` OUR PDOP threshold
    #: (never a norm's), `{count}` the fewest satellites or the horizon in days.
    gnss_no_point: str
    gnss_past: str
    gnss_no_elements: str
    gnss_stale: str
    #: `{count}` — how many days from the orbits' epoch we propagate.
    gnss_not_yet: str
    gnss_no_zone: str
    #: `{time}` — the first hour with fewer than four satellites in view.
    gnss_no_fix: str
    #: `{pdop}`, `{time}`, `{threshold}` — the worst hour, above our threshold.
    gnss_high_pdop: str
    #: `{threshold}`, `{pdop}`, `{count}` — with the terrain applied.
    gnss_none: str
    #: `{threshold}`, `{pdop}`, `{count}` — open sky: the terrain did not answer.
    gnss_none_open_sky: str


@dataclass(frozen=True, kw_only=True, slots=True)
class LiveAlertMessages:
    """The words of «Rodando», the live view of a shoot. Issue **#341**.

    The EDGE of `aerset_domain.live_alerts`, in the shape `ViabilityMessages`
    took for `viability.py`: the engine answers with an alert KEY, a reason and the
    facts, and these are the words — short, because the web may READ THEM ALOUD.
    One field per `live_alerts.AlertReason`, named after the value without its
    `live.` prefix, dots to underscores (`traffic_approaching`, `data_stale`), and
    `test_live_alerts.py` crosses the two sets in both directions.

    ## Nothing here grants anything, and nothing closes a set (#223)

    The traffic sentence always carries «No todo el tráfico emite su posición»; the
    wind names the FORECAST and its provider; a NOTAM says «consulta su texto». No
    sentence says «no hay», «puedes» or «sin restricciones», and every composed
    sentence goes through `no_promises.FORBIDDEN_BY_LOCALE`.

    ## What is interpolated is DATA

    `{distance}`, `{feet}`, `{measured}`, `{limit}`, `{minutes}`, `{kp}` are numbers
    the composer formats with this language's marks; `{clock}` and `{hour}` are
    local clock times; `{notam}` is ENAIRE's identifier; `{floor}` is item F
    verbatim; `{scale}` is NOAA's own G rung; `{aircraft}` is the inventory's name.
    """

    #: The marks of the numbers inside a sentence: `2,5 km` / `2.5 km`, and
    #: `1.500 pies` / `1,500 ft`.
    decimal_mark: str
    thousands_mark: str
    #: The eight winds, as the word after «al» / «to the».
    direction_n: str
    direction_ne: str
    direction_e: str
    direction_se: str
    direction_s: str
    direction_sw: str
    direction_w: str
    direction_nw: str
    #: `{feet}` — pressure altitude (adsb.lol), GNSS altitude (OGN), or none.
    altitude_pressure: str
    altitude_geometric: str
    altitude_unknown: str
    #: `{distance}`, `{direction}`, `{altitude}`.
    traffic_approaching: str
    traffic_track_unknown: str
    #: The three wind factors, as words inside a sentence; `{height}` in metres.
    factor_wind: str
    factor_gusts: str
    factor_wind_aloft: str
    #: Whose limit: `{aircraft}` and `{limit}` / `{limit}` / `{limit}`.
    limit_named: str
    limit_own: str
    limit_generic: str
    #: `{factor}`, `{measured}`, `{limit}` (one of the three above).
    wind_now: str
    #: `{hour}`, `{factor}`, `{measured}`, `{limit}`.
    wind_next_hour: str
    #: What a NOTAM without an identifier is called.
    notam_unnamed: str
    #: ` desde {floor}` — item F verbatim, appended when published.
    notam_floor: str
    #: Appended when item D could not be read and «active» is the safe reading.
    notam_schedule_unknown: str
    #: `{notam}`, `{floor}`.
    notam_active: str
    #: `{notam}`, `{minutes}`, `{clock}`, `{floor}`.
    notam_soon: str
    #: `{minutes}`, `{clock}`.
    light_sunset: str
    light_civil_dusk: str
    #: `{scale}`, `{kp}`.
    kp_storm: str
    #: The four sources a data alert can name.
    source_traffic: str
    source_weather: str
    source_notam: str
    source_kp: str
    #: `{n}` — an age in seconds, minutes, hours.
    age_seconds: str
    age_minutes: str
    age_hours: str
    #: `{source}`, `{age}`.
    data_stale: str
    #: `{source}`.
    data_unavailable: str
    #: Decided by the CLIENT when it cannot reach us; served ahead of time.
    data_connection_lost: str
    #: What «Rodando» is and is not, served above the live view.
    disclaimer: str
    #: Beside every frequency list: OurAirports is not the AIP.
    frequencies_verify: str
    #: `{start}`, `{end}`, `{alerts}`, `{marks}` — the notes of the logbook proposal.
    logbook_notes: str
    #: Why the proposal is a proposal.
    logbook_proposal: str


@dataclass(frozen=True, kw_only=True, slots=True)
class JobBoardMessages:
    """What the job board's projection SAYS about an archived paper. Issue **#226**.

    ## Why this block exists at all

    `aerset_domain.job_board.credential_sentence` composed one sentence, in
    Spanish, welded into the module — «tiene archivado un documento en la ranura
    Competencia A2 que declara caducar el 30/04/2027, fecha confirmada por su
    titular» — and that sentence is read by the OFFERER, who is a different
    person from the candidate it describes and may perfectly well have chosen
    English in `/studio/cuenta`. It is the last thing #231 left open in writing.

    Same shape the NOTAM refactor drew: **the domain answers with FACTS and a
    key, and the words are the interface's**. Nothing in here affirms anything
    about the regulation — it says that a file is on record in a slot and what
    date that file declares, which is a description of an ARCHIVE and never a
    verdict about a third party's flight (#223, and `test_no_promises.py` catches
    the enumerated shapes of it in both languages).

    ## The slot names are a TABLE and the Spanish side is not a second copy

    `slots` is keyed by the wire's `CATEGORY:KIND` string, which is what the
    column, the JSON body and the frozen projection all carry. The Spanish side
    is required to be `dossier.SLOT_LABEL` **byte for byte** —
    `test_job_board_messages.py` crosses them — so this table cannot become a
    second Spanish vocabulary that drifts; what is new is the English side.

    **It deliberately does NOT match `apps/web/src/lib/forms.ts::documentKinds`**,
    and that divergence is older than this block: the dossier's names are the
    long formal ones («Seguro de responsabilidad civil») and the studio's own
    screen prints the short ones («Seguro»). The screens already print their own
    (`lib/job-board.ts::slotLabel`) and ignore the wire's, which is the decision
    F2 wrote down; what travels inside a SERVER-composed sentence is the wire's,
    in both languages, so the two lists stay exactly as far apart in English as
    they already are in Spanish rather than crossing over in one language only.

    ## What is interpolated is DATA and is not translated

    `{date}` is `dd/mm/aaaa` in both languages: the convention of Spain, the
    United Kingdom and Ireland, and the same call the mails already made. The
    ambiguity is with the United States, whose regime this product does not
    serve.
    """

    #: The wire's `CATEGORY:KIND` → the name of that slot in this language.
    #: Required to cover `job_board.REQUESTABLE_SLOTS` exactly, in every locale.
    slots: dict[str, str]
    #: No file on record in that slot. `{slot}`. Never «no cumple».
    credential_absent: str
    #: A file is on record and declares no expiry. `{slot}` and `{provenance}`.
    credential_no_expiry: str
    #: A file is on record with a date. `{slot}`, `{date}` and `{provenance}`.
    credential_with_expiry: str
    #: Where that date comes from — its owner said so. A fragment of the two
    #: sentences above, never a sentence of its own.
    provenance_confirmed: str
    #: Read automatically off the document.
    provenance_read: str
    #: Typed, unconfirmed.
    provenance_typed: str


@dataclass(frozen=True, kw_only=True, slots=True)
class OccurrenceMessages:
    """The bell notice the DESIGNATED HANDLER gets when a report is written (#239).

    ## Two fields, and everything that is NOT here is the point

    A report has a title, an author, a narrative and possibly a linked flight, and
    **not one of them may travel in this notice**. Article 16(2) of Regulation (EU)
    376/2014 keeps personal data away from everyone but the person of article 6(1),
    and a bell line is read on a shared screen, in a list, beside notices anybody
    can be looking at. So the notice says a report exists and where it is, and the
    handler reads the rest behind the session that identifies them.

    That is also why there is no `{author}` and no `{title}` hole: a template
    without a hole cannot be filled in with a name by accident, which is a stronger
    guarantee than a rule saying not to.

    ## And it says nothing about what has to be done with it

    Not «tienes que notificarlo», not «revísalo antes de X»: the duty is switched
    on by the RESULT of the occurrence (article 3(2), and the dossier's §1.2), so
    what this product knows is that a report was written. `test_no_promises.py`
    carries the shapes that may never appear here.

    ## The language is the HANDLER's

    Same departure `FlightImportMessages` argues above and for the same reason
    doubled: there is a PERSON to write to —`app_occurrence_handler()` names
    them— and it is the one notice in this product whose recipient is chosen by a
    legal role rather than by a studio.
    """

    #: No holes. See the class docstring: this is deliberate.
    notice_title: str
    #: No holes either.
    notice_body: str
    #: The bell whoever WROTE the report hears when the handler closes it
    #: (0116's `app_notify_member`), in the reporter's language. It carries no
    #: conclusion: that is in the report, behind the projection, not in a bell line.
    closed_title: str
    closed_body: str


@dataclass(frozen=True, kw_only=True, slots=True)
class FlightImportMessages:
    """The bell notice a finished DJI import leaves. Issues **#242**, **#243**.

    ## Why this is not in `MailMessages` and sends nothing

    Nothing here is mailed. A reading of a flight record finishes in seconds and
    the person who started it is looking at the screen, so what is owed is a line
    on the bell for the case where they closed the tab — and an email for every
    import would be an email for something they already saw happen. Same call the
    document expiry made in the other direction and for the same reason written
    the other way round: mail is reserved for what needs doing now.

    ## It is written in the LANGUAGE OF THE PERSON, which departs from the two
    ## notices that came before it

    `notifications` rows are stored at the default locale by `document_expiry`
    and by `job_alert_sweep`, with the reason written at both: what goes in the
    row is what the studio's panel paints, and the panel is Spanish. **That
    argument does not reach here**, and the difference is a column:
    `flight_import_jobs.user_id` says WHO uploaded the record, so there is a
    person to write to rather than a studio. A pilot who chose English in
    `/studio/cuenta` and imported their own flight is told about their own import
    in Spanish otherwise, which is the thing #226 exists to stop.

    ## `failed` has a title here and NO body, and the absence is the design

    The body of a failure is the refusal itself — `refusal(error_code, locale)` —
    which is the same sentence the import screen shows, already keyed, already in
    both languages, and already saying which of the four things went wrong and
    whether trying again is worth anything. A second wording here would be a
    paraphrase of it that drifts: two sentences for one fact, and the one on the
    bell would be the one nobody updates.

    Nothing in here affirms anything about the regulation: it says a file was read
    or was not (#223, and `test_no_promises.py` reads this module).
    """

    #: The record was read and there is a proposal waiting. `{filename}`.
    read_title: str
    read_body: str
    #: The reading failed. The BODY is the refusal's own sentence — see the
    #: docstring — so there is only a title.
    failed_title: str
    #: The same record had already been read. `{filename}`.
    duplicate_title: str
    #: It became a flight already, so there is a logbook entry to open.
    duplicate_body_flight: str
    #: It has not been confirmed yet, so what there is to open is the proposal.
    duplicate_body_proposal: str


@dataclass(frozen=True, kw_only=True, slots=True)
class FlightExportMessages:
    """The bell notice a finished history export leaves. Issue **#248**.

    `FlightImportMessages`'s twin at the other end of the black box, and it copies
    its two decisions rather than re-deciding them:

    - **nothing here is mailed.** The archive is asked for and then waited for, and
      a person who left the tab gets a line on the bell. Mail is for what needs
      doing now.
    - **it is written in the LANGUAGE OF THE PERSON**, because
      `history_export_jobs.user_id` says who asked for it — the same column that
      made the import's notice depart from `document_expiry`'s default locale. A
      job whose author has been deleted (`SET NULL`, so the trace outlives the
      account) falls back to the default, which is what `resolve` does with a
      `NULL` and is not an error.

    **`ready_body` names two figures and both are needed**: how many flights are
    in the book and how many of them have a track. «Twelve files for a hundred
    flights» reads as a broken export until the sentence says that eighty-eight of
    them were typed by hand and carry no telemetry — which is the same «an
    explained gap is not a gap» rule `flightlog.py` writes down.

    **`failed` has a title and no body**, exactly like the import's, and the
    absence is the design: the body would be the refusal's own sentence, already
    keyed and already in both languages, and a second wording here would be a
    paraphrase of it that drifts.

    Nothing in here affirms anything about the regulation: it says a file was
    packed or was not (#223, and `test_no_promises.py` reads this module).
    """

    #: The archive is in the bucket and there is something to download.
    #: `{flights}` and `{tracks}`.
    ready_title: str
    ready_body: str
    #: It did not finish. The BODY is the refusal's own sentence — see the
    #: docstring — so there is only a title.
    failed_title: str


@dataclass(frozen=True, kw_only=True, slots=True)
class FlightPapersMessages:
    """What the papers of ONE flight say about themselves. Issue **#244**, phase 3.

    ## Why the sentences are here and not welded into the block that composes them

    `GET /v1/flights/{id}/papers` answers a person who is looking at a flight
    right now, so its sentences are owed in that person's language for the same
    reason the quota refusals are (`QuotaMessages`): a locale the account screen
    offers and this registry does not carry is an English studio reading in
    Spanish what its own papers said on the day it flew. Complete over `LOCALES`,
    therefore, and not shaped like `CONSENT`.

    **And the flight SHEET reads the very same table.** The PDF is written in
    Spanish end to end —see `flight_sheet.SHEET_LOCALE`, which is the one place
    that says so— and it prints these sentences at that locale rather than
    paraphrasing them: two wordings of «no consta documento a nombre de X» is one
    wording that stops being updated, and the one on paper would be the one
    nobody reviews.

    ## Two mappings of KEYS, and the precedent is `RefusalMessages`

    Everywhere else in this package a locale that forgets a field is a
    `TypeError` at import. That guarantee is given up here for the same reason it
    was given up for the 422s: what a block has to say is discovered by reading
    the block, the keys grow with it, and a dataclass field per sentence would
    look like the guarantee without being it once a nineteenth case appears. What
    replaces it is `test_flight_papers_messages.py`, which crosses the two
    mappings **key by key across every locale** — so a sentence added in Spanish
    and forgotten in English is red in CI, which no `TypeError` would have caught
    because the Spanish would have been there.

    The keys are dotted and prefixed by the surface they serve (`flight_papers.`,
    `flight_sheet.`) because they are read out of two renderers and a bare
    `pilot.no_match` in a traceback says nothing about which of them asked.

    ## Nothing in here says a flight was legal, and that is the whole register

    Every sentence is about what IS ON RECORD in Aerset and what the papers on
    record say about themselves, valued against the date of the flight — never
    about whether the operation was permitted, whether the pilot was entitled or
    whether the paperwork was complete. #223's rule, and the shapes of breaking
    it are swept in both languages by `test_no_promises.py`, which reads this
    module's string literals.

    A missing expiry date is `document.unverified` and NEVER the expired
    sentence: «no consta la fecha» and «caducó» are different facts, and the
    second one accuses a paper that may be perfectly valid.
    """

    #: `flight_papers.*` → the sentence, as a `str.format` template. Read by the
    #: route in the reader's language and by the sheet at its own.
    papers: dict[str, str]
    #: `flight_sheet.*` → the sentence. The captions, footnotes and severity
    #: words the sheet's new blocks need; the section labels are literals in
    #: `flight_sheet.py` like the rest of that document's chrome.
    sheet: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class FlightContextMessages:
    """WHAT A SECTION OF THE FLIGHT CONTEXT DOES NOT TELL YOU. Issue **#244**.

    ## This block is the feature, not a footnote on it

    `/v1/flights/{id}/context` crosses one flight with ENAIRE, with MITECO, with
    Open-Meteo's archive and with the GFZ Kp archive. Some of those answers cannot
    be obtained, and one of them cannot be obtained **by construction**: ENAIRE's
    NOTAM service publishes only what is still in force, measured on 2026-09-08 as
    823 NOTAMs and not one of them lapsed. So «we could not establish this» is a
    normal answer of this endpoint rather than an error path, and these are the
    sentences that say so. A context that filled a hole with something plausible
    would be worse than a short one, because the reader could not tell them apart.

    ## Why the sentence lives HERE and the key lives in the row

    `flight_context.payload` is STORED. A Spanish sentence frozen into that column
    would be the wrong language for whoever opens the flight sheet next year — on
    the one screen of the product where being able to disagree with us is the whole
    cost, which is the argument `NotamMessages` already makes one block up. So the
    engine and the column carry `ContextReason`, a key, and the words are composed
    at the edge in the language of whoever asked.

    `aerset_domain.flight_context` is where those keys are declared, and it may
    not import this package: `test_i18n_frontier.py` would refuse it, and rightly —
    a section that reported a different absence depending on the reader's language
    would be a statement about a country nobody chose.

    ## Three of these annotate a section that IS available

    `zones.published_today`, `height.aircraft_limit_not_recorded` and
    `window.hours_not_recorded` are CAVEATS: the section was consulted, it answered,
    and this is the part of the question it did not answer. They are in the same
    mapping as the failures because they are the same act — naming the boundary of
    what we know — and `flight_context.CAVEATS` is what keeps the two roles from
    being confused, crossed in both directions by `test_flight_context.py`.

    ## Nothing here affirms anything about anybody's flight

    Every sentence is about OUR SOURCES and their dates: what a service publishes,
    what our reader keeps, what a query could not reach. Not one of them says a
    flight was permitted, was legal or was in order — #223, whose enumerated shapes
    `test_no_promises.py` sweeps in both languages over this very file, **and whose
    Spanish and English lists gained the PAST tense with this block**: every pattern
    they carried was present or future, and this is the first surface of the product
    that talks about a flight that has already happened.
    """

    #: `flight_context.*` → the sentence. Keyed by the VALUE of
    #: `aerset_domain.flight_context.ContextReason`, which is what the stored
    #: payload carries, so the lookup needs no translation table in between.
    #:
    #: No placeholders in any of them today, and that is a decision rather than a
    #: coincidence: the numbers of this panel are drawn by the browser through
    #: `@numbers`, because a figure formatted on the server bypasses the one place
    #: that knows a Spanish decimal carries a comma (#178). A sentence here that
    #: interpolated metres would be that rule broken in the quietest possible way.
    reasons: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class FlightStatsMessages:
    """WHERE EACH FIGURE OF THE FLEET PANEL COMES FROM. Issue **#245**, phase 4.

    ## Why an overview needs a catalogue at all

    `GET /v1/flights/stats` adds up a studio's whole logbook, and the rows it adds
    up are not one kind of row: some were typed by a person on landing and some
    were read out of a record the aircraft wrote. So a figure of this panel can be
    complete, or partial, or simply absent — and the three look identical once they
    are a number on a tile.

    These are the sentences that say which. Every one of them is about OUR
    STORAGE and OUR SOURCES: what a migration keeps, what only an import brings,
    what is grouped by a serial because there is no row to point at. Not one of
    them says anything about anybody's flight, which is the rule #223 fixed and
    `test_no_promises.py` sweeps over this very file.

    ## The key travels beside the sentence, and NOT instead of it

    `flight_context` stores a key because its payload is a stored column that
    outlives the reader's language. **This panel is computed per request**, so the
    route already knows the locale and composes the words — the same shape
    `routes/flight_papers.py` uses. The key travels anyway, next to the sentence,
    because a screen needs something stable to decide WHERE to put a footnote and
    a sentence is not that thing.

    ## No placeholders, deliberately

    Not one of these interpolates a figure. The numbers of this panel are drawn by
    the browser through `@numbers`, and a count formatted on the server is the one
    place that forgets a Spanish decimal carries a comma (#178). What a sentence
    needs to say «twelve of a hundred and twenty-eight» it says by pointing at the
    `coverage` block, which travels as numbers.
    """

    #: `flight_stats.*` → the sentence. Keyed by the value of
    #: `aerset_api.routes.flight_stats.StatNote`, which is what the payload
    #: carries beside each composed sentence.
    notes: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class BatteryHealthMessages:
    """WHAT A BATTERY WARNING SAYS. Issue **#245**, phase 4, migration 0108.

    ## Why this block exists at all, when there is already a refusal catalogue

    Because none of these is a refusal. `RefusalMessages` may only hold keys that
    something RAISES —`test_refusal_catalogue.py::
    test_the_catalogue_carries_nothing_nobody_raises` enforces it from the other
    side— and what is here is the wording of a NOTIFICATION: a row
    `battery_health_sweep` writes into `notifications` so the warning is waiting on
    the panel instead of depending on somebody opening Equipo.

    ## The stored sentence is Spanish and that is not an oversight

    Same shape as `document_expiry`: the row carries what the studio's panel
    paints, and the panel is Spanish. The English is here for the day this warning
    also goes out as mail, which is the moment `ExpiryMessages` had to exist for —
    and having both now costs one dictionary and stops the second half being
    written against a Spanish string that is already in the database.

    ## The FIGURES interpolate, and both thresholds travel with them

    Unlike `FlightStatsMessages`, these sentences carry numbers: a warning that
    says «la desviación entre celdas ha subido» without saying to what, from what,
    and against which threshold is a warning nobody can act on — and the
    thresholds are the measured part of this feature
    (`djilog.CELL_DEVIATION_ALERT_V`, `djilog.HEALTH_ALERT_PCT`, both derived from
    thirty-five real records). They are formatted by the JOB and not by the
    browser, because a notification row is text by the time anybody reads it.
    """

    #: `battery.*` → the sentence. Keyed by the strings
    #: `aerset_worker.jobs.battery_health_sweep` names, which are also what the
    #: `dedupe_key` of the row is built from.
    notices: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class FleetAlertMessages:
    """WHAT A FLEET WARNING SAYS. Issue **#249**, phase 7.

    `BatteryHealthMessages`'s sibling and deliberately a block of its own rather
    than three more `battery.*` keys. What that one is about is ONE pack's
    condition, measured on the flights that pack flew; what is here is about the
    FLEET — two aircraft of the same model disagreeing about their firmware, a
    pack that has done many cycles, an aircraft whose logbook has stopped being
    fed by its own records. Folding them together would put «una batería se está
    desequilibrando» and «dos aeronaves iguales llevan firmware distinto» under one
    `kind`, which is a screen that cannot style them apart and a `dedupe_key`
    family that cannot be reasoned about.

    ## Every sentence names WHAT WAS OBSERVED and never what it means legally

    Issue #223 is the rule and here it bites in a particular way, because two of
    the three conditions are exactly the shape somebody would write a verdict
    about. A firmware split is **an observation about our own rows** — «estos dos
    registros traen versiones distintas» — and never «esta aeronave no es
    aeronavegable»; an import gap is «estas horas salen de lo que se tecleó» and
    never «las horas no valen». `test_no_promises.py` sweeps this file like every
    other, and the past-tense family of #244 is what it would catch first.

    ## The FIGURES interpolate, and the threshold travels with them

    Same decision as `BatteryHealthMessages` and for the same reason: a warning
    that says a pack has done many cycles without saying how many, against what,
    and where that number comes from is a warning nobody can act on. The cycle
    threshold is the one figure of this feature that is NOT measured on our own
    fleet (see `aerset_worker.jobs.fleet_alerts.BATTERY_CYCLES_ALERT` for what it
    is and what it is not), so the sentence says so instead of presenting it as
    ours.
    """

    #: `fleet_alert.*` → the sentence. Keyed by the strings
    #: `aerset_worker.jobs.fleet_alerts` names, which are also what the
    #: `dedupe_key` of the row is built from.
    notices: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class TrainingMessages:
    """WHAT IS SAID ABOUT A PILOT'S RECENT FLYING. Issue **#249**, phase 7.

    ## This is the block where #223 is not a formality

    Everything else in this catalogue describes a document, a pack or a zone.
    This one describes a PERSON, and the sentence a currency sweep wants to write
    — «no está habilitado», «ha perdido la vigencia», «no puede volar» — is
    simultaneously the most useful-sounding and the most false: what is being
    counted is minutes written down in OUR logbook, which is neither a licence
    register nor an operator's training record nor a flight the pilot may have
    made somewhere else. The destination form is fixed and it is in every
    sentence here: **«según los vuelos anotados»**.

    So the block says how many minutes are on record in the window, what the
    studio's own floor is, and where to look. It never says what that means for
    whether somebody flies, because that is the operator's decision and this
    product does not take it.

    ## Two readers, and they are told the same fact in different words

    The OWNER gets a studio notice (`notifications`, the bell of the studio); the
    pilot, **when their crew record points at an account**, gets one of their own
    (`user_notifications`, migration 0099). Two sentences and not one shared
    string, because «uno de tus pilotos» and «tus vuelos anotados» are different
    sentences about the same rows, and a shared one would have to be written in
    the third person to somebody about themselves.
    """

    #: `training.*` → the sentence. Keyed by the strings
    #: `aerset_worker.jobs.training_currency` names.
    notices: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class JobMatchMessages:
    """WHY an advert reached somebody, and why one did not. Issue **#231**, F3.

    The bell's own sentence lives in `JobAlertMessages`; these are the reasons
    UNDER it — «te avisamos porque es en Cantabria, una de tus zonas» — and the
    same list read backwards on the screen where the criteria are typed, where it
    answers «con estos criterios no te llegaría, y por esto».

    ## Every sentence restates two things and invents nothing

    A CRITERION the person themselves wrote, and a FACT the advert published.
    Nothing here may carry a word about whether that flight is legal, whether
    they may fly it, or what the norm asks of anybody: the bell is the surface
    where a verdict about a third party's flight would be believed most easily,
    and rule #223 is at its most expensive exactly there. `test_no_promises.py`
    reads this module.

    ## Keyed by `job_match.*`, and composed by nobody but `job_match.py`

    The keys are `MatchCriterion` values with a prefix, written once in
    `job_match.reason_keys`, so the offer page and the preferences screen cannot
    drift into two spellings of one reason. The registry shape is a `dict` for
    the reason `TrainingMessages` gives — the accessor answers WITH the key and
    never raises, because one of its callers is a nightly job — and it is
    therefore crossed by `test_message_catalogue.py` rather than by the
    interpreter.
    """

    #: `job_match.*` → the sentence. Keyed by `job_match.reason_keys`.
    notices: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class RecordedTrackMessages:
    """WHAT A TRACK RECORDED ON THE PHONE IS CALLED WHEN NOBODY NAMES IT.

    Wave **69**, the phone recorder. `POST /v1/spots/{id}/tracks/recorded` takes
    the walk somebody just recorded and composes the same GPX the upload route
    receives; `name` is optional there, because the point of recording from the
    phone is that it takes one tap and no typing.

    ## Why this is not in `RefusalMessages`, and not a literal either

    It is not a refusal: nothing is being turned down, and the codes in that
    registry are crossed against the `raise` sites of the source tree by
    `test_error_codes.py` — an entry with no raise behind it would be a lie to
    that sweep.

    And it is not a Spanish literal in the route, which is what the UPLOAD route
    still does (`parsed.name or "Aproximación"`, `routes/spots.py`): that string
    is STORED in `spot_tracks.name` and read back on the spot's sheet, which is
    served in English since phase 3 of the studio. A default nobody chose,
    written in one language, is exactly the class (a) of appendix F5.

    ## The date inside it is ISO and does not move with the reader

    `{date}` arrives as `2026-09-10` in both languages, which is what
    `flight_export.filename` and `ExportFlight.title` already write for the same
    reason: this is a NAME that gets stored, sorted in a list and compared with
    the file somebody has on their phone, not a date on a screen. A name whose
    shape depended on who created it would make two tracks of one spot look like
    two different things.
    """

    #: `recorded_track.*` → the label. One field, a dict, so
    #: `test_message_catalogue.py`'s registry walk crosses the languages: the
    #: interpreter cannot, and the symptom of a hole would be a stored track
    #: called `recorded_track.default_name`.
    labels: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class SpotSuggestionMessages:
    """«UN SITIO DONDE YA VUELAS». Issue **#249**, phase 7, the community box.

    `TrainingMessages`'s neighbour in one respect —it is written into a PERSON's
    bell (`user_notifications`, migration 0099) and therefore in that person's own
    language— and its opposite in another: that block describes somebody's flying,
    this one describes a PLACE, and the place is the one thing this product must
    be most careful about.

    ## Every sentence is a COUNT OF OUR OWN ROWS, and never a word about the sky

    What produced this notice is `flights.home_lat/home_lon`: the studio's own
    take-off points, grouped by distance. Nothing here has asked ENAIRE, MITECO or
    the terrain about anything, so no sentence may carry an adjective about the
    place — «buen sitio», «sin restricciones», «se puede volar» are all verdicts
    this feature has not computed and, worse, would be believed precisely because
    the person really has flown there. The airspace is classified when — and only
    when — somebody actually creates the spot and `community/classification.py`
    runs. Every sentence here therefore says the count, the dates and where to go,
    and says out loud that the classification happens on saving.

    ## And it never says the spot will be published

    A spot uploaded from here goes through the ordinary form, which is where the
    person types the name and presses the button; the notice offers a form with the
    coordinates filled in and nothing more. Saying «lo publicamos por ti» would
    make a community contribution out of somebody's flight log without them
    deciding — which is the opt-in this box is about.
    """

    #: `spot_suggestion.*` → the sentence. Keyed by the strings
    #: `aerset_worker.jobs.spot_suggestions` names.
    notices: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class AgentFlightMessages:
    """WHAT THE ASSISTANT IS TOLD ABOUT THE FLIGHT IT IS LOOKING AT. Issue **#249**.

    ## These sentences are read by a MODEL and then, in its words, by a person

    That is what makes them different from every other block here, and it is why
    they are in the catalogue at all rather than being Spanish literals inside
    `agent/flight.py`. A note the tool returns is DATA the model reads — the same
    status as `search_regulation`'s `corpus_status`, which exists for exactly this
    reason: «no match» and «there is no corpus» are the same empty list, and left
    ambiguous the model fills the gap from memory.

    So every note here says **what is on record and what is not**, in the form the
    assistant is expected to repeat. A section of the flight's context that came
    back `available: false` already carries its own reason
    (`FlightContextMessages`); these are the notes about the RECORD itself — no
    telemetry, no start time to hang a clock on, more events than fit, several
    flights matching one description.

    ## The voice, and why a note is not a hedge

    #223 in the retrospective tense (#244): the assistant describes a flight, it
    does not judge one. None of these sentences contains a verdict, and none of
    them is an apology either — «este vuelo no tiene telemetría» is a fact about
    the row, and a model handed «lo siento, no puedo…» learns to apologise instead
    of to answer.
    """

    #: `agent.flight.*` → the sentence. Keyed by the strings
    #: `aerset_api.agent.flight` names and returns inside the tool result.
    notes: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class FlightConditionMessages:
    """WHY these conditions are worth a second look. Issue **#236**, the last bite.

    ## Why this block exists and the verdict beside it does not

    `aerset_domain.flight_conditions` takes the numbers and returns the
    concerns, and until this block existed it returned them IN SPANISH: finished
    sentences composed in the engine, with the figures already interpolated. That
    is the shape `notam.py` had before `NotamMessages`, and it fails the same way
    — the day somebody translates the module by editing the strings in place, the
    Spanish is gone and nothing anywhere says what it used to be.

    So the engine answers with FACTS and a KEY (`ConcernNote`) and the words are
    the interface's, composed by `flight_condition_notes.py` for whoever is
    looking. **Nothing here affirms anything about the regulation**: the
    thresholds this block words are generic and OPERATIONAL — a typical consumer
    multirotor, or whatever the manufacturer publishes for the aircraft that is
    actually flying — and the one figure with a regulatory anchor is the 5 km of
    STS-02, which is quoted as what that scenario requires and never as
    permission. #223's shapes are swept over this file in both languages.

    ## Twenty-one sentences, and why three where a reader sees one

    «que aguanta tu Mavic 3 Pro», «que aguanta tu aeronave» and «que aguanta un
    multirrotor típico» are the same fact said three ways, and they are three
    entries rather than one sentence with a hole. A hole that holds «un
    multirrotor típico» is a hole holding the grammar of ONE language, which is
    the finding #236 wrote down for the six plurals: each case is its own key, and
    the branch is taken where the facts are, not where the words are.

    ## What is interpolated is DATA, and how it is shaped is the composer's

    `{value}` and `{limit}` are the measured figure and the ceiling, formatted by
    the composer exactly as the engine used to format them — `:.0f` for m/s and
    °C, `:.1f` for the kilometres of visibility, no thousands separator anywhere,
    because none of these numbers reaches four digits and a separator moved into
    one would be a figure changing shape between two people reading one shoot.
    `{share}` is `:.0%`. `{craft}` is the aircraft's own name as the operator
    typed it into the fleet, which is a proper noun and is never translated.
    """

    #: `flight_conditions.*` → the sentence. Keyed by the VALUE of
    #: `aerset_domain.flight_conditions.ConcernNote`, so the lookup needs no
    #: translation table in between and a log line naming the key names a surface.
    notes: dict[str, str]


@dataclass(frozen=True, kw_only=True, slots=True)
class MailMessages:
    """Everything one language has to say before a mail can go out in it.

    Adding a language is: a new module beside `es.py` and `en.py`, one entry in
    `CATALOGUE`, and the locale added to `language.MAIL_LOCALES` — in that order,
    because the last one is what makes `mail_locale` start answering it. Until
    the module is complete the interpreter refuses to import it, which is the
    point.

    **`kicker` is the section's NAME and never the numeral.** `// 02 · Caducidades`
    is composed in the builder: the numeral belongs to the system
    (`DESIGN.md`), the same line the chrome phase of #226 drew for `// NN` on
    screen, and a translator handed `// 02 · …` will eventually edit the number.
    """

    shell: ShellMessages
    money: MoneyMessages
    beta_invite: BetaInviteMessages
    expiry: ExpiryMessages
    trial_end: TrialEndMessages
    payment_failed: PaymentFailedMessages
    support_reply: SupportReplyMessages
    waitlist_confirm: WaitlistConfirmMessages
    team_invite: TeamInviteMessages
    contact_summary: ContactSummaryMessages
    contact_reply: ContactReplyMessages
    job_alert: JobAlertMessages
    notice_mail: NoticeMailMessages


@dataclass(frozen=True, kw_only=True, slots=True)
class PreflightVideoMessages:
    """The words around the READING of the pre-flight video of «Rodando» (#370).

    The reading itself is the model's (in the account's language, withheld where
    it states a verdict — `aerset_domain.preflight_video`); these are OURS: the
    names of the categories and the confidences, what each state is called, the
    disclaimer that always travels with a reading, and what the flight manual
    prints. Served inside the answer so no client keeps a copy.

    ## Nothing here grants anything, and nothing closes a set (#223)

    The disclaimer says what a 30-second clip from one point cannot see, and that
    the pilot decides; «nothing seen» is said as «la lectura no ha señalado nada
    concreto», never as «no hay nada».
    """

    category_obstacle_tree: str
    category_power_line: str
    category_takeoff_surface: str
    category_terrain: str
    category_sun_glare: str
    category_people: str
    category_vehicles: str
    category_aircraft_condition: str
    category_weather_visible: str
    category_other: str
    confidence_low: str
    confidence_medium: str
    confidence_high: str
    status_queued: str
    status_running: str
    status_done: str
    status_failed: str
    #: Always beside a reading.
    disclaimer: str
    nothing_flagged: str
    #: `{count}`: sentences the model wrote and the product withheld.
    withheld_one: str
    withheld_many: str
    proposals_title: str
    proposals_hint: str
    #: `{date}`: the day the clip is deleted / was deleted.
    video_expires: str
    video_deleted: str
    #: The flight manual's section.
    manual_section: str
    manual_intro: str
    #: `{time}` local, `{seconds}` the clip's length.
    manual_recorded: str
    manual_no_reading: str
    #: Why a reading failed, one per `preflight_video.ERROR_CODES` (the key without
    #: its family): a STATE of the row the worker wrote, not a refusal anybody raised.
    failure_reading_failed: str
    failure_unreadable_answer: str
    failure_video_gone: str
    failure_not_configured: str
    failure_quota_exhausted: str
    manual_keyframe_at: str


# ---------------------------------------------------------------------------
# 15 · Fixed lines of ours that are stored, constant or composed far from the reader
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True, slots=True)
class FixedLines:
    """Sentences of OURS that reach a studio screen from a place that knows no language.

    The i18n audit of 2026-10-31 (issue #521) found two kinds of line that stay Spanish
    in an English studio although they are not regulation:

      - **the provenance of a figure** — «Previsión: Open-Meteo», «Zonas y NOTAM: ENAIRE.
        La última palabra la tiene su visor oficial.»: our words around a publisher's name;
      - **the two fixed sentences of the spot classifier** — «Fuera de España: …».

    Both are module CONSTANTS (a Pydantic field default, a `ctx.Source(...)`), and a
    constant cannot know who is reading; the classifier's are also FROZEN into
    `spots.classification` when the point was classified. So these are not looked up where
    they are written: the Spanish text stays the identifier, exactly as every producer and
    every Spanish document (the flight sheet, the PDFs, the stored snapshots) prints it,
    and `aerset_api/fixed_lines.py` replaces a whole string that IS one of these by its
    translation in the JSON a person's account receives.

    `lines` maps a stable KEY to the sentence in this language. The key names the line and
    the Spanish text is what a producer emits; `test_fixed_lines.py` crosses the two against
    the real constants, so a producer that re-words its constant and leaves this catalogue
    behind is red rather than quietly Spanish again.

    **The publisher's or dataset's NAME is never translated** (the owner's rule of
    2026-10-31): «Open-Meteo», «ENAIRE», «OurAirports», «Ministerio para la Transición
    Ecológica y Reto Demográfico (MITECO)». Our words around it are.
    """

    lines: dict[str, str]
