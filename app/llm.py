# app/llm.py
"""Única costura con Gemini: crear el cliente, generar texto estructurado y embeddings.

Las funciones reciben el cliente como parámetro; los tests pasan un cliente falso.
Cada llamada registra en el log su duración, el modelo y los tokens.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSIONS = 768
TIMEOUT_MS = 30_000
# Intentos totales por solicitud HTTP (el primero más 2 reintentos) ante 429 y 5xx.
RETRY_ATTEMPTS = 3
# "El modelo no está disponible ahora": error de la API (cuota, 5xx tras los reintentos) o
# falla de transporte (timeout, conexión). httpx2 es el transporte HTTP de google-genai y
# un timeout llega como httpx2.TimeoutException, no como APIError (verificado con timeout=1 ms).
UNAVAILABLE_ERRORS: tuple[type[Exception], ...] = (genai_errors.APIError, httpx2.TransportError)


@dataclass(frozen=True)
class Usage:
    """Tokens de una llamada; output_tokens incluye los de razonamiento (se cobran igual)."""

    model: str
    input_tokens: int
    output_tokens: int


@lru_cache
def get_client() -> genai.Client:
    """Crea el cliente de Gemini (Vertex AI con ADC) la primera vez que se usa."""
    settings = get_settings()
    return genai.Client(
        enterprise=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
        http_options=types.HttpOptions(
            timeout=TIMEOUT_MS,
            retry_options=types.HttpRetryOptions(attempts=RETRY_ATTEMPTS),
        ),
    )


def usage_of(model: str, response: types.GenerateContentResponse) -> Usage:
    """Extrae los tokens de una respuesta de generate_content."""
    meta = response.usage_metadata
    if meta is None:
        return Usage(model, 0, 0)
    output = (meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)
    return Usage(model, meta.prompt_token_count or 0, output)


def _log_call(kind: str, model: str, started: float, usage: Usage) -> None:
    logger.info(
        "llm call",
        extra={
            "kind": kind,
            "model": model,
            "duration_ms": round((time.perf_counter() - started) * 1000),
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
        },
    )


async def generate_structured[T: BaseModel](
    client: genai.Client,
    *,
    model: str,
    system: str,
    prompt: str,
    schema: type[T],
) -> tuple[T, Usage]:
    """Genera una respuesta JSON validada contra un modelo de Pydantic.

    temperature=0 para que la evaluación sea lo más repetible posible.
    """
    started = time.perf_counter()
    response = await client.aio.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
        ),
    )
    usage = usage_of(model, response)
    _log_call("generate", model, started, usage)
    return schema.model_validate_json(response.text or ""), usage


async def generate_with_tools(
    client: genai.Client,
    *,
    model: str,
    system: str,
    contents: list[types.Content],
    tools: list[types.FunctionDeclaration],
) -> tuple[types.GenerateContentResponse, Usage]:
    """Un paso de function calling: el código decide si ejecuta las herramientas pedidas."""
    started = time.perf_counter()
    response = await client.aio.models.generate_content(
        model=model,
        contents=contents,  # type: ignore[arg-type]  # list[Content] es un ContentListUnion válido
        config=types.GenerateContentConfig(
            system_instruction=system,
            temperature=0,
            tools=[types.Tool(function_declarations=tools)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    usage = usage_of(model, response)
    _log_call("tools", model, started, usage)
    return response, usage


async def embed(
    client: genai.Client, *, model: str, texts: list[str]
) -> tuple[list[list[float]], Usage]:
    """Devuelve un embedding de EMBEDDING_DIMENSIONS valores por texto.

    gemini-embedding-2 no acepta task_type: el tipo de tarea va como prefijo del
    texto (ver query_text y document_text). Además, con una lista de textos
    devuelve UN embedding agregado: por eso se hace una llamada por texto.
    """
    started = time.perf_counter()
    config = types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIMENSIONS)
    responses = await asyncio.gather(
        *(client.aio.models.embed_content(model=model, contents=text, config=config) for text in texts)
    )
    embeddings = [item for response in responses for item in (response.embeddings or [])]
    vectors = [list(item.values or []) for item in embeddings]
    if len(vectors) != len(texts) or any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
        msg = f"Embeddings inesperados: {len(vectors)} para {len(texts)} textos"
        raise ValueError(msg)
    tokens = sum(int(item.statistics.token_count or 0) for item in embeddings if item.statistics)
    usage = Usage(model, tokens, 0)
    _log_call("embed", model, started, usage)
    return vectors, usage


def query_text(question: str) -> str:
    """Texto a embeber para una pregunta (prefijo de tarea de gemini-embedding-2)."""
    return f"task: search result | query: {question}"


def document_text(title: str, content: str) -> str:
    """Texto a embeber para un fragmento de documento."""
    return f"title: {title} | text: {content}"


def function_declaration(name: str, description: str, args: type[BaseModel]) -> types.FunctionDeclaration:
    """Declara una herramienta para Gemini con el JSON Schema de su modelo de argumentos."""
    schema: dict[str, Any] = args.model_json_schema()
    return types.FunctionDeclaration(
        name=name, description=description, parameters_json_schema=schema
    )
