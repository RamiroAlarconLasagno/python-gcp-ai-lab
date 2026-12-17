# app/events.py
"""Evento «quote.created» en Pub/Sub: se publica después de guardar la cotización.

La publicación espera la confirmación de Pub/Sub dentro de la solicitud: Cloud Run
reduce la CPU después de responder, así que una tarea en segundo plano podría no
terminar. Si falla, se registra un error con el quote_id y la cotización se devuelve
igual: el evento puede perderse (limitación aceptada, sin outbox; ver ND-008).
"""

import asyncio
import json
import logging
from functools import lru_cache

from google import pubsub_v1

from app.config import get_settings
from app.db import QuoteRecord

EVENT_TYPE = "quote.created"
EVENT_VERSION = 1
PUBLISH_TIMEOUT_SECONDS = 5.0

logger = logging.getLogger("app.events")


def build_quote_created(record: QuoteRecord) -> dict[str, object]:
    """Arma el cuerpo del evento: id de la cotización y datos para analítica, sin datos personales.

    Los importes y pesos viajan como texto para no perder precisión (Decimal).
    """
    return {
        "event_type": EVENT_TYPE,
        "event_version": EVENT_VERSION,
        "quote_id": str(record.id),
        "created_at": record.created_at.isoformat(),
        "zone": record.zone,
        "mode": record.mode,
        "billable_weight_kg": str(record.billable_weight_kg),
        "total": str(record.total),
        "currency": record.currency,
        "delivery_days": record.delivery_days,
    }


def encode_event(event: dict[str, object]) -> pubsub_v1.PubsubMessage:
    """Mensaje de Pub/Sub: JSON compacto en data y el tipo de evento como atributo."""
    data = json.dumps(event, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return pubsub_v1.PubsubMessage(data=data, attributes={"event_type": EVENT_TYPE})


@lru_cache
def get_publisher() -> pubsub_v1.PublisherAsyncClient:
    """Cliente async de Pub/Sub (ADC), creado la primera vez que se publica."""
    return pubsub_v1.PublisherAsyncClient()


async def publish_quote_created(record: QuoteRecord) -> None:
    """Publica «quote.created» y espera la confirmación; nunca lanza.

    Sin QUOTE_EVENTS_TOPIC (local, tests, CI) no publica nada.
    """
    topic = get_settings().quote_events_topic
    if not topic:
        return
    quote_id = str(record.id)
    try:
        async with asyncio.timeout(PUBLISH_TIMEOUT_SECONDS):
            response = await get_publisher().publish(
                topic=topic, messages=[encode_event(build_quote_created(record))]
            )
    except Exception:
        logger.exception("quote event not published", extra={"quote_id": quote_id})
        return
    logger.info(
        "quote event published",
        extra={"quote_id": quote_id, "message_id": response.message_ids[0]},
    )
