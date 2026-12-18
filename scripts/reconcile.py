# scripts/reconcile.py
"""Reconciliación diaria (etapa 5.4): republica «quote.created» de las cotizaciones que faltan en BigQuery.

Compara solo quote_id entre Cloud SQL (fuente de verdad) y la tabla de eventos, en la
ventana [ahora - window_days, ahora - min_age_minutes). Las cotizaciones más nuevas se
ignoran: su evento puede estar en camino o reintentándose. Republica las faltantes,
de la más vieja a la más nueva y hasta un límite; la función y su MERGE idempotente
hacen el resto (ND-009).

Código de salida: 0 si todo está al día o se republicó todo lo faltante; 1 si se
llegó al límite o falló alguna publicación (la ejecución queda como fallida).

Uso: uv run python -m scripts.reconcile [--dry-run] [--window-days 7]
     (en Cloud Run: el job quotes-reconcile, que ejecuta Cloud Scheduler)
"""

import argparse
import asyncio
import logging
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from google.cloud import bigquery

from app import db, events
from app.config import get_settings
from app.logs import setup_logging

logger = logging.getLogger("reconcile")

TABLE_ID_PATTERN = re.compile(r"[A-Za-z0-9-]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+")
BIGQUERY_IDS_QUERY = """
SELECT quote_id
FROM `{table}`
WHERE created_at >= @start AND created_at < @end
"""


@dataclass(frozen=True)
class Window:
    """Intervalo [start, end) de fechas de creación que se compara."""

    start: datetime
    end: datetime


@dataclass
class Summary:
    """Contadores de una ejecución; van en la línea de resumen del log."""

    window_start: str
    window_end: str
    dry_run: bool
    sql_count: int = 0
    bq_count: int = 0
    missing_count: int = 0
    republished: int = 0
    failed: int = 0
    limit_reached: bool = False

    @property
    def exit_code(self) -> int:
        """1 si quedó algo sin republicar por el límite o por un error (no aplica al dry run)."""
        if self.dry_run:
            return 0
        return 1 if self.limit_reached or self.failed else 0


def compute_window(now: datetime, window_days: int, min_age_minutes: int) -> Window:
    """Ventana que termina min_age_minutes antes de ahora y empieza window_days antes."""
    return Window(start=now - timedelta(days=window_days), end=now - timedelta(minutes=min_age_minutes))


def find_missing(sql_ids: list[uuid.UUID], bq_ids: set[str]) -> list[uuid.UUID]:
    """Ids de Cloud SQL que no están en BigQuery, en el mismo orden (de la más vieja a la más nueva)."""
    return [quote_id for quote_id in sql_ids if str(quote_id) not in bq_ids]


def bigquery_query(table: str) -> str:
    """Consulta de ids para la tabla <proyecto>.<dataset>.<tabla> (validada: va dentro del SQL)."""
    if not TABLE_ID_PATTERN.fullmatch(table):
        raise ValueError(f"QUOTE_EVENTS_TABLE inválida: {table!r}")
    return BIGQUERY_IDS_QUERY.format(table=table)


@lru_cache
def get_bigquery_client() -> bigquery.Client:
    """Cliente de BigQuery (ADC), creado la primera vez que se usa."""
    return bigquery.Client(project=get_settings().google_cloud_project)


def bigquery_ids(table: str, window: Window) -> set[str]:
    """quote_id de la tabla de eventos con created_at dentro de la ventana."""
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("start", "TIMESTAMP", window.start),
            bigquery.ScalarQueryParameter("end", "TIMESTAMP", window.end),
        ]
    )
    rows = get_bigquery_client().query(bigquery_query(table), job_config=job_config).result()
    return {row["quote_id"] for row in rows}


async def republish(ids: list[uuid.UUID], summary: Summary) -> None:
    """Publica el evento de cada id; un fallo se registra y no corta el resto."""
    for record in await db.get_quotes(ids):
        quote_id = str(record.id)
        try:
            message_id = await events.publish_event(record)
        except Exception:
            summary.failed += 1
            logger.exception("quote event republish failed", extra={"quote_id": quote_id})
            continue
        summary.republished += 1
        logger.info("quote event republished", extra={"quote_id": quote_id, "message_id": message_id})


async def reconcile(
    *, now: datetime, window_days: int, min_age_minutes: int, max_republish: int, dry_run: bool
) -> Summary:
    """Compara Cloud SQL con BigQuery en la ventana y republica (o solo informa) lo que falta."""
    settings = get_settings()
    if not dry_run and not settings.quote_events_topic:
        raise ValueError("Falta QUOTE_EVENTS_TOPIC")
    window = compute_window(now, window_days, min_age_minutes)
    summary = Summary(window.start.isoformat(), window.end.isoformat(), dry_run)

    sql_ids = await db.quote_ids_created_between(window.start, window.end)
    bq_ids = bigquery_ids(settings.quote_events_table, window)
    missing = find_missing(sql_ids, bq_ids)
    selected = missing[:max_republish]
    summary.sql_count, summary.bq_count, summary.missing_count = len(sql_ids), len(bq_ids), len(missing)
    summary.limit_reached = len(missing) > max_republish

    if dry_run:
        for quote_id in selected:
            logger.info("quote event missing", extra={"quote_id": str(quote_id)})
    else:
        await republish(selected, summary)

    level = logging.WARNING if summary.exit_code or summary.limit_reached else logging.INFO
    logger.log(level, "reconciliation finished", extra=vars(summary))
    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Argumentos de la línea de comandos (el job los recibe desde Terraform)."""
    parser = argparse.ArgumentParser(description="Republica quote.created de las cotizaciones que faltan en BigQuery.")
    parser.add_argument("--window-days", type=int, default=7, help="días hacia atrás (por defecto 7)")
    parser.add_argument("--min-age-minutes", type=int, default=60, help="ignora cotizaciones más nuevas (60)")
    parser.add_argument("--max-republish", type=int, default=500, help="máximo de eventos por ejecución (500)")
    parser.add_argument("--dry-run", action="store_true", help="solo informa: no publica nada")
    args = parser.parse_args(argv)
    for name in ("window_days", "min_age_minutes", "max_republish"):
        if getattr(args, name) < 1:
            parser.error(f"--{name.replace('_', '-')} debe ser mayor que 0")
    return args


async def main(argv: list[str] | None = None) -> int:
    """Corre la reconciliación, cierra las conexiones y devuelve el código de salida."""
    args = parse_args(argv)
    try:
        summary = await reconcile(
            now=datetime.now(UTC),
            window_days=args.window_days,
            min_age_minutes=args.min_age_minutes,
            max_republish=args.max_republish,
            dry_run=args.dry_run,
        )
    finally:
        await db.get_engine().dispose()
    return summary.exit_code


if __name__ == "__main__":
    setup_logging()
    sys.exit(asyncio.run(main()))
