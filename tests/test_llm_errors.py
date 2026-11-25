# tests/test_llm_errors.py
"""Un fallo de Gemini (timeout o error de la API) llega al cliente como 503, sin bloquear."""

import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import httpx2
import pytest
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from app import llm
from app.main import app
from tests.fake_gemini import FakeModels, fake_client

pytestmark = pytest.mark.anyio


class Answer(BaseModel):
    answer: str


class FailingModels(FakeModels):
    """Cliente falso cuyas llamadas fallan con la excepción indicada."""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    async def generate_content(self, **kwargs: Any) -> types.GenerateContentResponse:
        raise self.error

    async def embed_content(self, **kwargs: Any) -> types.EmbedContentResponse:
        raise self.error


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


ERRORS = [
    httpx2.ConnectTimeout("timeout"),
    genai_errors.ServerError(503, {"error": {"message": "overloaded"}}),
]


@pytest.mark.parametrize("error", ERRORS, ids=["timeout", "api_error"])
@pytest.mark.parametrize(("path", "body"), [("/ask", {"question": "¿Qué pasa?"}), ("/agent", {"message": "Hola"})])
async def test_llm_failure_is_503(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    path: str,
    body: dict[str, str],
) -> None:
    monkeypatch.setattr(llm, "get_client", lambda: fake_client(FailingModels(error)))
    response = await client.post(path, json=body)
    assert response.status_code == 503
    detail = response.json()["detail"][0]
    assert detail["type"] == "llm_unavailable"
    assert detail["loc"] == ["llm"]


@pytest.mark.manual
async def test_real_timeout_fails_fast() -> None:
    """Timeout provocado contra Gemini real (1 ms, sin reintentos): falla rápido y es UNAVAILABLE."""
    from app.config import get_settings

    settings = get_settings()
    client = genai.Client(
        enterprise=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
        http_options=types.HttpOptions(timeout=1, retry_options=types.HttpRetryOptions(attempts=1)),
    )
    started = time.perf_counter()
    with pytest.raises(llm.UNAVAILABLE_ERRORS):
        await llm.generate_structured(
            client, model=settings.generation_model, system="x", prompt="hola", schema=Answer
        )
    assert time.perf_counter() - started < 5
