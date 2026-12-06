# SPDX-License-Identifier: AGPL-3.0-or-later
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # The store, for the orphan sweep. Same names and same defaults as the API:
    # it is THE SAME store, and two sources of truth about where the files are
    # would be two places to get it wrong.
    storage_backend: str = "local"
    storage_local_dir: str = "/tmp/aerset-documents"
    gcs_bucket: str = ""

    # The store for the CATALOG PHOTOS, which is ANOTHER one (issue #131). Same
    # names and same defaults as the back office, for the same reason as above:
    # they are written there and swept here, and two different ideas about where
    # the photos are would be two places to get it wrong.
    #
    # `CATALOG_BUCKET` already reached this process —the worker mounts the whole
    # `aerset-config` ConfigMap through `envFrom` and that literal has been
    # there since the bucket exists—, it is just that nobody read it. In stg and
    # pro it points at a different bucket from the documents one; in local it is
    # not even the same disk. See `jobs/storage_sweep.py`.
    catalog_bucket: str = ""
    catalog_local_dir: str = "/tmp/aerset-catalog"

    # The store for the studio's MEDIA (ADR-060, issue #383), a FOURTH one. Same
    # names and defaults as the API, which writes it; here it is swept and its
    # per-studio bytes reconciled against the ledger (`jobs/storage_sweep.py`).
    # Empty with `gcs` = the media half is skipped and says so at INFO.
    media_bucket: str = ""
    media_local_dir: str = "/tmp/aerset-media"

    # The store for the CORPUS PDFs, which is a THIRD one (issue #172). Same
    # `STORAGE_BACKEND` as the two above — one switch for "where this
    # environment's files live" — and a bucket of its own, one per environment.
    #
    # Until this issue the 21 PDFs lived ONLY on Martin's laptop: there is a
    # `.gitignore` inside `corpus/files/` excluding them, so the image has never
    # carried them and `python -m aerset_worker.ingest_corpus` inside the pod
    # failed with `missing corpus file` on 21 of 23 documents.
    #
    # Empty with `STORAGE_BACKEND=gcs` is NOT harmless and does not degrade:
    # reading the corpus from the image's directory reads an EMPTY directory,
    # i.e. 21 "missing" documents instead of one configuration error. See
    # `corpus/store.py::build_corpus_store`.
    corpus_bucket: str = ""
    # Empty = the repository's own `corpus/files/`, which is where a laptop
    # already has them. So the local path does not change with this issue: drop
    # the PDF there and ingest, exactly as before.
    corpus_local_dir: str = ""

    # The worker connects as the OWNER role: its job is ingesting the corpus,
    # which writes corpus_documents/corpus_chunks — reference tables the
    # application role only has SELECT on. Same reason the MITECO importer uses
    # the admin URL.
    admin_database_url: str = Field(
        default="postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
        validation_alias="ADMIN_DATABASE_URL",
    )

    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    # `json` or `console`. Same names and same defaults as the API and the back
    # office: there is one single setup, in `aerset_domain.observability`.
    # `console` is for reading in a terminal and must not leave a laptop.
    log_format: str = Field(default="json", validation_alias="LOG_FORMAT")
    # AERSET_ENV, not ENVIRONMENT: the latter collides with Lilya's own global
    # settings and is deleted at package import. See aerset_worker/__init__.py.
    environment: str = Field(default="local", validation_alias="AERSET_ENV")

    # --- The job board (issue #231) ------------------------------------------
    # Whether the board exists in this environment AT ALL. **The same
    # `JOB_BOARD_UI` key the web reads**, out of the same `aerset-config`
    # ConfigMap both pods mount — the precedent of `PRIVATE_PREVIEW`, and for
    # the same reason: two names for one fact is how a screen and a job end up
    # disagreeing about whether a feature is live.
    #
    # Here it stops `job_alert_sweep` and nothing else. The reasoning for why
    # that is ONE decision with the screens and not two, and why the retention
    # sweep is deliberately NOT gated by it, is in `jobs/job_alert_sweep.py`.
    #
    # Defaults to False, the direction that cannot hurt: a deployment that
    # forgets the key does not mail anybody about a board it is not serving.
    job_board_ui: bool = Field(default=False, validation_alias="JOB_BOARD_UI")

    # --- The DJI import (issues #242, #243) ----------------------------------
    # The developer credential DJI's keychain API authenticates with. **It is
    # never logged, never written to a file and never copied anywhere**: it goes
    # from here to `dji-log`'s `--api-key` and nowhere else.
    #
    # Empty is a legitimate state and it degrades rather than crashing: an
    # environment with no key answers `dji.unavailable` on every import, which is
    # exactly what a revoked key looks like — and DJI's agreement says they may
    # revoke it «in DJI's sole discretion at any time», so that path has to work.
    # Litchi and Airdata go on importing either way.
    #
    # `DJI_API_KEY` and not `DRONELOG_DJI_API_KEY`: that second name belongs to
    # the compose test bench (`docker-compose.yml`, the AGPL `open-dronelog`
    # service ADR-026 describes), and giving the product's own secret the name of
    # a test bench's would be the first half of pointing one at the other.
    dji_api_key: str = Field(default="", validation_alias="DJI_API_KEY")
    # The CLI of `dji-log-parser` (MIT, 0.5.7), installed by the image with its
    # sha256 verified. A name and not a path so `PATH` decides; a path works too
    # and is what a laptop uses to point at a downloaded binary.
    dji_log_binary: str = Field(default="dji-log", validation_alias="DJI_LOG_BINARY")
    # The glTF optimiser (issue #273). In the image it is the `gltf-transform`
    # shim under `/opt/gltf` (see the Dockerfile's `gltf` stage); on a laptop it
    # is whatever `pnpm dlx @gltf-transform/cli` left on the PATH, or empty to
    # leave the queue alone — a worker without the tool must not mark rows
    # `failed` for a reason that is its own.
    gltf_transform_binary: str = Field(
        default="gltf-transform", validation_alias="GLTF_TRANSFORM_BINARY"
    )
    # How long an unconfirmed proposal is kept. Zero means «use the domain's
    # number», which is where the reasoning lives (`djilog.IMPORT_RETENTION_DAYS`);
    # this exists so an incident can shorten it without a deploy, the shape
    # `LOG_LEVEL` already has.
    dji_import_retention_days: int = Field(default=0, validation_alias="DJI_IMPORT_RETENTION_DAYS")

    # --- Embeddings ----------------------------------------------------------
    # `dev`   — deterministic, no model, no downloads. For local dev and tests;
    #           NOT semantically meaningful, only exercises the pipeline.
    # `bge-m3`— fastembed in process (needs the `embeddings` extra + a ~2 GB
    #           model download). Self-hosted, CPU-capable for batch ingestion.
    # `tei`   — an external HuggingFace Text Embeddings Inference server
    #           (embeddings_url), the production shape for GPU serving.
    embeddings_backend: str = Field(default="dev", validation_alias="EMBEDDINGS_BACKEND")
    embeddings_url: str = Field(default="", validation_alias="EMBEDDINGS_URL")
    # `gemini` — gemini-embedding-2 through the public API. It is the backend
    # actually used: the self-hosted ones need a model server the cluster can
    # reach, and while that server did not exist the corpus sat unloaded. The
    # SAME key generation uses; separating them would be one more key to rotate
    # and nothing gained, because both talk to the same provider.
    gemini_api_key: str = Field(default="", validation_alias="GEMINI_API_KEY")

    # --- AI gateway (aerset#610): the same values as the API, same names ------
    ai_backend: str = Field(default="direct", validation_alias="AI_BACKEND")
    litellm_base_url: str = Field(default="", validation_alias="LITELLM_BASE_URL")
    litellm_admin_url: str = Field(default="", validation_alias="LITELLM_ADMIN_URL")
    litellm_issuer_key: str = Field(default="", validation_alias="LITELLM_ISSUER_KEY")
    #: Read-only key of the proxy for the daily reconciliation (`/spend/logs/v2`).
    litellm_read_key: str = Field(default="", validation_alias="LITELLM_READ_KEY")
    litellm_team_id: str = Field(default="", validation_alias="LITELLM_TEAM_ID")
    litellm_key_alias_prefix: str = Field(default="", validation_alias="LITELLM_KEY_ALIAS_PREFIX")
    ai_keys_secret: str = Field(default="", validation_alias="AI_KEYS_SECRET")
    litellm_key_budget_usd: float = Field(default=2.0, validation_alias="LITELLM_KEY_BUDGET_USD")
    litellm_model_map: str = Field(default="", validation_alias="LITELLM_MODEL_MAP")
    #: Largest tolerated gap between the proxy's spend and `usage_events`, USD per studio/day.
    ai_reconcile_tolerance_usd: float = Field(
        default=0.05, validation_alias="AI_RECONCILE_TOLERANCE_USD"
    )

    # --- Asyncz ops dashboard (:8002) ---------------------------------------
    # Empty password locks the dashboard (deny-all). The dashboard exposes
    # run/pause/remove controls, so it is never left open.
    dashboard_user: str = Field(default="admin", validation_alias="DASHBOARD_USER")
    dashboard_password: str = Field(default="", validation_alias="DASHBOARD_PASSWORD")
    dashboard_port: int = Field(default=8002, validation_alias="DASHBOARD_PORT")
    worker_log_dir: str = Field(default="/var/log/aerset-worker", validation_alias="WORKER_LOG_DIR")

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

    # --- The notice mail (jobs/notice_mail.py, issue #262) -------------------
    # The key the unsubscribe link in that mail's footer is signed with. It is
    # shared with whoever VERIFIES the link — today `apps/web`, because the
    # column it flips belongs to Better Auth and Node is its only writer — so
    # the two have to be given the SAME value under the SAME name, exactly as
    # `META_CLIENT_SECRET` already is between the web and the API. Two names for
    # one secret is how one gets rotated and the other does not.
    #
    # EMPTY IS A LEGITIMATE STATE AND IT DEGRADES: with no secret the mail still
    # goes out and its footer names the account screen instead of carrying a
    # link. That is the rule `STUDIO_URL` already lives by — a button that leads
    # nowhere is worse than no button — and it is what lets this ship before the
    # key exists in a cluster.
    notice_link_secret: str = Field(default="", validation_alias="NOTICE_LINK_SECRET")

    # --- The notice PUSH (jobs/notice_push.py, issue #263) -------------------
    # Whether the bell also reaches the lock screen of the phone in the field.
    # **Default ON, and the switch is not a feature flag**: the job sends nothing
    # at all until somebody registers a handset, so a cluster with no app
    # installed does exactly what it did before. What this exists for is the
    # other direction — turning it off in one place, without a rollback, the day
    # Expo is the thing that is broken.
    expo_push_enabled: bool = Field(default=True, validation_alias="EXPO_PUSH_ENABLED")
    # Expo's own access token, and it is OPTIONAL because Expo's push API does not
    # require one: a token is a string Expo minted, and whoever holds it can send
    # to it. Setting this makes Expo REFUSE unsigned sends for the project, which
    # is what closes that door — so it is a *not yet* and not a nicety, and it
    # cannot be minted before the Expo project exists (see `docs/MOBILE.md`).
    #
    # EMPTY IS A LEGITIMATE STATE AND IT DEGRADES TO «send without it»: that is
    # exactly how Expo Go works today, and refusing to send without a token would
    # make this job dark for the whole of the period before the owner creates the
    # project.
    expo_access_token: str = Field(default="", validation_alias="EXPO_ACCESS_TOKEN")

    # --- The watchdog (jobs/watchdog.py) -------------------------------------
    # Who it warns when something on the platform goes wrong. **It is not a
    # customer's address**: it is the address of whoever operates this. It comes
    # from the same `OWNER_EMAIL` that already travels in the base ConfigMap, so
    # there are not two places to change it.
    #
    # EMPTY IS NOT HARMLESS: with no recipient the watchdog runs all its checks,
    # leaves its `platform_alert` lines in the log and sends nothing. It says so
    # with a warning, because a mute watchdog is worse than none.
    owner_email: str = Field(default="", validation_alias="OWNER_EMAIL")
    # Where the warning mail's button points. Empty = a mail with no button,
    # same criterion as `STUDIO_URL` in `document_expiry`: a button that leads
    # to `localhost` from production is worse than no button.
    backoffice_url: str = Field(default="", validation_alias="BACKOFFICE_URL")

    # --- The health of the services we depend on (`/estado`, 2026-10-01) -------
    # How often the probes run, in seconds: the floor for every probe (one that is
    # heavier, like Google Cloud's incidents feed, keeps its own longer interval).
    # The scheduler fires every `service_health_interval_s`; a ConfigMap edit and a
    # restart move it, the shape `LOG_LEVEL` has. See `jobs/service_health.py`.
    service_health_interval_s: int = Field(
        default=300, validation_alias="SERVICE_HEALTH_INTERVAL_S"
    )
    # Consecutive bad readings before the watchdog mails (`service_health.py::alert_sustained`).
    service_health_alert_after: int = Field(
        default=3, validation_alias="SERVICE_HEALTH_ALERT_AFTER"
    )

    # ElevenLabs' own usage figure (`jobs/provider_usage.py`, coordinator's decision for
    # #345): the SAME `aerset-secrets`/ELEVENLABS_API_KEY the API's voice uses, read
    # here so the panel reads a table and never calls ElevenLabs. Needs `user_read`.
    # Empty is legitimate: the job writes `not_configured` and the panel says so.
    elevenlabs_api_key: str = Field(default="", validation_alias="ELEVENLABS_API_KEY")


@lru_cache
def get_settings() -> Settings:
    return Settings()
