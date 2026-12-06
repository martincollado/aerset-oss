# SPDX-License-Identifier: AGPL-3.0-or-later
"""English — the second language the product writes a mail in.

Issue **#226**. This is the first copy in this repository that was WRITTEN and not
moved, so it is the first place where the house rules had to be applied instead of
preserved. What was followed, and what was checked:

  - **The twelve English forbidden shapes of `test_no_promises.py`.** The product
    advises; it never grants permission (#223). Nothing here says «you can fly»,
    «nothing is required», «you are all set» or «guaranteed», and the ban is
    grammatical rather than lexical, so the honest phrasing is available: «there
    is no password to create», «you have nothing to do», «what each aircraft
    demands». The sweep runs every language over every file, so this module is
    swept by the Spanish catalogue too.
  - **Names are not translated.** The plans (`Gratis`, `Piloto`, `Estudio`,
    `Productora`) keep their names, exactly as `/precios` does in English; so do
    the sign-in provider, the wordmark and the section numerals.
  - **«Google» is translated OBSOLETE, on purpose.** The Spanish mails say «se
    entra con Google» and the product has offered three providers since #228.
    Fixing it here would be a copy change inside a translation diff — the rule
    appendix E3 set for «cuenta de google» — so it is carried across as it stands
    and named in the wave's report. The day somebody fixes the Spanish, these
    lines are what make it visible that there were two.
  - **Dates stay `dd/mm/yyyy`.** They are formatted at the call site and are the
    convention of Spain, the UK and Ireland — every market a European expansion
    reaches in this language. The ambiguity is with the United States, whose
    regime this product does not serve. Written down rather than assumed.

## What English does NOT have, and how it says so

`plain_signature` and `plain_signature_ascii` hold the same string, because
English has no accents to strip. That is the honest way for a language to say a
distinction the Spanish copy carries does not exist in it — rather than inventing
a difference so the two fields look busy.
"""

from __future__ import annotations

from aerset_domain.messages.shapes import (
    AgentFlightMessages,
    BatteryHealthMessages,
    BetaInviteMessages,
    ConsentMessages,
    ContactReplyMessages,
    ContactSummaryMessages,
    EquipmentWarningMessages,
    ExpiryMessages,
    FixedLines,
    FleetAlertMessages,
    FlightConditionMessages,
    FlightContextMessages,
    FlightExportMessages,
    FlightImportMessages,
    FlightPapersMessages,
    FlightStatsMessages,
    JobAlertMessages,
    JobBoardMessages,
    JobMatchMessages,
    LiveAlertMessages,
    MailMessages,
    MoneyMessages,
    NotamMessages,
    NotFoundMessages,
    NoticeKindMessages,
    NoticeKinds,
    NoticeMailMessages,
    OccurrenceMessages,
    PaymentFailedMessages,
    PreflightVideoMessages,
    QuotaMessages,
    RecordedTrackMessages,
    RefusalMessages,
    ShellMessages,
    SpotSuggestionMessages,
    SupportReplyMessages,
    TeamInviteMessages,
    TrainingMessages,
    TrialEndMessages,
    ViabilityMessages,
    WaitlistConfirmMessages,
)

_SIGNATURE = "--\nAerset - Aerial shoot management\nThis is not legal advice.\n"

MESSAGES = MailMessages(
    shell=ShellMessages(
        footer_tagline="Aerial shoot management",
        footer_disclaimer="This is not legal advice",
        plain_signature=_SIGNATURE,
        # The same string: see this module's docstring.
        plain_signature_ascii=_SIGNATURE,
    ),
    money=MoneyMessages(
        period_month="per month",
        period_year="per year",
        period_week="per week",
        period_day="per day",
        every_n_months="every {count} months",
        every_n_years="every {count} years",
        every_n_weeks="every {count} weeks",
        every_n_days="every {count} days",
        # The wording `/precios` already uses in English: «prices exclude VAT».
        tax_exclusive=", plus VAT",
        tax_inclusive=", VAT included",
    ),
    beta_invite=BetaInviteMessages(
        subject="Your access to Aerset",
        preheader="Your address is on the list. You sign in with Google.",
        kicker="Invitation",
        title="You have access to Aerset",
        plain_body="""\
You have access to Aerset.

We are in closed testing with a small group of operators, and your address
({to}) is already in.

Sign in here: {login}

You sign in with Google, with this same address. There is no password to create.

Inside you have your projects and shoots, the aircraft catalogue with what each
one demands for flying over a town and out in the field, your flight log and the
expiry dates of your paperwork.

{closing}{signature}""",
        plain_closing_reply=(
            "If something does not fit, or you think of what is missing, reply to this\n"
            "mail: that is what we invited you for.\n\n"
        ),
        html_intro=(
            "We are in closed testing with a small group of operators, and your "
            "address (<strong>{to}</strong>) is already in."
        ),
        button="Go to the studio",
        html_google=(
            "You sign in with Google, with this same address. There is no password to create."
        ),
        html_inside=(
            "Inside you have your projects and shoots, the aircraft catalogue with what "
            "each one demands for flying over a town and out in the field, your flight "
            "log and the expiry dates of your paperwork."
        ),
        note_reply=(
            "If something does not fit, or you think of what is missing, reply to this "
            "mail: that is what we invited you for."
        ),
    ),
    expiry=ExpiryMessages(
        notice_clash=(
            "Expires on {expires} and does not cover the shoot on {clash}. "
            "Renew it first or that shoot goes out with no cover."
        ),
        notice_expired="Expired on {expires}.",
        notice_soon_one="Expires on {expires}, in {days} day.",
        notice_soon_many="Expires on {expires}, in {days} days.",
        term_overdue_one="Expired {days} day ago",
        term_overdue_many="Expired {days} days ago",
        term_today="Expires today",
        term_left_one="{days} day",
        term_left_many="{days} days",
        subject_one="Aerset · «{title}» {verb} on {date}",
        subject_verb_expired="expired",
        subject_verb_expires="expires",
        subject_many="Aerset · {count} of your documents expire soon",
        plain_opening_one="You have one document about to expire.",
        plain_opening_many="You have {count} documents about to expire.",
        plain_line="- {title}: {body}",
        renew_one="Renew it",
        renew_many="Renew them",
        plain_closing_link="{verb} and update the date here: {link}\n",
        plain_closing_no_link="{verb} and update the date in Documentos, inside the studio.\n",
        plain_panel_note=(
            "This warning is also waiting for you on the studio's panel: if the mail\n"
            "goes astray, the notification does not.\n\n"
        ),
        callout_uncovered_title="Shoots left without cover",
        callout_overdue_title="One of them is already past its date",
        callout_uncovered_many=(
            "{count} of these documents do not cover a shoot you already have booked."
        ),
        callout_uncovered_one=(
            "One of these documents does not cover a shoot you already have booked."
        ),
        callout_some_expired="One of these documents has already expired.",
        callout_single_clash_title="Does not cover a booked shoot",
        callout_single_clash_text=("Renew it first or the shoot on {date} goes out with no cover."),
        callout_single_expired_title="Past its date",
        callout_single_expired_text=(
            "This document has already expired. Renew it and update the date."
        ),
        html_paragraph_many="You have <strong>{count} documents</strong> about to expire.",
        html_paragraph_one="You have one document about to expire.",
        html_bullet="{title} — {body}",
        row_document="Document",
        row_expires_on="Expires on",
        row_term="Time left",
        # `Documentos` is the name of the screen, and the studio is served in
        # Spanish: sending an English reader to a button called «Documents» that
        # they will then look for and not find is worse than the loanword.
        button="Open Documentos",
        note=(
            "This warning is also waiting for you on the studio's panel: if the mail goes "
            "astray, the notification does not."
        ),
        kicker="Expiry dates",
        title_one="A document about to expire",
        title_many="Paperwork about to expire",
    ),
    trial_end=TrialEndMessages(
        title_no_card="Your {plan} trial ends with no payment method",
        title_ending="Your {plan} trial ends soon",
        body_no_card_dated="It ends on {when} and we have no card. ",
        body_no_card_undated="We have no card. ",
        body_no_card_tail=(
            "If you do not add one, the subscription will cancel itself and you will go "
            "back to the {free_plan} plan. Your data and your shoots stay where they are; "
            "what goes away are the paid features."
        ),
        after_back_to_free="Back to the {free_plan} plan",
        when_prefix_dated="On {when}, if nothing changes, ",
        when_prefix_undated="When it ends, ",
        body_unknown_amount=(
            "the subscription carries on. The exact figure —with your price and your "
            "discounts applied— is in the subscription portal."
        ),
        after_check_portal="Check it in the portal",
        body_free_with_discount=(
            "the subscription carries on and we will charge you nothing: your discount "
            "covers the whole amount."
        ),
        body_free="the subscription carries on and we will charge you nothing.",
        body_discount_ends_suffix=" When the discount runs out you will pay {list_price}.",
        body_will_charge="we will start charging {charge}.",
        body_discounted_expiring_suffix=(
            " That is your price with the discount applied; when it runs out it becomes "
            "{list_price}."
        ),
        body_discounted_suffix=" That is your price with the discount applied.",
        kicker_section="Subscription",
        callout_no_card_title="We have no card",
        row_plan="Plan",
        row_ends_on="Ends on",
        row_after="Afterwards",
        button="Manage the subscription",
        note="This warning is also waiting for you on the studio's panel.",
        plain_body=(
            "{title}.\n\n"
            "{body}\n\n"
            "Manage your subscription here: {url}\n\n"
            "This warning is also on the studio's panel.\n\n"
            "{signature}"
        ),
    ),
    payment_failed=PaymentFailedMessages(
        title="We could not charge your {plan} plan",
        body=(
            "The last receipt came back declined. We will try again over the next few "
            "days; in the meantime your studio carries on working the same and you lose "
            "nothing of what you have saved. Check the card in the subscription portal so "
            "it does not get cancelled."
        ),
        kicker_section="Subscription",
        callout_title="Receipt declined",
        row_plan="Plan",
        row_subscription="Your subscription",
        button="Update the payment method",
        note="This warning is also waiting for you on the studio's panel.",
        plain_body=(
            "{title}.\n\n"
            "{body}\n\n"
            "Update the card here: {url}\n\n"
            "This warning is also on the studio's panel.\n\n"
            "{signature}"
        ),
    ),
    support_reply=SupportReplyMessages(
        subject="Aerset · Reply about «{subject}»",
        preheader="We have answered what you told us.",
        kicker="Support",
        title="We have answered you",
        plain_body="""\
We have answered you about «{subject}».

{reply}

Follow the thread here: {thread}

{closing}{signature}""",
        plain_closing_reply=(
            "If that is not enough, reply to this mail or follow the thread from the\nstudio.\n\n"
        ),
        plain_closing_no_reply="If that is not enough, follow the thread from the studio.\n\n",
        html_intro="We have answered you about <strong>{subject}</strong>.",
        button="Follow the thread",
        note_reply="If that is not enough, reply to this mail and we carry on.",
        note_no_reply="If that is not enough, write to us from the thread in the studio.",
    ),
    waitlist_confirm=WaitlistConfirmMessages(
        subject="Confirm your address for the Aerset waiting list",
        preheader="Confirm it and we will tell you when there is room. If it was not you, say so here.",
        kicker="Waiting list",
        title="Is this address yours?",
        plain_body="""\
Somebody —we hope you— has asked us to tell them when we open places in the
Aerset beta, with this address: {to}

Confirm it here: {confirm}

Until you confirm it we keep nothing but this address, and if you do nothing it
deletes itself in a few days.

We will write to you ONCE, when there is room. No newsletter, no product news,
nothing else.

If it was not you, there is nothing for you to do — but if you would rather we
never wrote to this address again, say so here and that is that:
{unsubscribe}

{signature}""",
        html_intro=(
            "Somebody —we hope you— has asked us to tell them when we open places in the "
            "Aerset beta, with this address: <strong>{to}</strong>."
        ),
        button="Yes, tell me",
        html_nothing_kept=(
            "Until you confirm it we keep nothing but this address, and if you do nothing "
            "it deletes itself in a few days."
        ),
        html_once=(
            "We will write to you <strong>once</strong>, when there is room. No newsletter, "
            "no product news, nothing else."
        ),
        note=(
            "If it was not you, there is nothing for you to do — but if you would rather "
            'we never wrote to this address again, <a href="{unsubscribe}">say so here</a> '
            "and that is that."
        ),
    ),
    team_invite=TeamInviteMessages(
        role_owner="Studio owner",
        role_admin="Administration",
        role_member="Team",
        studio_fallback="A studio",
        subject="Aerset · {studio} invites you to its studio",
        preheader="{studio} invites you to its studio on Aerset.",
        kicker="Team invitation",
        title="{studio} invites you to its studio",
        plain_body="""\
{studio} has invited you to work in its Aerset studio.

Aerset is where that studio keeps its projects and shoots, the paperwork each
flight demands and the expiry dates of its documents. By coming in you work
inside THEIR studio: what is there is theirs, not yours.

Your role would be: {role}

Accept here: {accept}

You sign in with Google, with this same address ({to}). There is no
password to create.

{expiry}{inviter}{closing}{signature}""",
        plain_expiry_line="The link expires on {expires}.\n\n",
        plain_inviter_line="Invited by: {inviter}\n\n",
        plain_closing_reply=(
            "If you do not know what this is about, reply to this mail: it reaches\n"
            "whoever invited you.\n\n"
        ),
        plain_closing_no_reply=(
            "If you were not expecting this, do nothing: unless you accept, you are not\n"
            "inside anything.\n\n"
        ),
        html_intro=(
            "<strong>{studio}</strong> has invited you to work in its Aerset studio: "
            "their projects and shoots, the paperwork each flight demands and the expiry "
            "dates of their documents."
        ),
        row_studio="Studio",
        row_role="Your role",
        row_expires="The link expires",
        row_inviter="Invited by",
        button="Accept the invitation",
        html_google=(
            "You sign in with Google, with this same address "
            "(<strong>{to}</strong>). There is no password to create."
        ),
        note_reply=(
            "If you do not know what this is about, reply to this mail: it reaches whoever "
            "invited you."
        ),
        note_no_reply=(
            "If you were not expecting this, do nothing: unless you accept, you are not "
            "inside anything."
        ),
    ),
    contact_summary=ContactSummaryMessages(
        subject="Aerset · Validate the message you have just written to us",
        preheader="Validate that this address is yours and we read it. If it was not you, ignore it.",
        kicker="Contact",
        title="Was it you who wrote to us?",
        plain_body="""\
Somebody —we hope you— has written to us from the Aerset contact page with
this address: {to}

This is what they put:

{message}

For us to read it, validate that the address is yours here:
{validate}

Until you validate it nobody reads it, and if you do nothing it deletes itself
in a few days.

If it was not you, there is nothing for you to do: without that validation the
message goes nowhere and expires on its own.

{signature}""",
        html_intro=(
            "Somebody —we hope you— has written to us from the Aerset contact page "
            "with this address: <strong>{to}</strong>."
        ),
        html_wrote="This is what <strong>{name}</strong> put:",
        button="Yes, it is mine: read it",
        html_nothing_read=(
            "Until you validate it <strong>nobody reads it</strong>, and if you do nothing "
            "it deletes itself in a few days."
        ),
        note=(
            "If it was not you, there is nothing for you to do: without that validation "
            "the message goes nowhere and expires on its own."
        ),
    ),
    contact_reply=ContactReplyMessages(
        subject="Aerset · Reply to your message",
        preheader="We have answered what you wrote to us.",
        kicker="Contact",
        title="Here is our answer",
        greeting_fallback="Hello",
        plain_body="""\
Hello {greeting}:

{reply}

--- What you wrote to us ---

{message}

{closing}{signature}""",
        plain_closing_reply="If that is not enough, reply to this mail and we carry on.\n\n",
        plain_closing_no_reply=(
            "If that is not enough, write to us again from the contact page.\n\n"
        ),
        html_greeting="Hello <strong>{greeting}</strong>:",
        note_quoted=(
            "<strong>What you wrote to us</strong><br /><br />{message}<br /><br />{closing}"
        ),
        note_closing_reply="If that is not enough, reply to this mail and we carry on.",
        note_closing_no_reply="If that is not enough, write to us again from the contact page.",
    ),
    job_alert=JobAlertMessages(
        kicker="Job board",
        # An OFFER, never a verdict (#223): «a studio is looking for», never «you can».
        notice_title="New shoot in {region}",
        notice_body="A studio is looking for a pilot for a job on {date} in {region}.",
        subject_one="Aerset · New shoot in {region}",
        subject_many="Aerset · {count} new shoots match your alert",
        title_one="A shoot that matches your alert",
        title_many="Shoots that match your alert",
        html_paragraph_many=(
            "There are <strong>{count} new shoots</strong> that match what you asked "
            "for in your alert."
        ),
        html_paragraph_one="There is a new shoot that matches what you asked for in your alert.",
        html_bullet="{body}",
        row_region="Zone",
        row_date="Shoot date",
        plain_opening_one="There is a new shoot that matches your alert.",
        plain_opening_many="There are {count} new shoots that match your alert.",
        plain_line="- {body}",
        plain_closing_link="See them on the board: {link}\n",
        plain_closing_no_link="See them on the board, inside the studio.\n",
        plain_panel_note=(
            "This notice is also waiting for you in the studio's bell: if the email\n"
            "gets lost, the notification does not.\n\n"
        ),
        button="Open the board",
        note=(
            "You are getting this because you have an active job alert; adjust it or "
            "turn it off any time in your account."
        ),
    ),
    notice_mail=NoticeMailMessages(
        kicker="Notices",
        kinds=NoticeKinds(
            announcement=NoticeKindMessages(
                subject="Aerset · A notice from the platform",
                one="There is a platform notice waiting for you in the studio.",
                many="There are {count} platform notices waiting for you in the studio.",
            ),
            flight_import=NoticeKindMessages(
                subject="Aerset · A flight import has finished",
                one="A flight import has finished.",
                many="{count} flight imports have finished.",
            ),
            history_export=NoticeKindMessages(
                subject="Aerset · A logbook archive is ready",
                one="A logbook archive is ready.",
                many="{count} logbook archives are ready.",
            ),
            occurrence=NoticeKindMessages(
                subject="Aerset · An occurrence report is waiting for you",
                one="There is an occurrence report waiting for you in the studio.",
                many="There are {count} occurrence reports waiting for you in the studio.",
            ),
            fleet_alert=NoticeKindMessages(
                subject="Aerset · A new notice about your equipment",
                one="There is a new notice about your equipment.",
                many="There are {count} new notices about your equipment.",
            ),
            battery_health=NoticeKindMessages(
                subject="Aerset · A new notice about your batteries",
                one="There is a new notice about your batteries.",
                many="There are {count} new notices about your batteries.",
            ),
            training_currency=NoticeKindMessages(
                subject="Aerset · A new notice about training",
                one="There is a new notice about flight training.",
                many="There are {count} new notices about flight training.",
            ),
            spot_suggestion=NoticeKindMessages(
                subject="Aerset · A suggested spot is waiting for you",
                one="There is a suggested spot waiting for you in the community.",
                many="There are {count} suggested spots waiting for you in the community.",
            ),
        ),
        subject_many="Aerset · {count} new notices in your bell",
        title_one="One new notice",
        title_many="New notices",
        html_paragraph_one="You have one new notice waiting in the bell.",
        html_paragraph_many=("You have <strong>{count} new notices</strong> waiting in the bell."),
        html_bullet="{body}",
        plain_opening_one="You have one new notice waiting in the bell.",
        plain_opening_many="You have {count} new notices waiting in the bell.",
        plain_line="- {body}",
        plain_closing_link="What each one says is read inside: {link}\n",
        plain_closing_no_link="What each one says is read inside, in the studio.\n",
        plain_panel_note=(
            "This email does not repeat what the notice says: that is read inside,\n"
            "with your session. Here you only get how many there are and what about.\n\n"
        ),
        button="Open the bell",
        note="You are getting this because notice email is switched on in your account.",
        unsubscribe_note=(
            "You can switch it off in your account or "
            '<a href="{link}" style="color:inherit;">right here, without signing in</a>.'
        ),
        unsubscribe_note_no_link=(
            "You can switch it off in your account, under «Get notices by email too»."
        ),
        plain_unsubscribe="To stop receiving them: {link}\n",
        plain_unsubscribe_no_link=(
            "To stop receiving them, switch off «Get notices by email too» in your\naccount.\n"
        ),
    ),
)

