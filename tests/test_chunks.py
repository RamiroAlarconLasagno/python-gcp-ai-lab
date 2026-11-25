# tests/test_chunks.py
"""Índice de fragmentos en PostgreSQL con pgvector (marcados integration o manual).

Requieren la base de docker compose migrada (uv run alembic upgrade head). El test
manual además necesita la ingesta hecha (uv run python -m scripts.ingest) y ADC.
"""

from collections.abc import AsyncIterator

import pytest

from app import db, llm, rag
from app.config import get_settings

pytestmark = pytest.mark.anyio

DOC = "zz-test-documento"


def vector(axis: int) -> list[float]:
    """Vector unitario sobre un eje: similitud coseno 1 consigo mismo y 0 con los demás."""
    values = [0.0] * llm.EMBEDDING_DIMENSIONS
    values[axis] = 1.0
    return values


def chunk(section: str, axis: int, document_hash: str) -> db.PolicyChunk:
    return db.PolicyChunk(
        document=DOC, section=section, content=f"Texto de {section}",
        document_hash=document_hash, embedding=vector(axis),
    )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def clean() -> AsyncIterator[None]:
    """Borra el documento de prueba antes y después; cierra el pool (un loop por test)."""
    await db.delete_documents([DOC])
    yield
    await db.delete_documents([DOC])
    await db.get_engine().dispose()


@pytest.mark.integration
async def test_replacing_a_document_leaves_no_stale_chunks(clean: None) -> None:
    await db.replace_document(DOC, "hash-1", [chunk("Vieja A", 700, "hash-1"), chunk("Vieja B", 701, "hash-1")])
    await db.replace_document(DOC, "hash-2", [chunk("Nueva", 702, "hash-2")])

    assert (await db.document_hashes())[DOC] == "hash-2"
    found = await db.search_chunks(vector(700), limit=50)
    ours = [c.section for c in found if c.document == DOC]
    assert ours == ["Nueva"]  # sin fragmentos viejos ni duplicados


@pytest.mark.integration
async def test_search_orders_by_cosine_similarity(clean: None) -> None:
    await db.replace_document(DOC, "h", [chunk("Lejos", 710, "h"), chunk("Cerca", 711, "h")])
    found = await db.search_chunks(vector(711), limit=1)
    assert (found[0].document, found[0].section) == (DOC, "Cerca")
    assert found[0].similarity == pytest.approx(1.0)


@pytest.mark.manual
async def test_real_retrieval_finds_delivery_attempts() -> None:
    """Terminado cuando de la 3.3: «¿Qué pasa si no encuentran a nadie?» recupera los intentos."""
    chunks, _ = await rag.retrieve(
        llm.get_client(), embedding_model=get_settings().embedding_model,
        question="¿Qué pasa si no encuentran a nadie?",
    )
    await db.get_engine().dispose()
    # Observado: 1.º "Paquete no entregado" (0,70), 2.º "Intentos de entrega" (0,67); ambos sirven.
    assert ("entregas-e-intentos", "Intentos de entrega") in [(c.document, c.section) for c in chunks]
