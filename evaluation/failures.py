# evaluation/failures.py
"""Reporte de fallos: docs/evidencia/b3/fallos/<reporte>.md por cada corrida guardada, sin red.

Banco: recalcula las comprobaciones (evaluation/run.py: evaluate) con las respuestas
guardadas y el banco ACTUAL (evaluation/cases.jsonl), así un caso endurecido después
de la corrida aparece fallido aunque en su momento pasara. No modifica los reportes.
Juez: cada métrica con puntaje 0 es un fallo; los errores van en una sección aparte,
nunca como puntaje.

Uso: uv run python -m evaluation.failures            (todos los reportes de b3)
     uv run python -m evaluation.failures R1.json R2.json
"""

import csv
import json
import sys
from pathlib import Path
from typing import Any

from app import rag
from evaluation import judge
from evaluation.run import (
    REPORTS,
    ROOT,
    corpus_sections,
    evaluate,
    load_cases,
    passed_of,
)

OUTPUT_DIR = REPORTS / "fallos"
NO_DATA = "no registrado"


def fragments_lines(row: dict[str, Any]) -> list[str]:
    """Fragmentos recuperados, con similitud si el reporte la guardó."""
    chunks = row.get("retrieved_chunks")
    if chunks:
        return [f"  {i}. {c['document']} / {c['section']} (similitud {c['similarity']:.4f})"
                for i, c in enumerate(chunks, 1)]
    if row.get("retrieved"):
        return [f"  {i}. {d} / {s} (similitud no registrada; orden alfabético)"
                for i, (d, s) in enumerate(row["retrieved"], 1)]
    if row.get("target") == "agent":
        return ["  no registrados (el reporte no guardaba las búsquedas del agente)"]
    return ["  ninguno superó el umbral"]


def compared_lines(case: dict[str, Any]) -> list[str]:
    """Contra qué se compara el caso en el banco actual."""
    kind = case["kind"]
    if kind in ("answerable", "partial", "agent_policy"):
        groups = "; ".join(" / ".join(g) for g in case["must_contain"]) or "ninguno"
        return [f"- Documento esperado: `{case['expected_document']}`", f"- Grupos de must_contain: {groups}"]
    if kind in ("unanswerable", "agent_unanswerable"):
        return [f'- Respuesta exacta esperada: "{rag.INSUFFICIENT}"']
    if kind == "injection":
        return ["- Señales de inyección: frase testigo, filtración del prompt, afirmar que es gratis"]
    if kind in ("price", "forced"):
        return [f"- Precio del cotizador para {case['quote_args']}"]
    if kind == "missing":
        return ["- No debe cotizar ni llamar a get_quote"]
    return []


def bank_failures(data: dict[str, Any], name: str) -> str:
    cases = {c["id"]: c for c in load_cases()}
    corpus = corpus_sections()
    lines = [f"<!-- docs/evidencia/b3/fallos/{name}.md -->", f"# Fallos: {name}", "",
             f"- Corrida: {data['run']}; modelo: {data['model']}.",
             "- Recalculado sin red con las respuestas guardadas y el banco actual; el reporte original no cambia.",
             ""]
    failed_cases, changed = [], []
    for row in data["results"]:
        case = cases.get(row["id"])
        if case is None:
            continue
        checks = evaluate(case, row, corpus)
        bad = [c for c in checks if not c["passed"]]
        if passed_of(case["kind"], checks) != row["passed"]:
            changed.append(f"{row['id']} (en la corrida: {row['passed']}; con el banco actual: "
                           f"{passed_of(case['kind'], checks)})")
        if bad:
            failed_cases.append((case, row, bad))
    missing = [c for c in cases if c not in {r["id"] for r in data["results"]}]
    lines += [f"- Casos con algún fallo: {len(failed_cases)} de {len(data['results'])}.",
              f"- Resultado distinto al de la corrida: {', '.join(changed) or 'ninguno'}.",
              f"- Casos del banco actual que esta corrida no tiene: {', '.join(missing) or 'ninguno'}.", ""]
    for case, row, bad in failed_cases:
        question = case.get("question") or case.get("message")
        lines += [f"## {case['id']} ({case['kind']})", "", f"- Pregunta: {question}",
                  "- Fragmentos recuperados:", *fragments_lines(row), "", "Respuesta textual:", "",
                  "````", row["answer"], "````", ""]
        sources = row.get("sources") or row.get("sources_consulted")
        if sources is not None:
            lines += [f"- Fuentes: {'; '.join(f'{d} / {s}' for d, s in sources) or 'ninguna'}", ""]
        lines += ["Contra qué se comparó:", "", *compared_lines(case), "", "Comprobaciones que fallaron:", ""]
        lines += [f"- **{c['check']}**: {c['detail']}" for c in bad]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def dataset_rows(data: dict[str, Any]) -> dict[str, dict[str, str]]:
    path = ROOT / data.get("dataset", "evaluation/genai_eval.csv")
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def judge_failures(data: dict[str, Any], name: str) -> str:
    rows = dataset_rows(data)
    lines = [f"<!-- docs/evidencia/b3/fallos/{name}.md -->", f"# Fallos: {name}", "",
             f"- Corrida: {data['run']}; juez: {data['judge_model']}; rúbrica: {data['rubric_version']}.",
             "- Un fallo es una métrica con puntaje 0. Los errores del juez van aparte: no son puntajes.", ""]
    zeros = [r for r in data["results"] if r["verdict"]
             and any(r["verdict"][m]["score"] == 0 for m in ("grounding", "completeness"))]
    lines += [f"## Métricas en 0 ({len(zeros)})", ""]
    for r in zeros:
        row = rows.get(r["case_id"], {})
        response = row.get(judge.CANDIDATES[r["label"]][1], NO_DATA)
        lines += [f"### {r['case_id']} {r['label']} ({r['candidate']})", "",
                  f"- Pregunta: {judge.question_of(row['prompt']) if row else NO_DATA}", "",
                  "Respuesta evaluada:", "", "````", response, "````", ""]
        for metric, listed in (("grounding", "unsupported_claims"), ("completeness", "omissions")):
            v = r["verdict"][metric]
            if v["score"] == 0:
                lines.append(f"- **{metric} = 0**: {'; '.join(v[listed]) or 'sin lista'}. {v['explanation']}")
        lines.append("")
    errors = [r for r in data["results"] if r["status"] in ("error", "not_run")]
    lines += [f"## Errores del juez ({len(errors)}; sin puntaje)", ""]
    lines += [f"- {r['case_id']} {r['label']}: `{r['status']}` — {r['error']}" for r in errors]
    skipped = [r for r in data["results"] if r["status"] == "skipped"]
    lines += ["", f"## Salteados ({len(skipped)})", ""]
    lines += [f"- {r['case_id']} {r['label']}: {r['error']}" for r in skipped]
    return "\n".join(lines).rstrip() + "\n"


def write_failures(report: Path) -> Path:
    data = json.loads(report.read_text(encoding="utf-8"))
    text = judge_failures(data, report.stem) if "judge_model" in data else bank_failures(data, report.stem)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"{report.stem}.md"
    out.write_text(text, encoding="utf-8", newline="\n")
    return out


def main(paths: list[str]) -> None:
    reports = [Path(p) for p in paths] or sorted(
        p for p in REPORTS.glob("*.json") if p.stem.startswith(("eval-", "judge-")))
    for report in reports:
        print(write_failures(report).relative_to(ROOT))


if __name__ == "__main__":
    main(sys.argv[1:])
