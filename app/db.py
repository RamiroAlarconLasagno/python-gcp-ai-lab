# app/db.py
"""Acceso a PostgreSQL con SQLAlchemy async: cotizaciones y fragmentos de políticas (pgvector)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Index, Integer, Numeric, String, Text, delete, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import get_settings
from app.llm import EMBEDDING_DIMENSIONS
from app.quoting import Quote

QUOTE_VALIDITY = timedelta(hours=48)


class Base(DeclarativeBase):
    """Base de los modelos de SQLAlchemy (la usa Alembic para las migraciones)."""


class QuoteRecord(Base):
    """Cotización guardada: lo pedido, el desglose calculado y su vigencia."""

    __tablename__ = "quotes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    zone: Mapped[str] = mapped_column(String(32))
    mode: Mapped[str] = mapped_column(String(16))
    actual_weight_kg: Mapped[Decimal] = mapped_column(Numeric)
    volumetric_weight_kg: Mapped[Decimal] = mapped_column(Numeric)
    billable_weight_kg: Mapped[Decimal] = mapped_column(Numeric)
    length_cm: Mapped[Decimal] = mapped_column(Numeric)
    width_cm: Mapped[Decimal] = mapped_column(Numeric)
    height_cm: Mapped[Decimal] = mapped_column(Numeric)
    freight: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    urgent_surcharge: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3))
    delivery_days: Mapped[int] = mapped_column(Integer)


class PolicyChunk(Base):
    """Fragmento de una política (una sección) con su embedding.

    document_hash es el hash del documento completo: si no cambió, la ingesta no
    vuelve a embeber sus fragmentos.
    """

    __tablename__ = "policy_chunks"
    __table_args__ = (
        Index(
            "ix_policy_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document: Mapped[str] = mapped_column(String(100), index=True)
    section: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    document_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))


@dataclass(frozen=True)
class RetrievedChunk:
    """Fragmento recuperado y su similitud coseno con la pregunta (1 = idéntico)."""

    document: str
    section: str
    content: str
    similarity: float
    chunk_id: int | None = None  # id en policy_chunks; None si no viene de la base


@lru_cache
def get_engine() -> AsyncEngine:
    """Crea el engine (pool de conexiones) la primera vez que se usa.

    pool_pre_ping prueba cada conexión antes de usarla: si la base se reinició,
    descarta la conexión muerta y abre otra en vez de responder 500.
    """
    return create_async_engine(get_settings().database_url, pool_pre_ping=True)


def _session() -> AsyncSession:
    """Abre una sesión; expire_on_commit=False deja leer el objeto tras el commit."""
    return async_sessionmaker(get_engine(), expire_on_commit=False)()


async def save_quote(
    *,
    zone: str,
    mode: str,
    length_cm: Decimal,
    width_cm: Decimal,
    height_cm: Decimal,
    quote: Quote,
) -> QuoteRecord:
    """Guarda una cotización calculada; vence 48 horas después de crearse."""
    created_at = datetime.now(UTC)
    record = QuoteRecord(
        id=uuid.uuid4(),
        created_at=created_at,
        expires_at=created_at + QUOTE_VALIDITY,
        zone=zone,
        mode=mode,
        actual_weight_kg=quote.actual_weight_kg,
        volumetric_weight_kg=quote.volumetric_weight_kg,
        billable_weight_kg=quote.billable_weight_kg,
        length_cm=length_cm,
        width_cm=width_cm,
        height_cm=height_cm,
        freight=quote.freight,
        urgent_surcharge=quote.urgent_surcharge,
        total=quote.total,
        currency=quote.currency,
        delivery_days=quote.delivery_days,
    )
    async with _session() as session:
        session.add(record)
        await session.commit()
    return record


async def get_quote(quote_id: uuid.UUID) -> QuoteRecord | None:
    """Devuelve la cotización guardada con ese id, o None si no existe."""
    async with _session() as session:
        return await session.get(QuoteRecord, quote_id)


async def quote_ids_created_between(start: datetime, end: datetime) -> list[uuid.UUID]:
    """Ids de las cotizaciones creadas en [start, end), de la más vieja a la más nueva."""
    query = (
        select(QuoteRecord.id)
        .where(QuoteRecord.created_at >= start, QuoteRecord.created_at < end)
        .order_by(QuoteRecord.created_at)
    )
    async with _session() as session:
        return list(await session.scalars(query))


async def get_quotes(ids: list[uuid.UUID]) -> list[QuoteRecord]:
    """Cotizaciones con esos ids, de la más vieja a la más nueva (las que no existen se omiten)."""
    if not ids:
        return []
    query = select(QuoteRecord).where(QuoteRecord.id.in_(ids)).order_by(QuoteRecord.created_at)
    async with _session() as session:
        return list(await session.scalars(query))


async def search_chunks(vector: list[float], *, limit: int) -> list[RetrievedChunk]:
    """Devuelve los fragmentos más parecidos al vector, del más al menos similar."""
    distance = PolicyChunk.embedding.cosine_distance(vector)
    statement = (
        select(PolicyChunk.id, PolicyChunk.document, PolicyChunk.section, PolicyChunk.content, distance)
        .order_by(distance)
        .limit(limit)
    )
    async with _session() as session:
        rows = (await session.execute(statement)).all()
    return [
        RetrievedChunk(document, section, content, 1 - float(dist), chunk_id)
        for chunk_id, document, section, content, dist in rows
    ]


async def document_hashes() -> dict[str, str]:
    """Hash guardado de cada documento indexado."""
    statement = select(PolicyChunk.document, PolicyChunk.document_hash).distinct()
    async with _session() as session:
        rows = (await session.execute(statement)).all()
    return dict(rows)  # type: ignore[arg-type]  # cada fila es (document, hash)


async def replace_document(document: str, document_hash: str, chunks: list[PolicyChunk]) -> None:
    """Reemplaza todos los fragmentos de un documento en una sola transacción."""
    async with _session() as session, session.begin():
        await session.execute(delete(PolicyChunk).where(PolicyChunk.document == document))
        for chunk in chunks:
            chunk.document = document
            chunk.document_hash = document_hash
        session.add_all(chunks)


async def delete_documents(documents: list[str]) -> None:
    """Borra los fragmentos de documentos que ya no existen en policies/."""
    async with _session() as session, session.begin():
        await session.execute(delete(PolicyChunk).where(PolicyChunk.document.in_(documents)))
