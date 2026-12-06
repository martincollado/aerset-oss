# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's own refusal families: one per SURFACE, keyed at the raise site.

Issue **#226**, appendix F5, class (a), second half. `errors.Coded` gave sixty-six
refusals a stable key; the ~113 that appendix H4 counted as «still unkeyed» were
mostly a bare `ValidationFailed("…")` or a bare `ConflictError("…")` — a Spanish
sentence and nothing else, so the sentence was the identifier and the day it
existed in two languages nothing could tell «falta la marca» from «falta el
modelo».

## Why subclasses at all, and why one per surface

`ValidationFailed` and `ConflictError` carry the HTTP status and nothing else, and
they are raised from twenty-odd modules. A `code=` on the generic class would have
had to name every surface at once, which is the same as naming none:
`test_error_codes.py` maps **class → family prefix** precisely so that a key
cannot be assembled at the raise site out of whatever the author felt like.

So the prefix is the FRONTIER — *what is being refused* — and not the module:
`document.too_big` is refused about a document whichever route happens to receive
it, and renaming `InvalidDocument` does not rename a key that has already
travelled through a log. It is the rule `errors.Coded` already wrote for
`InvalidProposal` and `InvalidFlightLog`, applied to the rest of the product.

## The generic classes STAY, and what they mean now is narrower

`ValidationFailed` and `ConflictError` are not retired: every class here inherits
one of them, so the `DomainError` handler in `main.py` keeps answering 422 and 409
by type with no change at all — that was measured before any of this was written.

What a **bare** one means from now on is exactly one thing: *«a refusal that
already carries its key is being re-thrown one layer up»*, i.e.
`raise ValidationFailed(str(e)) from None` around a domain family that raised
`InvalidProposal`, `InvalidGpx`, `InvalidImage`… There the sentence has already
been composed by `refusal()` in the reader's language and the key is on the
exception that was caught; giving the wrapper a second key would say there are two
conditions where there is one.
`test_error_codes.py::test_a_bare_generic_refusal_is_only_ever_a_re_throw` is what
keeps that meaning true.

## Two classes for one prefix where the surface refuses in two ways

`InvalidClient` is a 422 and `ClientConflict` is a 409, and both are the `client`
family: the frontier is the same thing (a client record) and what differs is
whether the request was malformed or whether it lost a race against a row that
already exists. The 409s keep their status and their semantics — they are not
validation refusals and are not re-labelled as such — and they are archived in the
same catalogue by the same mechanism, because what a person reads is one sentence
either way and a second registry would be a second place to forget a language.

## Adding one

1. A class here, inheriting `Coded` FIRST and then the status class.
2. Its entry in `test_error_codes.py::FAMILY` — the sweep discovers the class and
   fails if no prefix is written down for it, which is what stops that map from
   silently narrowing.
3. The sentence in `messages/es.py` and `messages/en.py`, plus its line in
   `test_refusal_catalogue.py::SPANISH_BASELINE` rendered with concrete values.
"""

from __future__ import annotations

from aerset_api.ratelimit import RateExceeded
from aerset_domain.errors import (
    AuthenticationError,
    Coded,
    ConflictError,
    DomainError,
    ForbiddenError,
    QuotaExceeded,
    ValidationFailed,
)

# ---------------------------------------------------------------------------
# 422 · the shape of what somebody just sent is wrong
# ---------------------------------------------------------------------------


class InvalidAssistantRequest(Coded, ValidationFailed):
    """A turn asked of the assistant that cannot be started (family `assistant`)."""


class InvalidBilling(Coded, ValidationFailed):
    """A checkout that names a period or a plan that is not on sale (`billing`)."""


class InvalidChecklist(Coded, ValidationFailed):
    """A tenant's own checklist template (`checklist`)."""


class InvalidBlock(Coded, ValidationFailed):
    """Blocking or unblocking a community member (family `block`).

    App Review guideline 1.2 asks an app with user-generated content for a way to
    block abusive users, and migration 0121 is the boundary. The prefix names the
    FRONTIER — one person's decision about another — and never the module: the
    same thing is refused whether the person was named by the spot they authored
    or by their public handle.

    One class and not two: everything this surface refuses is «the request does
    not name somebody who can be blocked», which is a 422. Blocking twice is NOT
    a refusal and has no code here — it is the same block, answered the same way,
    because a 409 there would be a second device telling somebody their block did
    not work.
    """


