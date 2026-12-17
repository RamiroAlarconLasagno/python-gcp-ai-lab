# scripts/batch_quotes.py
"""Carga por lotes a BigQuery (etapa 5.1): CSV sintético, validación, carga y consultas.

Pasos (cada uno es un subcomando):
  generate  CSV sintético y reproducible (semilla), con filas inválidas a propósito.
  validate  separa filas válidas y rechazadas; cada rechazo queda con su línea y su motivo.
  expected  cantidad y total promedio por zona y modalidad, calculados en local (resultados conocidos).
  load      carga las filas válidas a la tabla (reemplaza su contenido: se puede repetir).
  check     estima los bytes con un dry run, corre la consulta y la compara con `expected`.

Uso: uv run python -m scripts.batch_quotes <subcomando> --help
"""

import argparse
import csv
import random
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from google.cloud import bigquery

from app.quoting import calculate_quote
from app.tariffs import MODES, ZONES

COLUMNS = [
    "quote_id", "created_at", "zone", "mode", "weight_kg", "length_cm", "width_cm",
    "height_cm", "billable_weight_kg", "total", "currency", "delivery_days",
]
DEFECTS = ["unknown_zone", "bad_number", "non_positive", "total_mismatch", "missing_field", "duplicate_id"]
START = datetime(2026, 12, 1, tzinfo=UTC)
CENT = Decimal("0.01")
DATA_DIR = Path("data/batch")

AGGREGATE_QUERY = """
SELECT zone, mode, COUNT(*) AS quotes, ROUND(AVG(total), 2) AS avg_total
FROM `{table}`
GROUP BY zone, mode
ORDER BY zone, mode
"""


@dataclass(frozen=True)
class Rejected:
    """Fila rechazada: número de línea en el CSV (el encabezado es la 1), motivo y fila original."""

    line: int
    reason: str
    row: dict[str, str]


def valid_row(rng: random.Random) -> dict[str, str]:
    """Una cotización válida al azar, calculada con el cotizador real."""
    while True:
        zone, mode = rng.choice(sorted(ZONES)), rng.choice(sorted(MODES))
        weight = Decimal(rng.randint(1, 300)) / 10
        dims = [Decimal(rng.randint(5, 60)) for _ in range(3)]
        try:
            quote = calculate_quote(zone=zone, weight_kg=weight, length_cm=dims[0],
                                    width_cm=dims[1], height_cm=dims[2], mode=mode)
        except ValueError:  # peso facturable por encima del máximo: se sortea otra
            continue
        created_at = START + timedelta(minutes=rng.randint(0, 60 * 24 * 14))
        return {
            "quote_id": str(uuid.UUID(int=rng.getrandbits(128), version=4)),
            "created_at": created_at.isoformat(),
            "zone": zone, "mode": mode, "weight_kg": str(weight),
            "length_cm": str(dims[0]), "width_cm": str(dims[1]), "height_cm": str(dims[2]),
            "billable_weight_kg": str(quote.billable_weight_kg), "total": str(quote.total),
            "currency": quote.currency, "delivery_days": str(quote.delivery_days),
        }


def break_row(row: dict[str, str], defect: str, previous_id: str) -> dict[str, str]:
    """Devuelve una copia de la fila con un defecto conocido."""
    broken = dict(row)
    if defect == "unknown_zone":
        broken["zone"] = "marte"
    elif defect == "bad_number":
        broken["weight_kg"] = "dos kilos"
    elif defect == "non_positive":
        broken["length_cm"] = "0"
    elif defect == "total_mismatch":
        broken["total"] = str(Decimal(row["total"]) + 1)
    elif defect == "missing_field":
        broken["quote_id"] = ""
    elif defect == "duplicate_id":
        broken["quote_id"] = previous_id
    return broken


