"""LLM gateway routing: off = untouched calls, on = translated calls. Key-free."""

import base64

import pytest

from dosadash_ai import config
from dosadash_ai.llm import client as llm_client
from dosadash_ai.llm import routing
from dosadash_ai.llm import stt as stt_module
from dosadash_shared import SttIn

BASE = "https://gateway.test/v1"


def _configure(monkeypatch, *, base: str, key: str) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "llm_gateway_base_url", base)
    monkeypatch.setattr(settings, "llm_gateway_api_key", key)


@pytest.fixture
def gateway_off(monkeypatch):
    _configure(monkeypatch, base="", key="")


@pytest.fixture
def gateway_on(monkeypatch):
    _configure(monkeypatch, base=BASE, key="gateway-key")


@pytest.mark.parametrize(("base", "key"), [("", ""), (BASE, ""), ("", "gateway-key")])
def test_needs_both_values_to_switch_on(monkeypatch, base, key):
    _configure(monkeypatch, base=base, key=key)
    for model in routing.GATEWAY_MODELS:
        assert routing.route(model) == {"model": model}
        assert routing.served_model(model) == model


def test_on_translates_model_and_endpoint(gateway_on):
    assert routing.route("groq/openai/gpt-oss-120b") == {
        "model": "openai/openai/gpt-oss-120b",
        "api_base": BASE,
        "api_key": "gateway-key",
    }


def test_env_override_names_still_route(gateway_on):
    assert routing.gateway_model("gpt-5-mini") == "openai/gpt-5-mini"
    assert routing.gateway_model("google/gemini-x") == "google/gemini-x"


def test_provenance_names_the_substitute_only_when_it_differs(gateway_on):
    assert routing.served_model("gpt-4o-mini") == "gpt-4o-mini"
    assert routing.served_model("groq/openai/gpt-oss-120b") == "groq/openai/gpt-oss-120b"
    assert routing.served_model("gemini/gemini-1.5-flash") == "google/gemini-3.5-flash-lite"
    assert routing.served_model("gpt-image-1.5") == "openai/gpt-image-2"


def test_key_is_not_printed_with_settings():
    settings = config.Settings(llm_gateway_api_key="do-not-print")
    assert "do-not-print" not in repr(settings)


async def test_embeddings_go_through_the_gateway(gateway_on, monkeypatch):
    seen: dict = {}

    class Response:
        data = [{"index": 0, "embedding": [0.1]}]

    async def fake(**kwargs):
        seen.update(kwargs)
        return Response()

    monkeypatch.setattr(llm_client.litellm, "aembedding", fake)
    await llm_client.embed_texts(["idli"])
    assert seen["model"] == "openai/openai/text-embedding-3-small"
    assert seen["api_base"] == BASE


@pytest.mark.parametrize("enabled", [True, False])
async def test_stt_asks_for_plain_json_only_behind_the_gateway(monkeypatch, enabled):
    _configure(monkeypatch, base=BASE if enabled else "", key="gateway-key" if enabled else "")
    seen: dict = {}

    class Response:
        text = "two dosas"

    async def fake(**kwargs):
        seen.update(kwargs)
        return Response()

    monkeypatch.setattr(stt_module.litellm, "atranscription", fake)
    audio = base64.b64encode(b"not-really-audio").decode()
    result = await stt_module.transcribe(SttIn(audio_base64=audio, mime_type="audio/ogg"))

    assert ("response_format" in seen) is enabled
    assert result.model == ("openai/whisper-1" if enabled else "groq/whisper-large-v3")