class InvalidClient(Coded, ValidationFailed):
    """A client record of the tenant's own address book (`client`)."""


class InvalidDjiImport(Coded, ValidationFailed):
    """The IMPORT of a DJI record, refused by the API (family `dji`).

    Second class of the `dji` family, and the split is the one this file's header
    already draws for `client`: `aerset_domain.djilog.InvalidDjiLog` refuses the
    RECORD —a version we cannot read, coordinates out of range, more than one
    flight in one file— and every one of those is decided in the worker, minutes
    after the request that uploaded it is gone. This one refuses the IMPORT: the
    consent that has to be given before the file may be sent at all, and the three
    states a job can be in when somebody presses «crear el vuelo».

    Two classes and not two families, because the frontier is the same thing —
    somebody importing a DJI record — and the person reads one sentence either
    way. And two classes and not one, because a `code=` on a shared class could
    not tell the sweep whether the refusal came from the API or from the worker,
    which is exactly the question `test_error_codes.py`'s class → family map
    exists to make answerable.
    """


class InvalidDocument(Coded, ValidationFailed):
    """A paper being filed: its folder, its kind, its bytes (`document`)."""


class InvalidEquipment(Coded, ValidationFailed):
    """A piece of the inventory and the tree it hangs from (`equipment`)."""


class InvalidFlightTag(Coded, ValidationFailed):
    """A word somebody tried to put on a flight and cannot (family `flight_tag`).

    A family APART from `flight_log` and from `dji`, and for the reason this file's
    header states: the prefix names the thing refused. `flight_log` refuses a FILE
    and `dji` refuses a DEPENDENCY; this refuses a LABEL a person typed, which is
    neither — and the way out is different in each of the three (fix the file, try
    again later, pick another word).

    Its three conditions are three keys on purpose: a shape that is not usable, a
    name the importer owns and will write again by itself, and a flight that
    already carries as many tags as a flight can be read with.
    """


class InvalidFlightExport(Coded, ValidationFailed):
    """Getting a flight, or a whole logbook, OUT (family `flight_export`, #248).

    A family APART from `flight_log`, from `dji` and from `flight_tag`, and the
    prefix names the thing refused exactly as this file's header says: those three
    refuse a FILE somebody uploaded, a DEPENDENCY that did not answer and a WORD
    somebody typed. This one refuses the way OUT — a format nobody serves, an
    archive that is not built yet, one that expired — and the way out of each of
    those is different from all three.

    **It is a 422 and never a 402, and that is the decision it carries.** Nothing
    on this surface has a plan gate: `entitlements.py`'s header says the flight log
    is not charged for in any plan, and rationing the export of somebody's own data
    is the behaviour this product differentiates itself from. A refusal here is
    always about the SHAPE of what was asked, never about what was paid.
    """


class InvalidFlightShare(Coded, ValidationFailed):
    """A link that shows one flight's replay to somebody with no account (`flight_share`).

    Its own family and not `flight_export`, although the two arrive in one issue:
    an export hands over a FILE and this hands over an ADDRESS that keeps working
    until it expires. What each one refuses has nothing in common — a format we do
    not write against a window longer than a month — and the two would have had to
    share a prefix for the rest of their lives to save one class.

    **What is NOT refused here is a token that does not resolve.** An expired,
    revoked or invented token is a 404 with a noun and never a keyed refusal: a
    sentence explaining that this link USED to work confirms the flight existed,
    which is the whole of what a share link has to protect. See the public route.
    """


class InvalidFlightMedia(Coded, ValidationFailed):
    """A photo or a video of the CARD, matched to a flight (`flight_media`, 0155).

    Its own family and not `flight_photos`' (which has none) nor `image`: what is
    refused is the MATCH — a file that does not belong to this flight's window, a
    thumbnail that is not small, a kind that is not on a drone's card — and the
    way out is always «check the file», never «try another image».
    """


