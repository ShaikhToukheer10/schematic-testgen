"""OpenAI-compatible client factory.

Phase 1 does not call the model. Later stages send the solver IR and ask for
plain-English steps. The grounding validator then rejects any designator or
number that is not in the solver output.

The endpoint is configured with LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL so
the same code talks to Ollama or vLLM on the factory network.
"""

from __future__ import annotations

import os

from openai import OpenAI


def llm_settings(env: dict[str, str] | None = None) -> dict[str, str]:
    source = os.environ if env is None else env
    return {
        "base_url": source.get("LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
        "api_key": source.get("LLM_API_KEY", "not-set"),
        "model": source.get("LLM_MODEL", "llama3.1"),
    }


def make_llm_client(env: dict[str, str] | None = None) -> OpenAI:
    settings = llm_settings(env)
    return OpenAI(base_url=settings["base_url"], api_key=settings["api_key"])
