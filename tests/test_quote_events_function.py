# tests/test_quote_events_function.py
"""Función quote_events (5.2) sin red: MERGE idempotente, evento repetido, fallo y evento inválido."""

import base64
import importlib.util
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from cloudevents.http import CloudEvent
from google.api_core.exceptions import ServiceUnavailable

from app.quoting import calculate_quote
from scripts.publish_quote_event import build_event

QUOTE_ID = "11111111-2222-4333-8444-555555555555"
TABLE = "demo-project.quotes_lab.quote_events"


def load_function() -> ModuleType:
    """Importa functions/quote_events/main.py (no es un paquete de la app).

    Sin __pycache__ en esa carpeta: Terraform la comprime y un archivo de más cambiaría
    el hash del zip y redesplegaría la función.
    """
    path = Path(__file__).parents[1] / "functions" / "quote_events" / "main.py"
    spec = importlib.util.spec_from_file_location("quote_events_main", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


fn = load_function()


def payload(**overrides: Any) -> dict[str, Any]:
    body = {
        "event_type": "quote.created",
        "event_version": 1,
        "quote_id": QUOTE_ID,
        "created_at": "2026-12-17T12:00:00+00:00",
        "zone": "amba",
        "mode": "standard",
        "billable_weight_kg": "3",
        "total": "12800.00",
        "currency": "ARS",
        "delivery_days": 4,
    }
    return body | overrides


def cloud_event(body: dict[str, Any] | str, event_id: str = "e-1") -> CloudEvent:
    raw = body if isinstance(body, str) else json.dumps(body)
    data = {"message": {"data": base64.b64encode(raw.encode()).decode(), "messageId": event_id}}
    attributes = {
        "type": "google.cloud.pubsub.topic.v1.messagePublished",
        "source": "//pubsub.googleapis.com/projects/demo-project/topics/quote-events",
        "id": event_id,
    }
    return CloudEvent(attributes, data)


class FakeJob:
    def __init__(self, inserted: int) -> None:
        self.num_dml_affected_rows = inserted

    def result(self) -> None:
        return None


class FakeBigQuery:
    """Imita el MERGE: inserta solo si el quote_id no está en la tabla."""

    def __init__(self, error: Exception | None = None) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.queries: list[str] = []
        self.error = error

    def query(self, sql: str, job_config: Any) -> FakeJob:
        self.queries.append(sql)
        if self.error:
            raise self.error
        params = {p.name: p.value for p in job_config.query_parameters}
        if params["quote_id"] in self.rows:
            return FakeJob(0)
        self.rows[params["quote_id"]] = params
        return FakeJob(1)


@pytest.fixture
def bigquery(monkeypatch: pytest.MonkeyPatch) -> FakeBigQuery:
    client = FakeBigQuery()
    monkeypatch.setattr(fn, "get_client", lambda: client)
    monkeypatch.setenv("QUOTE_EVENTS_TABLE", TABLE)
    return client


def test_merge_only_inserts_when_quote_id_is_missing() -> None:
    sql = fn.merge_query(TABLE)

    assert f"MERGE `{TABLE}` AS target" in sql
    assert "ON target.quote_id = source.quote_id" in sql
    assert "WHEN NOT MATCHED THEN" in sql
    assert "WHEN MATCHED" not in sql
    assert "12800" not in sql  # los valores van como parámetros


def test_merge_rejects_a_table_name_that_could_inject_sql() -> None:
    with pytest.raises(ValueError, match="QUOTE_EVENTS_TABLE"):
        fn.merge_query("p.d.t` WHERE TRUE; DROP TABLE x; --")


def test_parameters_have_bigquery_types() -> None:
    params = {p.name: (p.type_, p.value) for p in fn.query_parameters(fn.parse_event(payload()))}

    assert params["quote_id"] == ("STRING", QUOTE_ID)
    assert params["total"][0] == "NUMERIC"
    assert str(params["total"][1]) == "12800.00"
    assert params["created_at"][0] == "TIMESTAMP"
    assert params["delivery_days"] == ("INT64", 4)


def test_repeated_event_is_stored_once(bigquery: FakeBigQuery, capsys: pytest.CaptureFixture[str]) -> None:
    fn.handle_quote_created(cloud_event(payload(), "e-1"))
    fn.handle_quote_created(cloud_event(payload(), "e-2"))  # Pub/Sub lo entregó otra vez

    assert list(bigquery.rows) == [QUOTE_ID]
    assert len(bigquery.queries) == 2
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [entry["message"] for entry in logs] == ["quote event stored", "quote event duplicate ignored"]


def test_write_failure_raises_so_pubsub_retries(monkeypatch: pytest.MonkeyPatch,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(fn, "get_client", lambda: FakeBigQuery(ServiceUnavailable("bigquery down")))
    monkeypatch.setenv("QUOTE_EVENTS_TABLE", TABLE)

    with pytest.raises(ServiceUnavailable):
        fn.handle_quote_created(cloud_event(payload()))

    [entry] = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert entry["severity"] == "ERROR"
    assert entry["quote_id"] == QUOTE_ID


def test_retry_after_failure_stores_the_quote_once(monkeypatch: pytest.MonkeyPatch) -> None:
    client = FakeBigQuery(ServiceUnavailable("bigquery down"))
    monkeypatch.setattr(fn, "get_client", lambda: client)
    monkeypatch.setenv("QUOTE_EVENTS_TABLE", TABLE)

    with pytest.raises(ServiceUnavailable):
        fn.handle_quote_created(cloud_event(payload()))
    client.error = None  # BigQuery vuelve; Pub/Sub reintenta el mismo evento
    fn.handle_quote_created(cloud_event(payload()))

    assert list(client.rows) == [QUOTE_ID]


@pytest.mark.parametrize(
    "body",
    [
        "no es json",
        json.dumps(["lista"]),
        payload(event_type="quote.deleted"),
        payload(quote_id="no-es-un-uuid"),
        payload(total="mucho"),
        payload(created_at="2026-12-17T12:00:00"),  # sin zona horaria
        {k: v for k, v in payload().items() if k != "zone"},
    ],
)
def test_invalid_event_is_discarded_without_retry(bigquery: FakeBigQuery, body: Any,
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    fn.handle_quote_created(cloud_event(body))  # no lanza: reintentar no lo arreglaría

    assert bigquery.queries == []
    [entry] = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert entry["message"] == "quote event discarded"


def test_manual_event_from_script_is_accepted() -> None:
    """El evento de scripts/publish_quote_event.py pasa la validación, con los valores del cotizador."""
    parsed = fn.parse_event(build_event(QUOTE_ID, datetime(2026, 12, 17, 12, tzinfo=UTC)))
    quote = calculate_quote(
        zone="amba", weight_kg=Decimal("2.5"), length_cm=Decimal(20),
        width_cm=Decimal(15), height_cm=Decimal(10), mode="standard",
    )
    assert parsed["quote_id"] == QUOTE_ID
    assert parsed["billable_weight_kg"] == quote.billable_weight_kg
    assert parsed["total"] == quote.total
    assert parsed["delivery_days"] == quote.delivery_days