class InvalidFlightLogUpload(Coded, ValidationFailed):
    """The `flight_log` family, refused BEFORE the parser exists.

    The two size refusals of `POST /v1/flights/import` are raised before a single
    byte has been parsed, so they cannot travel as `InvalidFlightLog` — and they
    say exactly what `flight_log.too_big` says, so they come out of that same
    catalogue entry rather than out of a second sentence for one fact. That reuse
    is written down in `test_error_codes.py::SHARED_ON_PURPOSE`.
    """


class InvalidMaintenance(Coded, ValidationFailed):
    """A service entry of the maintenance log (`maintenance`)."""


class InvalidMapQuery(Coded, ValidationFailed):
    """What was asked OF THE MAP: a coordinate, or a bounding box (`map_query`).

    The last of #236. `map_query` and not `geo` because the prefix names the
    thing refused and `geo` is the module — the rule this file's header states
    and that makes `OperatorConflict` an `operator`.

    Five of the six sites were the same sentence about coordinates out of range,
    which is why `routes/geo.py` now composes it ONCE in `_check_coordinates`
    instead of six times: a key whose sentence is written six times is six
    sentences waiting to drift apart in the second language.
    """


class InvalidOccurrence(Coded, ValidationFailed):
    """An occurrence report, and who may touch one (family `occurrence`, #239).

    Its own family, and the prefix names what is refused exactly as this file's
    header requires: not the flight it may hang off, not the paper that will
    evidence it — the REPORT, which is the only row in this schema a colleague of
    the author may see less of than the studio does.

    **Nothing in this family says whether an occurrence had to be reported**, and
    that is the constraint the whole surface is written under (#223, and the
    dossier's §1.2: the duty is switched on by the RESULT, under article 3(2) of
    Regulation (EU) 376/2014, so a verdict of ours would be a reading of somebody
    else's facts). What these refusals are about is the SHAPE of what somebody
    sent and WHO is sending it — an Annex VI code that is not in the list, a
    handler who is not a member of this studio, a report somebody else wrote.

    `occurrence.not_yours` is a 422 and not a 403 for the reason
    `routes/replay.py` already gives about the pilot's own trace: refusing out
    loud tells a colleague that a report exists and who is behind it, which is the
    thing being protected. The route answers 404 where the row is not visible at
    all and this key where the row is visible de-identified and the act is not
    theirs to perform.
    """


class InvalidPermitRule(Coded, ValidationFailed):
    """A rule the TENANT wrote for itself (`permit`).

    The family is the tenant's own entry in the permit catalogue and never the
    regulation: nothing normative is worded here, which is the line
    `test_i18n_frontier.py` draws and this module does not cross.
    """


class InvalidPiece(Coded, ValidationFailed):
    """A portfolio piece: its title, its video id, its thumbnail (`portfolio`)."""


class InvalidPreferences(Coded, ValidationFailed):
    """The person's own switches: language and the bell's mail copy (`preferences`).

    Its own surface and not `account`, which is the family of «this account
    cannot be deleted yet»: leaving is an irreversible act about an organisation
    and these are two toggles somebody flips on a Tuesday. One prefix per thing
    that is being refused, never one per module.
    """


class InvalidProject(Coded, ValidationFailed):
    """A project of the studio (`project`)."""


class InvalidPublicProfile(Coded, ValidationFailed):
    """The `profile` family, refused by the ROUTE and not by the cleaners.

    `spots.clean_display_name`/`clean_handle`/`clean_bio` raise `InvalidProfile`,
    which is a `ValueError` the route re-throws. These two are a different kind of
    refusal and could not live there: they are about the STATE the profile would
    be left in —public with no address, public with no signature— which only the
    route knows because it holds the switch as well as the fields.
    """


class InvalidRepair(Coded, ValidationFailed):
    """A breakdown report and who fixed it (`repair`)."""


class InvalidShootSession(Coded, ValidationFailed):
    """An event that cannot belong to the session it names (family `shoot_session`, #341)."""


