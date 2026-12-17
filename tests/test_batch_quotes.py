# tests/test_batch_quotes.py
"""Carga por lotes (5.1) sin red: generación reproducible, validación y resultados conocidos."""

from decimal import Decimal

from scripts.batch_quotes import (
    AGGREGATE_QUERY,
    COLUMNS,
    DEFECTS,
    compare,
    expected_aggregates,
    generate_rows,
    validate_rows,
)


def test_generation_is_reproducible_and_complete() -> None:
    first = generate_rows(rows=60, seed=7, invalid_every=10)
    assert first == generate_rows(rows=60, seed=7, invalid_every=10)
    assert first != generate_rows(rows=60, seed=8, invalid_every=10)
    assert all(list(row) == COLUMNS for row in first)


def test_validation_rejects_one_row_per_defect_with_its_reason() -> None:
    rows = generate_rows(rows=60, seed=7, invalid_every=10)  # filas 10, 20, ..., 60: un defecto cada una

    valid, rejected = validate_rows(rows)

    assert len(valid) == 54
    assert [item.line for item in rejected] == [11, 21, 31, 41, 51, 61]  # la línea 1 es el encabezado
    reasons = [item.reason for item in rejected]
    assert len(reasons) == len(DEFECTS)
    assert "Zona inexistente" in reasons[0]
    assert reasons[1] == "número inválido en weight_kg: 'dos kilos'"
    assert "largo debe ser mayor que 0" in reasons[2]
    assert reasons[3].startswith("no coincide con el cotizador")
    assert reasons[4] == "faltan campos: quote_id"
    assert reasons[5].startswith("quote_id repetido")


def test_first_occurrence_of_a_repeated_id_is_kept() -> None:
    rows = generate_rows(rows=60, seed=7, invalid_every=10)

    valid, _ = validate_rows(rows)

    duplicated = rows[59]["quote_id"]
    assert [row["quote_id"] for row in valid].count(duplicated) == 1


def test_expected_aggregates_are_known_values() -> None:
    def row(zone: str, mode: str, total: str) -> dict[str, str]:
        return {"zone": zone, "mode": mode, "total": total}

    rows = [
        row("amba", "standard", "12800.00"),
        row("amba", "standard", "12800.01"),
        row("local", "urgent", "6450.00"),
    ]

    assert expected_aggregates(rows) == {
        ("amba", "standard"): (2, Decimal("12800.01")),  # 12800.005 redondea hacia arriba
        ("local", "urgent"): (1, Decimal("6450.00")),
    }


def test_compare_reports_only_differences() -> None:
    expected = {("amba", "standard"): (2, Decimal("10.00")), ("local", "urgent"): (1, Decimal("5.00"))}
    actual = {("amba", "standard"): (2, Decimal("10.00")), ("local", "urgent"): (2, Decimal("5.00"))}

    assert compare(expected, expected) == []
    assert compare(expected, actual) == ["local/urgent: esperado (1, Decimal('5.00')), BigQuery (2, Decimal('5.00'))"]


def test_aggregate_query_groups_by_zone_and_mode() -> None:
    sql = AGGREGATE_QUERY.format(table="p.d.t")

    assert "FROM `p.d.t`" in sql
    assert "GROUP BY zone, mode" in sql
    assert "ROUND(AVG(total), 2)" in sql
