# functions/quote_events/main.py
"""Cloud Run function (2.ª gen): consume «quote.created» de Pub/Sub y lo escribe en BigQuery.

Pub/Sub entrega al menos una vez, así que la escritura es idempotente: un MERGE por
quote_id que solo inserta si la cotización no está. Un MERGE que solo inserta corre
como un INSERT y dos ejecuciones simultáneas del mismo quote_id podrían duplicar la
fila; por eso la función está serializada (1 instancia, 1 solicitud por instancia).

Si la escritura falla, la excepción se propaga y Eventarc reintenta el evento. Un
evento con datos inválidos no se reintenta (nunca se arreglaría): se registra y se
descarta.
"""

import base64
import json
import os
import re
import sys
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any

import functions_framework
from cloudevents.http import CloudEvent
from google.cloud import bigquery

EVENT_TYPE = "quote.created"
TABLE_ID_PATTERN = re.compile(r"[A-Za-z0-9-]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+")

MERGE_TEMPLATE = """
MERGE `{table}` AS target
USING (SELECT @quote_id AS quote_id) AS source
ON target.quote_id = source.quote_id
WHEN NOT MATCHED THEN
  INSERT (quote_id, created_at, zone, mode, billable_weight_kg, total, currency,
          delivery_days, inserted_at)
  VALUES (@quote_id, @created_at, @zone, @mode, @billable_weight_kg, @total, @currency,
          @delivery_days, CURRENT_TIMESTAMP())
"""


class InvalidEventError(ValueError):
    """El evento no tiene la forma esperada; reintentarlo no lo arreglaría."""


def log(severity: str, message: str, **fields: Any) -> None:
    """Una línea JSON en stdout; Cloud Logging la toma como jsonPayload con su severidad."""
    print(json.dumps({"severity": severity, "message": message, **fields}, default=str), file=sys.stdout, flush=True)


def parse_event(payload: dict[str, Any]) -> dict[str, Any]:
    """Valida el cuerpo de «quote.created» y devuelve los valores con su tipo.

    Lanza InvalidEventError si falta un campo o un valor no tiene el formato esperado.
    """
    if payload.get("event_type") != EVENT_TYPE:
        raise InvalidEventError(f"event_type inesperado: {payload.get('event_type')!r}")
    try:
        event = {
            "quote_id": str(uuid.UUID(payload["quote_id"])),
            "created_at": datetime.fromisoformat(payload["created_at"]),
            "zone": str(payload["zone"]),
            "mode": str(payload["mode"]),
            "billable_weight_kg": Decimal(payload["billable_weight_kg"]),
            "total": Decimal(payload["total"]),
            "currency": str(payload["currency"]),
            "delivery_days": int(payload["delivery_days"]),
        }
    except (KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise InvalidEventError(f"evento inválido: {error!r}") from error
    if event["created_at"].tzinfo is None:
        raise InvalidEventError("created_at sin zona horaria")
    return event


def decode_message(cloud_event: CloudEvent) -> dict[str, Any]:
    """Saca el JSON del mensaje de Pub/Sub (data en base64) que trae el CloudEvent."""
    try:
        data = cloud_event.data["message"]["data"]
        payload = json.loads(base64.b64decode(data))
    except (KeyError, TypeError, ValueError) as error:
        raise InvalidEventError(f"mensaje ilegible: {error!r}") from error
    if not isinstance(payload, dict):
        raise InvalidEventError("el mensaje no es un objeto JSON")
    return payload


def merge_query(table: str) -> str:
    """MERGE idempotente para la tabla <proyecto>.<dataset>.<tabla> (validada: va dentro del SQL)."""
    if not TABLE_ID_PATTERN.fullmatch(table):
        raise ValueError(f"QUOTE_EVENTS_TABLE inválida: {table!r}")
    return MERGE_TEMPLATE.format(table=table)


def query_parameters(event: dict[str, Any]) -> list[bigquery.ScalarQueryParameter]:
    """Parámetros del MERGE: los valores nunca se concatenan en el SQL."""
    types = {
        "quote_id": "STRING",
        "created_at": "TIMESTAMP",
        "zone": "STRING",
        "mode": "STRING",
        "billable_weight_kg": "NUMERIC",
        "total": "NUMERIC",
        "currency": "STRING",
        "delivery_days": "INT64",
    }
    return [bigquery.ScalarQueryParameter(name, kind, event[name]) for name, kind in types.items()]


def write_event(client: bigquery.Client, table: str, event: dict[str, Any]) -> int:
    """Corre el MERGE y espera el resultado; devuelve las filas insertadas (0 = ya estaba)."""
    job = client.query(
        merge_query(table),
        job_config=bigquery.QueryJobConfig(query_parameters=query_parameters(event)),
    )
    job.result()
    return job.num_dml_affected_rows or 0


@lru_cache
def get_client() -> bigquery.Client:
    """Cliente de BigQuery con la cuenta de servicio de la función."""
    return bigquery.Client()


@functions_framework.cloud_event
def handle_quote_created(cloud_event: CloudEvent) -> None:
    """Punto de entrada: descarta eventos inválidos y deja que un fallo de BigQuery se reintente."""
    message_id = cloud_event.get("id")
    try:
        event = parse_event(decode_message(cloud_event))
    except InvalidEventError as error:
        log("ERROR", "quote event discarded", reason=str(error), event_id=message_id)
        return
    try:
        inserted = write_event(get_client(), os.environ.get("QUOTE_EVENTS_TABLE", ""), event)
    except Exception as error:
        log("ERROR", "quote event write failed, will retry", quote_id=event["quote_id"],
            event_id=message_id, error=repr(error))
        raise
    log("INFO", "quote event stored" if inserted else "quote event duplicate ignored",
        quote_id=event["quote_id"], event_id=message_id, inserted_rows=inserted)