#: The consent sentences in English. **SIGNED BY THE OWNER on 2026-08-21, and
#: reproduced here verbatim.**
#:
#: These two strings are the only ones in this module that were not written by
#: whoever did the translation, and the difference is not a formality. The two
#: public forms paint them character for character and the database FREEZES what
#: was painted into the row (`consent_text`, migrations 0067 and 0085), so what
#: has to be provable years later is what this exact text said on that day. A
#: translation of a consent is not a translation: it is a second legal text with
#: a second signature behind it — the same reason the legal pages are out of
#: scope for #226 (§1.6 of the dossier, issue #223).
#:
#: **So these lines are not edited. Not for a typo, not for house style, not to
#: match a Spanish wording that moves.** Anything that changes them is a new
#: sentence and needs the owner again; the shape of that is a new entry, not an
#: edit, because the old rows still point at what they consented to.
#: `test_message_catalogue.py::test_the_english_consent_is_the_one_the_owner_signed`
#: pins them byte for byte with that date, which is what makes an accidental
#: edit red instead of invisible.
#:
#: `waitlist_purpose` and `contact_form_purpose` are the bounded purpose cut
#: out of each sentence, for the small print that repeats it — never a second
#: wording of it. See `shapes.ConsentMessages`.
CONSENT = ConsentMessages(
    waitlist=(
        "I consent to Aerset storing my email address for one purpose only: "
        "to let me know when beta places open. I will receive one email to confirm it "
        "and another when there is room. I can unsubscribe with one click from either."
    ),
    waitlist_purpose="to let me know when beta places open",
    contact_form=(
        "By sending this, Aerset stores your name, your address and your message for "
        "one purpose only: to read your message and reply to you. We will send you an "
        "email to validate that the address is yours; until you click it, nobody reads "
        "the message. If you do not validate it, it deletes itself."
    ),
    contact_form_purpose="to read your message and reply to you",
)
#: The eight sentences of a 402, in English. Issue **#226**, appendix F5.
#:
#: **The plan NAMES are not translated and stay Spanish** — «Gratis», «Piloto»,
#: «Estudio», «Productora». They come from `PLAN_INFO[plan]['name']`, which is
#: the same word the invoice, the trial-end mail and the English `/precios` all
#: print (#175, #65): a plan renamed here is a word the customer never meets
#: again. That is why `job_posting_not_in_plan` reads «the Estudio and Productora
#: plans» in the middle of an English sentence, and why it looks like an
#: oversight and is not.
#:
#: **`{resource}` and `{feature}` are not translated either, because they are not
#: words**: they are internal column names (`portfolio_pieces`,
#: `custom_permit_rules`) and they are already being shown to a Spanish customer
#: today. Inventing an English vocabulary for them here would be inventing it in
#: one language only. What those two sentences need is copy work on both sides,
#: which is a different job from this one — written down rather than quietly
#: done.
QUOTA = QuotaMessages(
    thousands_separator=",",
    quota_reached=("The {plan} plan allows {limit} {resource}. Upgrade your plan to add more."),
    feature_not_included="The {plan} plan does not include {feature}.",
    instance_cap_reached="This instance allows {limit} {resource}.",
    instance_feature_off="This instance does not include {feature}.",
    resource_names={
        "projects": ("project", "projects"),
        "shoots_per_month": ("shoot a month", "shoots a month"),
        "locations": ("location", "locations"),
        "equipment": ("piece of equipment", "pieces of equipment"),
        "portfolio_pieces": ("portfolio piece", "portfolio pieces"),
        "clients": ("client", "clients"),
        "members": ("person in the studio", "people in the studio"),
        "agent_queries_per_month": ("assistant query a month", "assistant queries a month"),
        "drone_briefings_per_month": (
            "briefing by API key a month",
            "briefings by API key a month",
        ),
        "storyboard_generations_per_month": ("sketch a month", "sketches a month"),
        "custom_permit_rules": ("custom permit rules", "custom permit rules"),
        "agent": ("the assistant", "the assistant"),
        "storyboards": ("the storyboard", "the storyboard"),
        "unbranded_storyboards": ("the unbranded storyboard", "the unbranded storyboard"),
        "document_ocr": ("document reading", "document reading"),
        "document_ocr_per_month": ("document read a month", "documents read a month"),
        "premium_voice_minutes_per_month": (
            "minute of premium voice a month",
            "minutes of premium voice a month",
        ),
        # The media library (ADR-060): byte counters; their 402s word their own
        # sentences (`storage.*`), so these names are the fallback the test asks for.
        "media_storage_bytes": ("byte of media storage", "bytes of media storage"),
        "media_download_bytes_per_month": (
            "byte downloaded this month",
            "bytes downloaded this month",
        ),
        "extended_forecast": ("the extended forecast", "the extended forecast"),
        "job_postings": ("job posting", "job postings"),
        # The September split (#306): five deferred gates.
        "advanced_weather": ("the extended weather", "the extended weather"),
        "flight_3d": ("the flight in 3D in the analysis", "the flight in 3D in the analysis"),
        "gnss_terrain": ("GNSS with terrain", "GNSS with terrain"),
        "cadastre_heights": ("the Catastro heights in 3D", "the Catastro heights in 3D"),
        "equipment_labels": ("the fleet QR labels", "the fleet QR labels"),
    },
    job_posting_not_in_plan=(
        "Posting to the job board comes with the Estudio and Productora plans. "
        "Applying to any posting is free on all four plans, Gratis included."
    ),
    storyboard_no_sketches=(
        "Your plan includes the storyboard, but not the drawing of the frames. "
        "Upgrade your plan to draw them."
    ),
    storyboard_ceiling=(
        "You have used this month's {count} sketches, which is the ceiling of the "
        "{plan} plan. The counter resets on the 1st; if you need more as a matter "
        "of course, write to us."
    ),
    storyboard_exhausted=(
        "You have used this month's {count} sketches. The counter resets on the 1st, "
        "and you can upgrade your plan for more."
    ),
    agent_ceiling=(
        "You have used this month's {count} assistant queries, which is the ceiling "
        "of the {plan} plan. It is not a commercial cap —there is no plan above— "
        "it is there so that automated use cannot run away with nobody seeing it. "
        "The counter resets on the 1st; if your team needs more as a matter of "
        "course, write to us and we will raise it."
    ),
    agent_exhausted=(
        "You have used this month's {count} assistant queries. "
        "The counter resets on the 1st, or you can upgrade your plan."
    ),
)

#: The kit a shoot should not leave with, unlooked at (issue **#113**).
#:
#: **The item's own name is not translated and is not in here**: the brand and
#: the model are what its owner typed into the inventory, i.e. a datum, and the
#: frontier of #226 does not touch data — the same line the mails draw around a
#: document's title and a studio's name.
#:
#: `open_repairs_one` spells the singular out instead of interpolating a `1`,
#: because «has 1 open repair» is a sentence a machine wrote. That is a property
#: of both languages and is why it is two fields and not a template.
EQUIPMENT_WARNINGS = EquipmentWarningMessages(
    open_repairs_one="has an open repair",
    open_repairs_many="has {count} open repairs",
    status_maintenance="is marked as under maintenance",
    status_retired="is marked as retired",
    joiner=" and ",
    sentence="{name} {reasons}.",
)

