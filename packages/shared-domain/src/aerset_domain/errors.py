# SPDX-License-Identifier: AGPL-3.0-or-later
class DomainError(Exception):
    """Base class for all Aerset domain errors.

    `code` is optional and, when given, is the same stable key `Coded` carries —
    read off the exception by `main.py`'s handler and written into the
    problem+json. It is HERE rather than on each subclass so that the one thing
    that could not carry a key can: a re-throw. Every family in
    `aerset_api/refusals.py` inherits `Coded` too and sets `self.code` itself,
    so those need nothing from this argument; what needed it is
    `raise ValidationFailed(str(e), code=e.code)` around a domain family
    (`InvalidRecordedTrack`, `InvalidGpx`…), where until wave 69 the sentence
    crossed the wire and the key stayed behind.

    Set only when it is not `None`, which is what keeps `Coded.__init__` —whose
    `super().__init__(message)` lands here for the classes that inherit both—
    from having the key it just assigned overwritten by this default.
    """

    status_code = 500
    title = "Internal domain error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        if code is not None:
            self.code = code
        super().__init__(message)


class Coded(Exception):
    """An error that carries a STABLE KEY beside its sentence.

    Issue **#226**, appendix F5, and it is the prerequisite the 422s were waiting
    on rather than the 422s themselves. **Not one message changes here.** What is
    added is the `code`, and that order is the whole point: a translation cannot
    begin while the only thing identifying a refusal is the Spanish sentence
    itself.

    ## What was measured, and why the answer is an attribute

    Every one of these families is a `ValueError` (or a bare `Exception`) raised
    in `shared-domain` and re-thrown by the route with `str(e)` — measured across
    `routes/`: `raise HTTPException(status_code=422, detail=str(e))` or
    `raise ValidationFailed(str(e))`, twelve sites, no exception. So the sentence
    IS the identifier today: the only thing that tells «the brand is missing»
    from «the model is missing» is the prose, and the moment that prose exists in
    two languages nothing can tell them apart at all.

    An attribute set at the raise site is the shape this repository already has
    for exactly this — `NotFoundError` carries `resource` and `key`,
    `QuotaExceeded` carries `upgradable`, `ModelWithdrawn` carries `retired` —
    and it is the minimum that breaks no test of a message: `str(e)` is
    untouched, so every assertion on the wording keeps passing, and every
    payload on the wire is byte for byte what it was.

    The alternatives were weighed and each costs more for less:

      - **A registry of `(code, template)` pairs.** That is the 422 translation
        itself, and F5 costed it: over half of these messages interpolate a
        FIELD LABEL that is itself Spanish (`campo="El peso"`), so the templates
        cannot move until those labels become keys as well. Doing half of it
        would leave a catalogue whose entries are half Spanish, which is worse
        than none.
      - **One subclass per reason.** Sixty classes to say what sixty strings say,
        and a reason that appears twice would need two of them.

        *(Amendment 2026-08-25, and it is worth reading against what it does NOT
        say: `apps/api/src/aerset_api/refusals.py` adds subclasses per
        **SURFACE**, which is the opposite trade — twenty-eight classes carrying
        a hundred and fifty-odd codes, one class per thing-being-refused rather
        than one per reason. What was rejected here stays rejected; what the
        surface subclass buys is the only thing `code=` alone cannot: a place for
        `test_error_codes.py`'s class → family map to hang off, so a key cannot
        be assembled at a raise site out of whatever the author felt like.)*
      - **Deriving a code from the message.** A key derived from the text is not
        stable: it changes with a typo fix, i.e. exactly when it must not.

    ## The code is REQUIRED, and that is the guarantee

    No default. A family that inherits from here cannot be raised without saying
    which refusal it is, so a new condition added next month is keyed the day it
    is written and not the day somebody audits. There are no test doubles to
    rewrite: measured, nothing outside these modules constructs one.

    ## Shape: `family.reason`, and the family is the FRONTIER, not the module

    `proposal.brand_required`, `flight_log.not_a_flight_log`. Lowercase,
    underscores, exactly one dot — held by
    `packages/shared-domain/tests/test_error_codes.py`, which also refuses two
    raise sites sharing a code inside one family: two conditions with one key is
    the same failure as no key at all, one indirection further along.

    **A code is an IDENTIFIER, so it is English** (#222). The messages beside it
    stay Spanish, because they are copy.
    """

    def __init__(self, message: str, *, code: str) -> None:
        self.code = code
        super().__init__(message)


