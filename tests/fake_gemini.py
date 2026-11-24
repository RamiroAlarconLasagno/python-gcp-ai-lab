# tests/fake_gemini.py
"""Cliente falso mínimo de Gemini: imita client.aio.models con respuestas preparadas."""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from google.genai import types


def text_response(text: str, *, input_tokens: int = 10, output_tokens: int = 5) -> types.GenerateContentResponse:
    """Respuesta de generate_content con un texto y su uso de tokens."""
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[types.Part.from_text(text=text)]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=input_tokens, candidates_token_count=output_tokens
        ),
    )


def call_response(name: str, args: dict[str, Any]) -> types.GenerateContentResponse:
    """Respuesta de generate_content que pide ejecutar una herramienta."""
    part = types.Part(function_call=types.FunctionCall(name=name, args=args))
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[part]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=20, candidates_token_count=3
        ),
    )


class FakeModels:
    """Devuelve las respuestas en orden y guarda los argumentos de cada llamada."""

    def __init__(
        self,
        responses: list[types.GenerateContentResponse] | None = None,
        embedding: Callable[[str], list[float]] | None = None,
    ) -> None:
        self.responses = list(responses or [])
        self.embedding = embedding or (lambda _text: [0.1] * 768)
        self.generate_calls: list[dict[str, Any]] = []
        self.embed_calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> types.GenerateContentResponse:
        self.generate_calls.append(kwargs)
        return self.responses.pop(0)

    async def embed_content(self, **kwargs: Any) -> types.EmbedContentResponse:
        self.embed_calls.append(kwargs)
        return types.EmbedContentResponse(
            embeddings=[
                types.ContentEmbedding(
                    values=self.embedding(kwargs["contents"]),
                    statistics=types.ContentEmbeddingStatistics(token_count=7),
                )
            ]
        )


def fake_client(models: FakeModels) -> Any:
    """Objeto con la forma client.aio.models que usa app/llm.py."""
    return SimpleNamespace(aio=SimpleNamespace(models=models))
