# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ONE way this product builds a `google-genai` client.

`google-genai` 3.0 (2026-11-05) moved the Gemini Developer API default from
`v1beta` to `v1`. Every model and feature the product uses answered the same on
both on 2026-11-15 (measured from the stg pod: the 3.x Flash and Flash-Lite rows,
Gemini 4 Argon and Hydrogen, JSON schema output, `media_resolution`, tool calls
with thinking, image generation and embeddings), and only the `*-latest` aliases
are `v1beta`-only (`model_eligibility` already refuses them). Even so, the SDK
upgrade and the endpoint migration are two decisions, not one: this keeps the
endpoint where it was, `v1beta`, so that whatever breaks after the upgrade is the
library's and nothing else. Moving to `v1` is one constant here, and a decision.

Pinned in CODE and not with `GOOGLE_GENAI_API_VERSION`: an environment variable
is a setting a pod may or may not carry, and a client built without it moves to
`v1` in silence. `test_gemini_sdk.py` fails if a `genai.Client(` appears anywhere
else in the product.

The import is LAZY on purpose, the rule of `imagegen.py`: `aerset-domain` must
import without `google-genai` installed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from google.genai import Client

    from aerset_domain.ai_gateway import GatewayRoute

#: The Gemini Developer API version every client of ours speaks.
GEMINI_API_VERSION = "v1beta"


def gemini_client(
    api_key: str | None = None,
    *,
    timeout_s: float | None = None,
    gateway: GatewayRoute | None = None,
) -> Client:
    """A `genai.Client` on `GEMINI_API_VERSION`.

    `gateway`, when given, sends the call to the LiteLLM proxy with the organization's key.

    `timeout_s` is optional because the product's direct calls never set one and
    this upgrade does not change what they wait for; the agent's provider passes
    the 20 minutes Pydantic AI pins on the clients it builds itself (without it the
    SDK sends `timeout=None` and a hung request never ends).
    """
    from google import genai
    from google.genai import types

    timeout = int(timeout_s * 1000) if timeout_s is not None else None
    if gateway is not None:
        # Through the LiteLLM proxy (aerset#610): the organization's virtual key travels in
        # `x-litellm-api-key` and the response carries `x-litellm-response-cost` in
        # `sdk_http_response.headers` (measured on stg with google-genai 3.6, non-streaming).
        options = types.HttpOptions(
            base_url=gateway.root,
            api_version=GEMINI_API_VERSION,
            headers=gateway.native_headers(),
            timeout=timeout,
        )
        return genai.Client(api_key=gateway.key, http_options=options)
    options = types.HttpOptions(api_version=GEMINI_API_VERSION, timeout=timeout)
    return genai.Client(api_key=api_key, http_options=options)