class InvalidPreflightVideo(Coded, ValidationFailed):
    """The pre-flight video of «Rodando» and its keyframes (family `preflight_video`, #370).

    Refused about the CLIP — a container we cannot read, longer than the owner's 30
    seconds, heavier than the measured cap, a frame that is not a small image —
    whichever device sent it; the way out is always «record it again from Rodando».
    """


class InvalidShoot(Coded, ValidationFailed):
    """A shoot and the crew declared on it (`shoot`)."""


class InvalidSpot(Coded, ValidationFailed):
    """A community spot and the map queries over it (`spot`)."""


class InvalidStoryboard(Coded, ValidationFailed):
    """A storyboard, its frames and the sketch behind them (`storyboard`)."""


# ---------------------------------------------------------------------------
# 409 · the request is well formed and the world says no
# ---------------------------------------------------------------------------


class AccountConflict(Coded, ConflictError):
    """Deleting an account that cannot be deleted yet (`account`)."""


class BillingConflict(Coded, ConflictError):
    """409 for the storage add-on (family `billing`, #383 F3).

    The request is well formed and the studio's subscription does not allow it:
    no paid plan, still in the trial, a discount that would reach the packs, or a
    card that refused the prorated charge (nothing changed). Separate from
    `InvalidBilling` (422), which is a checkout naming something not on sale.
    """


class ClientConflict(Coded, ConflictError):
    """A client record that already exists, or that still holds work (`client`)."""


class CrewConflict(Coded, ConflictError):
    """A crew card that other rows still name (`crew`)."""


class EquipmentConflict(Coded, ConflictError):
    """A piece of kit another row still names (`equipment`)."""


class InvitationConflict(Coded, ConflictError):
    """An invitation that is no longer answerable (`invitation`)."""


class FlightMediaConflict(Coded, ConflictError):
    """The same file matched to the same flight twice (`flight_media`).

    A 409 and not a silent replace: replacing would move a moment somebody
    already reviewed, and «quitar y volver a añadir» is one click away.
    """


class LocationConflict(Coded, ConflictError):
    """A location some shoot is still planned at (`location`).

    `shoots.location_id` is `ON DELETE RESTRICT` on purpose — deleting a place
    must not take the shoots planned there with it — and until 2026-09-28 the
    route let the constraint answer, i.e. a 500 in the owner's face.
    """


class OperatorConflict(Coded, ConflictError):
    """A flight operator some shoot was flown under (`operator`).

    Its own family and not `crew`, although both live in `routes/crew.py`: a crew
    member is a PERSON and an operator is the registration a flight went out
    under, and the prefix names what is refused rather than the module it is
    refused in.
    """


class PermitConflict(Coded, ConflictError):
    """A rule code the tenant already used (`permit`)."""


class PortfolioConflict(Coded, ConflictError):
    """A public address on the portfolio that is already taken (`portfolio`)."""


class ProfileConflict(Coded, ConflictError):
    """A community handle that is already taken (`profile`)."""


class ProjectConflict(Coded, ConflictError):
    """A project address, or a client record, that already exists (`project`)."""


class ShootSessionConflict(Coded, ConflictError):
    """A session that is already open, or already ended (family `shoot_session`, #341).

    Same prefix as `InvalidShootSession`: the frontier is the session, and what
    differs is whether the request was malformed (422) or lost against a row that
    already exists (409) — the `InvalidClient`/`ClientConflict` rule.
    """


class VoiceNoteExpired(Coded, DomainError):
    """410: a crew voice note whose audio was let go after its 30 days (family `shoot_session`, #372).

    Not a 404 — the note exists, its row and its transcript are in the log — and not
    a ghost (`session_voice_note_ghost`, an object missing that should be there): the
    audio was deleted ON PURPOSE, on the term the privacy policy names, so the answer
    says so with the number of days.
    """

    status_code = 410
    title = "Voice note expired"


class ShootConflict(Coded, ConflictError):
    """Somebody already assigned to this shoot (`shoot`)."""


class SpotConflict(Coded, ConflictError):
    """A spot that refuses a second act on it (`spot`)."""