#: What a 422 says, in English. Issue **#226**, appendices F5 and H4.
#:
#: **The field labels carry their article, exactly as the Spanish ones do**, and
#: for a different reason: Spanish needs it because the article agrees with the
#: noun, English needs it because «Brand cannot be longer than 80 characters»
#: reads like a column header and not like a sentence. Two languages, two
#: reasons, one shape — which is what lets one template serve both.
#:
#: **Not every keyed family is in here, and the absences are the frontier rather
#: than the backlog.** The wave's report carries the list with a reason each; the
#: two that are decisions and not work left over are `verdict.not_proven` — the
#: engine's verdict, which `test_i18n_frontier.py` keeps out of every catalogue
#: for ever — and the whole `affiliate` family, which lives in the platform panel
#: that #226 leaves out by decision (class (b) of F5).
REFUSALS = RefusalMessages(
    fields={
        "brand": "The brand",
        "model": "The model",
        "weight": "The weight",
        "eas_class": "The class",
        "source_url": "The source",
        "max_speed": "The speed",
        "flight_time": "The endurance",
        "year_released": "The year",
        "notes": "The notes",
        "subject": "The subject",
        "body": "The message",
        "path": "The path",
        "video": "Video",
    },
    refusals={
        # --- proposal · the community's catalogue form -----------------------
        "proposal.too_long": "{field} cannot be longer than {limit} characters",
        "proposal.not_an_integer": "{field} has to be a whole number",
        "proposal.out_of_range": "{field} is outside what is possible ({min} to {max})",
        "proposal.brand_required": "The brand is missing",
        "proposal.model_required": "The model is missing",
        "proposal.unknown_category": "That category does not exist",
        "proposal.weight_required": "The weight in grams is missing",
        "proposal.unknown_class": "The class has to be C0 to C6, or left empty",
        "proposal.class_on_a_non_drone": "Only drones carry an EASA class",
        "proposal.source_required": "The link to where you took the data from is missing",
        "proposal.source_not_a_link": "The source has to be a link starting with http",
        # --- ticket · the support form ---------------------------------------
        "ticket.single_line_too_long": "{field} cannot be longer than {limit} characters",
        "ticket.multi_line_too_long": "{field} cannot be longer than {limit} characters",
        "ticket.subject_required": "A subject is missing",
        "ticket.body_required": "Tell us what is happening: with no message there is nothing "
        "we can do",
        "ticket.kind_required": "Pick what this is about: a problem, an improvement or a question",
        "ticket.reply_empty": "The message is empty",
        # --- contact_form · `/en/contacto`, served since 2026-08-21 -----------
        "contact_form.not_verified": (
            "We could not check that you are a person. Try again or write to us at info@aerset.com."
        ),
        "contact_form.name_required": "Tell us your name so we can write back.",
        "contact_form.message_required": (
            "Write the message: without it there is nothing to reply to."
        ),
        "contact_form.not_an_address": "That does not look like an email address.",
        "contact_form.daily_cap": (
            "We cannot take any more messages today. "
            "Come back tomorrow or write to us at info@aerset.com."
        ),
        # --- waitlist_form · `/en/lista-de-espera`, served since 2026-08-21 ---
        "waitlist_form.not_verified": (
            "We could not check that you are a person. Try again or write to us at info@aerset.com."
        ),
        "waitlist_form.closed": (
            "We cannot take addresses right now. Write to us and we will add you by hand."
        ),
        "waitlist_form.consent_required": "Tick the box so we can write to you.",
        "waitlist_form.not_an_address": "That does not look like an email address.",
        "waitlist_form.daily_cap": (
            "We cannot take any more addresses today. Write to us and we will add you by hand."
        ),
        # --- answer · the one-click question's FRAME, never the question -----
        "answer.unknown_question": "That question does not exist",
        "answer.option_not_of_this_question": "That option is not one of this question's",
        "answer.comment_too_long": "The comment cannot be longer than {limit} characters",
        # --- profile · the community signature. See `es.py` for the criterion.
        "profile.name_too_short": "Your name needs at least {min} characters",
        "profile.name_too_long": "Your name cannot be longer than {limit} characters",
        "profile.name_carries_a_link": "Your name cannot carry links",
        "profile.handle_too_short": "The address needs at least {min} characters",
        "profile.handle_too_long": "The address cannot be longer than {limit} characters",
        "profile.handle_bad_shape": (
            "The address only takes unaccented letters, digits and hyphens in between"
        ),
        "profile.handle_reserved": "That address is reserved",
        "profile.handle_impersonates_us": (
            "That address carries our name and would read as though we had signed it"
        ),
        "profile.handle_impersonates_an_authority": (
            "That address carries the name of an official body and would read as theirs"
        ),
        "profile.handle_implies_a_role": (
            "That address implies a post inside Aerset, so it is reserved"
        ),
        "profile.bio_too_long": "Your description cannot be longer than {limit} characters",
        "profile.bio_carries_a_link": "Your description cannot carry links",
        # --- flight_log · the CSV import. See `es.py`.
        # --- flight_tag · a flight's own labels (0108, #245) ------------------
        #
        # The KEYS are English identifiers on purpose — they travel in `?tag=`, so
        # a word that moved with a language would change what a saved filter
        # matches. These sentences are the other half: why the one that just
        # arrived is not being stored.
        "flight_tag.invalid": (
            "«{tag}» is not a usable tag: lower case, no spaces, up to 40 characters "
            "(letters, digits, hyphen, underscore and dot)."
        ),
        "flight_tag.reserved": (
            "«{tag}» is written by the record itself when it is imported, so it cannot "
            "be added by hand: the next import would write it again."
        ),
        "flight_tag.too_many": "A flight takes at most {max} tags",
        "flight_log.not_text": "That file is not a CSV: it carries binary data",
        "flight_log.litchi_waypoint_mission": (
            "This is a Litchi waypoint mission, not a flight log. The log is exported "
            "from «Flight Logs» inside the app."
        ),
        "flight_log.unknown_format": (
            "We do not recognise this CSV as a flight log. We take Litchi's CSV and "
            "Airdata's; DJI's log (.txt) not yet."
        ),
        # `YYYY-MM-DD` and not `AAAA-MM-DD`: the pattern is an instruction to a
        # person, so its letters are the initials of the words in their language.
        "flight_log.ambiguous_date": (
            "We cannot tell which date «{text}» is: with slashes, {first}/{second} could "
            "be day/month or month/day. Export the log again with the date written as "
            "YYYY-MM-DD."
        ),
        "flight_log.too_big": "That file is over {limit} MB",
        "flight_log.too_many_files": (
            "Upload at most {max} files at a time. It is not a quota: it is what one "
            "request can read in one go, and it is the same on every plan."
        ),
        "flight_log.too_many_jobs": (
            "Ask about at most {max} reads at a time. It is not a quota: it is what "
            "fits in one question, and it is the same on every plan."
        ),
        "flight_log.too_many_hashes": (
            "Ask about at most {max} files at a time. It is not a quota: it is what "
            "fits in one question, and it is the same on every plan."
        ),
        "flight_log.empty": "That file is empty",
        "flight_log.empty_after_decoding": "That file is empty",
        "flight_log.too_many_samples": (
            "The log carries more than {max} samples. It looks like a file of several "
            "flights rather than of one."
        ),
        "flight_log.coordinates_out_of_range": (
            "Line {line} carries coordinates out of range ({lat}, {lon}). Either the "
            "file is corrupt or the columns are not the ones the header names."
        ),
        "flight_log.not_enough_samples": (
            "The log does not carry enough samples: at least two are needed."
        ),
        "flight_log.more_than_one_flight": (
            "The log spans {hours} hours, so it holds more than one flight. Upload them "
            "separately: the logbook counts one flight per line and its minutes go to "
            "that aircraft's maintenance."
        ),
        "flight_log.impossible_altitude": (
            "The log's highest point comes out at {metres} m above take-off, which "
            "cannot be. Check the file."
        ),
        # --- dji · the DJI `.txt` import (`djilog.py`, `jobs/dji_import.py`) ---
        # The three below are refused by the API in the request itself. A fourth,
        # `consent_required`, was retired on 2026-09-09 with ADR-026's amendment 3;
        # see `es.py` for how a key is retired and where its claim went.
        "dji.import_not_finished": (
            "That record is still being read. Wait for it to finish and create the flight again."
        ),
        "dji.import_failed": (
            "That import failed, so there is nothing to confirm. Upload the record "
            "again, or log the flight by hand."
        ),
        "dji.import_already_confirmed": (
            "You already created the flight for that import. Look for it in the logbook."
        ),
        "dji.import_is_a_duplicate": (
            "You had already uploaded that record, so there is nothing new to confirm. "
            "Look for the flight in your logbook, or for the proposal you left "
            "unconfirmed: we did not ask DJI for anything again."
        ),
        "dji.unavailable": (
            "DJI could not give us the keys to decrypt this record, so we cannot read "
            "it right now. It is not your file's fault: try again later. Meanwhile you "
            "can write the flight down by hand or import a Litchi or Airdata CSV."
        ),
        "dji.unsupported_version": (
            "This record is version {version} of DJI's format and we cannot read that "
            "one yet. Write the flight down by hand and drop us a line: with the file "
            "in front of us we can add it."
        ),
        "dji.unreadable_output": (
            "We decrypted the record and could not make sense of it. Write to us and "
            "we will look at it with the file in front of us."
        ),
        # OUR storage, and not the decryption. See the Spanish beside this key for
        # the staging job of 2026-09-08 that this exists because of: a GCS 403 on
        # the bucket the API parks the `.txt` in, reported as «we decrypted your
        # record and could not read it», about a record nothing had downloaded and
        # DJI had never seen.
        "dji.storage_unavailable": (
            "We could not read the file you uploaded, and this is not DJI's doing nor "
            "your record's. Nothing of yours is lost: the file on your card or your "
            "phone is untouched. Upload it again, and write to us if it happens twice."
        ),
        "dji.not_enough_samples": "The log has too few samples: at least two are needed.",
        "dji.no_track": (
            "The log carries no position at all: the aircraft never locked GPS before "
            "the flight was aborted, so there is no flight to keep. If it really took "
            "off, the flight is in the next log."
        ),
        "dji.too_many_samples": (
            "The log has more than {max} samples. It looks like a file with several "
            "flights in it, not one."
        ),
        "dji.coordinates_out_of_range": (
            "The log carries coordinates out of range ({lat}, {lon}). The file is corrupt."
        ),
        "dji.impossible_altitude": (
            "The log's highest point comes out at {metres} m above take-off, which "
            "cannot be. Check the file."
        ),
        "dji.more_than_one_flight": (
            "The log spans {hours} hours, so it holds more than one flight. Upload them "
            "separately: the logbook counts one per line and its minutes go to the "
            "aircraft's maintenance."
        ),
        # --- flight_export · getting a flight, or the whole book, OUT (#248) ---
        #
        # Anchored to the same place as the Spanish: after `dji.*`, before
        # `track.*`. See that file for why the order is the feature's and not the
        # alphabet's.
        "flight_export.unknown_format": (
            "We do not write that format. The ones on offer are: {formats}."
        ),
        "flight_export.nothing_to_export": (
            "Your logbook is empty, so there is nothing to pack up. Log a flight or "
            "import a record and ask again."
        ),
        "flight_export.nothing_matches": (
            "No flight is left under those filters, so there is nothing to pack up. "
            "Widen the dates, drop the pilot or drop the aircraft and ask again."
        ),
        "flight_export.backwards_range": (
            "The start date is later than the end date, so that range holds no days "
            "at all. Swap them around and ask again."
        ),
        "flight_export.unknown_pilot": (
            "There is no flight under the name «{pilot}» in your logbook. The pilot's "
            "name is typed by hand on each flight, so check it exactly as it was "
            "written down."
        ),
        "flight_export.unknown_aircraft": (
            "That aircraft is not in your inventory. Pick one of yours and ask again."
        ),
        "flight_export.already_running": (
            "We are already preparing an export of your history. Wait for it to "
            "finish —we will let you know— and download it; if you want a fresher "
            "one, ask again once that one is ready."
        ),
        "flight_export.not_finished": (
            "That export is still being prepared. We will let you know as soon as it is ready."
        ),
        "flight_export.failed": (
            "That export never finished, so there is nothing to download. Ask for it "
            "again; if it happens twice, write to us."
        ),
        "flight_export.expired": (
            "That file is gone: exports are kept for {days} days and then deleted. "
            "Ask for another one and you will have it in a few minutes."
        ),
        # --- flight_share · showing ONE replay to somebody with no account ------
        #
        # **A link that does not resolve is not in here**: an expired, revoked or
        # invented token answers 404 with a noun and never with a sentence, because
        # explaining that the link USED to work already confirms the flight exists.
        # --- flight_media · the photos and videos of the CARD (0155) ----------
        "flight_media.no_telemetry": (
            "That flight has no black box, so there is no clock to match photos or "
            "videos against. Import its DJI record first."
        ),
        "flight_media.not_a_card_file": (
            "That file is not a photo (JPG or DNG) or a video (MP4 or MOV) from the drone's card."
        ),
        "flight_media.outside_the_flight": (
            "That file belongs to another flight: its time falls outside this record."
        ),
        "flight_media.bad_moment": (
            "The moment or the position sent with the file make no sense. Add it again "
            "from the flight's screen."
        ),
        "flight_media.thumbnail_too_big": (
            "The thumbnail weighs more than {max_kb} KB. We only keep a small "
            "thumbnail, never the original."
        ),
        "flight_media.thumbnail_not_an_image": (
            "The thumbnail is not a WebP or JPEG image of at most {max_px} px a side. "
            "We only keep a small thumbnail, never the original."
        ),
        "flight_media.too_many": (
            "That flight already has {max} photos and videos matched. Remove some "
            "before adding more."
        ),
        "flight_media.already_matched": (
            "That file is already matched to this flight. Remove it first if you want "
            "to match it again."
        ),
        "flight_share.window_too_long": (
            "A shared link lasts {max} days at most. Pick fewer and make a new one if "
            "you need longer: a link that never expires is a link nobody takes down."
        ),
        "flight_share.no_telemetry": (
            "That flight has no telemetry, so there is no replay to show. Flights "
            "logged by hand and flights imported from a CSV carry no track."
        ),
        "flight_share.too_many": (
            "That flight already has {max} live links. Revoke one before making "
            "another: a handful of links nobody remembers creating is the same thing "
            "as a public flight."
        ),
        # --- track · the community GPX upload (`community/tracks.py`) ----------
        "track.too_big": "That file is over {limit} MB",
        "track.empty": "That file is empty",
        "track.has_a_dtd": (
            "The GPX declares a DTD and is not accepted. A track exported by a watch, "
            "a phone or a GPS carries none: export it again."
        ),
        "track.unreadable_xml": "This is not a valid GPX: the XML cannot be read",
        "track.root_not_gpx": "This is not a GPX: the file's root is not <gpx>",
        "track.point_without_coordinates": "The GPX has points with no valid coordinates",
        "track.too_many_points": (
            "The track carries more than {max} points. Trim the route to the approach to the spot."
        ),
        "track.not_enough_points": "The GPX holds no route with enough points",
        # --- recorded_track · the route RECORDED on the phone (`community/recorded.py`)
        #
        # A family APART from `track.*`: that one refuses a FILE somebody
        # exported, this one refuses a RECORDING — the GPX is composed by the
        # server, so there is no file of anybody's to fix. See `es.py`.
        "recorded_track.not_enough_points": (
            "A route needs at least {min} points and that recording falls short. "
            "Record it again, walking the whole stretch."
        ),
        "recorded_track.coordinates_out_of_range": (
            "That recording carries impossible coordinates. Record it again with GPS on."
        ),
        "recorded_track.time_goes_backwards": (
            "Time runs backwards in that recording, so there is no telling which way you "
            "went in. Record it again without changing the phone's clock."
        ),
        # The one refusal of this family that is not about the walk: the legs are
        # what the phone opens on pause and resume, so legs out of order is an app
        # that assembled the body wrong. Hence «update the app» and never «record
        # it again» — walking the hill a second time cannot fix it. See `es.py`.
        "recorded_track.legs_out_of_order": (
            "The stretches of that recording arrive out of order, so there is no telling "
            "where you stopped and where you carried on. Update the app and send it again."
        ),
        "recorded_track.longer_than_a_day": (
            "An approach does not last more than a day. Record only the stretch from "
            "where you park to the take-off point."
        ),
        "recorded_track.no_fix": (
            "That recording never got a GPS lock: every one of its points sits at the same "
            "spot in the middle of nowhere. Wait for the phone to fix a position and "
            "record it again."
        ),
        "recorded_track.too_inaccurate": (
            "Not one usable stretch is left of that recording: its points are more than "
            "{accuracy} m out. That happens under dense cover or in a gorge; try again "
            "under open sky."
        ),
        # --- image · the community photo AND video upload (`community/media.py`)
        "image.too_big": "The image is over {limit} MB. Crop it or lower its quality.",
        "image.empty_or_not_an_image": "The file is empty or is not an image",
        "image.heic": (
            "iPhone HEIC photos do not show in most browsers. In Settings > Camera "
            "> Formats pick «Most Compatible», or export it as JPEG."
        ),
        "image.not_a_supported_image": "The file is not a JPEG, PNG or WebP image",
        "image.video_link_unreadable": "That video link cannot be understood",
        "image.only_youtube_or_vimeo": (
            "We only take YouTube or Vimeo videos. Paste the video's link."
        ),
        "image.wrong_provider": (
            "«{field}» says {provider} and that link is {derived}. "
            "Pick the right provider or paste the other link."
        ),
        "image.not_an_id": (
            "«{field}» is not a {provider} identifier: they are {shape}, and we read "
            "«{text}». Paste the video's link or just its identifier."
        ),
        "image.decompression_bomb": (
            "That image declares a disproportionate size and cannot be processed."
        ),
        "image.corrupt": "The image is incomplete or damaged. Try uploading it again.",
        # ── The studio's own surfaces · class (a) of F5, finished 2026-08-25 ──
        #
        # What is NOT translated here is what the reader would go looking for
        # under another name: «Documentos» and «Reparaciones» are the studio's own
        # screens, `lead_time_days` is the name of a field, and a client's or a
        # crew member's name is a datum its owner typed. Same line the mails draw.
        #
        # --- account · deleting an account that cannot be deleted yet ---------
        "account.sole_owner_with_members": (
            "You are the only owner of an organisation that has other members. "
            "Name another owner before deleting your account."
        ),
        "account.subscription_cannot_be_cancelled": (
            "We cannot cancel the subscription right now. Write to us and we will sort it out."
        ),
        "account.subscription_cancel_failed": (
            "We could not cancel your subscription. Nothing has been deleted; "
            "try again in a moment."
        ),
        # --- assistant · a turn that cannot be started ------------------------
        "assistant.question_required": "Write a question",
        "assistant.no_such_conversation": "That conversation does not exist",
        # --- billing · the checkout, before Stripe is ever called -------------
        "billing.unknown_interval": "That is not a valid billing period",
        "billing.unknown_plan": "Unknown plan",
        "billing.plan_not_for_sale": "That plan is not for sale",
        # The storage add-on (F3 of #383): packs of 50 GB.
        "billing.storage_addon_needs_a_plan": (
            "Extra storage is added to a running paid plan (Piloto, Estudio or Productora). "
            "Choose a plan first."
        ),
        "billing.storage_addon_in_trial": (
            "Extra storage cannot be added during the trial: packs are charged from the first "
            "day. You can add them once the subscription starts."
        ),
        "billing.storage_addon_discounted": (
            "Your subscription carries a discount that would also apply to extra storage, and "
            "packs are not sold at a discount. Write to us from Support and we will sort it out."
        ),
        "billing.storage_addon_not_charged": (
            "The charge for the packs did not go through, so nothing was added. Check the card "
            "from «Manage subscription» and try again."
        ),
        # --- checklist · a tenant's own template ------------------------------
        "checklist.template_needs_an_item": "A template needs at least one item",
        "checklist.item_needs_a_label": (
            "Write what has to be checked. A blank line can still be ticked, "
            "but afterwards it does not say what was ticked."
        ),
        # --- client · the address book (migration 0065) -----------------------
        "client.duplicate_name": (
            "You already have a client with that name. Open it instead of creating another: "
            "the point of the record is that all of a client's work sits together."
        ),
        "client.duplicate_tax_id": (
            "You already have a client with that tax id, even under a different name. "
            "Two records with the same tax identifier are the same entity."
        ),
        "client.clash": ("The client could not be saved: it clashes with one that already exists."),
        "client.not_in_your_book": "That client is not in your address book.",
        "client.has_projects_one": (
            "{name} has {count} project linked to it. Deleting the record does not delete the "
            "work: either unlink them and they will be left with no client, or move them to "
            "another client first."
        ),
        "client.has_projects_many": (
            "{name} has {count} projects linked to it. Deleting the record does not delete the "
            "work: either unlink them and they will be left with no client, or move them to "
            "another client first."
        ),
        # --- crew · the people a studio flies with ----------------------------
        "crew.duplicate_document": (
            "You already have a card with that document. Open it instead of creating another: "
            "two cards with the same document are the same person, and their qualifications "
            "would end up split between the two."
        ),
        "crew.account_already_has_a_card": (
            "That account already has a card in your studio. One account, one person."
        ),
        "crew.clash": "It could not be saved: it clashes with something that already exists.",
        "crew.has_documents_one": (
            "{name} has {count} document filed in their name. It is their personal data: "
            "delete it or reassign it in Documentos before removing the card."
        ),
        "crew.has_documents_many": (
            "{name} has {count} documents filed in their name. It is their personal data: "
            "delete them or reassign them in Documentos before removing the card."
        ),
        "crew.did_repairs_one": (
            "{name} is on record as having done {count} repair. Removing the card leaves those "
            "breakdowns with no name on them; if that is what you want, confirm it."
        ),
        "crew.did_repairs_many": (
            "{name} is on record as having done {count} repairs. Removing the card leaves those "
            "breakdowns with no name on them; if that is what you want, confirm it."
        ),
        "crew.assigned_to_shoots_one": (
            "{name} is assigned to {count} shoot. "
            "Removing the card erases the record that they were there; if that is what you "
            "want, confirm it."
        ),
        "crew.assigned_to_shoots_many": (
            "{name} is assigned to {count} shoots. "
            "Removing the card erases the record that they were there; if that is what you "
            "want, confirm it."
        ),
        # --- location · a place some shoot is still planned at ---------------
        "location.used_by_shoots_one": (
            "{name} is the location of {count} shoot. "
            "Move that shoot elsewhere or delete it before removing the location."
        ),
        "location.used_by_shoots_many": (
            "{name} is the location of {count} shoots. "
            "Move those shoots elsewhere or delete them before removing the location."
        ),
        # --- document · the folder, the kind and the bytes --------------------
        "document.unknown_folder": "Unknown folder: {category}",
        "document.unknown_kind": "Unknown document type: {kind}",
        "document.kind_not_in_that_folder": "The type {kind} does not belong to that folder",
        "document.empty": "The file is empty",
        "document.too_big": "The file is over {limit} MB",
        "document.coverage_needs_an_insurance": (
            "Only an insurance policy can name aircraft or kit. Change this document's "
            "type to “Insurance” before ticking what it names."
        ),
        # --- equipment · the inventory and the tree it hangs from -------------
        "equipment.class_label_unconfirmed": (
            "The class label belongs to your aircraft and not to the model: the same reference "
            "was sold before and after certification. Confirm that your unit physically carries "
            "the class label, or save it as unmarked."
        ),
        "equipment.confirmed_without_a_class": (
            "You have confirmed the class label, but the aircraft is recorded as unmarked. "
            "Pick the class its label carries, or withdraw the confirmation."
        ),
        "equipment.purchased_in_the_future": (
            "The purchase date cannot be later than today. "
            "Enter the one on the invoice, or leave it blank."
        ),
        "equipment.cannot_belong_to_itself": "A piece of kit cannot belong to itself",
        # Not «only one level is allowed»: `test_no_promises.py` refuses that
        # shape in English, and it is right to — the product does not hand out
        # permissions, not even about its own tree. What is said instead is what
        # the tree IS.
        "equipment.parent_already_belongs": (
            "The piece you picked already belongs to another one: the tree is one level deep"
        ),
        "equipment.already_has_accessories": (
            "This piece already has accessories of its own: it cannot belong to another one"
        ),
        "equipment.used_as_a_replaced_part_one": (
            "This piece is on record as the part fitted in {count} repair. "
            "Remove that line in Reparaciones before deleting it from the inventory."
        ),
        "equipment.used_as_a_replaced_part_many": (
            "This piece is on record as the part fitted in {count} repairs. "
            "Remove that line in Reparaciones before deleting it from the inventory."
        ),
        # --- invitation · one that can no longer be answered ------------------
        "invitation.not_pending": "That invitation is no longer pending.",
        "invitation.expired": "That invitation has expired. Invite that address again.",
        # --- job_board · the community board and a PERSON's own alerts ---------
        #
        # One family and not two: the frontier is the board's vocabulary — zones,
        # operation types, requestable papers, declared-hours bands — and it is
        # the SAME on both sides on purpose. The reasons do separate a posting
        # from an alert wherever the sentence separates them.
        "map_query.coordinates_out_of_range": "Coordinates out of range",
        "map_query.area_too_wide": "Zoom in to see the zones",
        "job_board.unknown_operated_by": (
            "«{value}» does not say whose operator registration this flight goes under."
        ),
        "job_board.platform_is_not_an_operator": (
            "Aerset is not registered as a UAS operator, so it cannot appear as the "
            "operator of a flight. Choose who answers to the authority: the production "
            "company publishing the posting, or the pilot with their own operator "
            "registration."
        ),
        "job_board.unknown_operation_type": (
            "«{value}» is not an operation type (VLOS, EVLOS or BVLOS)."
        ),
        "job_board.unknown_environment": "«{value}» is not a known shooting environment.",
        "job_board.unknown_region": (
            "«{value}» is not an autonomous community. A posting's zone is the "
            "community and nothing finer: only whoever is chosen sees the exact point."
        ),
        "job_board.unknown_required_slot": (
            "«{value}» is not a requirement a posting can ask for."
        ),
        "job_board.unknown_declared_hours": "«{value}» is not a declarable hours band.",
        "job_board.unknown_alert_region": (
            "«{value}» is not an autonomous community. An alert filters by the same "
            "zones the board publishes: the community and nothing finer."
        ),
        "job_board.unknown_alert_operation_type": (
            "«{value}» is not an operation type (VLOS, EVLOS or BVLOS)."
        ),
        "job_board.negative_min_notice": (
            "The notice days cannot be negative: it is how much margin you want "
            "before the shoot, not a date in the past."
        ),
        "job_board.hours_shared_without_a_band": (
            "To share your hours you have to declare a band: you cannot share "
            "something you have not stated."
        ),
        # --- maintenance · a service entry of the maintenance log -------------
        "maintenance.repair_of_another_aircraft": "That repair belongs to another aircraft.",
        # --- operator · the registration a flight went out under --------------
        "operator.duplicate_registration": (
            "You already have an operator with that registration number. The number is what "
            "identifies an operator to AESA, so two cards with the same one are the same one."
        ),
        "operator.clash": "It could not be saved: it clashes with something that already exists.",
        "operator.declared_in_shoots_one": (
            "{name} is declared on {count} shoot. "
            "Change it on those shoots before removing it: "
            "the flight manual has to be able to say which operator the flight went out under."
        ),
        "operator.declared_in_shoots_many": (
            "{name} is declared on {count} shoots. "
            "Change it on those shoots before removing it: "
            "the flight manual has to be able to say which operator the flight went out under."
        ),
        # --- occurrence · an occurrence report (#239) --------------------------
        #
        # The Spanish block carries the argument; what matters on this side is that
        # none of these five is a translation exercise that could quietly acquire a
        # verdict. «Had to be reported» does not appear in any of them, in either
        # language, and `test_no_promises.py` sweeps both catalogues with both sets
        # of forbidden shapes.
        "occurrence.unknown_code": (
            "Heading {code} is not in the list of occurrences we transcribe. Leave it "
            "blank and keep the section, or write to us if you read it in a newer "
            "version than ours."
        ),
        "occurrence.handler_not_a_member": (
            "The occurrence handler has to be somebody from this studio. "
            "Invite them first from Settings → Members."
        ),
        "occurrence.not_yours": (
            "That report is edited by whoever wrote it or by the studio's occurrence "
            "handler. You can see it without the reporter's details."
        ),
        "occurrence.reported_without_date": (
            "If you mark the report as filed, add the date you filed it. And the other "
            "way round: a date with no filing says nothing."
        ),
        "occurrence.transition_not_available": (
            "That report is no longer where it was: somebody moved it while you had it "
            "open. Reload the page and you will see what can be done now."
        ),
        "occurrence.transition_not_yours": (
            "That step is taken by the studio's occurrence handler. You can write reports "
            "and submit your own."
        ),
        "occurrence.conclusion_required": (
            "To close the report, write what was concluded. One line is enough; blank is not."
        ),
        "occurrence.attachments_unavailable": (
            "Photographs and PDFs cannot be kept with a report yet. What you write is "
            "saved all the same; the files will come later."
        ),
        "occurrence.attachment_type": (
            "A report takes photographs (JPG, PNG or WebP) and PDFs. If what you have is "
            "something else, photograph it or turn it into a PDF."
        ),
        "occurrence.attachment_too_big": (
            "That file is over {mb} MB. Lower the photograph's resolution or split the PDF."
        ),
        "occurrence.nothing_to_export": (
            "No report has been written yet, so there is nothing to export."
        ),
        "occurrence.unknown_filter": (
            "That filter does not exist. Reload the screen and pick it from the list again."
        ),
        "occurrence.nothing_matches": (
            "No report matches those filters. Try widening the dates or dropping the status."
        ),
        "occurrence.no_black_box": (
            "That flight has no black-box record, so there is no instant to draft from. "
            "You can still write the report by hand and link it to the flight."
        ),
        # --- permit · the rule a TENANT wrote for ITSELF -----------------------
        "permit.duplicate_code": "You already have a rule with the code {code}",
        "permit.negative_lead_time": "lead_time_days must be >= 0",
        # --- portfolio · a piece of the tenant's public face ------------------
        "portfolio.title_has_no_slug": (
            "The title {title} gives no web address at all. "
            "Add at least one word with letters or numbers in it."
        ),
        "portfolio.slug_taken": (
            "You already have a piece published at /{slug}. Change this one's title."
        ),
        "portfolio.video_id_too_long": (
            "«{field}» does not fit: the identifier is {length} characters and the cap is {limit}."
        ),
        "portfolio.thumbnail_not_https": (
            "The thumbnail has to be a full https:// address. "
            "An http:// one is blocked by the browser on a secure page."
        ),
        "portfolio.thumbnail_too_big": (
            "That thumbnail weighs {size} and the cap "
            "is {cap}. It is shown in a 333 px card, "
            "so what is left over is never seen: the only person who pays for it is the "
            "customer who opens your portfolio on mobile data. Export the image at 1280x720 "
            "and upload it again, or leave the field empty to use the video's own thumbnail."
        ),
        "portfolio.thumbnail_over_the_cap": (
            "That thumbnail weighs more than {size} and the cap "
            "is {cap}. It is shown in a 333 px card, "
            "so what is left over is never seen: the only person who pays for it is the "
            "customer who opens your portfolio on mobile data. Export the image at 1280x720 "
            "and upload it again, or leave the field empty to use the video's own thumbnail."
        ),
        # --- profile · the community signature, refused by the ROUTE ----------
        "profile.handle_required_before_publishing": (
            "Choose your public address before switching the profile on"
        ),
        "profile.display_name_required_before_publishing": (
            "Choose how you sign before switching the profile on"
        ),
        "profile.handle_taken": "That address is already taken",
        # --- project · a project of the studio --------------------------------
        "project.title_has_no_slug": (
            "The title {title} gives no web address at all. "
            "Add at least one word with letters or numbers in it."
        ),
        "project.no_handwritten_client": "This project has no hand-typed client on it.",
        "project.slug_taken": "There is already a project with the slug {slug}",
        "project.client_already_linked": "This project already has a client record linked to it.",
        "project.client_just_created": (
            "Somebody has just created that client. Open the project again and pick it."
        ),
        # --- repair · a breakdown report and who fixed it ---------------------
        "repair.crew_member_required": "Pick the crew member who did the repair.",
        "repair.crew_member_without_crew": (
            "A crew member can only be named if they did it themselves. "
            "Change who did it, or remove the person."
        ),
        "repair.workshop_required": "Write the workshop's name.",
        "repair.workshop_without_workshop": (
            "A workshop can only be named if a workshop did it. "
            "Change who did it, or clear the name."
        ),
        "repair.closed_before_reported": (
            "The back-in-service date cannot be earlier than the breakdown's."
        ),
        # --- shoot · the shoot and the crew declared on it --------------------
        "shoot.unknown_operator": "That operator is not registered in your studio.",
        "shoot.only_a_pilot_signs": "Only a pilot can sign the filing.",
        "shoot.crew_already_assigned": "That person is already assigned to this shoot.",
        # --- preferences · the person's own two switches -----------------------
        "preferences.nothing_to_change": (
            "Tell us what to change: the language, the notice mail, or both"
        ),
        # --- block · one person's decision about another (0121) ---------------
        #
        # Guideline 1.2 asks for a way to block an abusive user, and these are the
        # only three ways of getting it wrong. There is deliberately no sentence
        # for «already blocked»: pressing twice is the same block and answers the
        # same way.
        "block.yourself": "You cannot block yourself",
        "block.nobody_to_block": "That spot has no author to block",
        "block.name_one": "Tell us who to block: a spot or a public identifier",
        # --- spot · the community spot and the public map ---------------------
        "spot.unknown_values": "Values we do not recognise — {problems}",
        "spot.bad_bbox": "That search rectangle is not valid",
        "spot.bad_near": (
            "Searching near a point needs «near=latitude,longitude» and a radius in kilometres, and no rectangle alongside it"
        ),
        "spot.not_a_suggestion": "That is not a place suggestion",
        "spot.zoom_in": "Zoom in to see the spots in this area",
        "spot.cannot_rate_your_own": "You cannot rate your own spot",
        "spot.photo_cap": "This spot already has {max} photos",
        # --- storyboard · the frames and the sketch behind them ---------------
        "storyboard.unknown_values": "Values we do not recognise — {problems}",
        "storyboard.frames_do_not_match": "The list of frames does not match the project's",
        "storyboard.sketch_failed": "We could not generate the sketch",
        "storyboard.banner_failed": "We could not draw the banner",
        "storyboard.banner_needs_frames": "Write at least one frame: the banner is drawn from them.",
        # ─── device_link · the phone's link (issue #261, carril B) ───────────
        # Wave 75, carril B. ONE sentence per surface and NEVER one per reason:
        # §1.2 of the mobile-access dossier says whoever tries credentials at
        # random must not learn which ones ever existed, and somebody who has
        # just been removed from a studio must not hear it from their phone. The
        # four reasons migration 0120's definer can tell apart — invalid,
        # revoked, expired, no longer a member — and the fifth that rotation
        # brings, `reused`, are separated in the LOG and never on the wire.
        "device_link.code_refused": (
            "That link no longer works. Make another one from Settings → Link the app "
            "on your computer: codes expire after ten minutes and are spent when used."
        ),
        "device_link.refresh_refused": (
            "This phone is no longer linked. Link it again from Settings → Link the app."
        ),
        "device_link.not_a_device": (
            "This credential is not a linked phone's, so there is nothing to renew."
        ),
        "device_link.already_paired": (
            "This phone already uses the new credential: there is nothing to exchange."
        ),
        # The review link (0148) is redeemed without being spent, so it has a
        # ceiling of live families. Whoever reaches it stays in with the `aex_`.
        "device_link.demo_full": (
            "This demo link already has too many phones linked. This one keeps working "
            "with the link as it is."
        ),
        # ─── live · «Rodando», the live view (#341) ─────────────────────────────
        "live.not_enabled": (
            "The live view of shoots is being trialled and is not switched on for your "
            "account. If you would like to try it, write to us from Support."
        ),
        # ─── live_socket · Rodando's live channel (ADR-059) ─────────────────────
        "live_socket.not_configured": (
            "The live connection is not available right now. The screen keeps "
            "updating every few seconds."
        ),
        # ─── voice · the premium voice of Rodando (#341, wave D) ─────────────────
        "voice.not_in_plan": (
            "The premium voice is not included in your plan. Alerts are still spoken with the system voice."
        ),
        "voice.quota_exhausted": (
            "You have used this month's {minutes} minutes of premium voice. Alerts are still spoken with the system voice."
        ),
        "voice.unavailable": (
            "The premium voice is not available right now. Alerts are still spoken with the system voice."
        ),
        "voice.transcription_unavailable": (
            "We cannot transcribe the question right now. Try again in a moment."
        ),
        "voice.invalid_phrase": (
            "That phrase is not one the Rodando announcer composes, so it cannot be spoken with the premium voice."
        ),
        "voice.audio_empty": ("No audio arrived. Hold «Ask» down while you speak."),
        "voice.audio_too_long": (
            "The question is longer than {seconds} seconds. Ask something shorter."
        ),
        "voice.audio_format": ("We cannot transcribe that audio format."),
        "voice.nothing_heard": (
            "We could not make out any words. Try again closer to the microphone."
        ),
        "voice.answer_failed": (
            "The assistant could not finish the answer. Try again in a moment."
        ),
        # ─── storage · the studio's media capacity (ADR-060, #383) ─────────────
        "storage.full": (
            "Your studio's storage is full: {used} of {capacity}. To upload more, free "
            "some space in the library or extend the capacity from Settings. Nothing has "
            "been deleted."
        ),
        "storage.photo_too_big": (
            "That photo is {size} and your plan takes photos of up to {limit}."
        ),
        "storage.video_too_big": (
            "That video is {size} and your plan takes videos of up to {limit}."
        ),
        "storage.downloads_exhausted": (
            "{used} of the {limit} of originals your plan includes have already been "
            "downloaded this month, and this file is {size}. The allowance comes back on "
            "the 1st; posters and thumbnails can still be seen."
        ),
        # ─── media · the photo and video library (ADR-060, #383) ───────────────
        "media.type_not_supported": (
            "That kind of file does not go into the library: JPEG, PNG, WebP, HEIC or DNG "
            "photos, and MP4 or MOV videos."
        ),
        "media.upload_expired": ("That upload is no longer open. Choose the file again."),
        "media.upload_incomplete": (
            "The file has not finished uploading yet. Wait until the bar reaches the end."
        ),
        "media.size_mismatch": (
            "The file that arrived does not measure what was announced and it has been discarded. Upload it again."
        ),
        "media.not_what_it_says": (
            "The file's content is not a photo or a video we recognise and it has been discarded."
        ),
        "media.not_configured": "The library is not available right now. Try again in a moment.",
        "media.upload_not_opened": (
            "We could not prepare the upload. Nothing was saved and no space was taken; "
            "try again in a moment."
        ),
        "media.download_not_signed": (
            "We could not prepare the download. Nothing was taken from your allowance; "
            "try again in a moment."
        ),
        # ─── shoot_session · the session of a shoot's day (#341, 0150) ─────────
        "shoot_session.already_open": (
            "This shoot already has an open session. End it before starting another."
        ),
        "shoot_session.already_ended": "This session has already ended.",
        "shoot_session.event_out_of_window": (
            "The time of that record falls outside the session: it has to be between its "
            "start and now."
        ),
        "shoot_session.event_incomplete": (
            "That record is missing what identifies it: an alert carries its key and its "
            "severity, and a checklist mark its line and its state."
        ),
        "shoot_session.too_many_events": (
            "This session already has {limit} records, the maximum. End it and start another."
        ),
        # ─── preflight_video · Rodando's pre-flight video (#370) ───────────────
        "preflight_video.not_a_video": (
            "That file is not a video we can read: record it with Rodando or upload an "
            "MP4, MOV or WebM."
        ),
        "preflight_video.too_big": (
            "The video is larger than {max_mb} MB. Record it from Rodando, which asks for "
            "720p, or trim it."
        ),
        "preflight_video.too_long": (
            "The video is longer than {seconds} seconds. Record a short turn around the "
            "take-off point."
        ),
        "preflight_video.too_many": (
            "This session already has {max} videos. Remove one before uploading another."
        ),
        "preflight_video.bad_frame": (
            "One of the frames is not a small image: it has to be a JPEG or WebP of at "
            "most {max_px} px and {max_kb} KB."
        ),
        "preflight_video.too_many_frames": "More than {max} frames came with the video.",
        "preflight_video.not_this_flight": (
            "That video belongs to a session of another shoot and cannot be linked to this flight."
        ),
        # ─── shoot_session · Rodando's tower (#372, 0158) ───────────────────────
        "shoot_session.message_incomplete": (
            "That message is missing what identifies it: an alert carries its type (and "
            "its text when it is «other»), and a chat line its text."
        ),
        "shoot_session.message_too_long": (
            "That text is longer than {limit} characters. Shorten it and send it again."
        ),
        "shoot_session.too_many_messages": (
            "This session already has {limit} messages, the maximum. End it and start another."
        ),
        "shoot_session.voice_note_empty": (
            "No audio arrived. Hold the button down while you speak."
        ),
        "shoot_session.voice_note_too_long": (
            "The voice note is longer than {seconds} seconds. Record a shorter one."
        ),
        "shoot_session.voice_note_format": "We cannot keep that audio format.",
        "shoot_session.voice_note_expired": (
            "This note's audio was deleted after {days} days, as the privacy policy says. "
            "What was said is still in the log if it was transcribed."
        ),
        # ─── shoot_session · sharing an answer of «Preguntar» (0160) ────────────
        "shoot_session.answer_not_yours": (
            "Only the person who asked can share that answer with the crew."
        ),
        "shoot_session.answer_not_from_rodando": (
            "That answer did not come from “Ask” in Rodando, so it cannot be shared with "
            "the crew from here."
        ),
        "shoot_session.answer_before_session": (
            "That answer is from before this session started. Ask again and share the new answer."
        ),
        "shoot_session.answer_too_long": (
            "That answer is longer than {limit} characters and does not fit in the tower. "
            "Ask something more specific and share that one."
        ),
        # ─── device_attest · the device proves itself (#261, carril C1) ───────
        # Wave 76, carril C1. TWO sentences and not one because the way out
        # differs: the first is fixed by installing the App Store build, the
        # second cannot be fixed from the phone at all. Neither says which of
        # Apple's seven checks failed — that goes to the log, which is the same
        # line `device_link` draws between what the operator may know and what
        # the caller may not.
        "device_attest.required": (
            "This studio only links phones that can prove they are running the Aerset "
            "app. Install it from the App Store and scan the code again."
        ),
        "device_attest.refused": (
            "We could not confirm that this device is running the Aerset app, so it has "
            "not been linked. Install it from the App Store and scan the code again."
        ),
        "device_attest.key_bound": (
            "The proof this device presented is already associated with another linked "
            "phone, so it has not been linked. Scan the code again from the Aerset app "
            "on the phone you want to link."
        ),
        # --- billing · payments and the subscription, when Stripe is missing or does not answer ---
        "billing.not_configured": ("Billing is not set up yet"),
        "billing.plan_not_published": ("That plan is not yet available to buy"),
        "billing.storage_addon_not_published": ("Extra storage is not available to buy yet"),
        "billing.no_payment_url": ("Stripe did not return a payment link"),
        "billing.storage_addon_change_refused": (
            "Stripe did not accept the change; nothing has been charged"
        ),
        "billing.checkout_failed": (
            "We could not open the payment page. Try again; if it keeps happening, write to us and tell us when it was."
        ),
        "billing.checkout_failed_with_reference": (
            "We could not open the payment page. Try again; if it keeps happening, write to us and tell us when it was. Reference: {reference}."
        ),
        "billing.no_subscription": ("There is no subscription to manage yet"),
        "billing.private_preview": ("Aerset is in private preview: it cannot be purchased yet"),
        "billing.founders_exhausted": (
            "The places in the founders' offer have just run out. Try again and you will see the list price."
        ),
        # --- catalog · the equipment catalogue: records and proposals ---
        "catalog.no_such_model": ("That model does not exist"),
        "catalog.no_photo": ("This model has no photo"),
        "catalog.no_3d_model": ("This model has no 3D model"),
        "catalog.already_listed": (
            "“{name}” is already in the catalogue: you can use it right away."
        ),
        "catalog.already_proposed": (
            "You have already proposed that model and it is in the queue."
        ),
        # --- stored_file · a file the row names and storage no longer has ---
        "stored_file.document_missing": (
            "This document's file is not in storage: the record points to something that no longer exists. We have made a note of it; the rest of the record is still correct and you can upload the file again."
        ),
        "stored_file.flight_thumbnail_missing": (
            "This file's thumbnail is not in storage: the row points to something that no longer exists. We have made a note of it; the rest of the flight is still correct."
        ),
        "stored_file.voice_note_missing": (
            "This note's audio is not in storage: the row points to something that no longer exists. We have made a note of it; the rest of the log is still correct."
        ),
        "stored_file.preflight_frame_missing": (
            "This frame is not in storage: the row points to something that no longer exists. We have made a note of it; the reading of the video stays the same."
        ),
        "stored_file.flight_photo_missing": (
            "This photo's file is not in storage: the row points to something that no longer exists. We have made a note of it; the rest of the flight is still correct."
        ),
        "stored_file.catalog_photo_missing": (
            "This model's photo is not in storage: the record points to a file that no longer exists. We have made a note of it; the rest of the record is still correct."
        ),
        "stored_file.catalog_model_missing": (
            "This record's 3D model is not in storage: the record points to a file that no longer exists. We have made a note of it; the rest of the record is still correct."
        ),
        # --- support · what the studio tells the team ---
        "support.already_open": (
            "You have already written to us about that and we have not looked at it yet. We are on it."
        ),
        "support.no_such_thread": ("That thread does not exist"),
        # --- job_board · the community board: postings and applications ---
        "job_board.no_such_posting": ("We could not find that posting."),
        "job_board.no_such_open_posting": ("We could not find that open posting."),
        "job_board.no_such_published_posting": ("We could not find that published posting."),
        "job_board.published_is_frozen": (
            "A published posting is not edited: it is closed and another one is published. Whoever applied did so on the strength of what this one said, and changing it underneath would leave their application talking about a different job."
        ),
        "job_board.own_posting": (
            "This posting is published by your own studio, so there is nobody to notify."
        ),
        "job_board.already_applied": ("You had already applied to this posting."),
        "job_board.no_such_application": ("We could not find that application."),
        "job_board.application_of_another_studio": (
            "This application answers a posting from another studio."
        ),
        "job_board.only_the_applicant_withdraws": (
            "Only the person who applied can withdraw their application."
        ),
        "job_board.applicant_withdrew": ("The person who applied has withdrawn their application."),
        "job_board.application_not_alive": (
            "That application is no longer active: it was withdrawn or declined."
        ),
        "job_board.already_accepted": ("You had already accepted this application."),
        # --- assistant · a conversation that is not yours ---
        "assistant.not_your_conversation_ask": (
            "That conversation belongs to someone else: you can read it, but to ask a question open a new one."
        ),
        "assistant.not_your_conversation_read": (
            "That conversation belongs to someone else: you can only read it."
        ),
        # --- permit · the global catalogue is not edited from a studio ---
        "permit.global_rules_are_read_only": ("The rules of the global catalogue are not edited"),
        # --- credential · revoking the app's or the extension's credential ---
        "credential.review_demo_link": (
            "This is the review demonstration link: it is revoked from the studio in the browser, not from a phone."
        ),
        "credential.not_yours": (
            "That credential belongs to someone else in the studio. You can revoke your own; anyone else's is for whoever administers the studio."
        ),
        # --- briefing · the drone briefing by coordinates and date (#585) ---
        "briefing.date_out_of_range": (
            "The briefing date has to be between yesterday and the next {days} days."
        ),
        # --- api_key · the read-only API key for third parties (#585) ---
        "api_key.invalid": (
            "The API key is not valid, has expired, has been revoked or its studio no longer recognises it."
        ),
        "api_key.scope_missing": ("This API key is not allowed to make this request."),
        "api_key.too_many": (
            "This studio already has {count} active API keys, which is the maximum. Revoke one you do not use to create another."
        ),
        "api_key.briefings_exhausted": (
            "This studio has used this month's {count} drone briefings by API key. The counter resets on the 1st, or you can upgrade your plan."
        ),
        "api_key.briefings_ceiling": (
            "This studio has used this month's {count} drone briefings by API key, which is the ceiling of the {plan} plan. The counter resets on the 1st; if you regularly need more, write to us."
        ),
        "api_key.capability_required": (
            "The studio API and its MCP are not included in this studio's plan. They are a Productora feature."
        ),
        "api_key.scope_unknown": ("“{scope}” is not an API key scope that exists."),
        "api_key.scopes_empty": ("An API key needs at least one scope."),
        "api_key.expiry_past": ("The key's expiry has to be a date in the future."),
        "api_key.cursor_invalid": (
            "The pagination cursor is not valid: ask for the first page again."
        ),
        "rate.api_key_studio": (
            "Too many requests in a row with this key. This is not a plan limit: wait {seconds} s."
        ),
        # --- webhook · the studio API's signed webhooks (#294) ---
        "webhook.url_invalid": ("The webhook address is not a valid address."),
        "webhook.url_not_https": ("The webhook address has to start with https://."),
        "webhook.url_private": (
            "The webhook address points to an internal or private network, and only public internet addresses are called."
        ),
        "webhook.url_unresolvable": (
            "The name in the webhook address could not be resolved. Check that it exists."
        ),
        "webhook.events_invalid": ("Choose at least one event, and one that exists."),
        "webhook.too_many": (
            "This studio already has {count} webhooks, which is the maximum. Delete one you do not use to create another."
        ),
        "webhook.disabled": ("This webhook is disabled. Enable it again before sending it events."),
        "platform.ai_paused": (
            "Artificial intelligence is temporarily paused across the platform. This is not a limit of your plan: try again in a while."
        ),
        "platform.ai_budget_spent": (
            "The platform has used up its artificial intelligence budget for today. This is not a limit of your plan: try again tomorrow."
        ),
        "quota.places_exhausted": (
            "You have used this month's {count} place searches. The counter resets on the 1st."
        ),
        "quota.too_many_at_once": (
            "You already have {count} requests running. Wait for one to finish before starting another."
        ),
        # --- lightwake_link · the studio's key to its Lightwake space (#616) ---
        "lightwake_link.rejected": (
            "Lightwake does not accept this key. Check that it was made by an owner of the space and paste it again."
        ),
        "lightwake_link.malformed": (
            "That does not look like a Lightwake key: it starts with lws_. Paste only the key, with no spaces or quotes."
        ),
        "lightwake_link.unavailable": (
            "This server cannot store keys for other products yet. Write to us and we will turn it on."
        ),
        "lightwake_link.silent": (
            "Lightwake did not answer and nothing was saved. Try again in a while."
        ),
        # --- ai_key · a studio's own AI provider key (#612) ---
        "ai_key.rejected": (
            "{provider} does not accept this key. Check it in its console and paste it again."
        ),
        "ai_key.malformed": (
            "That does not look like a {provider} key: paste only the key, with no spaces or quotes."
        ),
        "ai_key.unavailable": (
            "This server cannot store your own keys yet. Write to us and we will turn it on."
        ),
        "ai_key.turn_rejected": (
            "Your AI provider stopped accepting the saved key. Paste it again in Settings → AI; "
            "we did not use Aerset credits instead."
        ),
        "ai_key.turn_unavailable": (
            "We could not open your studio's saved AI key. Paste it again in Settings → AI; "
            "we did not use Aerset credits instead."
        ),
        "rate.api_key_briefing": (
            "Too many briefings in a row with this key. This is not a plan limit: wait {seconds} s."
        ),
        # --- storyboard · serving a frame when the watermark fails ---
        "storyboard.banner_not_ready": ("The banner could not be prepared for serving. Try again."),
        "storyboard.sketch_not_ready": ("The sketch could not be prepared for serving. Try again."),
        # --- rate · a pace cap, which is neither a fault nor a plan limit ---
        "rate.api_per_user": (
            "You are making a lot of requests in a row. This is neither a plan limit nor a fault: wait {seconds} s and carry on where you left off."
        ),
        "rate.live_socket_tickets": (
            "Too many reconnections in a row. The screen keeps updating in the meantime; try again in a moment."
        ),
        "rate.live_voice": (
            "Too many voice requests in a row. The system voice is used in the meantime."
        ),
        "rate.crew_alerts": (
            "Too many alerts in a row. The last one has already reached the crew."
        ),
        "rate.session_messages": (
            "Too many messages in a row. Wait a moment before sending another."
        ),
        "rate.shared_answers": (
            "Too many shared answers in a row. Wait a moment before sharing another."
        ),
        "rate.voice_notes": (
            "Too many voice notes in a row. Wait a moment before sending another."
        ),
        "rate.media_library": ("Too many requests to the library in a row. Wait a moment."),
        "rate.block_people": (
            "You have blocked or unblocked a lot of people in a row. Wait {seconds} s and try again."
        ),
        "rate.reclassify_spot": (
            "You have re-checked a lot of spots in a row. Wait a moment and try again."
        ),
    },
)

