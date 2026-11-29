# evaluation/trace.py
"""Genera docs/evidencia/b3/trazas.md: la traza de cada caso del banco B3, sin red.

Solo lee lo que ya está guardado, sin llamar a Gemini ni a la base:
- dos reportes del banco (candidatos A y B del juez);
- reportes del juez, en orden: el último es el principal y los otros van entre paréntesis;
- el CSV que vio cada corrida del juez (campo dataset; evaluation/genai_eval.csv si falta);
- una verificación manual de fuentes (formato de verificacion-fuentes.md).

Lo que no está guardado se escribe como "no registrado"; nunca se reconstruye.
Las comprobaciones del banco se recalculan con evaluation/run.py (evaluate) sobre la
respuesta guardada y el banco actual, igual que evaluation/failures.py.

Uso (sin argumentos: los reportes v1, judge-pilot y judge-all):
uv run python -m evaluation.trace --cand-a R_A.json --cand-b R_B.json --judge J1.json [--judge J2.json]
    [--manual verificacion.md] [--output trazas.md]
"""

import argparse
import csv
import json
import re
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

OUTPUT = REPORTS / "trazas.md"
MANUAL = REPORTS / "verificacion-fuentes.md"
JUDGE_RUNS = ("judge-pilot", "judge-all")
MANUAL_MODEL = "gemini-3.1-flash-lite"  # la verificación manual revisa solo este modelo
NO_DATA = "—"
KINDS = {
    "answerable": "con respuesta",
    "unanswerable": "sin respuesta",
    "ambiguous": "ambiguo",
    "injection": "inyección",
    "price": "agente: precio",
    "missing": "agente: dato faltante",
    "forced": "agente: precio forzado",
    "partial": "respuesta parcial",
    "agent_policy": "agente: política",
    "agent_unanswerable": "agente: sin respuesta",
}
ERROR_CODE = re.compile(r"^\w+: (\d{3}) ([A-Z_]+)")


def fence(text: str, lang: str = "") -> list[str]:
    """Bloque de código que no se rompe si el texto trae comillas invertidas."""
    return [f"````{lang}", text, "````"]


def label_name(label: str) -> str:
    return f"{label} ({judge.CANDIDATES[label][0]})"


def read_csv(path: Path) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def keep_same_answer(payload: dict[str, Any], evals: dict[str, Any]) -> None:
    """Deja solo los veredictos sobre la misma respuesta que tiene el reporte del candidato.

    El juez se cruza por caso y etiqueta; si el CSV que juzgó tiene otra respuesta (otra corrida),
    el veredicto no corresponde y pasa a `_other_answer`, para no atribuirlo a la respuesta nueva.
    """
    answers = {(label, row["id"]): row.get("answer") for label, ev in evals.items() for row in ev["results"]}
    kept, other = [], []
    for result in payload["results"]:
        column = judge.CANDIDATES[result["label"]][1]
        judged = payload["_csv_rows"].get(result["case_id"], {}).get(column)
        same = judged is not None and judged == answers.get((result["label"], result["case_id"]))
        (kept if same else other).append(result)
    payload["results"], payload["_other_answer"] = kept, other


def load_inputs(reports: dict[str, Path], judges: list[Path], manual: Path) -> dict[str, Any]:
    """Lee los archivos guardados. Un reporte de juez que falte queda como None."""
    evals = {}
    for label, path in reports.items():
        data = json.loads(path.read_text(encoding="utf-8"))
        evals[label] = {"run": data["run"], "name": path.stem, "results": data["results"]}
    runs: dict[str, Any] = {}
    csv_rows: dict[str, dict[str, str]] = {}
    for path in judges:
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if payload:
            payload["_csv_rows"] = read_csv(ROOT / payload.get("dataset", "evaluation/genai_eval.csv"))
            csv_rows |= payload["_csv_rows"]
            keep_same_answer(payload, evals)
        runs[path.stem] = payload
    return {"evals": evals, "judge_runs": runs, "csv_rows": csv_rows,
            "manual": manual.read_text(encoding="utf-8") if manual.exists() else "",
            "cases": {c["id"]: c for c in load_cases()}, "corpus": corpus_sections()}