# ---------------------------------------------------------------------------
# 403 · the request is well formed, and the DEVICE behind it may not have this
# ---------------------------------------------------------------------------


class DeviceAttestationRefused(Coded, ForbiddenError):
    """The phone did not prove itself (family `device_attest`, carril C1).

    **403 and deliberately not 401**, which is what every other refusal in
    `routes/link.py` answers. A 401 there means «this credential does not open»
    and the phone's own middleware reads it as «link again» — which is exactly
    the wrong advice here, because linking again on a build that cannot attest
    produces the same refusal for ever. What this says is «you are presenting a
    perfectly good code and the DEVICE is what we will not accept», and the way
    out is a different build, not a different QR.

    **It is a family apart from `device_link` for the same reason `dji` is one
    apart from `flight_log`**: those refuse a SECRET that does not open, this
    refuses the thing holding it. Sharing a prefix would file «ese enlace ya no
    vale» and «este dispositivo no puede demostrar que es la app» under one word,
    and only the first of the two is ever the pilot's own doing.

    ## What it does and does not leak (§1.2)

    Telling this apart from `device_link.code_refused` says one thing: the code
    presented was live. **That is not an enumeration oracle**, and the ordering
    is what makes it so — a guessed code never reaches this branch, because it
    fails at the lookup first and comes back as `device_link.code_refused` like
    everything else. The only caller who can tell the two apart is one already
    holding a code our own definer accepted, i.e. somebody who scanned the QR,
    and knowing it is valid buys them nothing they did not already have.

    **`device_attest.key_bound` is the second key of the family (wave 78, migration
    0124) and it leaks nothing more than the first.** Apple's recommendation is that
    an attested public key must not already have an association with another user, so
    a second link presenting a key id that is already bound is refused. Reaching that
    branch requires a live code AND an attestation Apple's own checks accept, so the
    only caller who can tell it from `device_attest.refused` is one holding a
    COPIED attestation object — which is precisely what the index exists to refuse.
    The sentence says nothing about WHOSE credential holds that key: that is a third
    party's, the same reading `routes/tenant.py`'s 409 took for a taken domain.
    """


__all__ = [
    "AccountConflict",
    "AssistantForbidden",
    "BillingCheckoutFailed",
    "BillingGatewayFailed",
    "BillingNotFound",
    "BillingUnavailable",
    "CatalogConflict",
    "CatalogNotFound",
    "ClientConflict",
    "CredentialForbidden",
    "CrewConflict",
    "DeviceAttestationRefused",
    "EquipmentConflict",
    "InvalidAssistantRequest",
    "InvalidBilling",
    "InvalidChecklist",
    "InvalidClient",
    "InvalidDjiImport",
    "InvalidDocument",
    "InvalidEquipment",
    "InvalidFlightExport",
    "InvalidFlightLogUpload",
    "InvalidFlightShare",
    "InvalidFlightTag",
    "InvalidMaintenance",
    "InvalidOccurrence",
    "InvalidPermitRule",
    "InvalidPiece",
    "InvalidProject",
    "InvalidPublicProfile",
    "InvalidRepair",
    "InvalidShoot",
    "InvalidSpot",
    "InvalidStoryboard",
    "InvitationConflict",
    "JobBoardConflict",
    "JobBoardForbidden",
    "JobBoardNotFound",
    "OperatorConflict",
    "PermitConflict",
    "PermitForbidden",
    "PortfolioConflict",
    "ProfileConflict",
    "ProjectConflict",
    "RateCapped",
    "ShootConflict",
    "SpotConflict",
    "StoredFileMissing",
    "StoryboardUnavailable",
    "SupportConflict",
    "SupportNotFound",
]


class LiveModeNotEnabled(Coded, ForbiddenError):
    """«Rodando» is not switched on for this ACCOUNT (family `live`, #341).

    **403, and the reason is a switch and not a role or a plan**: the live view is
    experimental and the owner opens it to one person at a time from the panel
    (`user_features`, migration 0149). The sentence says so and names no plan,
    because there is nothing to buy — the same distinction the weather 429 draws
    against a 402.
    """


