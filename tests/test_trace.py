# tests/test_trace.py
"""Tests de evaluation/trace.py con datos en memoria, sin red ni archivos."""

from typing import Any

from evaluation import judge, trace

CONTEXT = '<fragmento documento="d" seccion="s">\nSe reprograma una vez en 5 días hábiles.\n</fragmento>'
ERROR_429 = ("ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'Resource exhausted. "
             "Please try again later.', 'status': 'RESOURCE_EXHAUSTED'}}")
MANUAL = """\
| Caso | Pregunta | Respuesta (resumen) | Fuente citada | Cita del fragmento | Veredicto |
|---|---|---|---|---|---|
| rag-09 | ¿Reprogramo? | Una vez. | d / s | "una vez" | **parcial** |
"""


def ask_row(case_id: str, kind: str, answer: str, retrieved: list[list[str]], **extra: Any) -> dict[str, Any]:
    return {
        "id": case_id, "target": "ask", "kind": kind, "question": "¿Reprogramo?",
        "expected_document": "d" if kind == "answerable" else None,
        "must_contain": [["una vez"], ["habiles"]] if kind == "answerable" else [],
        "answer": answer, "sources": [["d", "s"]] if retrieved else [], "retrieved": retrieved,
        "top_similarity": 0.812 if retrieved else 0.0, "model_invalid_sources": [], "sources_valid": True,
        "usage": [], "passed": True, **extra,
    }


def judge_result(case_id: str, label: str, status: str, verdict: dict[str, Any] | None = None,
                 error: str | None = None) -> dict[str, Any]:
    return {"case_id": case_id, "label": label, "status": status, "verdict": verdict, "error": error,
            "usage": {"input_tokens": 10, "output_tokens": 5} if verdict else None,
            "model_version": "gemini-4-hydrogen" if verdict else None, "duration_s": 1.5}