#: The 404s, in English. Issue **#226**.
#:
#: **The template is not the one that was there**, and that is the one place in
#: this catalogue where English moved too. `f"{resource} not found: {key}"` was a
#: LOG line that ended up in a customer's browser — with a class name inside it —
#: and there is no English reader with a baseline to protect, because until
#: today the product answered that sentence to everybody, Spanish readers
#: included. `str(exc)` still says exactly what it always said, so the log line
#: and every test of a message are untouched; what changed is what is SERVED.
#:
#: The nouns carry their article for the same reason the refusal labels do.
NOT_FOUND = NotFoundMessages(
    template="We could not find {resource}: {key}",
    nouns={
        # The media library (ADR-060, #383).
        "MediaLibrary": "the media library",
        "MediaItem": "that library file",
        "MediaUpload": "that upload",
        "StorageAddon": "the extra storage",
        "MediaFile": "that file",
        "Autor": "the author",
        "Boceto": "the sketch",
        "Banner": "the storyboard banner",
        "ChecklistItem": "the checklist line",
        "ChecklistTemplate": "the checklist template",
        "ChecklistTemplateItem": "the template line",
        "Client": "the client",
        "Conversación": "the conversation",
        "CrewMember": "the crew member",
        "Document": "the document",
        # A name of its own and not a synonym for the kit: the battery-health
        # route 404s a piece of kit that exists and is not a battery (0108).
        "Battery": "the battery",
        "Equipment": "the piece of kit",
        "ExtensionToken": "the extension credential",
        "ApiKey": "the API key",
        "WebhookEndpoint": "the webhook",
        "Flight": "the flight",
        "FlightContext": "the flight context",
        # The black box (#242/#243). See `es.py` for why there are four and not
        # three: the last one is a column and not a row, and it still needs a
        # word because a person reads that 404.
        "FlightImportJob": "the import",
        "FlightOperator": "the operator",
        "FlightPhoto": "the flight photo",
        "FlightMedia": "the photo or video matched to the flight",
        "FlightPilotSeries": "the pilot's own track",
        # Issue **#248**. See the Spanish for why `FlightShare` is ONE noun for the
        # four ways a link does not resolve.
        "FlightShare": "that link",
        "LightwakeHandoff": "that link",
        "LightwakeConnection": "that connection",
        "HistoryExport": "that export",
        "FlightTelemetry": "the flight telemetry",
        "Foto": "the photo",
        "Invitación": "the invitation",
        "Location": "the location",
        "MaintenanceLog": "the maintenance entry",
        "Notification": "the notice",
        "Occurrence": "the occurrence report",
        "PermitRequest": "the permit request",
        "PermitDraft": "the written request for that filing",
        "PermitRule": "the permit rule",
        "PortfolioPiece": "the portfolio piece",
        "Project": "the project",
        "Proyecto": "the project",
        "PublicPortfolio": "the public portfolio",
        "Repair": "the repair",
        "RepairPart": "the repair part",
        "Respuesta": "the answer",
        "Shoot": "the shoot",
        "ShootSession": "the shoot session",
        "PreflightVideo": "the pre-flight video",
        "PreflightVideoFrame": "the video frame",
        "SessionMessage": "the tower message",
        "ShootCrew": "the crew assignment",
        "Spot": "the spot",
        "Tenant": "the studio",
        "Track": "the track",
        "Viñeta": "the frame",
    },
)