class SharedAnswerNotYours(Coded, ForbiddenError):
    """403: sharing an answer of «Preguntar» that somebody ELSE asked (family `shoot_session`).

    Only the person who asked can share an answer with the crew (the owner's decision
    of 2026-10-02, migration 0160). A 403 that explains and not a 404, by the rule of
    #197: a conversation a colleague shared IS visible to this person, so «it does not
    exist» would deny something they have in front of them. What is invisible —
    another person's private turn, another studio's — stays the plain 404.
    """


class InvalidVoiceRequest(Coded, ValidationFailed):
    """The premium voice was asked for something it does not say (family `voice`, #341 D).

    422: a phrase the announcer does not compose (`voice.invalid_phrase`) — the
    endpoint is NOT a free text-to-speech service — or a recording that cannot be a
    question (empty, too long, a format we do not transcribe, no words in it).
    """


class VoiceQuotaExhausted(Coded, QuotaExceeded):
    """402 for the premium voice: not in the plan, or the month's minutes are used.

    A 402 and not a 403 because there is a way out that is a plan — except at the
    top, where `upgradable` is false, the rule `QuotaExceeded` already carries. And
    nothing is lost by it: the client says the same phrase with the system voice.
    """

    def __init__(self, message: str, *, code: str, upgradable: bool) -> None:
        super().__init__(message, code=code)
        self.upgradable = upgradable


class LiveSocketUnavailable(Coded, DomainError):
    """503: the live socket of «Rodando» cannot be opened here (family `live_socket`).

    Today one case: this API holds no key to sign a ticket with (`AGENT_TURN_SECRET`
    empty, `live_socket.ticket_key`). Not a 500 — nothing broke — and the screen's
    answer is the same as for a socket that drops: it keeps its backup polling and
    says «respaldo (sin conexión en directo)».
    """

    status_code = 503
    title = "Live socket unavailable"


class VoiceNotAvailable(Coded, DomainError):
    """503: ElevenLabs cannot speak now (no key, the vendor refused or is down).

    Not a 500 — nothing of ours broke — and not a 502, because the screen's answer
    is the same in every case: fall back to the browser's own voice.

    And `voice.answer_failed` (2026-10-01): «Preguntar»'s turn failed for a reason
    that is not a refusal — a bug, a vendor answering nonsense. Said in words on
    the card instead of a bare 500, on the JSON route and on the streamed one.
    """

    status_code = 503
    title = "Premium voice unavailable"


class StorageQuotaExhausted(Coded, QuotaExceeded):
    """402 for the media library (family `storage`, ADR-060, issue #383).

    The capacity is full (`storage.full`), a file is larger than the plan takes
    (`storage.photo_too_big`, `storage.video_too_big`) or the month's downloads
    of originals are spent (`storage.downloads_exhausted`). A 402 and not a 403
    because the way out is a plan or a storage pack — except at the top, where
    `upgradable` is computed false, the rule `QuotaExceeded` carries. **Nothing is
    ever deleted by reaching a cap**, and the sentence says so.
    """

    def __init__(self, message: str, *, code: str, upgradable: bool) -> None:
        super().__init__(message, code=code)
        self.upgradable = upgradable


class InvalidMedia(Coded, ValidationFailed):
    """An upload to the media library that cannot be taken (family `media`, #383).

    422: a type the library does not take, a reservation that is no longer open
    or not finished yet, an object whose real size or first bytes contradict what
    was announced — the last two delete the object before answering.
    """


class MediaUnavailable(Coded, DomainError):
    """503: the media store cannot be reached or is not configured (family `media`)."""

    status_code = 503
    title = "Media library unavailable"


# ---------------------------------------------------------------------------
# The i18n audit of 2026-10-31 (issue #521): every `detail=` that was a Spanish
# literal and reached a reader who may have chosen English.
#
# **Status codes other than 422 and 409.** The classes above are almost all
# validation or conflict, because that is what a form refuses. These are the
# rest — a record that is not there, a payment provider that did not answer, a
# cap on pace, a door that is shut — and each one sets its own `status_code` the
# way `LiveSocketUnavailable` and `MediaUnavailable` already do, with an ENGLISH
# `title`. **The title rule, said once:** a `title` is the stable, English name of
# the CLASS of problem (`Not found`, `Too many requests`), never a sentence a
# person is shown; the sentence is `detail`, composed in the reader's language,
# so a `detail` in English can no longer sit under a Spanish `title`.
# ---------------------------------------------------------------------------


