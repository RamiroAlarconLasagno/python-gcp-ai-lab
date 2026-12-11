# tests/test_logs.py
"""Tests de los logs JSON (formato de Cloud Logging) y del middleware de request_id, sin red."""

import json
import logging

import httpx
import pytest

from app.logs import CloudJsonFormatter, request_id_var, trace_var
from app.main import app

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def record(msg: str, level: int = logging.INFO, **extra: object) -> logging.LogRecord:
    rec = logging.LogRecord("app.llm", level, __file__, 1, msg, None, None)
    for key, value in extra.items():
        setattr(rec, key, value)
    return rec


def test_formatter_writes_one_json_line_with_cloud_logging_fields() -> None:
    token = request_id_var.set("abc123")
    trace_token = trace_var.set("projects/p/traces/t1")
    try:
        line = CloudJsonFormatter().format(
            record("llm call", model="gemini-3.1-flash-lite", input_tokens=120, output_tokens=30))
    finally:
        request_id_var.reset(token)
        trace_var.reset(trace_token)
    assert "\n" not in line
    entry = json.loads(line)
    assert entry["severity"] == "INFO"
    assert entry["message"] == "llm call"
    assert entry["request_id"] == "abc123"
    assert entry["logging.googleapis.com/trace"] == "projects/p/traces/t1"
    assert (entry["model"], entry["input_tokens"], entry["output_tokens"]) == ("gemini-3.1-flash-lite", 120, 30)
    assert "args" not in entry and "levelno" not in entry  # solo extras, no atributos internos


def test_formatter_without_request_has_no_request_id_and_keeps_errors() -> None:
    try:
        raise ValueError("falla")
    except ValueError:
        import sys

        rec = record("boom", logging.ERROR)
        rec.exc_info = sys.exc_info()
    entry = json.loads(CloudJsonFormatter().format(rec))
    assert entry["severity"] == "ERROR"
    assert "request_id" not in entry
    assert "ValueError: falla" in entry["stack_trace"]


async def request(headers: dict[str, str] | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get("/health", headers=headers or {})


async def test_middleware_logs_request_with_request_id_and_latency(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.request"):
        response = await request()
    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32
    logged = [r for r in caplog.records if r.getMessage() == "request"]
    assert len(logged) == 1
    entry = json.loads(CloudJsonFormatter().format(logged[0]))
    assert entry["status_code"] == 200 and entry["path"] == "/health" and entry["method"] == "GET"
    assert isinstance(entry["latency_ms"], int)


async def test_middleware_reuses_a_safe_incoming_request_id() -> None:
    assert (await request({"X-Request-ID": "req-42.a_b"})).headers["X-Request-ID"] == "req-42.a_b"
    # Un valor con caracteres raros o muy largo no se reutiliza.
    assert (await request({"X-Request-ID": "x" * 65})).headers["X-Request-ID"] != "x" * 65
    assert (await request({"X-Request-ID": "a b\"c"})).headers["X-Request-ID"] != "a b\"c"
