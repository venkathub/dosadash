"""Live smoke for the production LLM gateway: real calls, costs a few rupees.

    set -a; . ./.env.eval; set +a          # needs AICREDITS_API_KEY
    uv run python scripts/smoke_llm_gateway.py --voice note.ogg

Goes through the app's own call paths with the gateway switched on, so a
model the gateway lists but no longer serves fails here, not in production.
Pass --voice with a real Telegram voice note to check transcription; read
the printed transcript yourself. With OPENAI_API_KEY also set, embeddings are
compared with direct OpenAI (stored vectors must stay comparable).
"""

import argparse
import asyncio
import base64
import math
import os
import sys
from pathlib import Path

from pydantic import BaseModel

KEY = os.environ.get("AICREDITS_API_KEY", "")
if not KEY:
    sys.exit("AICREDITS_API_KEY is not set")
os.environ["AI_LLM_GATEWAY_API_KEY"] = KEY
os.environ.setdefault("AI_LLM_GATEWAY_BASE_URL", "https://api.aicredits.in/v1")
OPENAI_KEY = os.environ.pop("OPENAI_API_KEY", "")  # nothing may reach OpenAI by accident

import litellm  # noqa: E402

from dosadash_ai.config import get_settings  # noqa: E402
from dosadash_ai.invoice.extract import VISION_MODELS  # noqa: E402
from dosadash_ai.llm.client import (  # noqa: E402
    embed_texts,
    stream_text_completion,
    structured_completion,
)
from dosadash_ai.llm.routing import gateway_model  # noqa: E402
from dosadash_ai.llm.stt import transcribe  # noqa: E402
from dosadash_ai.qc.extract import qc_dish_photo  # noqa: E402
from dosadash_ai.routers.imagegen import generate_image  # noqa: E402
from dosadash_shared import DishQCIn, MenuImageRequest, SttIn  # noqa: E402


class Order(BaseModel):
    items: list[str]


MESSAGES = [
    {"role": "system", "content": 'Reply with JSON only: {"items": [string]}.'},
    {"role": "user", "content": "one masala dosa and a filter coffee"},
]
photo: dict[str, str] = {}


async def chat(model: str) -> str:
    order, _ = await structured_completion(
        messages=MESSAGES,
        response_model=Order,
        trace_name="gateway.smoke",
        prompt_version="smoke",
        models=[model],
    )
    return str(order.items)


async def stream() -> str:
    pieces = [
        piece
        async for piece in stream_text_completion(
            messages=MESSAGES, trace_name="gateway.smoke", prompt_version="smoke"
        )
    ]
    Order.model_validate_json("".join(pieces))
    return f"{len(pieces)} chunks"


async def embeddings() -> str:
    texts = ["masala dosa with potato filling", "ஒரு மசாலா தோசை வேணும்"]
    ours = await embed_texts(texts)
    assert len(ours[0]) == 1536, len(ours[0])
    if not OPENAI_KEY:
        return "1536 dimensions (no OPENAI_API_KEY: not compared)"
    model = get_settings().embedding_model
    direct = await litellm.aembedding(model=model, input=texts, api_key=OPENAI_KEY)
    cosines = [
        math.sumprod(a, b["embedding"]) / math.hypot(*a) / math.hypot(*b["embedding"])
        for a, b in zip(ours, direct.data, strict=True)
    ]
    assert min(cosines) > 0.999, cosines
    return f"1536 dimensions, cosine to direct OpenAI {min(cosines):.6f}"


async def image() -> str:
    result = await generate_image(MenuImageRequest(item_name="Masala Dosa", category="Dosa"))
    photo["b64"] = result.image_b64
    return result.model


async def vision(model: str) -> str:
    """Dish QC on the generated photo, pinned to one vision model."""
    assert "b64" in photo, "needs the image check to pass first"
    chain = list(VISION_MODELS)
    VISION_MODELS[:] = [model]
    try:
        result = await qc_dish_photo(
            DishQCIn(
                image_base64=photo["b64"], mime_type="image/png", expected_dishes=["Masala Dosa"]
            )
        )
    finally:
        VISION_MODELS[:] = chain
    assert result.verdict == "PASS", result
    return "saw the dish"


async def voice(clip: bytes, mime: str) -> str:
    audio = base64.b64encode(clip).decode()
    result = await transcribe(SttIn(audio_base64=audio, mime_type=mime))
    return f"{result.transcript!r}"


async def main(voice_path: Path | None) -> int:
    settings = get_settings()
    checks = [(f"chat {gateway_model(m)}", chat(m)) for m in settings.llm_models]
    checks += [("streaming", stream()), ("embeddings", embeddings()), ("image", image())]
    checks += [(f"vision {gateway_model(m)}", vision(m)) for m in VISION_MODELS]
    if voice_path:
        mime = "audio/ogg" if voice_path.suffix in (".ogg", ".oga") else "audio/mpeg"
        clip = voice_path.read_bytes()  # noqa: ASYNC240 — one-shot CLI, nothing else running
        checks.append((f"voice {gateway_model(settings.stt_model)}", voice(clip, mime)))
    failures = 0
    for name, check in checks:
        try:
            print(f"PASS {name}: {await check}")
        except Exception as exc:  # noqa: BLE001 — report every check
            failures += 1
            print(f"FAIL {name}: {type(exc).__name__}: {str(exc)[:300]}")
    if not voice_path:
        print("SKIP voice: pass --voice with a real voice note before switching")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice", type=Path)
    sys.exit(asyncio.run(main(parser.parse_args().voice)))