#: Why a NOTAM is still on the list, or why it was set aside. Issue **#226**.
#:
#: **One sentence covers three different facts on purpose**, and it is the line a
#: translator would be tempted to «improve»: an `FL065`, a `1500FT AMSL` and a
#: missing item F all land here, because the caller does the same thing with all
#: three — keep the NOTAM and say the height could not be bounded. What they have
#: in common is that each needs the terrain elevation under the flight, and this
#: product does not guess it (`parse_level_m_agl`'s own docstring).
#:
#: `{schedule}` and `{floor}` are ENAIRE's own characters and are never
#: translated — the same frontier the mails draw around a document's title.
NOTAM = NotamMessages(
    period_incomplete="Validity period incomplete: kept.",
    period_before="The shoot ends before this NOTAM comes into force.",
    period_after="This NOTAM lapses before the shoot begins.",
    schedule_unreadable=(
        "Daily schedule «{schedule}»: we could not bound the hours, so it is kept."
    ),
    schedule_outside="Active only {schedule} UTC; the shoot's hours fall outside it.",
    floor_unreferenced=(
        "The NOTAM's floor {floor} cannot be compared with a height above ground: it "
        "depends on the elevation of the point. Kept."
    ),
    floor_above_flight="Its floor is at {floor_m} m AGL, above the shoot's {flight_m} m.",
    floor_quoted="«{floor}»",
    floor_absent="— not published —",
)