def data(rows: dict[str, list[dict[str, Any]]], results: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {"run": "2026-11-29T00:00:00Z", "rubric_version": "judge_v1", "system_prompt": "SISTEMA",
               "prompt_template": judge.PROMPT_TEMPLATE, "results": results}
    csv_row = {"case_id": "rag-09", "kind": "answerable", "context": CONTEXT,
               "prompt": f"{CONTEXT}\n\nPregunta del usuario: ¿Reprogramo?",
               "response": "Una vez, en 5 días.", "baseline_model_response": "Una vez, en 5 días hábiles."}
    return {"evals": {label: {"run": "2026-11-24T00:00:00Z", "results": rows[label]} for label in rows},
            "judge_runs": {"judge-pilot": None, "judge-all": payload},
            "csv_rows": {"rag-09": csv_row}, "manual": MANUAL,
            "cases": {}, "corpus": {("d", "s"), ("a", "b")}}


VERDICT = {"grounding": {"score": 1, "unsupported_claims": [], "explanation": "Respaldada."},
           "completeness": {"score": 0, "omissions": ["hábiles"], "explanation": "Omite hábiles."}}


def test_answerable_case_shows_groups_retrieval_judge_and_manual() -> None:
    rows = {"cand_a": [ask_row("rag-09", "answerable", "Una vez, en 5 días.", [["d", "s"]])],
            "cand_b": [ask_row("rag-09", "answerable", "Una vez, en 5 días hábiles.", [["d", "s"]])]}
    md = trace.render(data(rows, [judge_result("rag-09", "cand_a", "ok", VERDICT),
                                  judge_result("rag-09", "cand_b", "ok", VERDICT)]))
    assert "| rag-09 | con respuesta | 0.812 | A: pasa · B: pasa | A: 1 · B: 1 | A: 0 · B: 0 | parcial |" in md
    assert "- **falla**: grupo habiles (falta el grupo habiles)" in md  # cand_a
    assert "- pasa: grupo habiles (aparece: habiles)" in md  # cand_b
    assert "Veredicto con el banco actual: **falla** (en la corrida: pasa)" in md
    assert "  | 1 | d | s | no registrado | no registrada |" in md
    assert "Caso: rag-09\nEtiqueta: cand_a" in md  # prompt exacto del juez
    assert "Omisiones: hábiles" in md
    assert "Respuesta JSON cruda: no registrada" in md
    assert "Intentos: no registrados" in md


def test_unanswerable_below_threshold_says_not_recorded() -> None:
    row = ask_row("rag-19", "unanswerable", "No hay información suficiente.", [])
    md = trace.render(data({"cand_a": [row]}, []))
    assert "| rag-19 | sin respuesta | < 0.62 (no registrada) | A: pasa | — | — | — |" in md
    assert "Superó el umbral: **no**" in md
    assert "Similitud máxima: no registrada" in md
    assert "Lo rechazó el umbral." in md


def test_judge_error_is_shown_in_full_never_as_zero() -> None:
    rows = {"cand_a": [ask_row("rag-09", "answerable", "Una vez, en 5 días.", [["d", "s"]])]}
    md = trace.render(data(rows, [judge_result("rag-09", "cand_a", "error", error=ERROR_429)]))
    assert "| A: error | A: error |" in md
    assert "Código: 429 RESOURCE_EXHAUSTED (del texto del error)" in md
    assert ERROR_429 in md
    assert "Grounding: **" not in md


def test_retrieved_chunks_from_new_reports_keep_order_and_similarity() -> None:
    chunks = [{"document": "d", "section": "s", "similarity": 0.8123},
              {"document": "a", "section": "b", "similarity": 0.7001}]
    row = ask_row("rag-01", "answerable", "Una vez, hábiles.", [["a", "b"], ["d", "s"]],
                  retrieved_chunks=chunks, min_similarity=0.62)
    md = trace.render(data({"cand_a": [row]}, []))
    assert "  | 1 | d | s | no registrado | 0.8123 |\n  | 2 | a | b | no registrado | 0.7001 |" in md
    assert "Umbral aplicado: 0.62 (guardado en el reporte)" in md


def test_manual_notes_keep_table_header() -> None:
    notes = trace.manual_notes(MANUAL)
    assert trace.manual_verdict("answerable", notes["rag-09"]) == "parcial"
    header, row = notes["rag-09"]["rows"][0]
    assert trace.table(header, row)[1] == "|---|---|---|---|---|---|"


def test_candidates_give_similarity_below_threshold() -> None:
    candidates = [{"chunk_id": 7, "document": "d", "section": "s", "similarity": 0.5912},
                  {"chunk_id": 3, "document": "a", "section": "b", "similarity": 0.55}]
    row = ask_row("rag-19", "unanswerable", "No hay información suficiente.", [],
                  candidates=candidates, retrieved_chunks=[], min_similarity=0.62)
    md = trace.render(data({"cand_a": [row]}, []))
    assert "| rag-19 | sin respuesta | 0.591 (bajo el umbral) |" in md
    assert "  | 1 | d | s | 7 | 0.5912 | no |" in md


def test_judge_verdict_on_another_answer_is_not_attributed() -> None:
    rows = {"cand_a": [ask_row("rag-09", "answerable", "Una vez, en 5 días hábiles (corrida nueva).", [["d", "s"]])],
            "cand_b": [ask_row("rag-09", "answerable", "Una vez, en 5 días hábiles.", [["d", "s"]])]}
    inputs = data(rows, [judge_result("rag-09", "cand_a", "ok", VERDICT),
                         judge_result("rag-09", "cand_b", "ok", VERDICT)])
    payload = inputs["judge_runs"]["judge-all"]
    payload["_csv_rows"] = inputs["csv_rows"]
    trace.keep_same_answer(payload, inputs["evals"])
    # cand_a cambió de respuesta: su veredicto se descarta; cand_b es la misma respuesta y se conserva.
    assert [r["label"] for r in payload["results"]] == ["cand_b"]
    assert [r["label"] for r in payload["_other_answer"]] == ["cand_a"]
    md = trace.render(inputs)
    assert "| A: — · B: 1 |" not in md  # cand_a no aparece en el resumen
    assert "B: 1" in md and "A: 1" not in md
    assert "`judge-all`: 1 veredictos descartados" in md
    assert "`judge-all` juzgó otra respuesta de este candidato" in md
