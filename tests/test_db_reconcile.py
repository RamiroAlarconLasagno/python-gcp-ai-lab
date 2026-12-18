# tests/test_db_reconcile.py
"""Consultas de la reconciliación (5.4) contra la base de docker compose (marcadas integration).

Requieren PostgreSQL levantado y migrado: docker compose up -d db y uv run alembic upgrade head.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app import db
from app.quoting import calculate_quote

pytestmark = pytest.mark.integration


@pytest.fixture
def anyio_backend() -> str:
    """Corre las pruebas async solo con asyncio (trio no está instalado)."""
    return "asyncio"


@pytest.fixture
async def saved() -> AsyncIterator[db.QuoteRecord]:
    """Guarda una cotización real y cierra el pool al terminar (un event loop por test)."""
    quote = calculate_quote(
        zone="amba", weight_kg=Decimal("2.5"), length_cm=Decimal(20),
        width_cm=Decimal(15), height_cm=Decimal(10), mode="standard",
    )
    record = await db.save_quote(
        zone="amba", mode="standard", length_cm=Decimal(20), width_cm=Decimal(15),
        height_cm=Decimal(10), quote=quote,
    )
    yield record
    await db.get_engine().dispose()


@pytest.mark.anyio
async def test_ids_in_window_include_the_new_quote_and_exclude_it_outside(saved: db.QuoteRecord) -> None:
    now = datetime.now(UTC)

    inside = await db.quote_ids_created_between(now - timedelta(minutes=5), now + timedelta(minutes=5))
    before = await db.quote_ids_created_between(now - timedelta(days=7), saved.created_at)

    assert saved.id in inside
    assert saved.id not in before  # el final de la ventana es excluyente


@pytest.mark.anyio
async def test_get_quotes_returns_full_records_and_skips_unknown_ids(saved: db.QuoteRecord) -> None:
    unknown = uuid.UUID("00000000-0000-4000-8000-000000000000")

    records = await db.get_quotes([saved.id, unknown])

    assert [r.id for r in records] == [saved.id]
    assert records[0].total == Decimal("12800.00")
    assert await db.get_quotes([]) == []