#: The board's projection: what is printed beside an archived paper. Issue
#: **#231** (the sentence) and **#226** (that it exists in two languages).
#:
#: **The reader here is the OFFERER and not the candidate**, which is what makes
#: this block worth its keep: the sentence describes somebody else's archive and
#: is read by whoever published the advert, so an English studio was reading in
#: Spanish what a candidate had on file. It is the last thing #231 left open in
#: writing.
#:
#: **It describes a FILE and never judges it.** «Has on file» and «does not
#: provide», never «meets», «complies», «is qualified» or «is in order»: that
#: would be asserting the legality of a third party's flight, which is rule #223
#: in its most expensive form. `test_job_board_messages.py` runs the English
#: sentences through the SAME catalogue `test_no_promises.py` uses, in both
#: languages.
#:
#: The slot names are the DOSSIER's — the long formal ones — and deliberately not
#: `forms.ts::documentKinds`'s short ones, which is exactly as far apart as the
#: two already are in Spanish. Making them agree in English only would be
#: crossing over in one language, which is worse than a divergence that is the
#: same on both sides.
JOB_BOARD = JobBoardMessages(
    slots={
        "PILOT:PILOT_TRAINING_A1_A3": "A1/A3 training",
        "PILOT:PILOT_COMPETENCE_A2": "A2 competence",
        "PILOT:RADIO_OPERATOR": "radio operator certificate",
        "PILOT:QUALIFICATION": "pilot qualification (unspecified)",
        "PILOT:INSURANCE": "public liability insurance",
        "PILOT:OPERATOR_REGISTRATION": "operator registration",
        "FLIGHT_PERMIT:STS_DECLARATION": "operational declaration (scenario unspecified)",
        "FLIGHT_PERMIT:STS_ES_01": "STS-ES-01 operational declaration",
        "FLIGHT_PERMIT:STS_ES_02": "STS-ES-02 operational declaration",
        "FLIGHT_PERMIT:STS_EU_01": "STS-EU-01 operational declaration",
        "FLIGHT_PERMIT:STS_EU_02": "STS-EU-02 operational declaration",
    },
    credential_absent="Provides no document on file in the {slot} slot",
    credential_no_expiry=(
        "Has a document on file in the {slot} slot, with no expiry date recorded ({provenance})"
    ),
    credential_with_expiry=(
        "Has a document on file in the {slot} slot which states it expires on {date}, {provenance}"
    ),
    provenance_confirmed="date confirmed by its holder",
    provenance_read="date read automatically off the document",
    provenance_typed="date typed in, unconfirmed",
)


#: The bell notice a finished DJI import leaves (#242, #243). See
#: `shapes.FlightImportMessages`, and the Spanish beside it, for why this one is
#: written in the language of the PERSON who uploaded the record rather than at
#: the default locale like the two notices that came before it.
OCCURRENCE = OccurrenceMessages(
    notice_title="An occurrence report has been written",
    notice_body=(
        "Somebody in your studio has filed an occurrence report and you are the one who handles it. Open it to read it in full: this notice carries neither who wrote it nor what it says."
    ),
    closed_title="Your occurrence report has been closed",
    closed_body=(
        "Whoever handles it has closed the report and written down the conclusion. Open it to read it."
    ),
)


#: The bell notice of a history export (#248). The import notice's twin at the
#: other end of the black box, in the language of the PERSON for the same
#: reason: `history_export_jobs.user_id` says who asked for it.
FLIGHT_EXPORT = FlightExportMessages(
    ready_title="Your export is ready",
    ready_body=(
        "We have packed up your {flights} flights. {tracks} of them carry a track: "
        "the rest were logged by hand or came from a CSV, which carry no "
        "telemetry. Download it from here; the file is kept for a few days and "
        "then deleted."
    ),
    failed_title="We could not prepare your export",
)


FLIGHT_IMPORT = FlightImportMessages(
    read_title="Flight record read",
    read_body=(
        "We have read “{filename}” and the proposal is ready. Pick the aircraft and "
        "confirm: you create the flight, the import does not."
    ),
    failed_title="We could not read the flight record",
    duplicate_title="That flight record had already been read",
    duplicate_body_flight=(
        "“{filename}” is the same record you imported before, and its flight is in "
        "your logbook. We did not ask DJI for anything again."
    ),
    duplicate_body_proposal=(
        "“{filename}” is the same record you uploaded before, and its proposal is "
        "still waiting for you to confirm the flight. We did not ask DJI for "
        "anything again."
    ),
)


#: What the papers of ONE flight say about themselves (#244, phase 3). See
#: `shapes.FlightPapersMessages`, and the Spanish beside it, for why one table
#: serves two renderers — the route, in the reader's language, and the flight
#: sheet, which is written in Spanish end to end.
#:
#: Every sentence is about what is ON RECORD and what a paper says about itself,
#: valued against the date of the flight. None of them says an operation was
#: permitted or that anybody was entitled to fly it (#223).
#: What each section of a flight's context does NOT tell you. Issue **#244**.
#:
#: Keyed by the values of `flight_context.ContextReason`, which is exactly what the
#: stored `flight_context.payload` carries — see the Spanish block for why the row
#: holds a key and never a sentence.
#:
#: **Not a translation of the Spanish word for word, and two of them say so.** The
#: NOTAM one has to state a measurement about a feed and then admit the size of
#: what it cannot state, and the weather one has to name a licence; both read as
#: contortions when carried across literally, so both were written again in English
#: rather than mapped. Same discipline `ConsentMessages` writes down for a sentence
#: somebody signs.
FLIGHT_CONTEXT = FlightContextMessages(
    reasons={
        "flight_context.no_track": (
            "This flight carries no usable position, so there is no path to cross with our sources."
        ),
        "flight_context.zones.unreachable": (
            "We could not reach ENAIRE's UAS zone service. That says nothing about what "
            "stood over the path: it says the query did not arrive."
        ),
        "flight_context.zones.published_today": (
            "These are the zones ENAIRE publishes TODAY, not the ones in force at the "
            "hour of the flight: its service publishes no validity period per zone, "
            "only the date each one was last updated."
        ),
        "flight_context.notam.not_retrievable_for_past_flights": (
            "ENAIRE's feed publishes only NOTAMs still in force, so for a flight that "
            "is over, all that can be recovered is what has not lapsed yet. What is "
            "here was in force at that hour; whatever expired in between is in no "
            "source we hold, and we cannot say how much that is."
        ),
        "flight_context.notam.unreachable": "We could not reach ENAIRE's NOTAM service.",
        "flight_context.protected_areas.unreachable": (
            "The lookup against MITECO's protected spaces failed, so this section "
            "states nothing in either direction."
        ),
        "flight_context.height.not_recorded": (
            "This flight's record carries no height column, so there is no flown height "
            "to put beside the limit of the point."
        ),
        "flight_context.height.aircraft_limit_not_recorded": (
            "The ceiling and the return height the aircraft had configured are in the "
            "record and our reader does not keep them, so that half is missing. The "
            "figure you see is our catalogue's, not the one the controller carried."
        ),
        "flight_context.terrain.unreachable": (
            "We could not obtain the ground elevation under the path, so floors "
            "referenced to sea level stay undecided."
        ),
        "flight_context.terrain.rate_limited": (
            "Too many elevations were asked for in a row and the terrain goes "
            "unconsulted. Nothing else in this context rests on that figure."
        ),
        "flight_context.terrain.obstacles_unreachable": (
            "We could not query the obstacles published beside the path. An empty list "
            "would not mean there was nothing either: ENAIRE surveys the ones around "
            "aerodromes."
        ),
        "flight_context.weather.not_contracted": (
            "We do not hold the weather of that day, and this is not a fault: this "
            "environment has no commercial Open-Meteo key, and the free service does "
            "not permit commercial use of what it returns. With the key in place, "
            "recomputing the context fills this section in."
        ),
        "flight_context.weather.unreachable": ("We could not reach Open-Meteo's weather service."),
        "flight_context.weather.day_not_published": (
            "The weather service publishes nothing yet for the hours of this flight. "
            "A very recent flight may fill in when the context is recomputed later on."
        ),
        "flight_context.weather.beyond_the_window": (
            "The weather of that day is gone: the weather service keeps about two "
            "months back and this flight is older. Recomputing the context does not "
            "change that; the rest of the flight sheet is complete."
        ),
        "flight_context.weather.rate_limited": (
            "Our own cap on calls to the weather service was reached, so we did not "
            "ask this time. It is not an Open-Meteo outage: wait a moment and "
            "recompute the context."
        ),
        "flight_context.kp.unreachable": "We could not reach the Kp index archive.",
        "flight_context.kp.day_not_published": (
            "The Kp index archive publishes no three-hour interval covering this flight."
        ),
        "flight_context.window.hours_not_recorded": (
            "This flight has no hours recorded, so the window evaluated is the whole "
            "local day. Recording them is what narrows the NOTAM list."
        ),
    },
)


FLIGHT_PAPERS = FlightPapersMessages(
    papers={
        "flight_papers.as_of": (
            "Everything below is valued against the date of the flight, {date}, and not "
            "against today: an insurance policy that is good today did not cover a flight "
            "last year."
        ),
        "flight_papers.pilot.not_named": (
            "The flight records no pilot, so there is no crew file to cross the documents against."
        ),
        "flight_papers.pilot.no_match": (
            "The name recorded on the flight, “{name}”, matches no crew file of this studio: "
            "that person's documents, if there are any, are not on record here."
        ),
        "flight_papers.pilot.ambiguous": (
            "The name recorded on the flight, “{name}”, matches {count} crew files. We do not "
            "pick one: until somebody says which it was, we attribute documents to none of "
            "them."
        ),
        "flight_papers.pilot.matched": (
            "Documents on record in the name of {name}, the crew file matching the name "
            "recorded on the flight, valued against the date of the flight."
        ),
        "flight_papers.pilot.matched_without_papers": (
            "No document in the name of {name} is on record in Aerset for the date of this "
            "flight. They may hold them and never have uploaded them."
        ),
        "flight_papers.operator.account_holder": (
            "The flight goes under the account holder, {name}, which is what the studio's "
            "settings record."
        ),
        "flight_papers.operator.foreign": (
            "This flight's shoot goes under the operator {name}, and their documentation is "
            "not in Aerset: what is on record here is the account holder's and does not "
            "cover this flight."
        ),
        "flight_papers.operator.unknown": (
            "The studio's settings record no operator name, so this sheet does not state one."
        ),
        "flight_papers.aircraft.matched": (
            "The aircraft of the flight is {name}, as the studio's inventory records it."
        ),
        "flight_papers.aircraft.serial_differs": (
            "The serial number the flight record carries, {log}, is not the one on record in "
            "the inventory, {inventory}. It may be another airframe, or an inventory row "
            "nobody updated: check it yourself, we only show it."
        ),
        "flight_papers.aircraft.missing": (
            "This flight's aircraft is no longer on record in the studio's inventory."
        ),
        "flight_papers.shoot.none": (
            "This flight hangs off no shoot. A test flight or a practice flight is a real "
            "flight, and it does not have to have a shoot behind it."
        ),
        "flight_papers.shoot.linked": (
            "The flight hangs off the “{project}” shoot of {date}, which is where the client "
            "and the procedures below come from."
        ),
        "flight_papers.shoot.gone": (
            "The flight pointed at a shoot that is no longer on record, so there is no client "
            "and no procedure to link to."
        ),
        "flight_papers.permits.no_shoot": (
            "With no shoot there is nothing for the engine to compute: it evaluates a shoot "
            "with its point, its time and its aircraft, and a loose flight has none of that "
            "written down."
        ),
        "flight_papers.permits.computed": (
            "Requirements the engine computes today for that shoot ({count}), with the "
            "documents on record valued against the date of the flight. It is what the "
            "catalogue says is asked for, not a ruling about this flight."
        ),
        "flight_papers.storyboard.none": ("No storyboard is on record for this shoot's project."),
        "flight_papers.storyboard.present": (
            "This shoot's project has a storyboard: {frames} frames, {here} of them recorded "
            "against this shoot."
        ),
        "flight_papers.document.valid": "on record as valid until {date}",
        "flight_papers.document.expired": "by what is on record, it expired on {date}",
        "flight_papers.document.unverified": (
            "its expiry date is not on record: we cannot say what validity it had that day"
        ),
        "flight_papers.document.unconfirmed": " (date read by OCR, unconfirmed)",
        "flight_papers.insurance.valid": "on record as running until {date}",
        "flight_papers.insurance.expired": (
            "by what is on record, it ran out on {date}, before this flight"
        ),
        "flight_papers.insurance.unknown": ("no end date is on record, so we say nothing about it"),
    },
    sheet={
        "flight_sheet.profile.caption": (
            "Highest point drawn {top} m above the take-off point, across {minutes} min of flight."
        ),
        "flight_sheet.profile.footnote": (
            "The profile is drawn from the record's own telemetry, decimated so it can be "
            "drawn. The height is above the take-off point and not above sea level."
        ),
        "flight_sheet.events.none": "This flight's record left no events behind.",
        "flight_sheet.events.more": (
            "And {count} further events that do not fit on this sheet. The whole list is in "
            "the flight's replay."
        ),
        "flight_sheet.severity.info": "Fact",
        "flight_sheet.severity.warning": "Notice",
        "flight_sheet.severity.serious": "Serious",
        "flight_sheet.papers.footnote": (
            "This is what is on record as uploaded to Aerset and what those papers say "
            "about themselves, valued against the date of the flight. Nobody has verified it "
            "and it certifies nothing about this flight."
        ),
        "flight_sheet.context.missing": (
            "This flight's context has not been computed, so this sheet does not state it."
        ),
    },
)