class BillingUnavailable(Coded, DomainError):
    """503: there is nothing to charge with or nothing on sale (family `billing`).

    No Stripe key in this deployment, a plan that exists in code and not in the
    Stripe account, or the storage pack that is not published. Nothing of ours
    broke, so not a 500; and not a 409, because no state of the studio's
    subscription is what refuses it.
    """

    status_code = 503
    title = "Billing unavailable"


class BillingGatewayFailed(Coded, DomainError):
    """502: Stripe answered, and what it answered cannot be used (family `billing`)."""

    status_code = 502
    title = "Payment provider error"


class BillingCheckoutFailed(Coded, DomainError):
    """500: the checkout could not be opened and the cause is ours (family `billing`).

    Stays a 500 on purpose — see `routes/billing.py::_checkout_failed`: the
    request was correct and what broke is on this side, and changing the status
    would change who believes they have to fix it.
    """

    status_code = 500
    title = "Checkout failed"


class BillingNotFound(Coded, DomainError):
    """404: the studio has no subscription to manage yet (family `billing`)."""

    status_code = 404
    title = "Not found"


class CatalogNotFound(Coded, DomainError):
    """404: a model of the equipment catalogue, or the photo or 3D model it lacks (`catalog`)."""

    status_code = 404
    title = "Not found"


class CatalogConflict(Coded, ConflictError):
    """409: a model already in the catalogue, or already proposed by this person (`catalog`)."""


class StoredFileMissing(Coded, DomainError):
    """404: the row names a file that storage does not have (family `stored_file`).

    The **ghost** of issues #129 and #172: not a wrong address, a record that
    points at nothing. It is said apart from `NotFoundError` on purpose — a wrong
    id and a ghost have different fixes, and one sentence for both is how the
    incident hides behind the ordinary case — and the sentence names the file so
    the person knows what to do about it.
    """

    status_code = 404
    title = "Stored file missing"


class SupportConflict(Coded, ConflictError):
    """409: a second ticket about what is already open (family `support`)."""


class SupportNotFound(Coded, DomainError):
    """404: a support thread that is not this person's, or not there (family `support`)."""

    status_code = 404
    title = "Not found"


class JobBoardNotFound(Coded, DomainError):
    """404: a posting or an application the board does not have (family `job_board`).

    The same family `aerset_domain.job_board.InvalidJobBoard` refuses its
    vocabulary with; this class refuses the ADDRESS, and the prefix names the
    frontier (the board), not the module.
    """

    status_code = 404
    title = "Not found"


class JobBoardConflict(Coded, ConflictError):
    """409: the board's state says no (family `job_board`)."""


class JobBoardForbidden(Coded, ForbiddenError):
    """403: the act belongs to the other side of an application (family `job_board`)."""


class AssistantForbidden(Coded, ForbiddenError):
    """403: somebody else's conversation with the assistant (family `assistant`)."""


class PermitForbidden(Coded, ForbiddenError):
    """403: the global permit catalogue is not edited from a studio (family `permit`)."""


class CredentialForbidden(Coded, ForbiddenError):
    """403: a credential the caller may not revoke (family `credential`)."""


class InvalidBriefing(Coded, ValidationFailed):
    """422: a drone briefing asked for outside what it answers (family `briefing`, #585)."""


class ApiKeyRefused(Coded, AuthenticationError):
    """401: a third party's API key that opens nothing (family `api_key`, #585).

    ONE sentence for unknown, revoked and «its owner left the studio», on
    purpose: whoever tries keys at random must not learn which ones ever existed
    (the same rule as `auth._refuse_bearer`). The reason class goes to the log.
    """


class ApiKeyForbidden(Coded, ForbiddenError):
    """403: a key without the scope, or a person who may not mint one (`api_key`)."""