class NotFoundError(DomainError):
    status_code = 404
    title = "Resource not found"

    def __init__(self, resource: str, key: object) -> None:
        self.resource = resource
        self.key = key
        super().__init__(f"{resource} not found: {key}")


class ConflictError(DomainError):
    """The request is well formed and the world says no.

    **A bare one means exactly one thing since 2026-08-25** (issue #226, class
    (a) of F5): *«a refusal that already carries its key is being re-thrown one
    layer up»*. Everything that ORIGINATES a 409 goes through a subclass in
    `apps/api/src/aerset_api/refusals.py`, whose prefix names the surface and
    whose sentence comes out of the catalogue in the reader's language.
    `test_error_codes.py::test_a_bare_generic_refusal_is_only_ever_a_re_throw` is
    what keeps that meaning true.

    **The 409s were NOT re-labelled as validation refusals.** They keep this
    status and this title, and they are archived in the same catalogue by the
    same mechanism: what a person reads is one sentence either way, and a second
    registry would be a second place to forget a language.
    """

    status_code = 409
    title = "Conflict"


class ValidationFailed(DomainError):
    """The shape of what somebody just sent is wrong.

    Same rule as `ConflictError` above: a BARE one is only ever
    `raise ValidationFailed(str(e)) from None` around a domain family that
    already raised a keyed refusal — `InvalidProposal`, `InvalidGpx`,
    `InvalidImage`, `InvalidProfile`, `InvalidFlightLog`, `RespuestaInvalida`,
    `InvalidTicket`. There the sentence has already been composed by `refusal()`
    for that reader and the key is on the exception that was caught, so giving
    the wrapper a second key would say there are two conditions where there is
    one.
    """

    status_code = 422
    title = "Validation failed"


class AuthenticationError(DomainError):
    status_code = 401
    title = "Not authenticated"


class ForbiddenError(DomainError):
    status_code = 403
    title = "Forbidden"


class NoTenantError(DomainError):
    """Authenticated, but no active organization could be resolved."""

    status_code = 409
    title = "No active organization"


class ModelWithdrawn(DomainError):
    """The provider retired the model in use AND there is nothing left to try.

    Raised only when the live 404 hit BOTH the model being served and the plan's
    reserve (`entitlements.PLAN_MODELS`), or when the two are the same name and
    so there is no second rung. One dead model degrades and answers; two dead
    models is an honest error — see `model_eligibility.call_or_fall_back`.

    **503 and not 500**: nothing broke here. The dependency stopped serving what
    it used to serve, the state is external to this process, and a 500 would send
    whoever reads it to look for a bug in our code. It is also NOT the empty-turn
    notice of issue #230: that one means the model answered with nothing and the
    question is worth sending again; this one means no model answered at all and
    sending it again cannot work until somebody changes the model.

    `retired` and `substitute` ride on the exception because the log line and the
    message are written in different places and both need them.
    """

    status_code = 503
    title = "Model withdrawn by the provider"

    def __init__(self, message: str, *, retired: str, substitute: str | None = None) -> None:
        self.retired = retired
        self.substitute = substitute
        super().__init__(message)


class QuotaExceeded(DomainError):
    """The tenant's plan does not allow this operation.

    `upgradable` says whether there is a plan above this one that lifts the
    limit. It travels in the 402 payload because the client renders a "ver
    planes" link next to the message, and offering that to somebody already on
    the top plan turns a deliberate ceiling into a dead end — which is how a
    plan limit ends up being read as a broken product (issue #118).

    Default `True`: every cap below EXPERT does have a rung above it, and a new
    caller that forgets the argument keeps the behaviour it always had.
    """

    status_code = 402
    title = "Plan limit reached"

    def __init__(self, message: str, *, upgradable: bool = True) -> None:
        self.upgradable = upgradable
        super().__init__(message)
