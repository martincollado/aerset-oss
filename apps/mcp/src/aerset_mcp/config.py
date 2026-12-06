# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuration. Short on purpose: this process holds no credential.

Every other Python app in this repository reads a database URL, an API key or
both. This one reads neither, and the absence is the design rather than a stage it
has not reached: it talks to the API over HTTP and the API is what holds the
corpus, the engine and the rows. So there is nothing here for
`test_secret_blast_radius.py` to be strict about, and its Deployment has no
`secretKeyRef` at all — the only service of the five that does not.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    #: Where the API answers. In the cluster it is the in-namespace Service, which
    #: is the same `API_URL` the web reads out of the shared ConfigMap — one name
    #: for one destination, so a mistake is made once.
    #:
    #: It is deliberately NOT `api.lowlevel.now`: routing our own pod's call out to
    #: the Gateway and back in would put the public hostname, TLS and the per-IP cap
    #: that is coming (ADR-055, carril D2) in front of a call that never leaves the
    #: cluster.
    api_url: str = "http://localhost:8000"

    #: How long to wait for the API. Longer than a page render and shorter than the
    #: patience of the agent on the other side: `search` embeds a question with the
    #: provider before it searches, measured at 364-372 ms in `retrieval.py`'s own
    #: table, and `flight_requirements` calls servAIS, measured at 180-210 ms. Ten
    #: seconds is `classification.TIMEOUT_S`, taken rather than reinvented.
    api_timeout_s: float = 10.0

    #: The hostnames this server answers to, comma-separated. See
    #: `server.build_app` — **the SDK's DNS-rebinding protection is on by default
    #: and rejects everything that is not localhost**, which is a 421 on every
    #: request the day this is deployed and nothing else.
    #:
    #: The default is the local one so a laptop works with no configuration; the
    #: overlays set the real name.
    mcp_allowed_hosts: str = "localhost:8004,127.0.0.1:8004"

    #: The port the ASGI server binds. 8004, after the api (8000), the web (3000),
    #: the worker (8002) and the back office (8003).
    port: int = 8004

    #: Same names and same defaults as the other three (ADR-019). `console` is only
    #: for reading in a terminal and must never leave a laptop.
    log_level: str = "INFO"
    log_format: str = "json"

    environment: str = "local"

    @property
    def allowed_hosts(self) -> list[str]:
        """Normalised, and with the `:*` form added for each bare name.

        A `Host` header carries the port when the client used a non-default one, and
        the SDK's check is an exact string match with one wildcard form (`name:*`).
        Listing only `mcp.lowlevel.now` would therefore refuse
        `mcp.lowlevel.now:443` — which is what a client that writes the port
        explicitly sends — so each bare name is accompanied by its port wildcard.
        Measured, both shapes, in `test_host_header.py`.
        """
        names = [h.strip() for h in self.mcp_allowed_hosts.split(",") if h.strip()]
        out: list[str] = []
        for name in names:
            out.append(name)
            if ":" not in name:
                out.append(f"{name}:*")
        return out


@lru_cache
def get_settings() -> Settings:
    return Settings()
