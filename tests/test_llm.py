# tests/test_llm.py
"""Tests de app/llm.py con un cliente falso; una prueba real marcada como manual."""

import pytest
from pydantic import BaseModel

from app import llm
from tests.fake_gemini import FakeModels, fake_client, text_response

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Answer(BaseModel):
    answer: str


async def test_generate_structured_validates_and_counts_tokens() -> None:
    models = FakeModels([text_response('{"answer": "ok"}', input_tokens=12, output_tokens=4)])
    output, usage = await llm.generate_structured(
        fake_client(models), model="m", system="s", prompt="p", schema=Answer
    )
    assert output == Answer(answer="ok")
    assert usage == llm.Usage("m", 12, 4)
    config = models.generate_calls[0]["config"]
    assert config.response_mime_type == "application/json"
    assert config.temperature == 0


async def test_generate_structured_rejects_invalid_json() -> None:
    models = FakeModels([text_response('{"other": 1}')])
    with pytest.raises(ValueError, match="answer"):
        await llm.generate_structured(
            fake_client(models), model="m", system="s", prompt="p", schema=Answer
        )


async def test_embed_makes_one_call_per_text() -> None:
    models = FakeModels()
    vectors, usage = await llm.embed(fake_client(models), model="e", texts=["a", "b", "c"])
    assert len(vectors) == 3
    assert all(len(v) == llm.EMBEDDING_DIMENSIONS for v in vectors)
    assert [c["contents"] for c in models.embed_calls] == ["a", "b", "c"]
    assert models.embed_calls[0]["config"].output_dimensionality == 768
    assert usage == llm.Usage("e", 21, 0)


async def test_embed_rejects_wrong_dimensions() -> None:
    models = FakeModels(embedding=lambda _text: [0.1] * 10)
    with pytest.raises(ValueError, match="Embeddings inesperados"):
        await llm.embed(fake_client(models), model="e", texts=["a"])


def test_thinking_tokens_count_as_output() -> None:
    response = text_response("x", input_tokens=3, output_tokens=2)
    assert response.usage_metadata is not None
    response.usage_metadata.thoughts_token_count = 40
    assert llm.usage_of("m", response) == llm.Usage("m", 3, 42)


@pytest.mark.manual
async def test_real_gemini_call() -> None:
    """Llama de verdad a Gemini con ADC (cuesta centavos): uv run pytest -m manual."""
    from app.config import get_settings

    settings = get_settings()
    client = llm.get_client()
    output, usage = await llm.generate_structured(
        client,
        model=settings.generation_model,
        system="Respondé solo con el JSON pedido.",
        prompt='Devolvé {"answer": "ok"}',
        schema=Answer,
    )
    assert output.answer.lower().startswith("ok")
    assert usage.input_tokens > 0
    vectors, _ = await llm.embed(client, model=settings.embedding_model, texts=["hola"])
    assert len(vectors[0]) == llm.EMBEDDING_DIMENSIONS
