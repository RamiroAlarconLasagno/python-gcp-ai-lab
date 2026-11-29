# evaluation/genai_eval.py
"""Genera evaluation/genai_eval.csv para Gen AI Evaluation de la consola (sin red).

Toma los casos con respuesta y sin respuesta del banco y las respuestas ya guardadas en
dos reportes del banco (docs/evidencia/b3/eval-*.json). Columnas (nombres que reconoce
el servicio):
- prompt: fragmentos recuperados + pregunta, con el formato de rag.ask. Son los mismos
  fragmentos que vio el modelo, en su orden por similitud si el reporte lo guardó
  (retrieved_chunks); los reportes v1 no lo guardan y quedan en orden alfabético.
  KINDS incluye solo casos con y sin respuesta.
- context: solo los fragmentos (entrada de la métrica GROUNDING).
- reference: respuesta esperada si existe ("No hay información suficiente." en los casos
  sin respuesta; vacía en los demás, porque el banco valida datos clave, no un texto).
- response: gemini-3.1-flash-lite (el modelo elegido).
- baseline_model_response: gemini-3.5-flash (candidato de comparación).

Uso: uv run python -m evaluation.genai_eval --candidate REPORTE_A.json --baseline REPORTE_B.json
     --output evaluation/genai_eval-<etiqueta>.csv
Sin argumentos usa los reportes v1 (eval-<modelo>.json). No pisa un CSV existente: el
juez de corridas anteriores lo necesita para reconstruir sus prompts.
"""

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from app import db, rag
from evaluation.run import REPORTS, ROOT

OUTPUT = ROOT / "evaluation" / "genai_eval.csv"
CANDIDATE = "gemini-3.1-flash-lite"
BASELINE = "gemini-3.5-flash"
KINDS = ("answerable", "unanswerable", "partial")
MAX_ROWS = 200  # límite de la consola para subir un archivo


def load_results(report: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(report.read_text(encoding="utf-8"))
    return {r["id"]: r for r in data["results"]}


def section_texts() -> dict[tuple[str, str], str]:
    """Contenido de cada (documento, sección) de policies/, como se indexa."""
    return {
        (s.document, s.section): s.content
        for path in rag.POLICIES_DIR.glob("*.md")
        for s in rag.split_sections(path.stem, path.read_text(encoding="utf-8"))
    }


def retrieved_order(row: dict[str, Any]) -> list[tuple[str, str]]:
    """Orden por similitud si el reporte lo guardó (retrieved_chunks); si no, alfabético."""
    if row.get("retrieved_chunks"):
        return [(c["document"], c["section"]) for c in row["retrieved_chunks"]]
    return [(d, s) for d, s in row["retrieved"]]


def build_rows(candidate_report: Path, baseline_report: Path) -> list[dict[str, str]]:
    candidate, baseline = load_results(candidate_report), load_results(baseline_report)
    texts = section_texts()
    rows = []
    for case_id, row in candidate.items():
        if row["kind"] not in KINDS:
            continue
        chunks = [
            db.RetrievedChunk(document=d, section=s, content=texts[(d, s)], similarity=0.0)
            for d, s in retrieved_order(row)
        ]
        context = rag.format_chunks(chunks)
        rows.append({
            "case_id": case_id,
            "kind": row["kind"],
            "prompt": f"{context}\n\nPregunta del usuario: {row['question']}".strip(),
            "context": context,
            "reference": rag.INSUFFICIENT if row["kind"] == "unanswerable" else "",
            "response": row["answer"],
            "baseline_model_response": baseline[case_id]["answer"],
        })
    if len(rows) > MAX_ROWS:
        raise ValueError(f"{len(rows)} filas: la consola acepta hasta {MAX_ROWS}")
    return rows


def main(candidate: Path, baseline: Path, output: Path) -> None:
    if output.exists():
        raise SystemExit(f"ya existe {output}: elegí otro --output")
    rows = build_rows(candidate, baseline)
    with output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{output.resolve().relative_to(ROOT)}: {len(rows)} filas")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--candidate", type=Path, default=REPORTS / f"eval-{CANDIDATE}.json")
    parser.add_argument("--baseline", type=Path, default=REPORTS / f"eval-{BASELINE}.json")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    main(args.candidate, args.baseline, args.output)
