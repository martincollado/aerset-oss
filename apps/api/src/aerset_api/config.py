# SPDX-License-Identifier: AGPL-3.0-or-later
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Restricted role: subject to Row-Level Security.
    database_url: str = "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
    # Owner role: migrations and global catalog seeding only.
    admin_database_url: str = "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
    dev_auth_bypass: bool = False
    owner_email: str = "owner@example.com"
    # `local` / `stg` / `pro`, from the shared ConfigMap. Read for one reason:
    # some defaults are fine on a laptop and are data loss in a cluster, so the
    # startup checks need to know which of the two they are running in.
    # Defaults to `local` — the safe assumption is a developer, not production.
    environment: str = "local"
    # Seconds a validated session token stays in the in-process cache.
    session_cache_ttl: int = 300

    # --- Logs ------------------------------------------------------------------
    # Same names and same defaults in the three services; the setup is a single
    # one and it lives in `aerset_domain.observability`.
    #
    # `json` ALWAYS outside a laptop. `console` exists for reading in a terminal
    # and is the one thing that must not reach stg or pro — which is why the
    # default is already the right one and the other has to be asked for.
    log_level: str = "INFO"
    log_format: str = "json"

    # --- Agent (F6) ----------------------------------------------------------
    # Embedding the user's query for retrieval. Same backends as the worker;
    # `dev` is deterministic and non-semantic, so retrieval quality is only real
    # once this points at the same model the corpus was embedded with.
    embeddings_backend: str = "dev"
    embeddings_url: str = ""

    # Generation. `stub` returns a deterministic, honest placeholder that still
    # cites the retrieved sources, so the endpoint and the UI work with no key.
    # `gemini` needs GEMINI_API_KEY. The generator NEVER decides what paperwork
    # is required — the deterministic engine already did; it explains and cites.
    generation_backend: str = "stub"
    gemini_api_key: str = ""

    # --- AI gateway (aerset#610, #603) ---------------------------------------
    # `direct` (default): the provider keys of the operator, as ever. `litellm`: every model
    # call of a studio goes through the team's LiteLLM proxy with THAT studio's virtual key,
    # minted on first use and stored sealed (`ai_gateway_keys`, migration 0169). Off unless
    # all of the settings below are present: a half-configured gateway refuses to start the
    # feature rather than serving calls on the wrong key.
    ai_backend: str = "direct"
    #: The proxy's data plane (`:4000`): the models. The management API (`/key/*`) lives on
    #: the backend service (`:4001`) and answers 404 on this one.
    litellm_base_url: str = ""
    litellm_admin_url: str = ""
    #: The issuer user's key: may only mint and delete keys of its own team. Secret.
    litellm_issuer_key: str = ""
    litellm_team_id: str = ""
    litellm_key_alias_prefix: str = ""
    #: Seals the stored tokens. Secret, api and worker only (never the agent).
    ai_keys_secret: str = ""
    #: The ceiling of each studio's key per month, USD. A flat figure for stg; the rule for pro
    #: (plan-based, packs, grants) is the owner's decision and is not made here.
    litellm_key_budget_usd: float = 2.0
    #: JSON `{"aerset name": "proxy model_name"}` for names the proxy registers differently.
    litellm_model_map: str = ""
    # **WHICH MODEL IS NOT A SETTING ANY MORE, and that is issue #99.**
    #
    # `gemini_model`, `gemini_ocr_model` and `gemini_image_model` lived here,
    # fed by `GEMINI_MODEL` / `GEMINI_OCR_MODEL` in the base ConfigMap: one value
    # for the four plans, and a full deploy to change it. Gemini is the largest
    # measured cost of the product, so which model answers a FREE tenant and
    # which answers an EXPERT one is a margin lever, not a deployment detail.
    #
    # It lives in `aerset_domain.entitlements.PLAN_MODELS` (per plan, in git)
    # and can be overridden per plan from the panel, which writes `model_choices`
    # (migration 0075). The API asks `aerset_api.model_for_request.served_model_for`
    # once per request and passes the answer to the call AND to `record_usage`, so
    # the cost recorded is the cost of the model that ran.
    #
    # They are DELETED rather than kept as a fallback, deliberately. A setting
    # that nothing reads is the trap this repo has already documented twice
    # (`extra="ignore"` swallows it): it would sit in the ConfigMap looking
    # authoritative. And a setting that something reads would be a second default
    # next to `PLAN_MODELS`, which is how two answers to one question start.
    #
    # The rule that did NOT move is the one that cost money: **never a `*-latest`
    # alias.** It is no longer defended by a comment — the panel cannot offer one
    # (`aerset_domain.model_eligibility.is_alias`), the resolution refuses one that was
    # written by hand, and `main.py` still checks at startup that the pinned
    # defaults are still served.

    # Is the user shown the list of sources backing the answer?
    #
    # On in stg, OFF in pro while the agent is being tried out: what is wanted
    # first is the quality of the answer without the citation apparatus around it.
    #
    # Turning it off does NOT relax the grounding rule — the model still cannot
    # assert what the sources do not say, and with an empty corpus the stub is
    # still what answers. The only thing that changes is whether the backing is
    # shown. It also changes the prompt: with no visible list the model is
    # forbidden to number, because a text sprinkled with [1] pointing at nothing
    # looks like a broken answer.
    #
    # TRUE by default. The product promises that a normative claim says where it
    # comes from, so a deployment that forgets this variable fails towards showing
    # too much, not towards showing too little.
    show_citations: bool = True

    # --- The cable to `apps/agent` (ADR-057, wave 90) --------------------------
    # Where the assistant lives now. A ClusterIP `Service` with no `HTTPRoute`:
    # this API is the only thing that may reach it, and what enforces that is the
    # product's first `NetworkPolicy` and not this string.
    #
    # **EMPTY MEANS THE IN-PROCESS ENGINE, and that is the switch this wave turns
    # over.** It is not a fallback for a bad day: it is what keeps a laptop, the
    # test suite and the evaluation bench running the same loop without a second
    # process, and it is what makes the change revertible with a ConfigMap key
    # instead of an image. Both overlays set it, so stg and pro relay.
    #
    # The failure it CANNOT have is the quiet one: a typo here must not fall back
    # to the in-process engine and serve a perfectly good answer from the wrong
    # place. So the value is read once and, when it is set, a transport failure is
    # an `error` event and never a silent switch — see
    # `aerset_api.agent_link.relay_turn`.
    agent_url: str = ""

    # The key this service signs a STUDIO TURN TOKEN with (2026-09-18, the
    # owner's «dotar al agente de más inteligencia»). `flight_requirements` in
    # `apps/agent` needs the weather window and the airspace over a point, and
    # both live behind `current_principal` on this API — the agent has no
    # identity of its own (ADR-057) and must never hold a person's session. So
    # every relayed turn carries a string THIS process signed, naming the tenant,
    # the person, the role and the language, worth five minutes, that
    # `auth.current_principal` opens for a GET on the two routes named in
    # `auth.TURN_TOKEN_PATHS` and for nothing else. Only this pod holds the key:
    # a compromised agent cannot mint one for a tenant nobody asked about.
    #
    # Empty is a legitimate state that DEGRADES: no token travels, the tool
    # answers `weather: not_configured` and the turn goes on without it — the
    # shape of `google_geocoding_api_key`. The manifest still mounts it as a
    # required secret (#149): a cluster without it should fail to start rather
    # than silently serve an assistant that never looks at the sky.
    agent_turn_secret: str = ""

    # --- Agent traces (LangSmith) ---------------------------------------------
    # OFF by default EVERYWHERE, local included, and not out of generic caution:
    # a trace carries the operator's question, the corpus text that was retrieved
    # and the answer. That is a customer's content leaving towards a third party,
    # so turning it on has to be a deliberate act and not something inherited
    # from a default.
    #
    # What it adds, which is NOT what `costs.py` adds: that one already says what
    # each answer costs to the nanoeuro; this says WHY the answer came out the
    # way it did — which fragments were retrieved, which tools the model asked
    # for and how many rounds the loop made.
    #
    # The key and the endpoint are read by the SDK from the environment
    # (`LANGSMITH_API_KEY`, `LANGSMITH_ENDPOINT`). `langsmith_api_key` is
    # declared here ONLY so the «on and with no key» combination can be warned
    # about, which otherwise is silence: somebody waiting for traces that were
    # never going to arrive.
    langsmith_tracing: bool = False
    langsmith_api_key: str = ""

    # Where uploaded documents live. `local` is development only: a pod with
    # state does not survive a rescheduling. `gcs` needs GCS_BUCKET and ambient
    # credentials (Workload Identity in the cluster).
    #: Reverse geocoding, used ONLY to learn which country a spot is in — which
    #: is what decides whether our Spanish sources can speak for it. Empty means
    #: no lookup, and no lookup means no claim: spots fall back to
    #: `sin_cobertura` rather than being classified with sources that may not
    #: apply to them.
    google_geocoding_api_key: str = ""

    storage_backend: str = "local"
    # Writable without root, which /var/lib is not. Development only and
    # ephemeral by design: production sets STORAGE_BACKEND=gcs.
    storage_local_dir: str = "/tmp/aerset-documents"
    gcs_bucket: str = ""

    # Catalog photos: ANOTHER bucket, and over it this API only has read access.
    #
    # Separate from `gcs_bucket` on purpose. That one holds tenant documents
    # —insurance, licences— and this one reference data that is the same for
    # everybody. With a single bucket, the write permission the back office needs
    # for the photos would reach the customers' documents too.
    #
    # Empty = the catalog is served with no photos, which is exactly what happens
    # in an environment where none has been uploaded yet.
    catalog_bucket: str = ""
    # And its DIRECTORY, which was missing (review #166, B1). With
    # `STORAGE_BACKEND=local` this API asked for the catalog bucket and the
    # DOCUMENTS directory, so it looked for the photos in
    # `/tmp/aerset-documents/catalog/…` while they were in
    # `/tmp/aerset-catalog`: six broken images at once in `/studio/catalogo`, on
    # any laptop. In stg and pro it was invisible because with `gcs` the bucket
    # was the right one and nobody looks at the directory.
    #
    # The value is the SAME as the back office's (`catalog_local_dir`), which is
    # who writes them: two services with two different directories for the same
    # store is the bug above all over again, from the other end.
    catalog_local_dir: str = "/tmp/aerset-catalog"

    # The MEDIA LIBRARY (ADR-060, issue #383): a studio's photo and video
    # originals, in a bucket of their OWN per environment — never the documents
    # one, whose versioning is a paper's. Same `STORAGE_BACKEND` switch as the
    # rest. With `local` the files live under `media_local_dir` and the upload
    # and download routes go through a development-only door of this API
    # (`routes/media.py::_local_*`), refused outside `ENVIRONMENT=local`.
    media_bucket: str = ""
    media_local_dir: str = "/tmp/aerset-media"
    #: The whole feature's switch while it is in trials: TRUE in stg, FALSE in pro
    #: until the add-on is verified and the owner flips it. Off, the media routes
    #: answer 404, the storage counters do not travel in `/v1/tenant`, and the
    #: SAME key read by the web hides the screen and the pricing rows. Read
    #: through `media_library_on()`, never here directly.
    media_library_enabled: bool = False
    #: The studio origins a browser may UPLOAD media from, comma separated: the
    #: resumable session is opened for one of them (its CORS), so a session cannot be
    #: opened for somebody else's site. Per environment in the overlays.
    media_upload_origins: str = "http://localhost:3000,http://app.localhost:3000"
    #: Whether the public waiting list takes new addresses. FALSE until somebody
    #: decides otherwise, and read by the API because the API is public: a closed
    #: page in the web would not stop whoever posts to `/v1/public/waitlist`.
    #: Closed on 2026-11-04: from 2026-11-01 a bot signed up 87 third-party
    #: addresses and none confirmed, so each sign-up was a mail with our domain to
    #: somebody who never asked for it.
    waitlist_open: bool = False
    #: reCAPTCHA for the two public forms (`recaptcha.py`). The site key is public:
    #: the browser sends it. There is no secret, because the api asks Google with
    #: its own identity. Per environment in the overlays; see `infra/gcp/recaptcha.sh`.
    recaptcha_site_key: str = ""
    recaptcha_project: str = ""
    #: Below this a form is refused. 0.5 is Google's suggested start, to be tuned
    #: with the scores `recaptcha_evaluado` logs. A cost of being too strict is a
    #: person told to write to us; a cost of being too loose is the daily cap.
    recaptcha_min_score: float = 0.5

    # The instance's key-encryption key for the studios' own AI provider keys (#612):
    # base64 of 32 random bytes. `SecretStr` so a dumped Settings never prints it.
    # Empty = the instance cannot store a studio key and says so (409), never stores one
    # in the clear. Cloud replaces the wrapper with a KMS one (`aerset_api.ai_keys`).
    byok_kek: SecretStr = SecretStr("")
    # Open-Meteo commercial API key (Standard plan, contracted 2026-08-14:
    # 29 EUR/month, 1M calls/month — issue #182). Empty = free-tier hosts,
    # which are NON-COMMERCIAL: acceptable only on a laptop. The single
    # gate (`routes/geo.py::_open_meteo`) switches every call to the
    # customer host when this is set, so stg and pro MUST carry it — the
    # deployment references it as a required secret on purpose: a missing
    # key breaks the rollout instead of silently degrading to a licence
    # violation.
    open_meteo_api_key: str = ""
    # AEMET OpenData API key (issue #287): the latest observation of the station
    # nearest to a point, shown beside the forecast's «now». OPTIONAL, and that
    # is the difference with Open-Meteo's: without it the nowcast block says out
    # loud that it is not configured and nothing else changes — the forecast and
    # its verdict never read it. Read from the environment at runtime (never
    # inlined, never a URL parameter: AEMET takes it in the `api_key` HEADER).
    # The owner requests it by email; `docs/PENDIENTE-DUENO.md` has the steps.
    aemet_api_key: str = ""
    # ElevenLabs (#341, wave D): the PREMIUM voice of «Rodando». OPTIONAL, of the
    # #228 kind: without it every plan hears the browser's own voice — the routes
    # answer 503 `voice.unavailable`, the client falls back, and the process says
    # `elevenlabs_not_configured` ONCE at WARNING. Never a 500 and never an alert
    # left unsaid. Read at runtime from `aerset-secrets`; it never reaches a URL
    # or argv (it travels in the `xi-api-key` header). **It is an ADMIN key today**
    # (2026-10-01): replacing it with one restricted to text_to_speech and
    # speech_to_text is written in `infra/kustomize/base/README.md`.
    elevenlabs_api_key: str = ""
    # The FOUR voices: one per language and gender (the owner's decision of
    # 2026-10-01: the pilot chooses only the gender and the language; WHICH voice is
    # ours). Three were designed for Aerset with Voice Design and one comes from the
    # library, all in the Creator account (a library voice on the free plan answers
    # 402 `paid_plan_required`). The ConfigMap declares the four keys
    # (`ELEVENLABS_VOICE_{ES,EN}_{M,F}`); these defaults are the same ids so a laptop
    # with the key speaks with the same voices. Changing a voice is a ConfigMap key,
    # never a deploy of code; the phrase cache keys on the voice.
    elevenlabs_voice_es_m: str = "NpjVpALvubyx4hk2Nf4l"  # «Aerset ES Masculina v1»
    elevenlabs_voice_es_f: str = "EmBUXL7XIn8PEfFbcAfu"  # «Aerset ES Femenina v2»
    elevenlabs_voice_en_m: str = "WOYn3Yb1H2WODrDnaaBn"  # «Aerset EN Male v2»
    elevenlabs_voice_en_f: str = "aHCytOTnUOgfGPn5n89j"  # «Bea, Corporate…» (library)

    # There is NO switch for the weather of a past day any more (issue #262 had
    # `OPEN_METEO_ARCHIVE_ENABLED`, waiting for the Professional plan): the section
    # reads the forecast endpoint's own past window, which the Standard plan
    # carries — `routes/flight_context.py::OPEN_METEO_PAST_URL` has the measurement.

    # The App Secret of the Meta app (issue #228). **It is the SAME credential as
    # `META_CLIENT_SECRET` in the web pod**, and that is why the key is named the
    # same on both sides: there it signs the OAuth exchange, here it verifies the
    # HMAC of the `signed_request` of the data-deletion callback Meta requires.
    # Two names for the same secret is how one gets rotated and the other does
    # not.
    #
    # **Empty = the callback does not exist** (404), and that is the only safe
    # default: with no secret there is no signature to check, and a deletion
    # endpoint that believes whatever reaches it is an account-deleting button
    # published on the internet. Same reasoning as `stripe_webhook_secret`.
    meta_client_secret: str = ""

    # The public site. **It already exists in the shared ConfigMap** (the web
    # reads it as Astro's `site`), so declaring it here adds no infrastructure:
    # the API pod mounts that same ConfigMap with `envFrom`.
    #
    # It is used by the waiting-list confirmation email (issue #155), which has
    # to carry two ABSOLUTE links —an email has nowhere to resolve a relative path
    # from— and they are the only two links of the product opened by somebody who
    # is not a customer yet. The default is a laptop's, and a deployment that
    # forgets it sends people to `localhost`: the same bug `STRIPE_RETURN_URL` had
    # in stg, and which was only spotted because the address bar looked wrong.
    public_site_url: str = "http://localhost:3000"
    # The STUDIO's origin: `app.aerset.com` once the studio has its own host
    # (`APP_HOST_SPLIT`), the apex before. The same `STUDIO_URL` key of the
    # shared ConfigMap the worker already reads for its buttons. Only the links
    # into a screen that needs a session use it (the team invitation); empty
    # falls back to `public_site_url`, where the web answers them with a 301.
    studio_url: str = ""
    # Lightwake's public origin, where «Pensar ideas en Lightwake» (issue #615) sends
    # the browser with an opaque code. The environment sets it (stg is
    # `https://studio.stg.lightwake.app`). EMPTY by default: no button, no route.
    lightwake_url: str = ""

    # --- Email -----------------------------------------------------------------
    # `console` writes the message to the log and reports success — the default
    # everywhere without credentials, so nothing can accidentally mail a real
    # operator from a laptop. `ses` needs MAIL_SENDER and AWS credentials.
    #
    # A failed send NEVER breaks the notice: every email here also exists as an
    # in-app notification, and that notification is the source of truth. Email
    # is the second channel, not the channel.
    mail_backend: str = "console"
    # Regional, and not a detail to revisit: the identity, the configuration set
    # and the IAM policy ARNs are all tied to it. See infra/aws/SES.md.
    mail_region: str = "eu-west-1"
    # Must be on the verified domain. Empty degrades to console with a warning.
    mail_sender: str = ""
    # Bound to the identity in AWS as the default too. Named here as well because
    # a send with no configuration set emits no bounce or complaint events at
    # all, and the first symptom of that is the domain getting blocked.
    mail_configuration_set: str = "lowlevel-transactional"

    # --- App Attest (issue #261, carril C1) ------------------------------------
    # Whether a phone MUST attest before it is handed a credential.
    #
    # **FALSE by default, and the default is the honest one rather than the
    # convenient one**: App Attest does not exist on the iOS Simulator, it does
    # not exist on Android (Play Integrity is out of C1 — no Google account yet)
    # and it does not exist on the web build. So a laptop cannot attest, and a
    # process that required it by default would make linking a phone impossible
    # on the only machine where this is developed.
    #
    # **True in stg and pro from the base ConfigMap.** It is not derived from
    # `environment` the way `dev_auth_bypass_active` is, and that asymmetry is
    # deliberate: the bypass is a switch whose dangerous direction must take
    # deliberate work, and this one is a switch whose dangerous direction is
    # being UNABLE to link a real phone — an operator in a field, with the app in
    # front of them, locked out by a flag. That is an operational decision per
    # environment and it belongs in an overlay somebody can read and change
    # without a deploy of this image.
    app_attest_required: bool = False
    # The Apple team and bundle that make up the App ID. `rpIdHash` is the
    # SHA-256 of `<team>.<bundle>`, so a wrong value here refuses EVERY
    # attestation with `app` — loudly, which is the right way round.
    #
    # They are settings and not constants because the same image serves stg and
    # pro and because an App ID is the kind of thing that changes when an Apple
    # account does. The defaults are this product's real values
    # (`apps/mobile/eas.json` and `app.json`), so an environment that sets
    # neither still verifies correctly.
    # --- The September plan gates (issue #306) ---------------------------------
    # Whether the gates of `entitlements.DEFERRED_GATES` CLOSE. The owner's
    # decision of 2026-09-23: those five get their plan, printed on `/precios`,
    # and none of them closes during the closed beta — this switches them on when
    # it ends (task t32).
    #
    # **FALSE by default and in both overlays**, the direction that cannot hurt:
    # a forgotten key leaves a feature open to a Gratis, recoverable by editing
    # one ConfigMap key; the opposite would close, the day a deploy forgot it, a
    # screen somebody was already using. It is the SAME key of the SAME ConfigMap
    # the web reads (`apps/web/src/lib/config.ts`), so a screen and a route cannot
    # disagree about whether a door is shut. It touches NOTHING else: the gates
    # that were already enforced (`extended_forecast`, the quotas…) do not read
    # it. Read through `tenancy.opens_now`, never here directly.
    plan_gates_enforced: bool = False
    app_attest_team_id: str = "APPLETEAM0"
    #: The iOS bundle ids whose App Attest the API accepts, comma separated. Two
    #: during the rename (#317): the new `com.aerset.app` and the one the builds
    #: already installed carry. Drop the old one once no linked phone uses it.
    app_attest_bundle_id: str = "com.aerset.app,studio.lowlevel.app"

    @property
    def app_attest_app_ids(self) -> tuple[str, ...]:
        """Apple App IDs (`<team>.<bundle>`), in the order they are tried."""
        from aerset_domain.app_attest import app_id_of

        bundles = [b.strip() for b in self.app_attest_bundle_id.split(",") if b.strip()]
        return tuple(app_id_of(self.app_attest_team_id, b) for b in bundles)

    @property
    def app_attest_allows_development_builds(self) -> bool:
        """Whether an `appattestdevelop` aaguid is accepted.

        A build run from Xcode or installed from a development profile attests
        with a different aaguid. That still proves a Secure Enclave and an
        Apple-signed chain; what it does NOT prove is that the binary came from
        the App Store — so it is exactly what stg wants (a dev client on a real
        phone is the only way this gets exercised at all) and exactly what
        production must not have.

        Derived rather than given its own variable, because the two questions
        have one answer per environment and a second switch would be a second
        place to get it wrong. `!= "pro"` and not `in ("local", "stg")` is the
        one place in this file that deliberately fails OPEN, and it is the safe
        direction here: a fourth environment nobody added to a list would
        otherwise refuse every development build on the day it is created, which
        is the failure mode this whole flag exists to avoid — and production,
        the only place where it matters, is named explicitly.
        """
        return self.environment != "pro"

    @property
    def dev_auth_bypass_active(self) -> bool:
        """Whether the bypass is REALLY on. Read this, never `dev_auth_bypass`.

        The flag on its own defines a fixed, published token that mints an OWNER
        principal for whoever presents it — the whole of authentication, off. It
        is `false` in both overlays today and CI has a gate, but every one of
        those guards lives OUTSIDE this process: a ConfigMap edit, a
        `kubectl set env`, a fifth environment nobody added to the CI list, or a
        new overlay copied from the wrong one all arrive here with nothing left
        in the way. `environment` is the one fact the process knows about
        itself, so the two are ANDed once, here, and every caller reads the
        result. Same reasoning as `stripe_webhook_secret` being required: the
        dangerous direction has to be the one that takes deliberate work.
        """
        return self.dev_auth_bypass and self.environment == "local"

    @property
    def serve_openapi(self) -> bool:
        """Whether THIS process serves `/openapi.json`, `/docs` and `/redoc`.

        The API is internal (ADR-007): today the browser never reaches it, the
        web proxies it server-side, and only two `Exact` webhook paths are
        published to the internet (`infra/kustomize/base/httproute-webhook.yaml`).
        So the interactive docs and the schema route have **no audience outside a
        laptop** — serving them in stg and pro is surface with nobody on the other
        side of it. They are off there, and the contract is instead published as
        an artifact, out of band, by `scripts/gen_openapi.py`, which calls
        `app.openapi()` directly and does not depend on this route.

        This is also the foundation issue #84 builds on: when #87 gives the API
        its own domain, exposing the contract stops being a FastAPI default and
        becomes a deliberate decision made here, with its own auth story (see the
        exposure design in `scripts/gen_openapi.py`). `== "local"` and not
        `not in ("stg", "pro")` on purpose — the second fails OPEN the day a
        `sbx` or preview environment exists, the same trap as `dev_auth_bypass`.
        """
        return self.environment == "local"


@lru_cache
def get_settings() -> Settings:
    return Settings()
