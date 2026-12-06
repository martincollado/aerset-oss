# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuration. Same shape as the other four (`pydantic_settings`, `@lru_cache`).

**What this service holds and the MCP server deliberately does not**: a database
URL and a provider key. `apps/mcp/src/aerset_mcp/config.py` opens with the
observation that it is the only one of the six with neither; this is the seventh,
and it has both — so everything `test_secret_blast_radius.py` is strict about
applies here in full, and the Deployment lists its keys one by one with
`secretKeyRef` (issue #149).

**The database URL is the `aerset_agent` role and never `aerset_app`.**
Migration 0129 creates it with `SELECT` and nothing else over the eighteen tables
the tools read. Pointing this at the app role would hand a language model's tool
loop the product's whole write surface; pointing it at the owner would delete RLS
without an error anywhere (CLAUDE.md, «Database roles»).

**What is NOT here, on purpose:** no session secret, no Stripe key, no storage
bucket, no `admin_database_url`. This process authenticates nobody, persists
nothing and prices nothing — the API does all three (ADR-057).
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    #: The agent's OWN role (migration 0129): `NOSUPERUSER NOBYPASSRLS`, `SELECT`
    #: and nothing else. `db.session_for` is what puts the tenant and the user
    #: into the transaction; without that context the tenant tables are `FORCE
    #: ROW LEVEL SECURITY` and answer **zero rows with no error**.
    database_url: str = "postgresql+asyncpg://aerset_agent:aerset_agent@localhost:5433/aerset"

    #: The provider key for the model AND for the embedding of a corpus search.
    #: It lives in this process since ADR-057 and no longer answers the
    #: assistant's calls from the API's.
    gemini_api_key: str = ""

    #: The SECOND provider's key (#272, 2026-09-19). `provider.model_for` reads it
    #: when a plan is pointed at an OpenAI model from `/modelos`. Empty is a
    #: legitimate state that DEGRADES rather than one that refuses to start: the
    #: turn is served by the plan's Gemini reserve with `provider_key_missing` at
    #: ERROR, because the key is provisioned in the owner's console after this
    #: manifest exists — the Apple/Meta shape of #228, not the SES asymmetry —
    #: and until a plan names an OpenAI model nothing reads it.
    openai_api_key: str = ""

    # --- AI gateway (aerset#610) --------------------------------------------
    # The agent holds NO issuer key and NO sealing secret: the API mints the studio's key and
    # hands it over per turn in the `x-aerset-ai-key` header. Only the proxy's address lives here.
    litellm_base_url: str = ""
    #: JSON `{"aerset name": "proxy model_name"}` (same as the API's).
    litellm_model_map: str = ""
    #: Whether the cross-provider reserve (`gpt-5.6-terra`) is registered on the proxy. Off
    #: until the owner registers it: an unregistered model answers 400 there, not 404.
    litellm_reserve_enabled: bool = False

    # --- Corpus retrieval ----------------------------------------------------
    #: The query has to be embedded with the SAME backend the corpus was ingested
    #: with, or the search is nearest-neighbour over two different spaces and
    #: returns plausible nonsense with no error. `gemini` is what stg and pro run
    #: (set in the BASE ConfigMap, so both inherit it); `dev` is deterministic and
    #: not semantic, for tests.
    embeddings_backend: str = "dev"
    embeddings_url: str = ""
    #: Empty means «use `gemini_api_key`», which is what `routes/agent.py` does
    #: today (`embeddings_api_key=settings.gemini_api_key`). It is a separate name
    #: so that pointing the embedder at a self-hosted endpoint with its own
    #: credential does not mean handing it the generation key — but nothing
    #: provides it in any environment yet, and that is why the default degrades
    #: instead of failing.
    embeddings_api_key: str = ""

    #: The port the ASGI server binds. **8005**, after the api (8000), the web
    #: (3000), the worker (8002), the back office (8003) and the mcp (8004).
    port: int = 8005

    # --- Places (wave 91) ----------------------------------------------------
    #: Where `flight_requirements` asks for the verdict of a point:
    #: `GET {api_url}/v1/public/regulation/requirements`, the same route the public
    #: MCP calls and by the same name the web and the MCP read. The pod gets it from
    #: the `aerset-config` ConfigMap through `envFrom` (`AGENT_URL`'s neighbour);
    #: outside the cluster it is the API on a laptop. The engine runs THERE and not
    #: here — the catalogue is a table this role cannot read (0129) and the price
    #: is the API's (dossier §5.1).
    api_url: str = "http://localhost:8000"
    #: The geocoder's key, read HERE and only here (`geo.geocode` takes it as an
    #: argument and never reads the environment). Empty is a legitimate state that
    #: degrades: the tool answers `geocoding_unavailable` and asks for coordinates,
    #: with ONE error line per process. It is the same key the API and the web
    #: mount, arriving by `secretKeyRef` and never logged, never in a span, never
    #: on a command line.
    google_geocoding_api_key: str = ""

    # --- Logs ----------------------------------------------------------------
    #: Same names and same defaults as the other four (ADR-019). `console` is only
    #: for reading in a terminal and must never leave a laptop, which is why the
    #: default is already the right one.
    log_level: str = "INFO"
    log_format: str = "json"

    environment: str = "local"

    # --- Tracing (lane 89d) --------------------------------------------------
    # **All three are OPT-IN and all three default to empty**, because a trace
    # carries the operator's question and the retrieved corpus text — customer
    # content leaving for a third party. With nothing set the turn runs
    # identically and exports nothing; that is the same decision
    # `docker-compose.yml` already writes for the API's `LANGSMITH_TRACING`.
    #
    # Their effect is lane 89d's; what this module owes it is that they READ and
    # that «unset» is a legitimate state rather than a crash at import.
    langsmith_api_key: str = ""
    #: Which LangSmith project the runs land in. Empty lets the SDK fall back to
    #: its own `default`, which is the honest degradation: traces that arrive
    #: somewhere findable beats traces that do not arrive.
    langsmith_project: str = ""
    #: Where the OpenTelemetry spans go. LangSmith is reached THROUGH OTel since
    #: ADR-057 (dossier §5), so this being empty is what turns exporting off.
    otel_exporter_otlp_endpoint: str = ""

    @property
    def embedding_key(self) -> str:
        """The credential the embedder uses. See `embeddings_api_key`."""
        return self.embeddings_api_key or self.gemini_api_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