#: Where each figure of the fleet panel comes from (#245, phase 4). Composed by
#: `GET /v1/flights/stats` in the language of whoever asked; the key travels
#: beside the sentence so a screen can place each footnote without reading it.
#:
#: Every one is about OUR STORAGE and OUR SOURCES: what a migration keeps, what
#: only an import brings, what is grouped by a serial because there is no row to
#: point at. Not one of them says anything about anybody's flight (#223). No
#: figures inside them, deliberately: the browser draws those with `@numbers`, and
#: a number formatted on the server skips the one place that knows a Spanish
#: decimal carries a comma (#178).
FLIGHT_STATS = FlightStatsMessages(
    notes={
        "flight_stats.travelled.only_where_context_is_computed": (
            "No column stores how far a flight travelled: it is worked out when the flight is "
            "crossed with our sources, and that crossing is asked for one flight at a time. So "
            "this total covers only the flights whose context has already been computed, and "
            "the coverage block says how many of how many that is."
        ),
        "flight_stats.speed.not_stored": (
            "No column stores speed: it lives inside each flight's compressed telemetry, which "
            "is opened one flight at a time. So this panel leaves a gap rather than printing a "
            "number nobody measured; flight by flight it is on the replay."
        ),
        "flight_stats.maxima.imported_only": (
            "Height above the take-off point and distance from that point are brought only by "
            "a flight imported from a record. A hand-typed flight does not carry them, and "
            "nothing fills them in here."
        ),
        "flight_stats.duration.zero_is_not_a_short_flight": (
            "A flight whose duration is zero is not a short flight: it is a flight nobody wrote "
            "a duration on, which is how the row starts. That is why it is in neither the "
            "banding nor the average."
        ),
        "flight_stats.hour.only_with_a_start_time": (
            "The time-of-day banding counts only flights with a start time written on them, and "
            "the hour is the flight's own local hour exactly as it was written."
        ),
        "flight_stats.battery.by_serial": (
            "Batteries are grouped by the serial number the flight record left behind, which is "
            "not the same thing as a row in the inventory. Where that number matches a "
            "registered battery, the panel says which one; where it does not, the group still "
            "exists and stays without a row."
        ),
        "flight_stats.home.from_the_track_or_the_place": (
            "Take-off points come from the first point of the track where the flight's context "
            "has been computed, and from the place written on the flight where it has not. The "
            "trace does not come out of here: only the one-kilometre cell each flight started "
            "in."
        ),
        "flight_stats.pilot.by_folded_name": (
            "Minutes per pilot are grouped by the name written on each flight, folded the same "
            "way a flight's papers fold it: accents and case do not matter, the order of the "
            "surnames does. Where that name matches two crew records, neither is picked."
        ),
        "flight_stats.range.clamped": (
            "The window asked for is wider than the one this panel adds up, so what comes back "
            "is the trimmed window. The dates it carries are the ones that were added up."
        ),
        "flight_stats.range.empty": (
            "The two dates asked for leave the window inside out, so it contains no day at all "
            "and every figure comes back empty."
        ),
    },
)


# ---------------------------------------------------------------------------
# A battery's health, and what its owner is told (#245, migration 0108)
# ---------------------------------------------------------------------------
BATTERY_HEALTH = BatteryHealthMessages(
    notices={
        "battery.cell_deviation_title": "Cells out of balance: {name}",
        "battery.cell_deviation_body": (
            "On its last flight ({date}) this pack's cells drifted {deviation} V apart, "
            "over the {threshold} V we warn at. That figure is not off a datasheet: it "
            "comes from measuring 35 real flights, whose worst spread was 0.070 V. Check "
            "the pack before the next shoot and retire it if it climbs again."
        ),
        "battery.health_title": "Capacity falling: {name}",
        # A sentence of its own for the cycles, for the reason written in `es.py`:
        # when the record did not carry them a WORD goes there, not a number.
        "battery.health_body": (
            "This pack holds {health}% of its designed capacity ({full} of {designed} mAh) "
            "and we warn below {threshold}%. Counted cycles: {cycles}. What no longer adds "
            "up is the endurance you plan this aircraft's flights against: budget for less "
            "airborne time, or replace it."
        ),
        # What to call it in the warning when the inventory row has neither brand
        # nor model written down. **No model is invented**: the serial is what is
        # physically stuck on the pack.
        "battery.cycles_unknown": "unknown",
        "battery.unnamed": "Battery {serial}",
    },
)


# ---------------------------------------------------------------------------
# The FLEET warnings, and where each threshold comes from (#249, phase 7)
# ---------------------------------------------------------------------------
#
# See the Spanish block for the reasoning. What matters here: the cycle threshold
# is the one figure of this feature that is NOT measured on our own fleet, and the
# sentence says so rather than presenting it as ours.
FLEET_ALERTS = FleetAlertMessages(
    notices={
        "fleet_alert.firmware_title": "Two {model} on different firmware",
        "fleet_alert.firmware_body": (
            "In the most recent imported record of each one, these aircraft of the same "
            "model report different firmware versions: {units}. That is what each flight "
            "controller declared about itself, not a check of ours, and we do not know "
            "which version the manufacturer asks for on this model. What is on record is "
            "that they do not match."
        ),
        "fleet_alert.cycles_title": "Cycles counted: {name}",
        "fleet_alert.cycles_body": (
            "This pack's most recent record ({date}) counts {cycles} charge cycles, above "
            "the {threshold} at which we warn. That threshold does not come from our own "
            "measurements: the packs we have read do not go past {measured_max} cycles and "
            "the catalogue holds no manufacturer's service life, so it is a conservative "
            "figure written by hand. The figure we HAVE measured is the capacity: {health}."
        ),
        "fleet_alert.cycles_health_known": "the pack gives {health} % of its designed capacity",
        "fleet_alert.cycles_health_unknown": (
            "the record carries only one of the two capacities, so it cannot be computed"
        ),
        "fleet_alert.import_gap_title": "Hours typed by hand: {name}",
        "fleet_alert.import_gap_body": (
            "This aircraft has {typed} flights typed by hand since its last imported "
            "record, which is from {last} ({days} days ago). The hours its logbook adds up "
            "come from what a person typed and not from what the aircraft measured, and its "
            "next service date is computed from those hours. If you kept the records of "
            "those flights, import them."
        ),
        "fleet_alert.import_gap_never": (
            "This aircraft has {typed} flights typed by hand and no imported record at all. "
            "The hours its logbook adds up come from what a person typed and not from what "
            "the aircraft measured, and its next service date is computed from those hours. "
            "If you kept the records of those flights, import them."
        ),
        "fleet_alert.unnamed": "Aircraft {serial}",
    },
)


# ---------------------------------------------------------------------------
# What is said about a pilot's logged flying (#249, phase 7)
# ---------------------------------------------------------------------------
#
# The destination form is in all four: «per the flights on record». Never a
# sentence about whether somebody may fly.
TRAINING = TrainingMessages(
    notices={
        "training.currency_title": "{pilot}: flights on record over {window} days",
        "training.currency_body": (
            "Per the flights on record in this studio, {pilot} has {minutes} minutes across "
            "{flights} in the last {window} days, below the {threshold} minutes this product "
            "takes as a reference while the studio has not set its own. That is what our logbook says and nothing more: "
            "flights that person made elsewhere are not on record here, and we do not know "
            "what your operations manual asks for. The decision is the operator's."
        ),
        "training.currency_pilot_title": "Your flights on record over {window} days",
        "training.currency_pilot_body": (
            "Per the flights on record under your name at {studio}, you have {minutes} "
            "minutes across {flights} in the last {window} days, below the {threshold} "
            "reference minutes. That is what that logbook says: "
            "anything you flew outside it is not on record there. If the figure looks "
            "wrong, tell the operator."
        ),
        "training.no_flights": "no flights",
        "training.one_flight": "1 flight",
        "training.many_flights": "{count} flights",
        "training.unnamed_pilot": "a pilot with no name on record",
    },
)


# ---------------------------------------------------------------------------
# A place you already fly from (#249, phase 7, the community box)
# ---------------------------------------------------------------------------
# Why a job-board advert reached somebody (#231, F3)
# ---------------------------------------------------------------------------
#
# Every sentence restates a CRITERION that person wrote and a FACT the advert
# published, and nothing else. Not a word about whether that flight is legal,
# whether they may fly it or what the norm asks of them: the bell is the surface
# where a verdict about a third party's flight would be believed most easily
# (#223).

JOB_MATCH = JobMatchMessages(
    notices={
        "job_match.region": "It is in {region}, one of the regions you asked for.",
        "job_match.operation_type": (
            "It is a {operation_type} operation, one of the types you asked for."
        ),
        "job_match.night": "It is a night shoot and you did not rule nights out.",
        "job_match.notice": (
            "The shoot is on {date} and you asked for at least {days} days' notice."
        ),
        "job_match.any": "You narrowed nothing: every open advert reaches you.",
        "job_match.blocked_region": (
            "It is in {region}, which is not among the regions you asked for."
        ),
        "job_match.blocked_operation_type": (
            "You asked for specific operation types and this advert is none of them."
        ),
        "job_match.blocked_night": ("It is a night shoot and you asked not to hear about nights."),
        "job_match.blocked_notice": (
            "The shoot is on {date} and you asked for at least {days} days' notice."
        ),
        "job_match.blocked_off": "Your job-board alert is switched off.",
        "job_match.blocked_not_published": "The advert is not taking applications.",
        "job_match.blocked_own": "The advert belongs to your own studio.",
    },
)


# ---------------------------------------------------------------------------
#
# Not one word about the place, only the count of our own rows: the airspace is
# classified when the spot is SAVED, and the sentences say so.

# ---------------------------------------------------------------------------
# What a route recorded on the phone is called (wave 69)
# ---------------------------------------------------------------------------
#
# STORED in `spot_tracks.name` and read back on the spot's sheet. The date is ISO
# in both languages: this is a name that gets sorted in a list, not a date on a
# screen. See `shapes.RecordedTrackMessages`.
RECORDED_TRACK = RecordedTrackMessages(
    labels={
        "recorded_track.default_name": "Recorded route {date}",
    },
)


SPOT_SUGGESTIONS = SpotSuggestionMessages(
    notices={
        "spot_suggestion.title": "A place you already fly from: {flights} take-offs on {days} days",
        "spot_suggestion.body": (
            "Between {first} and {last} there are {flights} take-offs of yours on record around "
            "{point}, on {days} different days. {height} No community spot is on record within "
            "{spot_radius} m, and none of your own locations within {location_radius} m. This is "
            "a count of your logbook and says nothing about the place: if you upload it as a "
            "spot, the point's airspace is classified on saving and the spot is signed by you."
        ),
        "spot_suggestion.height_known": (
            "The highest on record there is {height} m above the take-off point."
        ),
        "spot_suggestion.height_unknown": "None of those flights carries a height on record.",
    },
)


# ---------------------------------------------------------------------------
# What the assistant reads about the flight in front of it (#249, phase 7)
# ---------------------------------------------------------------------------
#
# These notes travel INSIDE the `flight_lookup` result, so the model reads them as
# DATA — the same status as `corpus_status` in `search_regulation`.
AGENT_FLIGHT = AgentFlightMessages(
    notes={
        "agent.flight.voice": (
            "Describe what the record measured and what is on record in our sources. Do not "
            "judge the flight or whoever flew it, and do not rule on its lawfulness: the "
            "competent authority decides that with the file in front of them, not this "
            "record."
        ),
        "agent.flight.several_matches": (
            "Several flights of this studio match that description. Ask which of the ones "
            "in `matches` before answering; do not pick one yourself."
        ),
        "agent.flight.no_match": (
            "No flight of this studio matches that description. Say so, and offer the "
            "recent flights that are on record."
        ),
        "agent.flight.times_are_as_annotated": (
            "Each event's clock time is its offset added to the start time written on the "
            "flight, which is the local time exactly as whoever logged it wrote it down."
        ),
        "agent.flight.no_start_time": (
            "This flight has no start time on record, so events carry minutes and seconds "
            "from take-off rather than a clock time. Say so if you are asked about an hour."
        ),
        "agent.flight.typed_flight": (
            "This flight was typed by hand: there is no aircraft record behind it, so there "
            "is no telemetry, no events and none of the maxima a record measures."
        ),
        "agent.flight.no_telemetry": (
            "This flight has its events on record but not its telemetry, so there is no "
            "battery percentage and no speed to quote at any instant."
        ),
        "agent.flight.events_truncated": (
            "This flight has {total} events on record and {shown} are listed here. The "
            "warnings and the mode changes were kept and the least severe ones were "
            "trimmed, so do not count anything from this list."
        ),
        "agent.flight.context_not_computed": (
            "This flight's context — zones, NOTAM, protected areas, height, terrain, "
            "weather and Kp — has not been computed, so this sheet says nothing about them. "
            "Do not fill that in from your own knowledge: say it has not been computed and "
            "that it is requested from the flight sheet."
        ),
        "agent.flight.context_sections": (
            "Every context section carries `available` and, when it is false, the reason it "
            "could not be consulted. Repeat that reason as it is: a section that could not "
            "be consulted is not an empty section, and «not on record» is not «there is "
            "none»."
        ),
    },
)


# ---------------------------------------------------------------------------
# Why these conditions are worth a second look (#236, the last bite)
# ---------------------------------------------------------------------------
#
# Written as English and not translated word by word, the discipline the rest of
# this file follows. Two things that are deliberately NOT symmetrical with the
# Spanish and have their reason here:
#
#   - «vuela, pero…» becomes «still flyable, but…» and never «you can fly, but…».
#     The English of #223 forbids a product sentence that tells a person they may
#     fly, and the Spanish original is an imperative — «vuela» — which is a
#     different act. The honest English of an imperative here is an adjective.
#   - «está protegido contra el agua» becomes «is sealed against water». The
#     Spanish is about a machine and survives the sweep for that reason
#     (`test_no_promises.py` narrowed the pattern to the second person on
#     purpose); saying «protected» in English would put the product one edit away
#     from a sentence about a PERSON being protected.

FLIGHT_CONDITIONS = FlightConditionMessages(
    notes={
        "flight_conditions.gusts.stop_named": (
            "Gusts of {value} m/s, above the {limit} m/s your {craft} withstands."
        ),
        "flight_conditions.gusts.stop_own": (
            "Gusts of {value} m/s, above the {limit} m/s your aircraft withstands."
        ),
        "flight_conditions.gusts.stop_generic": (
            "Gusts of {value} m/s, above the {limit} m/s a typical multirotor withstands."
        ),
        "flight_conditions.gusts.caution_own": (
            "Gusts of {value} m/s ({share} of its limit). They are what upsets the gimbal, "
            "more than sustained wind."
        ),
        "flight_conditions.gusts.caution_generic": (
            "Gusts of {value} m/s. They are what upsets the gimbal, more than sustained wind."
        ),
        "flight_conditions.wind.stop_named": (
            "Sustained wind of {value} m/s, above the {limit} m/s your {craft} resists."
        ),
        "flight_conditions.wind.stop_own": (
            "Sustained wind of {value} m/s, above the {limit} m/s your aircraft resists."
        ),
        "flight_conditions.wind.stop_generic": (
            "Sustained wind of {value} m/s, above the usual limit of {limit} m/s."
        ),
        "flight_conditions.wind.caution_named": (
            "Wind of {value} m/s, {share} of your {craft}'s {limit} m/s: still flyable, "
            "but with no room for a gust."
        ),
        "flight_conditions.wind.caution_own": (
            "Wind of {value} m/s, {share} of your aircraft's {limit} m/s: still flyable, "
            "but with no room for a gust."
        ),
        "flight_conditions.wind.caution_generic": (
            "Wind of {value} m/s: still flyable, but it costs battery and it shows in the shots."
        ),
        "flight_conditions.rain.stop": (
            "{value}% chance of rain. Almost no camera drone is sealed against water."
        ),
        "flight_conditions.rain.caution": "{value}% chance of rain. Have a plan B.",
        "flight_conditions.visibility.stop": (
            "Visibility of {value} km. Keeping the aircraft in sight, which VLOS flight "
            "demands, stops being realistic."
        ),
        "flight_conditions.visibility.caution": (
            "Visibility of {value} km, below the 5 km the STS-02 scenario requires as a minimum."
        ),
        "flight_conditions.cold.named": (
            "{value} °C, below your {craft}'s minimum of {limit} °C: batteries lose "
            "capacity. Carry them warm."
        ),
        "flight_conditions.cold.own": (
            "{value} °C, below your aircraft's minimum of {limit} °C: batteries lose "
            "capacity. Carry them warm."
        ),
        "flight_conditions.cold.generic": ("{value} °C: batteries lose capacity. Carry them warm."),
        "flight_conditions.heat.named": (
            "{value} °C, above your {craft}'s maximum of {limit} °C: keep an eye on "
            "batteries and motors."
        ),
        "flight_conditions.heat.own": (
            "{value} °C, above your aircraft's maximum of {limit} °C: keep an eye on "
            "batteries and motors."
        ),
        "flight_conditions.heat.generic": (
            "{value} °C: keep an eye on battery and motor temperature."
        ),
        "flight_conditions.wind_aloft.stop_named": (
            "Wind of {value} m/s at {height} m, above the {limit} m/s your {craft} withstands."
        ),
        "flight_conditions.wind_aloft.stop_own": (
            "Wind of {value} m/s at {height} m, above the {limit} m/s your aircraft withstands."
        ),
        "flight_conditions.wind_aloft.stop_generic": (
            "Wind of {value} m/s at {height} m, above the usual limit of {limit} m/s."
        ),
        "flight_conditions.wind_aloft.caution_named": (
            "Wind of {value} m/s at {height} m, close to the {limit} m/s of your {craft}: "
            "it blows harder up there than where you take off."
        ),
        "flight_conditions.wind_aloft.caution_own": (
            "Wind of {value} m/s at {height} m, close to the {limit} m/s of your aircraft: "
            "it blows harder up there than where you take off."
        ),
        "flight_conditions.wind_aloft.caution_generic": (
            "Wind of {value} m/s at {height} m: it blows harder up there than where you "
            "take off, and the way back is flown against it."
        ),
        "flight_conditions.shear.caution": (
            "At {height} m the wind blows {value} m/s harder than at 10 m: it cannot be "
            "felt from the ground. Our own measured threshold, not a regulatory one."
        ),
    },
)