def generate_rows(rows: int, seed: int, invalid_every: int) -> list[dict[str, str]]:
    """Filas sintéticas; cada `invalid_every` filas, una tiene un defecto (en el orden de DEFECTS)."""
    rng = random.Random(seed)
    result: list[dict[str, str]] = []
    for index in range(1, rows + 1):
        row = valid_row(rng)
        if invalid_every and index % invalid_every == 0 and result:
            defect = DEFECTS[(index // invalid_every - 1) % len(DEFECTS)]
            row = break_row(row, defect, previous_id=result[-1]["quote_id"])
        result.append(row)
    return result


def check_row(row: dict[str, str], seen_ids: set[str]) -> str | None:
    """Motivo de rechazo de una fila, o None si es válida."""
    missing = [name for name in COLUMNS if not (row.get(name) or "").strip()]
    if missing:
        return f"faltan campos: {', '.join(missing)}"
    try:
        quote_id = str(uuid.UUID(row["quote_id"]))
        created_at = datetime.fromisoformat(row["created_at"])
        delivery_days = int(row["delivery_days"])
    except ValueError as error:
        return f"formato inválido: {error}"
    numbers: dict[str, Decimal] = {}
    for name in ("weight_kg", "length_cm", "width_cm", "height_cm", "billable_weight_kg", "total"):
        try:
            numbers[name] = Decimal(row[name])
        except InvalidOperation:
            return f"número inválido en {name}: {row[name]!r}"
    if created_at.tzinfo is None:
        return "created_at sin zona horaria"
    if quote_id in seen_ids:
        return f"quote_id repetido: {quote_id}"
    try:
        quote = calculate_quote(zone=row["zone"], mode=row["mode"], weight_kg=numbers["weight_kg"],
                                length_cm=numbers["length_cm"], width_cm=numbers["width_cm"],
                                height_cm=numbers["height_cm"])
    except ValueError as error:
        return f"regla de negocio: {error}"
    expected = (quote.billable_weight_kg, quote.total, quote.currency, quote.delivery_days)
    actual = (numbers["billable_weight_kg"], numbers["total"], row["currency"], delivery_days)
    if expected != actual:
        return f"no coincide con el cotizador: esperado {expected}, recibido {actual}"
    return None


def validate_rows(rows: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[Rejected]]:
    """Separa válidas y rechazadas; el primer quote_id gana y los repetidos se rechazan."""
    valid: list[dict[str, str]] = []
    rejected: list[Rejected] = []
    seen: set[str] = set()
    for line, row in enumerate(rows, start=2):
        reason = check_row(row, seen)
        if reason is None:
            seen.add(row["quote_id"])
            valid.append(row)
        else:
            rejected.append(Rejected(line, reason, row))
    return valid, rejected


def expected_aggregates(rows: list[dict[str, str]]) -> dict[tuple[str, str], tuple[int, Decimal]]:
    """Cantidad y total promedio (2 decimales, mitad hacia arriba, como ROUND de BigQuery)."""
    totals: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    for row in rows:
        totals[(row["zone"], row["mode"])].append(Decimal(row["total"]))
    return {
        key: (len(values), (sum(values, Decimal(0)) / len(values)).quantize(CENT, rounding=ROUND_HALF_UP))
        for key, values in sorted(totals.items())
    }


def compare(expected: dict[tuple[str, str], tuple[int, Decimal]],
            actual: dict[tuple[str, str], tuple[int, Decimal]]) -> list[str]:
    """Diferencias entre lo calculado en local y lo que devolvió BigQuery (vacío = coinciden)."""
    return [
        f"{zone}/{mode}: esperado {expected.get((zone, mode))}, BigQuery {actual.get((zone, mode))}"
        for zone, mode in sorted(set(expected) | set(actual))
        if expected.get((zone, mode)) != actual.get((zone, mode))
    ]


def read_csv(path: Path) -> list[dict[str, str]]:
    """Lee el CSV; el encabezado debe ser exactamente COLUMNS."""
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != COLUMNS:
            raise SystemExit(f"{path}: encabezado inesperado {reader.fieldnames}")
        return list(reader)


def write_csv(path: Path, rows: list[dict[str, str]], columns: list[str]) -> None:
    """Escribe filas con el encabezado dado (crea la carpeta si falta)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def bigquery_client() -> bigquery.Client:
    """Cliente de BigQuery con ADC (google-cloud-bigquery está en el grupo dev, no en la imagen)."""
    return bigquery.Client()


def load(path: Path, table: str) -> int:
    """Carga el CSV válido reemplazando el contenido de la tabla; devuelve las filas cargadas."""
    config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.CSV,
        skip_leading_rows=1,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    with path.open("rb") as file:
        job = bigquery_client().load_table_from_file(file, table, job_config=config)
    job.result()
    return int(job.output_rows or 0)


def run_aggregates(table: str) -> tuple[int, dict[tuple[str, str], tuple[int, Decimal]]]:
    """Dry run (bytes estimados) y después la consulta real."""
    client = bigquery_client()
    sql = AGGREGATE_QUERY.format(table=table)
    dry = client.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False))
    rows = client.query(sql).result()
    return int(dry.total_bytes_processed or 0), {
        (row["zone"], row["mode"]): (int(row["quotes"]), Decimal(row["avg_total"])) for row in rows
    }


def main(argv: list[str] | None = None) -> int:
    """Interfaz de línea de comandos; devuelve el código de salida."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate", help="CSV sintético")
    gen.add_argument("--rows", type=int, default=1000)
    gen.add_argument("--seed", type=int, default=42)
    gen.add_argument("--invalid-every", type=int, default=25)
    gen.add_argument("--out", type=Path, default=DATA_DIR / "quotes.csv")
    val = commands.add_parser("validate", help="separar válidas y rechazadas")
    val.add_argument("--in", dest="source", type=Path, default=DATA_DIR / "quotes.csv")
    val.add_argument("--valid", type=Path, default=DATA_DIR / "valid.csv")
    val.add_argument("--rejected", type=Path, default=DATA_DIR / "rejected.csv")
    exp = commands.add_parser("expected", help="resultados conocidos, en local")
    exp.add_argument("--in", dest="source", type=Path, default=DATA_DIR / "valid.csv")
    for name in ("load", "check"):
        sub = commands.add_parser(name, help="cargar" if name == "load" else "comparar con BigQuery")
        sub.add_argument("--in", dest="source", type=Path, default=DATA_DIR / "valid.csv")
        sub.add_argument("--table", required=True, help="<proyecto>.<dataset>.<tabla>")
    args = parser.parse_args(argv)

    if args.command == "generate":
        write_csv(args.out, generate_rows(args.rows, args.seed, args.invalid_every), COLUMNS)
        print(f"{args.rows} filas en {args.out}")
    elif args.command == "validate":
        valid, rejected = validate_rows(read_csv(args.source))
        write_csv(args.valid, valid, COLUMNS)
        write_csv(args.rejected, [{"line": str(r.line), "reason": r.reason, **r.row} for r in rejected],
                  ["line", "reason", *COLUMNS])
        print(f"válidas: {len(valid)} -> {args.valid}; rechazadas: {len(rejected)} -> {args.rejected}")
        for item in rejected:
            print(f"  línea {item.line}: {item.reason}")
    elif args.command == "expected":
        for (zone, mode), (count, average) in expected_aggregates(read_csv(args.source)).items():
            print(f"{zone:<14}{mode:<10}{count:>6}{average:>14}")
    elif args.command == "load":
        print(f"filas cargadas: {load(args.source, args.table)} en {args.table}")
    elif args.command == "check":
        expected = expected_aggregates(read_csv(args.source))
        bytes_processed, actual = run_aggregates(args.table)
        print(f"dry run: {bytes_processed} bytes a procesar (se factura un mínimo de 10 MB por consulta)")
        differences = compare(expected, actual)
        for line in differences:
            print(f"  DIFERENCIA {line}")
        print("coinciden" if not differences else f"{len(differences)} diferencias")
        return 1 if differences else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