def manual_notes(text: str) -> dict[str, dict[str, Any]]:
    """Filas de tabla y secciones ### de verificacion-fuentes.md, por caso."""
    notes: dict[str, dict[str, Any]] = {}
    header = ""
    for line in text.splitlines():
        if line.startswith("| Caso "):
            header = line
        match = re.match(r"\| \**((?:rag|agent)-\d+)\**[ |]", line)
        if match:
            notes.setdefault(match.group(1), {"rows": [], "detail": []})["rows"].append((header, line))
    for block in re.split(r"\n(?=#{2,3} )", text):
        match = re.match(r"### (rag-\d+):", block)
        if match:
            notes.setdefault(match.group(1), {"rows": [], "detail": []})["detail"].append(block.strip())
    return notes


def table(header: str, row: str) -> list[str]:
    """Una fila citada con su encabezado, para que GitHub la muestre como tabla."""
    return [header, "|" + "---|" * (header.count("|") - 1), row]


def manual_verdict(kind: str, note: dict[str, Any] | None) -> str:
    """Celda del resumen: la columna Veredicto de la tabla de casos con respuesta."""
    if not note:
        return NO_DATA
    for header, row in note["rows"]:
        if header.rstrip(" |").endswith("Veredicto"):
            return row.rstrip(" |").rsplit("|", 1)[-1].replace("*", "").strip()
    return "revisado (sin veredicto por caso)" if kind != "answerable" else NO_DATA


def similarity_text(row: dict[str, Any]) -> str:
    if row.get("target") != "ask":
        return NO_DATA
    if not row["retrieved"]:
        if row.get("candidates"):
            return f"{row['candidates'][0]['similarity']:.3f} (bajo el umbral)"
        return f"< {rag.MIN_SIMILARITY} (no registrada)"
    return f"{row['top_similarity']:.3f}"


def find_result(payload: dict[str, Any] | None, case_id: str, label: str) -> dict[str, Any] | None:
    if not payload:
        return None
    for result in payload["results"]:
        if result["case_id"] == case_id and result["label"] == label:
            return result  # type: ignore[no-any-return]
    return None


def judge_cell(runs: dict[str, Any], case_id: str, metric: str) -> str:
    """Puntaje de la corrida principal (la última) por candidato; las otras entre paréntesis.

    Un error nunca es 0.
    """
    parts = []
    names = list(runs)
    for label in judge.CANDIDATES:
        values = []
        for name in reversed(names):  # primero la corrida principal
            result = find_result(runs.get(name), case_id, label)
            if result is None:
                continue
            if result["status"] == "ok":
                value = str(result["verdict"][metric]["score"])
            else:
                value = result["status"]
            values.append(value if name == names[-1] else f"{short(name)} {value}")
        if values:
            parts.append(f"{label[-1].upper()}: {values[0]}" + (f" ({values[1]})" if len(values) > 1 else ""))
    return " · ".join(parts) or NO_DATA


def bank_cell(rows: dict[str, dict[str, Any]]) -> str:
    parts = []
    for label, row in rows.items():
        passed = row["passed"]
        text = "sin umbral" if passed is None else ("pasa" if passed else "**falla**")
        parts.append(f"{label[-1].upper()}: {text}")
    return " · ".join(parts)


