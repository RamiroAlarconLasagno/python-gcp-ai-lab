# tests/test_events.py
"""Evento «quote.created» sin red: armado, codificación y publicación que nunca rompe la respuesta."""

import json
import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app import events
from app.config import get_settings
from app.db import QuoteRecord

QUOTE_ID = uuid.UUID("11111111-2222-4333-8444-555555555555")


def make_record() -> QuoteRecord:
    return QuoteRecord(
        id=QUOTE_ID,
        created_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        zone="amba",
        mode="standard",
        billable_weight_kg=Decimal(3),
        total=Decimal("12800.00"),
        currency="ARS",
        delivery_days=4,
    )


class FakePublisher:
    """Imita PublisherAsyncClient.publish: guarda lo publicado o falla."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, list[object]]] = []
        self.error = error

    async def publish(self, *, topic: str, messages: list[object]) -> SimpleNamespace:
        if self.error:
            raise self.error
        self.calls.append((topic, messages))
        return SimpleNamespace(message_ids=["m-1"])


@pytest.fixture
def topic(monkeypatch: pytest.MonkeyPatch) -> str:
    name = "projects/demo/topics/quote-events"
    monkeypatch.setattr(get_settings(), "quote_events_topic", name)
    return name


def test_event_has_quote_id_and_no_personal_data() -> None:
    event = events.build_quote_created(make_record())

    assert event == {
        "event_type": "quote.created",
        "event_version": 1,
        "quote_id": str(QUOTE_ID),
        "created_at": "2026-12-17T12:00:00+00:00",
        "zone": "amba",
        "mode": "standard",
        "billable_weight_kg": "3",
        "total": "12800.00",
        "currency": "ARS",
        "delivery_days": 4,
    }


def test_message_is_compact_json_with_event_type_attribute() -> None:
    message = events.encode_event(events.build_quote_created(make_record()))

    assert json.loads(message.data)["quote_id"] == str(QUOTE_ID)
    assert message.attributes["event_type"] == "quote.created"


@pytest.mark.anyio
async def test_publish_waits_for_confirmation(monkeypatch: pytest.MonkeyPatch, topic: str) -> None:
    publisher = FakePublisher()
    monkeypatch.setattr(events, "get_publisher", lambda: publisher)

    await events.publish_quote_created(make_record())

    [(published_topic, [message])] = publisher.calls
    assert published_topic == topic
    assert json.loads(message.data)["total"] == "12800.00"  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_publish_failure_is_logged_with_quote_id_and_not_raised(
    monkeypatch: pytest.MonkeyPatch, topic: str, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(events, "get_publisher", lambda: FakePublisher(RuntimeError("pubsub down")))

    with caplog.at_level(logging.ERROR, logger="app.events"):
        await events.publish_quote_created(make_record())

    [record] = caplog.records
    assert record.getMessage() == "quote event not published"
    assert record.quote_id == str(QUOTE_ID)  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_no_topic_means_no_publish(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "quote_events_topic", "")
    publisher = FakePublisher()
    monkeypatch.setattr(events, "get_publisher", lambda: publisher)

    await events.publish_quote_created(make_record())

    assert publisher.calls == []