class ApiKeyConflict(Coded, ConflictError):
    """409: the studio already holds the most live keys it may (`api_key.too_many`)."""


class AiKeyRefused(Coded, ValidationFailed):
    """422: the provider rejects the studio's key or it is not shaped like one (`ai_key`)."""


class AiKeyUnavailable(Coded, ConflictError):
    """409: this instance has no key-encryption key, so it cannot store one (`ai_key.unavailable`)."""


class LightwakeKeyRefused(Coded, ValidationFailed):
    """422: Lightwake rejects the studio's key or it is not shaped like one (`lightwake_link`)."""


class LightwakeLinkUnavailable(Coded, ConflictError):
    """409: this instance cannot seal a key, or Lightwake did not answer (`lightwake_link.unavailable`)."""


class ApiKeyQuotaExhausted(Coded, QuotaExceeded):
    """402: the studio's monthly briefings by API key are spent (`api_key`).

    A 402 and not a 429 because the way out is a plan (or the 1st of the month);
    `upgradable` is false at the top, the rule `QuotaExceeded` carries.
    """

    def __init__(self, message: str, *, code: str, upgradable: bool) -> None:
        super().__init__(message, code=code)
        self.upgradable = upgradable


class ApiKeyCapabilityRequired(Coded, QuotaExceeded):
    """402: the studio's edition does not open the REST API / studio MCP (`api_key`, #294/#295).

    Asked on EVERY request a studio key makes, and when a key is minted: a plan that lapses
    closes the door on the next call. `upgradable` comes from the edition's answer.
    """

    def __init__(self, message: str, *, code: str, upgradable: bool) -> None:
        super().__init__(message, code=code)
        self.upgradable = upgradable


class InvalidApiKey(Coded, ValidationFailed):
    """422: what was asked for in a new key is not possible (`api_key`): an unknown scope, none, a past expiry."""


class WebhookInvalid(Coded, ValidationFailed):
    """422: a webhook endpoint that cannot be created (`webhook`): a URL the guard refuses, no events."""


class WebhookConflict(Coded, ConflictError):
    """409: too many endpoints, or a test event for a disabled one (`webhook`)."""


class TooManyAtOnce(Coded, DomainError):
    """429: the studio already has as many paid turns running as it may (`quota`).

    A reservation of the same quota is still in flight. Not a plan cap and not a
    fault: it clears when one of them finishes.
    """

    status_code = 429
    title = "Too many requests at once"


class PlacesQuotaExhausted(Coded, QuotaExceeded):
    """402: the studio's monthly Places search sessions are spent (`quota`).

    The way out is a plan (or the 1st of the month); `upgradable` is false at the top.
    """

    def __init__(self, message: str, *, code: str, upgradable: bool) -> None:
        super().__init__(message, code=code)
        self.upgradable = upgradable


class StoryboardUnavailable(Coded, DomainError):
    """500: a storyboard image could not be watermarked, so it is not served (`storyboard`).

    Fails CLOSED, and stays a 500: returning the image unmarked would be the only
    way for the plan gate to be escaped without leaving a trace.
    """

    status_code = 500
    title = "Storyboard unavailable"


class RateCapped(Coded, RateExceeded):
    """429: a cap on PACE, with its key (family `rate`).

    `RateExceeded` is unchanged and is still what the machines get (the bearer
    flood, the Stripe and Meta webhooks, the public replay): this one is for a
    caller we know the language of. It was a literal with no key by design —
    `routes/link.py` explains why a 429 is not a refusal of anything the caller
    sent — and the objection that «a sentence in the catalogue no `raise` names
    is dead copy» is answered the way `refusals.py` answers it everywhere: a
    keyed raise site is what the catalogue's sweep walks.

    `retry_after` and `limit` ride exactly as in the parent, so the headers and
    `retry_after_seconds` the handler writes are byte for byte what they were.
    """

    def __init__(self, message: str, *, code: str, retry_after: int, limit: int) -> None:
        RateExceeded.__init__(self, message, retry_after=retry_after, limit=limit)
        self.code = code
