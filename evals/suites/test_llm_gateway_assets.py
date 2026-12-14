"""Key-free gates for the production LLM gateway (llm/routing.py)."""

from pathlib import Path

from dosadash_ai.config import Settings
from dosadash_ai.invoice.extract import VISION_MODELS
from dosadash_ai.llm.routing import GATEWAY_MODELS

ROOT = Path(__file__).resolve().parents[2]


def test_every_default_model_has_a_live_tested_gateway_entry():
    """A new default must be added to the table after a live smoke: without
    this it would reach the gateway under a name it may not serve."""
    defaults = {name: field.default for name, field in Settings.model_fields.items()}
    used = {
        *defaults["llm_models"],
        *VISION_MODELS,
        defaults["stt_model"],
        defaults["embedding_model"],
        defaults["image_model"],
        defaults["batch_model"],
    }
    assert used <= set(GATEWAY_MODELS)


def test_ci_never_switches_the_gateway_on():
    """CI stays on the direct OpenAI key."""
    for workflow in (ROOT / ".github/workflows").glob("*.yml"):
        text = workflow.read_text()
        assert "AI_LLM_GATEWAY" not in text and "AICREDITS" not in text, workflow.name


def test_compose_wires_the_gateway_to_the_ai_service_only():
    compose = (ROOT / "infra/docker-compose.yml").read_text()
    assert compose.count("AI_LLM_GATEWAY_API_KEY: ${AICREDITS_API_KEY:-}") == 1
