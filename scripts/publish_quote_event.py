# scripts/publish_quote_event.py
"""Publica «quote.created» a mano en el tópico, para probar la función (etapa 5.2).

Arma el mismo cuerpo que la API (sin datos personales) y lo publica N veces con el
mismo quote_id, para la prueba de evento duplicado. Usa ADC; no pasa JSON por la
línea de comandos.

Uso: uv run python -m scripts.publish_quote_event --topic projects/<id>/topics/quote-events --times 2
"""

import argparse
import uuid
from datetime import UTC, datetime

from google import pubsub_v1

from app.events import EVENT_TYPE, EVENT_VERSION, encode_event


def build_event(quote_id: str, created_at: datetime) -> dict[str, object]:
    """Evento de prueba con la cotización conocida (AMBA, 2,5 kg, 20x15x10, standard)."""
    return {
        "event_type": EVENT_TYPE,
        "event_version": EVENT_VERSION,
        "quote_id": quote_id,
        "created_at": created_at.isoformat(),
        "zone": "amba",
        "mode": "standard",
        "billable_weight_kg": "3",
        "total": "12800.00",
        "currency": "ARS",
        "delivery_days": 4,
    }


def main() -> None:
    """Publica el evento --times veces y muestra el quote_id y cada message_id."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--topic", required=True, help="projects/<id>/topics/<tópico>")
    parser.add_argument("--quote-id", default=None, help="UUID; si falta, uno nuevo")
    parser.add_argument("--times", type=int, default=1, help="cuántas veces publicarlo")
    args = parser.parse_args()

    quote_id = str(uuid.UUID(args.quote_id)) if args.quote_id else str(uuid.uuid4())
    message = encode_event(build_event(quote_id, datetime.now(UTC)))
    client = pubsub_v1.PublisherClient()
    print(f"quote_id {quote_id}")
    for attempt in range(1, args.times + 1):
        response = client.publish(topic=args.topic, messages=[message], timeout=30)
        print(f"publicación {attempt}: message_id {response.message_ids[0]}")


if __name__ == "__main__":
    main()