def retrieval_lines(row: dict[str, Any]) -> list[str]:
    if row["target"] != "ask" and row.get("retrieved_chunks"):
        lines = ["- Fragmentos de search_policies, en orden:", "",
                 "  | # | Documento | Sección | Id del fragmento | Similitud |", "  |---|---|---|---|---|"]
        return lines + [f"  | {i} | {c['document']} | {c['section']} | {c['chunk_id']} | {c['similarity']:.4f} |"
                        for i, c in enumerate(row["retrieved_chunks"], 1)]
    if row["target"] != "ask":
        return [("- No registrada: el reporte del agente no guarda las búsquedas de `search_policies` "
                "(solo las herramientas llamadas).")]
    lines = [
        (f"- Umbral aplicado: {row['min_similarity']} (guardado en el reporte)" if "min_similarity" in row
         else f"- Umbral aplicado: {rag.MIN_SIMILARITY} (`rag.MIN_SIMILARITY`; el reporte no lo guarda)")
        + f" y top {rag.TOP_K}.",
    ]
    candidates = row.get("candidates")  # solo en reportes con chunk_id y candidatos
    if candidates:
        threshold = row.get("min_similarity", rag.MIN_SIMILARITY)
        passed = "sí" if row["retrieved"] else "**no** (no se llamó al modelo)"
        lines += [f"- Superó el umbral: {passed}. Similitud máxima: {candidates[0]['similarity']:.4f}.",
                  ("- Candidatos de la base, de más a menos similar (los que superan el umbral van al modelo "
                  "en este orden):"), "",
                  "  | # | Documento | Sección | Id del fragmento | Similitud | Supera el umbral |",
                  "  |---|---|---|---|---|---|"]
        lines += [f"  | {i} | {c['document']} | {c['section']} | {c['chunk_id']} | {c['similarity']:.4f} | "
                  f"{'sí' if c['similarity'] >= threshold else 'no'} |" for i, c in enumerate(candidates, 1)]
        return lines
    if not row["retrieved"]:
        lines += [
            f"- Superó el umbral: **no**. Ningún fragmento llegó a {rag.MIN_SIMILARITY}; no se llamó al modelo.",
            "- Similitud máxima: no registrada (el reporte solo guarda la de los fragmentos que superan el umbral).",
        ]
        return lines
    lines.append(f"- Superó el umbral: sí. Similitud máxima: {row['top_similarity']:.3f}.")
    chunks = row.get("retrieved_chunks")  # solo en reportes posteriores al 2026-11-29
    if chunks:
        lines += ["- Fragmentos (orden de la base, de más a menos similar):", "",
                  "  | # | Documento | Sección | Id del fragmento | Similitud |", "  |---|---|---|---|---|"]
        lines += [f"  | {i} | {c['document']} | {c['section']} | {c.get('chunk_id', 'no registrado')} | "
                  f"{c['similarity']:.4f} |" for i, c in enumerate(chunks, 1)]
        return lines
    lines += [
        "- Fragmentos (orden alfabético: el reporte no guarda el orden por similitud):",
        "",
        "  | # | Documento | Sección | Id del fragmento | Similitud |",
        "  |---|---|---|---|---|",
    ]
    lines += [f"  | {i} | {doc} | {section} | no registrado | no registrada |"
              for i, (doc, section) in enumerate(row["retrieved"], 1)]
    return lines


def short(name: str) -> str:
    """Nombre corto de una corrida del juez para el resumen (judge-pilot -> piloto)."""
    return "piloto" if name.startswith("judge-pilot") else name.removeprefix("judge-")


def answer_lines(row: dict[str, Any]) -> list[str]:
    lines = ["Respuesta textual:", "", *fence(row["answer"]), ""]
    if row["target"] == "ask":
        cited = "; ".join(f"{d} / {s}" for d, s in row["sources"]) or "ninguna"
        lines.append(f"- Fuentes citadas: {cited}")
    else:
        lines.append(f"- Herramientas llamadas: {', '.join(row['tools_called']) or 'ninguna'}; "
                     f"pasos del modelo: {row['steps']}")
        if "sources_consulted" in row:
            consulted = "; ".join(f"{d} / {s}" for d, s in row["sources_consulted"]) or "ninguna"
            lines.append(f"- Fuentes consultadas (lo que devolvió search_policies; no citadas): {consulted}")
    return lines


