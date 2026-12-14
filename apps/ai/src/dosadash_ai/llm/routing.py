"""Optional OpenAI-compatible gateway for provider calls (production: AICredits).

Off unless BOTH `AI_LLM_GATEWAY_BASE_URL` and `AI_LLM_GATEWAY_API_KEY` are
set. Off, `route()` returns only the model name, so litellm calls direct
providers exactly as before (CI, local dev, evals).

The rest of the codebase keeps its own model names; the translation to what
the gateway serves happens here and nowhere else. The table is what a LIVE
call proved (2026-12-14), not what the public catalog lists: the catalog
advertised gemini-2.5-flash and gpt-image-1.5 and neither was served.
Re-check with `scripts/smoke_llm_gateway.py` after changing any entry.
"""

from typing import Any

from dosadash_ai.config import get_settings

GATEWAY_MODELS: dict[str, str] = {
    "gpt-4o-mini": "openai/gpt-4o-mini",
    "groq/openai/gpt-oss-120b": "openai/gpt-oss-120b",
    "gemini/gemini-1.5-flash": "google/gemini-3.5-flash-lite",
    "groq/whisper-large-v3": "openai/whisper-1",
    "text-embedding-3-small": "openai/text-embedding-3-small",
    "gpt-image-1.5": "openai/gpt-image-2",
}


def gateway_enabled() -> bool:
    settings = get_settings()
    return bool(settings.llm_gateway_base_url and settings.llm_gateway_api_key)


def gateway_model(model: str) -> str:
    """The gateway's id for one of our model names. A name missing from the
    table (an env override) is taken as a gateway id; bare names are OpenAI's."""
    if model in GATEWAY_MODELS:
        return GATEWAY_MODELS[model]
    return model if "/" in model else f"openai/{model}"


def route(model: str) -> dict[str, Any]:
    """The model/endpoint kwargs for one litellm call."""
    if not gateway_enabled():
        return {"model": model}
    settings = get_settings()
    return {
        # "openai/" picks litellm's OpenAI-compatible client and is stripped
        # before the request leaves
        "model": f"openai/{gateway_model(model)}",
        "api_base": settings.llm_gateway_base_url,
        "api_key": settings.llm_gateway_api_key,
    }


def served_model(model: str) -> str:
    """Model name to record as provenance: ours, unless the gateway serves a
    different model in its place."""
    if not gateway_enabled():
        return model
    target = gateway_model(model)
    return model if target.rsplit("/", 1)[-1] == model.rsplit("/", 1)[-1] else target
