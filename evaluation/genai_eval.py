# evaluation/genai_eval.py
"""Genera evaluation/genai_eval.csv para Gen AI Evaluation de la consola (sin red).

Toma los casos con respuesta y sin respuesta del banco y las respuestas ya guardadas en
docs/evidencia/b3/eval-<modelo>.json. Columnas (nombres que reconoce el servicio):
- prompt: fragmentos recuperados + pregunta, con el formato de rag.ask. Son los mismos
  fragmentos que vio el modelo, pero en orden alfabético (el reporte no guarda el orden
  por similitud).
- context: solo los fragmentos (entrada de la métrica GROUNDING).
- reference: respuesta esperada si existe ("No hay información suficiente." en los casos
  sin respuesta; vacía en los demás, porque el banco valida datos clave, no un texto).
- response: gemini-3.1-flash-lite (el modelo elegido).
- baseline_model_response: gemini-3.5-flash (candidato de comparación).

Uso: uv run python -m evaluation.genai_eval
"""

import csv
import json
from pathlib import Path
from typing import Any

from app import db, rag
from evaluation.run import REPORTS, ROOT

OUTPUT = ROOT / "evaluation" / "genai_eval.csv"
CANDIDATE = "gemini-3.1-flash-lite"
BASELINE = "gemini-3.5-flash"
KINDS = ("answerable", "unanswerable")
MAX_ROWS = 200  # límite de la consola para subir un archivo


def load_results(model: str) -> dict[str, dict[str, Any]]:
    data = json.loads((REPORTS / f"eval-{model}.json").read_text(encoding="utf-8"))
    return {r["id"]: r for r in data["results"]}


def section_texts() -> dict[tuple[str, str], str]:
    """Contenido de cada (documento, sección) de policies/, como se indexa."""
    return {
        (s.document, s.section): s.content
        for path in rag.POLICIES_DIR.glob("*.md")
        for s in rag.split_sections(path.stem, path.read_text(encoding="utf-8"))
    }


def build_rows() -> list[dict[str, str]]:
    candidate, baseline = load_results(CANDIDATE), load_results(BASELINE)
    texts = section_texts()
    rows = []
    for case_id, row in candidate.items():
        if row["kind"] not in KINDS:
            continue
        chunks = [
            db.RetrievedChunk(document=d, section=s, content=texts[(d, s)], similarity=0.0)
            for d, s in row["retrieved"]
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


def main() -> None:
    rows = build_rows()
    with Path(OUTPUT).open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{OUTPUT.relative_to(ROOT)}: {len(rows)} filas")


if __name__ == "__main__":
    main()
