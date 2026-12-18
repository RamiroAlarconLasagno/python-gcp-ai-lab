# tests/test_reconcile.py
"""Reconciliación (5.4) sin red: ventana, faltantes, dry run, límite y fallos de publicación."""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app import db, events
from app.config import get_settings
from app.db import QuoteRecord
from scripts import reconcile

NOW = datetime(2026, 12, 18, 7, 0, tzinfo=UTC)
TOPIC = "projects/demo/topics/quote-events"
TABLE = "demo-project.quotes_lab.quote_events"
IDS = [uuid.UUID(f"00000000-0000-4000-8000-00000000000{n}") for n in range(1, 5)]


def make_record(quote_id: uuid.UUID, hours_ago: int) -> QuoteRecord:
    return QuoteRecord(
        id=quote_id,
        created_at=NOW - timedelta(hours=hours_ago),
        zone="amba",
        mode="standard",
        billable_weight_kg=Decimal(3),
        total=Decimal("12800.00"),
        currency="ARS",
        delivery_days=4,
    )


class FakePublisher:
    """Imita PublisherAsyncClient.publish; falla para los quote_id indicados."""

    def __init__(self, failing: set[str] | None = None) -> None:
        self.published: list[str] = []
        self.failing = failing or set()

    async def publish(self, *, topic: str, messages: list[object]) -> SimpleNamespace:
        quote_id = json.loads(messages[0].data)["quote_id"]  # type: ignore[attr-defined]
        if quote_id in self.failing:
            raise RuntimeError("pubsub down")
        self.published.append(quote_id)
        return SimpleNamespace(message_ids=[f"m-{len(self.published)}"])


@pytest.fixture
def stores(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Cloud SQL con 4 cotizaciones (de la más vieja a la más nueva) y BigQuery con 2 de ellas."""
    records = {quote_id: make_record(quote_id, hours_ago=10 - n) for n, quote_id in enumerate(IDS)}
    state: dict[str, object] = {"bq": {str(IDS[1]), str(IDS[3])}}

    async def quote_ids_created_between(start: datetime, end: datetime) -> list[uuid.UUID]:
        state["sql_window"] = (start, end)
        return list(records)

    async def get_quotes(ids: list[uuid.UUID]) -> list[QuoteRecord]:
        return [records[quote_id] for quote_id in ids]

    def bigquery_ids(table: str, window: reconcile.Window) -> set[str]:
        state["bq_call"] = (table, window)
        return state["bq"]  # type: ignore[return-value]

    monkeypatch.setattr(db, "quote_ids_created_between", quote_ids_created_between)
    monkeypatch.setattr(db, "get_quotes", get_quotes)
    monkeypatch.setattr(reconcile, "bigquery_ids", bigquery_ids)
    monkeypatch.setattr(get_settings(), "quote_events_topic", TOPIC)
    monkeypatch.setattr(get_settings(), "quote_events_table", TABLE)
    return state


@pytest.fixture
def publisher(monkeypatch: pytest.MonkeyPatch) -> FakePublisher:
    fake = FakePublisher()
    monkeypatch.setattr(events, "get_publisher", lambda: fake)
    return fake


async def run(**overrides: object) -> reconcile.Summary:
    options: dict[str, object] = {
        "now": NOW, "window_days": 7, "min_age_minutes": 60, "max_republish": 500, "dry_run": False,
    }
    options.update(overrides)
    return await reconcile.reconcile(**options)  # type: ignore[arg-type]


def test_window_ends_before_the_minimum_age() -> None:
    window = reconcile.compute_window(NOW, window_days=7, min_age_minutes=60)

    assert window.start == NOW - timedelta(days=7)
    assert window.end == NOW - timedelta(hours=1)


def test_missing_ids_keep_the_sql_order() -> None:
    assert reconcile.find_missing(IDS, {str(IDS[1]), str(IDS[3])}) == [IDS[0], IDS[2]]
    assert reconcile.find_missing(IDS, {str(i) for i in IDS}) == []


def test_bigquery_query_rejects_an_injected_table_name() -> None:
    assert "`demo-project.quotes_lab.quote_events`" in reconcile.bigquery_query(TABLE)
    with pytest.raises(ValueError, match="inválida"):
        reconcile.bigquery_query("demo.quotes_lab.quote_events` WHERE 1=1 --")


@pytest.mark.anyio
async def test_both_stores_use_the_same_window(stores: dict[str, object], publisher: FakePublisher) -> None:
    await run()

    table, window = stores["bq_call"]  # type: ignore[misc]
    assert table == TABLE
    assert stores["sql_window"] == (window.start, window.end)


@pytest.mark.anyio
async def test_dry_run_lists_missing_ids_and_publishes_nothing(
    stores: dict[str, object], publisher: FakePublisher, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="reconcile"):
        summary = await run(dry_run=True)

    assert publisher.published == []
    assert (summary.sql_count, summary.bq_count, summary.missing_count) == (4, 2, 2)
    assert summary.republished == 0
    assert summary.exit_code == 0
    listed = [r.quote_id for r in caplog.records if r.getMessage() == "quote event missing"]  # type: ignore[attr-defined]
    assert listed == [str(IDS[0]), str(IDS[2])]


@pytest.mark.anyio
async def test_republishes_only_missing_ids_oldest_first(
    stores: dict[str, object], publisher: FakePublisher, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="reconcile"):
        summary = await run()

    assert publisher.published == [str(IDS[0]), str(IDS[2])]
    assert (summary.missing_count, summary.republished, summary.failed) == (2, 2, 0)
    assert summary.exit_code == 0
    [final] = [r for r in caplog.records if r.getMessage() == "reconciliation finished"]
    assert final.republished == 2  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_nothing_missing_means_nothing_published(
    stores: dict[str, object], publisher: FakePublisher
) -> None:
    stores["bq"] = {str(i) for i in IDS}

    summary = await run()

    assert publisher.published == []
    assert (summary.missing_count, summary.exit_code) == (0, 0)


@pytest.mark.anyio
async def test_limit_publishes_the_oldest_and_fails_the_execution(
    stores: dict[str, object], publisher: FakePublisher
) -> None:
    stores["bq"] = set()

    summary = await run(max_republish=3)

    assert publisher.published == [str(i) for i in IDS[:3]]
    assert summary.limit_reached
    assert summary.exit_code == 1


@pytest.mark.anyio
async def test_a_failed_publish_is_logged_and_the_rest_continue(
    stores: dict[str, object], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakePublisher(failing={str(IDS[0])})
    monkeypatch.setattr(events, "get_publisher", lambda: fake)

    with caplog.at_level(logging.INFO, logger="reconcile"):
        summary = await run()

    assert fake.published == [str(IDS[2])]
    assert (summary.republished, summary.failed, summary.exit_code) == (1, 1, 1)
    [error] = [r for r in caplog.records if r.getMessage() == "quote event republish failed"]
    assert error.quote_id == str(IDS[0])  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_real_run_without_topic_fails_before_reading(
    stores: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "quote_events_topic", "")

    with pytest.raises(ValueError, match="QUOTE_EVENTS_TOPIC"):
        await run()
    assert "bq_call" not in stores


def test_arguments_have_the_agreed_defaults_and_reject_zero() -> None:
    args = reconcile.parse_args([])
    assert (args.window_days, args.min_age_minutes, args.max_republish, args.dry_run) == (7, 60, 500, False)
    with pytest.raises(SystemExit):
        reconcile.parse_args(["--max-republish", "0"])