#: The viability of a shoot: why each layer is in its state. Issue **#278**.
#: Every sentence names WHICH source says it and never grants a permission (#223).
VIABILITY = ViabilityMessages(
    joiner=", ",
    decimal_mark=".",
    fact_weight="the weight of the aircraft",
    fact_class_marking="the EASA class marking",
    factor_wind="wind",
    factor_gusts="gusts",
    factor_rain="rain",
    factor_visibility="visibility",
    factor_cold="cold",
    factor_heat="heat",
    factor_wind_aloft="wind at flight height",
    factor_shear="wind shear",
    use_residential="residential",
    use_commercial="commercial",
    use_industrial="industrial",
    use_public_services="public-service",
    use_agriculture="agricultural",
    use_unpublished="unpublished-use",
    paperwork_impediment="Our catalogue marks an impediment for the operation as planned: {names}.",
    paperwork_refused="Recorded as refused in your records: {names}.",
    paperwork_late=(
        "Not filed, and the lead time in our catalogue no longer fits before the shoot "
        "date: {names}."
    ),
    paperwork_pending="Not filed: {names}. The first deadline in our catalogue falls on {date}.",
    paperwork_pending_undated="Not filed: {names}.",
    paperwork_awaiting="Filed, with no answer on record: {names}.",
    paperwork_no_aircraft=(
        "No aircraft assigned: the paperwork is worked out for the most restrictive case."
    ),
    paperwork_unverified="The paperwork rests on unverified data: {names}.",
    paperwork_on_record=(
        "The procedures our catalogue asks for ({count}) are recorded as approved in your records."
    ),
    paperwork_none="With these data, our catalogue asks for no procedure for this shoot.",
    airspace_no_point="The location has no coordinates: the airspace could not be consulted.",
    airspace_unavailable="ENAIRE did not answer: the airspace could not be consulted.",
    airspace_areas_unavailable=(
        "The areas of the location could not be crossed with the published zones."
    ),
    airspace_prohibited=(
        "ENAIRE publishes a zone that reaches the operation as prohibited: {names}."
    ),
    airspace_zones=(
        "ENAIRE publishes zones that reach the operation: {names}. Review their conditions."
    ),
    airspace_above_height=(
        "The zones ENAIRE publishes over the point ({count}) sit above the planned height."
    ),
    airspace_none="Our sources (ENAIRE) record no UAS zone over the point.",
    infrastructure_no_point=(
        "The location has no coordinates: the infrastructure zones could not be consulted."
    ),
    infrastructure_unavailable=(
        "ENAIRE did not answer: the infrastructure zones could not be consulted."
    ),
    infrastructure_inside=(
        "The point falls inside an infrastructure zone ENAIRE publishes: {names}. Inside it, "
        "the rules require the prior and express permission of its holder."
    ),
    infrastructure_nearby=(
        "ENAIRE publishes {count} infrastructure zones within 150 m of the point; the nearest "
        "is {metres} m away. Check whether the flight enters any of them."
    ),
    infrastructure_none_published=(
        "Our sources (ENAIRE) record no infrastructure zone within 150 m. Critical "
        "infrastructure is not public, and roads, power lines or hospitals are not in our "
        "sources: the rules protect them all the same."
    ),
    a3_not_a3=(
        "By weight and confirmed marking, no aircraft of the shoot falls into A3 here: the "
        "150 m of A3 is not its regime."
    ),
    a3_no_point="The location has no coordinates: the A3 distance could not be estimated.",
    a3_no_aircraft=(
        "No aircraft with a weight is assigned: whether the operation falls into A3, and so "
        "whether its 150 m applies, cannot be told."
    ),
    a3_not_consulted=(
        "The Catastro has not been consulted yet: it is asked from the shoot's buildings "
        "page, which takes a few seconds."
    ),
    a3_no_coverage=(
        "No Catastro data at this point (Navarre and the Basque Country keep their own "
        "cadastres): the A3 distance could not be estimated."
    ),
    a3_unavailable=(
        "The Catastro's buildings could not be measured: the A3 distance could not be estimated."
    ),
    a3_areas=(
        "Estimated from the Catastro's use codes: there are {names} buildings; the nearest "
        "is {metres} m away. In A3 the rules ask for 150 m from those areas."
    ),
    a3_incomplete=(
        "The Catastro returned more buildings than we asked for, none of them residential, "
        "commercial, industrial or public-service: the estimate stays open."
    ),
    a3_unpublished_use=(
        "There are {count} buildings within 150 m whose use the Catastro does not publish: "
        "check them on the ground."
    ),
    a3_none=(
        "The Catastro records no residential, commercial, industrial or public-service "
        "building within 150 m. Parks, beaches and other recreational areas are not in that "
        "layer: check it on the ground."
    ),
    protected_no_point="The location has no coordinates: this could not be consulted.",
    protected_unavailable="The protected-areas layer could not be consulted.",
    protected_inside=(
        "In our sources (MITECO) the point falls inside a protected area: {names}. Ask its "
        "managing body."
    ),
    protected_none="Our sources (MITECO) record no protected area over the point.",
    notam_no_point="The location has no coordinates: the NOTAMs could not be consulted.",
    notam_unavailable="ENAIRE did not answer: the NOTAMs could not be consulted.",
    notam_applying=(
        "{count} of {total} NOTAMs published over the point can reach the shoot window."
    ),
    notam_set_aside=(
        "Our sources (ENAIRE) record no NOTAM that reaches the shoot window; {total} are "
        "set aside by date, schedule or height."
    ),
    notam_none="Our sources (ENAIRE) record no NOTAM over the point as of today.",
    weather_no_point="The location has no coordinates: there is no forecast to consult.",
    weather_unavailable="The forecast could not be consulted: we do not know.",
    weather_rate_limited="Too many forecast requests in a row: wait a few seconds and reload.",
    weather_past="The shoot has already taken place: there is no forecast to consult.",
    weather_not_published=(
        "The forecast does not reach that date yet: it is published {count} days ahead."
    ),
    weather_concerns="The forecast for the shoot window crosses generic thresholds: {names}.",
    weather_after_sunset=(
        "The shoot window ends after sunset ({sunset}): it would be a night operation."
    ),
    weather_partial=(
        "The forecast does not carry {names} for the shoot window: that could not be "
        "judged, and not on record is not the same as not there."
    ),
    weather_none="The forecast for the shoot window crosses no generic threshold.",
    kp_unavailable="NOAA did not answer: there is no Kp reading.",
    kp_not_the_day=(
        "The NOAA Kp is a reading of now (Kp {kp}), not a forecast for the shoot date: it "
        "is checked on the day."
    ),
    kp_storm=(
        "NOAA classifies current geomagnetic activity as a {scale} storm on its scale (Kp {kp})."
    ),
    kp_no_storm="NOAA publishes no geomagnetic storm on its scale (Kp {kp}).",
    gnss_no_point="The location has no coordinates: the satellites could not be worked out.",
    gnss_past="The shoot has already taken place: satellites are worked out for dates to come.",
    gnss_no_elements=(
        "We do not have the orbits of the four constellations yet (CelesTrak): we do not know "
        "which satellites there will be."
    ),
    gnss_stale=(
        "The stored orbits (CelesTrak) have not been renewed for days: we do not use them, so "
        "as not to draw an old sky."
    ),
    gnss_not_yet=(
        "The date is more than {count} days from the orbits we hold: it is worked out as it "
        "gets closer."
    ),
    gnss_no_zone="We do not know which civil time the point runs on: no satellites by the hour.",
    gnss_no_fix=(
        "At {time} fewer than four satellites would be in view, or the geometry has no "
        "solution: check the sky over the point before flying."
    ),
    gnss_high_pdop=(
        "The satellite geometry gets worse: PDOP {pdop} at {time}, above the threshold of "
        "{threshold} we use (ours, not a rule)."
    ),
    gnss_none=(
        "With the surrounding terrain, the geometry does not cross our PDOP threshold of "
        "{threshold} in the slot (worst PDOP {pdop}; at least {count} satellites)."
    ),
    gnss_none_open_sky=(
        "Without terrain (the elevation model did not answer): under open sky, the geometry "
        "does not cross our PDOP threshold of {threshold} (worst PDOP {pdop}; at least {count} "
        "satellites)."
    ),
)


#: «Rodando», the live view of the day of a shoot. Issue **#341**. Short sentences,
#: because the web may read them aloud; every one names its source or its limit and
#: none grants anything (#223).
LIVE = LiveAlertMessages(
    decimal_mark=".",
    thousands_mark=",",
    direction_n="north",
    direction_ne="northeast",
    direction_e="east",
    direction_se="southeast",
    direction_s="south",
    direction_sw="southwest",
    direction_w="west",
    direction_nw="northwest",
    altitude_pressure="{feet} ft",
    altitude_geometric="{feet} ft (GNSS)",
    altitude_unknown="altitude unknown",
    traffic_approaching=(
        "Visible traffic {distance} km to the {direction}, {altitude}, approaching. "
        "Not all traffic broadcasts its position."
    ),
    traffic_track_unknown=(
        "Visible traffic {distance} km to the {direction}, {altitude}, track unknown. "
        "Not all traffic broadcasts its position."
    ),
    factor_wind="wind",
    factor_gusts="gusts",
    factor_wind_aloft="wind aloft ({height} m)",
    limit_named="limit of {aircraft} ({limit} m/s)",
    limit_own="aircraft's limit ({limit} m/s)",
    limit_generic="generic limit ({limit} m/s)",
    wind_now="Open-Meteo forecast for this hour: {factor} of {measured} m/s, above the {limit}.",
    wind_next_hour=(
        "Open-Meteo forecast for the next hour ({hour}): {factor} of {measured} m/s, "
        "above the {limit}."
    ),
    notam_unnamed="without an identifier",
    notam_floor=" from {floor}",
    notam_schedule_unknown=" We could not read its schedule, so it is treated as active.",
    notam_active="NOTAM {notam} is active now at this point{floor}. Read its text.",
    notam_soon=(
        "NOTAM {notam} activates in {minutes} min ({clock}) at this point{floor}. Read its text."
    ),
    light_sunset="{minutes} min to sunset ({clock}).",
    light_civil_dusk="{minutes} min to the end of civil twilight ({clock}).",
    kp_storm=(
        "NOAA classifies current geomagnetic activity as a {scale} storm (Kp {kp}). "
        "Check the satellites on your aircraft."
    ),
    source_traffic="The visible traffic",
    source_weather="The forecast",
    source_notam="The NOTAM list",
    source_kp="The Kp index",
    age_seconds="{n} s",
    age_minutes="{n} min",
    age_hours="{n} h",
    data_stale="{source} has not been updated for {age}: it may not be current.",
    data_unavailable="{source} could not be read: that part has no data.",
    data_connection_lost=(
        "No connection to Aerset: what you see may be out of date. Check the age of each reading."
    ),
    disclaimer=(
        "Rodando gathers our sources with their time. It informs the pilot: it is not a "
        "collision-avoidance system and does not replace their judgement; the decision to "
        "fly is theirs."
    ),
    frequencies_verify=(
        "Frequencies from OurAirports (public domain), not from the AIP: check each one in "
        "ENAIRE's AIP before using it."
    ),
    logbook_notes=(
        "Rodando session from {start} to {end}: {alerts} alerts recorded and {marks} "
        "checklist marks."
    ),
    logbook_proposal=(
        "This is a proposal: no flight has been written. Review it and save it yourself in "
        "the logbook."
    ),
)


#: The words around the reading of Rodando's pre-flight video (#370).
PREFLIGHT_VIDEO = PreflightVideoMessages(
    category_obstacle_tree="Trees and branches",
    category_power_line="Power lines and cables",
    category_takeoff_surface="Take-off area",
    category_terrain="Terrain",
    category_sun_glare="Sun and glare",
    category_people="People",
    category_vehicles="Vehicles",
    category_aircraft_condition="State of the drone",
    category_weather_visible="Weather in view",
    category_other="Other",
    confidence_low="low confidence",
    confidence_medium="medium confidence",
    confidence_high="fairly clear",
    status_queued="Uploaded · waiting to be analysed",
    status_running="Analysing the video…",
    status_done="Reading of the video",
    status_failed="Could not be read",
    disclaimer=(
        "This is what the video shows, read by an AI model. A 30-second turn from one "
        "point does not see everything: something not appearing does not mean it is not "
        "there. The checks are yours to make."
    ),
    nothing_flagged=(
        "The reading did not point out anything specific in the video, which does not "
        "mean there is nothing to check."
    ),
    withheld_one=(
        "We withheld one sentence of the reading because it claimed more than a video can tell."
    ),
    withheld_many=(
        "We withheld {count} sentences of the reading because they claimed more than a "
        "video can tell."
    ),
    proposals_title="The video may help you check",
    proposals_hint="Tick it yourself once you have checked. The video ticks nothing.",
    video_expires=(
        "The video is deleted on {date}; the reading and the frames stay with the session."
    ),
    video_deleted=(
        "The video was deleted on {date} (it is kept for 30 days); the reading and the "
        "frames remain."
    ),
    manual_section="Video of the surroundings before take-off",
    manual_intro=(
        "An AI model's reading of the video the crew recorded around the take-off point. "
        "It is what the video shows: something not appearing does not mean it is not "
        "there, and it does not replace the pilot's inspection of the site."
    ),
    manual_recorded="Recorded at {time} · {seconds} s",
    manual_no_reading="This video has no reading.",
    failure_reading_failed=(
        "We could not read the video. It is still stored; you can upload it again later."
    ),
    failure_unreadable_answer=(
        "The reading of the video came back in a shape we cannot show. Nothing has been ticked."
    ),
    failure_video_gone="The video is no longer stored, so it cannot be read.",
    failure_not_configured=(
        "Video reading is not available in this environment. The video has been stored anyway."
    ),
    failure_quota_exhausted=(
        "The studio had already used this month's assistant queries when this video's turn to "
        "be read came. The video has been stored anyway."
    ),
    manual_keyframe_at="second {second}",
)


#: Fixed lines of OURS that reach a screen in the studio: the provenance of a figure and
#: the two sentences of the spot classifier. See `shapes.FixedLines`.
FIXED_LINES = FixedLines(
    lines={
        "provenance.miteco": (
            "Source: © Ministerio para la Transición Ecológica y Reto Demográfico (MITECO)"
        ),
        "provenance.forecast_open_meteo": ("Forecast: Open-Meteo"),
        "provenance.forecast_ecmwf_ifs": ("Forecast: ECMWF IFS (CC BY 4.0) via Open-Meteo"),
        "provenance.forecast_ecmwf_aifs": ("Forecast: ECMWF AIFS (CC BY 4.0) via Open-Meteo"),
        "provenance.weather_archive": (
            "Weather of that day: Open-Meteo (archive of its forecast models), CC BY 4.0"
        ),
        "provenance.terrain": ("Elevation: Copernicus DEM GLO-90 via Open-Meteo"),
        "provenance.enaire": ("Zones and NOTAMs: ENAIRE. The official viewer has the final word."),
        "provenance.enaire_infrastructure": (
            "Infrastructure zones: ENAIRE. The official viewer has the final word."
        ),
        "provenance.solar": ("Astronomical calculation by NOAA (Meeus) from the coordinates"),
        "provenance.gnss": (
            "GP orbital elements from CelesTrak (18 SDS data), propagated with SGP4"
        ),
        "provenance.aerodromes": ("Aerodromes: OurAirports · public domain"),
        "provenance.aerodromes_table": (
            "Aerodromes: OurAirports · public domain (`aerodromes` table)"
        ),
        "provenance.aerodrome_frequencies": ("Frequencies: OurAirports · public domain"),
        "provenance.buildings_osm": (
            "Buildings: © OpenStreetMap contributors (ODbL), via OpenMapTiles and OpenFreeMap"
        ),
        "provenance.catastro": ("Source: Dirección General del Catastro"),
        "provenance.kp": ("Kp index: NOAA SWPC"),
        "provenance.kp_archive": ("Kp index (archive): GFZ, Niemegk Geomagnetic Observatory"),
        "spot_verdict.abroad": (
            "Outside Spain: we do not check the airspace of this point. What is shown is provided by whoever uploaded the spot — always verify with the country's aeronautical authority before flying."
        ),
        "spot_verdict.airspace_unavailable": (
            "ENAIRE's airspace could not be queried when classifying this point."
        ),
    }
)