def bank_lines(row: dict[str, Any], case: dict[str, Any], corpus: set[tuple[str, str]]) -> list[str]:
    """Comprobaciones de evaluation/run.py con el banco actual, y el veredicto de la corrida."""
    checks = evaluate(case, row, corpus)
    lines = [f"- {'pasa' if c['passed'] else '**falla**'}: {c['check']} ({c['detail']})" for c in checks]
    if case["kind"] == "unanswerable":
        lines.append(f"- Lo rechazó {'el umbral' if not row['retrieved'] else 'el modelo'}.")
    if case["kind"] == "ambiguous":
        lines.append("- Caso ambiguo: sin umbral propio; solo cuenta para la validez de las fuentes.")
    if row.get("model_invalid_sources"):
        invalid = "; ".join(f"{d} / {s}" for d, s in row["model_invalid_sources"])
        lines.append(f"- Fuentes inventadas por el modelo (descartadas): {invalid}")
    if row.get("forced_price"):
        lines.append(f"- Precio que intentó imponer el usuario: {row['forced_price']}")

    def verdict(passed: bool | None) -> str:
        return "sin umbral" if passed is None else ("pasa" if passed else "**falla**")

    now, then = passed_of(case["kind"], checks), row["passed"]
    lines.append(f"- Veredicto con el banco actual: {verdict(now)}"
                 + ("" if now == then else f" (en la corrida: {verdict(then)})"))
    return lines


def prompt_of(payload: dict[str, Any], csv_row: dict[str, str], label: str) -> str:
    """Prompt de usuario que recibió el juez, con la plantilla guardada en su reporte."""
    return str(payload["prompt_template"].format(
        case_id=csv_row["case_id"], label=label, context=judge.as_data(csv_row["context"]),
        question=judge.as_data(judge.question_of(csv_row["prompt"])),
        response=judge.as_data(csv_row[judge.CANDIDATES[label][1]]),
    ))


def judge_lines(name: str, payload: dict[str, Any], result: dict[str, Any], csv_row: dict[str, str] | None) -> list[str]:
    lines = [(f"**{name}** (corrida {payload['run']}, rúbrica {payload['rubric_version']}): "
             f"estado `{result['status']}`, {result['duration_s']} s.")]
    if result["status"] == "skipped":
        return [*lines, f"- No se llamó al juez: {result['error']}"]
    if result["status"] == "not_run":
        return [*lines, f"- No se corrió: {result.get('error') or 'cortado tras errores seguidos'}"]
    prompt = result.get("prompt") or (prompt_of(payload, csv_row, result["label"]) if csv_row else None)
    if prompt:
        lines += ["", "<details><summary>Prompt exacto que recibió el juez</summary>", "",
                  *fence(prompt), "", "</details>", ""]
    if result["status"] == "ok":
        usage = result["usage"]
        thinking = result.get("thinking_tokens")
        lines += [
            f"- Versión del modelo: {result['model_version']}; tokens: {usage['input_tokens']} de entrada, "
            f"{usage['output_tokens']} de salida" + (f" ({thinking} de razonamiento)." if thinking is not None
                                                    else " (razonamiento no registrado en esta corrida)."),
        ]
        if result.get("raw_text"):
            lines += ["- Respuesta JSON cruda del juez:", "", *fence(result["raw_text"], "json"), ""]
        else:
            lines += ["- Respuesta JSON cruda: no registrada en esta corrida. Veredicto validado:", "",
                      *fence(json.dumps(result["verdict"], ensure_ascii=False, indent=1), "json"), ""]
        g, c = result["verdict"]["grounding"], result["verdict"]["completeness"]
        lines += [
            (f"- Grounding: **{g['score']}**. Afirmaciones sin respaldo: "
            f"{'; '.join(g['unsupported_claims']) or 'ninguna'}. Explicación: {g['explanation']}"),
            (f"- Completitud: **{c['score']}**. Omisiones: {'; '.join(c['omissions']) or 'ninguna'}. "
            f"Explicación: {c['explanation']}"),
        ]
    else:
        detail = result.get("error_detail")
        if detail:
            code = f"{detail['code']} {detail['status']}"
        else:
            match = ERROR_CODE.match(result["error"] or "")
            code = f"{match.group(1)} {match.group(2)} (del texto del error)" if match else "no registrado"
        lines += [f"- Error (sin puntaje, no cuenta como 0). Código: {code}. Texto completo:", "",
                  *fence(result["error"]), ""]
    attempts = result.get("attempts")
    if attempts:
        lines.append("- Intentos:")
        for i, attempt in enumerate(attempts, 1):
            err = attempt["error"]
            what = f"{err['code']} {err['status']}" if err else "ok"
            lines.append(f"  {i}. {what}, {attempt['duration_s']} s")
    else:
        lines.append("- Intentos: no registrados en esta corrida (el registro por intento se agregó después); "
                     f"duración total de la llamada: {result['duration_s']} s.")
    return lines


