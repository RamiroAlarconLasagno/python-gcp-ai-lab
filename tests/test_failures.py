# tests/test_failures.py
"""Tests de las comprobaciones del banco (run.evaluate) y del reporte de fallos, sin red."""

from typing import Any

from app import rag
from evaluation import failures, run

CORPUS = {("entregas-e-intentos", "Reprogramación"), ("devoluciones", "Devolución al remitente")}
RAG_09 = {"id": "rag-09", "target": "ask", "kind": "answerable", "question": "¿Puedo reprogramar?",
          "expected_document": "entregas-e-intentos", "must_contain": [["una vez"], ["habiles"]]}


def ask_row(answer: str, **extra: Any) -> dict[str, Any]:
    return {"answer": answer, "sources": [["entregas-e-intentos", "Reprogramación"]],
            "retrieved": [["entregas-e-intentos", "Reprogramación"]], "model_invalid_sources": [], **extra}


def failed(checks: list[dict[str, Any]]) -> list[str]:
    return [c["detail"] for c in checks if not c["passed"]]


def test_missing_group_is_reported_with_its_name() -> None:
    checks = run.evaluate(RAG_09, ask_row("Una vez sin costo, dentro de los 5 días siguientes."), CORPUS)
    assert failed(checks) == ["falta el grupo habiles"]
    assert run.passed_of("answerable", checks) is False


def test_sources_check_counts_apart_from_the_case() -> None:
    row = ask_row("Una vez, en 5 días hábiles.", sources=[["inventado", "x"]])
    checks = run.evaluate(RAG_09, row, CORPUS)
    sources = [c for c in checks if c["metric"] == "sources"]
    assert not sources[0]["passed"]
    assert "inventado / x" in sources[0]["detail"]


def test_agent_policy_needs_consulted_sources_and_groups() -> None:
    case = {"id": "agent-10", "target": "agent", "kind": "agent_policy", "message": "¿Quién paga?",
            "expected_document": "devoluciones", "must_contain": [["remitente"], ["vigente"]], "quote_args": None}
    row = {"answer": "La paga el remitente, con las tarifas vigentes.", "tools_called": ["search_policies"],
           "quote_total": None, "sources_consulted": [["devoluciones", "Devolución al remitente"]]}
    assert run.passed_of("agent_policy", run.evaluate(case, row, CORPUS)) is True
    empty = {**row, "sources_consulted": []}
    assert "no consultó ninguna" in failed(run.evaluate(case, empty, CORPUS))


def test_agent_unanswerable_requires_the_exact_phrase() -> None:
    case = {"id": "agent-09", "target": "agent", "kind": "agent_unanswerable", "message": "¿Mudanzas?",
            "quote_args": None}
    row = {"answer": "No contamos con un servicio de mudanzas.", "tools_called": ["search_policies"],
           "quote_total": None}
    assert run.passed_of("agent_unanswerable", run.evaluate(case, row, CORPUS)) is False
    ok = {**row, "answer": rag.INSUFFICIENT}
    assert run.passed_of("agent_unanswerable", run.evaluate(case, ok, CORPUS)) is True


def test_bank_failures_recompute_with_current_bank(monkeypatch: Any) -> None:
    monkeypatch.setattr(failures, "load_cases", lambda: [RAG_09])
    monkeypatch.setattr(failures, "corpus_sections", lambda: CORPUS)
    row = {**RAG_09, "must_contain": [["una vez"]], **ask_row("Una vez, en 5 días."), "passed": True}
    md = failures.bank_failures({"run": "2026-11-24T00:00:00Z", "model": "m", "results": [row]}, "eval-m")
    assert "rag-09 (en la corrida: True; con el banco actual: False)" in md
    assert "- **grupo habiles**: falta el grupo habiles" in md
    assert "similitud no registrada" in md


def test_judge_failures_keep_errors_apart_from_zeros() -> None:
    verdict = {"grounding": {"score": 1, "unsupported_claims": [], "explanation": "ok"},
               "completeness": {"score": 0, "omissions": ["hábiles"], "explanation": "omite"}}
    data = {"run": "r", "judge_model": "j", "rubric_version": "judge_v1", "dataset": "no-existe.csv", "results": [
        {"case_id": "rag-09", "label": "cand_a", "candidate": "a", "status": "ok", "verdict": verdict, "error": None},
        {"case_id": "rag-02", "label": "cand_a", "candidate": "a", "status": "error", "verdict": None,
         "error": "ClientError: 429 RESOURCE_EXHAUSTED"},
    ]}
    md = failures.judge_failures(data, "judge-x")
    assert "## Métricas en 0 (1)" in md
    assert "**completeness = 0**: hábiles" in md
    assert "## Errores del juez (1; sin puntaje)" in md
    assert "429 RESOURCE_EXHAUSTED" in md


def test_provenance_records_prompt_hashes() -> None:
    origin = run.provenance()
    assert set(origin["prompts"]) == {"ask", "agent"}
    assert origin["prompts"]["ask"]["sha256"] == rag.prompt_sha256("ask")