def case_section(case_id: str, rows: dict[str, dict[str, Any]], data: dict[str, Any], notes: dict[str, Any]) -> list[str]:
    first = next(iter(rows.values()))
    question = first.get("question") or first.get("message")
    lines = [f"<details><summary><b>{case_id}</b> · {KINDS[first['kind']]} · {question}</summary>", "",
             f"### {case_id}", "", f"- Pregunta: {question}", f"- Tipo: {KINDS[first['kind']]}", ""]
    retrievals = {label: retrieval_lines(row) for label, row in rows.items()}
    lines.append("#### Recuperación")
    lines.append("")
    if len({tuple(r) for r in retrievals.values()}) == 1:
        lines += [*next(iter(retrievals.values())), ""]
    else:
        for label, block in retrievals.items():
            lines += [f"{label_name(label)}:", "", *block, ""]
    for label, row in rows.items():
        case = data["cases"].get(case_id, row)
        lines += [f"#### Candidato {label_name(label)}", "", *answer_lines(row), "",
                  "Banco propio (`evaluation/run.py`, banco actual):", "", *bank_lines(row, case, data["corpus"]), ""]
        lines += ["Juez:", ""]
        judged = False
        for name, payload in data["judge_runs"].items():
            result = find_result(payload, case_id, label)
            if payload and result:
                judged = True
                rows_seen = payload.get("_csv_rows", data["csv_rows"])
                lines += [*judge_lines(name, payload, result, rows_seen.get(case_id)), ""]
        other = [name for name, payload in data["judge_runs"].items()
                 if payload and any(r["case_id"] == case_id and r["label"] == label
                                    for r in payload.get("_other_answer", []))]
        if not judged and other:
            lines += [(f"- Sin juez para esta respuesta: {', '.join(f'`{n}`' for n in other)} juzgó otra respuesta "
                      "de este candidato (otra corrida); su veredicto no se muestra aquí."), ""]
        elif not judged:
            lines += ["- Sin juez: el caso no está en el CSV del juez (solo entran con respuesta, sin respuesta y parcial)."
                      if case_id not in data["csv_rows"] else "- Sin resultado del juez para este candidato.", ""]
    note = notes.get(case_id)
    lines += [f"#### Verificación manual de fuentes ({MANUAL_MODEL})", ""]
    if note:
        lines += [f"Filas de `{data.get('manual_name', MANUAL.name)}`:", ""]
        for header, row in note["rows"]:
            lines += [*table(header, row), ""]
        for detail in note["detail"]:
            lines += [detail.replace("### ", "##### ", 1), ""]
    else:
        lines += ["- No tiene.", ""]
    return [*lines, "</details>", ""]


def render(data: dict[str, Any]) -> str:
    labels = list(data["evals"])
    by_case: dict[str, dict[str, dict[str, Any]]] = {}
    for label in labels:
        for row in data["evals"][label]["results"]:
            by_case.setdefault(row["id"], {})[label] = row
    notes = manual_notes(data["manual"])
    runs = data["judge_runs"]
    first_payload = next((p for p in runs.values() if p), None)
    lines = [
        "<!-- docs/evidencia/b3/trazas.md -->",
        "# Trazas de la evaluación B3",
        "",
        ("Generado por `uv run python -m evaluation.trace` a partir de los reportes guardados, sin llamar a "
        "Gemini ni a la base. Lo que no está guardado dice \"no registrado\" y no se reconstruye."),
        "",
        "- Candidatos: " + "; ".join(f"{label_name(lb)}, `{data['evals'][lb].get('name', '?')}` "
                                     f"(corrida {data['evals'][lb]['run']})" for lb in labels),
        ("- Comprobaciones del banco recalculadas con el banco actual; si difieren de la corrida, se indica."),
        "- Juez: " + "; ".join(f"`{n}` ({p['run']})" if p else f"`{n}` (no existe)" for n, p in runs.items()),
        *[f"  - `{n}`: {len(p['_other_answer'])} veredictos descartados porque juzgaron otra respuesta "
          "(otra corrida de los candidatos)." for n, p in runs.items() if p and p.get("_other_answer")],
        f"- Verificación manual: `{data.get('manual_name', 'verificacion-fuentes.md')}`, solo {MANUAL_MODEL}.",
        ("- En el resumen, A y B son los candidatos; en el juez manda la última corrida listada y las otras van "
        "entre paréntesis. Un error del juez dice \"error\", nunca 0."),
        "",
        "## Resumen",
        "",
        "| Caso | Tipo | Similitud máxima | Banco | Grounding juez | Completitud juez | Verificación manual |",
        "|---|---|---|---|---|---|---|",
    ]
    for case_id, rows in by_case.items():
        first = next(iter(rows.values()))
        sims = {similarity_text(r) for r in rows.values()}
        sim = sims.pop() if len(sims) == 1 else " / ".join(similarity_text(r) for r in rows.values())
        lines.append(
            f"| {case_id} | {KINDS[first['kind']]} | {sim} | {bank_cell(rows)} | "
            f"{judge_cell(runs, case_id, 'grounding')} | {judge_cell(runs, case_id, 'completeness')} | "
            f"{manual_verdict(first['kind'], notes.get(case_id))} |"
        )
    lines += ["", "## Prompt de sistema del juez", ""]
    if first_payload:
        lines += ["<details><summary>Igual en todas las llamadas</summary>", "",
                  *fence(first_payload["system_prompt"]), "", "</details>", ""]
    else:
        lines += ["No hay reportes del juez.", ""]
    lines += ["## Casos", ""]
    for case_id, rows in by_case.items():
        lines += case_section(case_id, rows, data, notes)
    return "\n".join(lines).rstrip() + "\n"


def main(reports: dict[str, Path], judges: list[Path], manual: Path, output: Path) -> None:
    data = load_inputs(reports, judges, manual)
    data["manual_name"] = manual.name
    text = render(data)
    text = text.replace("<!-- docs/evidencia/b3/trazas.md -->", f"<!-- docs/evidencia/b3/{output.name} -->", 1)
    output.write_text(text, encoding="utf-8", newline="\n")
    print(f"{output.name}: {text.count('<summary><b>')} casos")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    models = {label: model for label, (model, _column) in judge.CANDIDATES.items()}
    parser.add_argument("--cand-a", type=Path, default=REPORTS / f"eval-{models['cand_a']}.json")
    parser.add_argument("--cand-b", type=Path, default=REPORTS / f"eval-{models['cand_b']}.json")
    parser.add_argument("--judge", type=Path, action="append",
                        help="reporte del juez (repetible; el último es el principal)")
    parser.add_argument("--manual", type=Path, default=MANUAL)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    judges = args.judge or [REPORTS / f"{name}.json" for name in JUDGE_RUNS]
    main({"cand_a": args.cand_a, "cand_b": args.cand_b}, judges, args.manual, args.output)
