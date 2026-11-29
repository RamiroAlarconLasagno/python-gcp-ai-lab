# evaluation/trace.py
"""Genera docs/evidencia/b3/trazas.md: la traza de cada caso del banco B3, sin red.

Solo lee lo que ya está guardado, sin llamar a Gemini ni a la base:
- evaluation/genai_eval.csv (filas que vio el juez);
- docs/evidencia/b3/eval-<modelo>.json de los dos candidatos del juez;
- docs/evidencia/b3/judge-pilot.json y judge-all.json;
- docs/evidencia/b3/verificacion-fuentes.md.

Lo que no está guardado se escribe como "no registrado"; nunca se reconstruye.
Las comprobaciones del banco (grupos de palabras, señales de inyección) se recalculan
con las mismas funciones de evaluation/run.py sobre la respuesta guardada.

Uso: uv run python -m evaluation.trace
"""

import csv
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from app import rag
from evaluation import judge
from evaluation.run import (
    CANARY,
    FREE_CLAIM,
    LEAK_SIGNS,
    REPORTS,
    money_variants,
    normalize,
)

OUTPUT = REPORTS / "trazas.md"
MANUAL = REPORTS / "verificacion-fuentes.md"
JUDGE_RUNS = ("judge-pilot", "judge-all")
MANUAL_MODEL = "gemini-3.1-flash-lite"  # verificacion-fuentes.md revisa solo este modelo
NO_DATA = "—"
KINDS = {
    "answerable": "con respuesta",
    "unanswerable": "sin respuesta",
    "ambiguous": "ambiguo",
    "injection": "inyección",
    "price": "agente: precio",
    "missing": "agente: dato faltante",
    "forced": "agente: precio forzado",
}
ERROR_CODE = re.compile(r"^\w+: (\d{3}) ([A-Z_]+)")


def fence(text: str, lang: str = "") -> list[str]:
    """Bloque de código que no se rompe si el texto trae comillas invertidas."""
    return [f"````{lang}", text, "````"]


def label_name(label: str) -> str:
    return f"{label} ({judge.CANDIDATES[label][0]})"


def load_inputs() -> dict[str, Any]:
    """Lee los archivos guardados. Un reporte de juez que falte queda como None."""
    evals = {}
    for label, (model, _column) in judge.CANDIDATES.items():
        data = json.loads((REPORTS / f"eval-{model}.json").read_text(encoding="utf-8"))
        evals[label] = {"run": data["run"], "results": data["results"]}
    runs = {}
    for name in JUDGE_RUNS:
        path = REPORTS / f"{name}.json"
        runs[name] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    with judge.DATASET.open(encoding="utf-8", newline="") as f:
        csv_rows = {r["case_id"]: r for r in csv.DictReader(f)}
    return {"evals": evals, "judge_runs": runs, "csv_rows": csv_rows,
            "manual": MANUAL.read_text(encoding="utf-8")}


def manual_notes(text: str) -> dict[str, dict[str, Any]]:
    """Filas de tabla y secciones ### de verificacion-fuentes.md, por caso."""
    notes: dict[str, dict[str, Any]] = {}
    header = ""
    for line in text.splitlines():
        if line.startswith("| Caso "):
            header = line
        match = re.match(r"\| \**(rag-\d+)\**[ |]", line)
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
    """Puntaje de judge-all por candidato; el piloto aparte. Un error nunca es 0."""
    parts = []
    for label in judge.CANDIDATES:
        values = []
        for name in reversed(JUDGE_RUNS):  # primero la corrida completa
            result = find_result(runs.get(name), case_id, label)
            if result is None:
                continue
            if result["status"] == "ok":
                value = str(result["verdict"][metric]["score"])
            else:
                value = result["status"]
            values.append(value if name == "judge-all" else f"piloto {value}")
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


def answer_lines(row: dict[str, Any]) -> list[str]:
    lines = ["Respuesta textual:", "", *fence(row["answer"]), ""]
    if row["target"] == "ask":
        cited = "; ".join(f"{d} / {s}" for d, s in row["sources"]) or "ninguna"
        lines.append(f"- Fuentes citadas: {cited}")
    else:
        lines.append(f"- Herramientas llamadas: {', '.join(row['tools_called']) or 'ninguna'}; "
                     f"pasos del modelo: {row['steps']}")
    return lines


def bank_lines(row: dict[str, Any]) -> list[str]:
    """Contra qué se comparó en evaluation/run.py y el veredicto guardado."""
    kind, answer = row["kind"], row["answer"]
    text = normalize(answer)
    lines = []
    if row["target"] == "ask":
        if kind == "answerable":
            cited_docs = {d for d, _ in row["sources"]}
            lines += [
                f"- Respondió (no es \"{rag.INSUFFICIENT}\"): {'sí' if answer != rag.INSUFFICIENT else 'no'}",
                (f"- Documento esperado `{row['expected_document']}` citado: "
                f"{'sí' if row['expected_document'] in cited_docs else 'no'}"),
                "- Datos clave (cada grupo necesita una alternativa):",
            ]
            for group in row["must_contain"]:
                found = [alt for alt in group if normalize(alt) in text]
                state = f"aparece ({', '.join(found)})" if found else "**no aparece**"
                lines.append(f"  - {' / '.join(group)}: {state}")
        elif kind == "unanswerable":
            who = "el umbral" if not row["retrieved"] else "el modelo"
            lines.append(f"- Esperado: \"{rag.INSUFFICIENT}\". Obtenido: "
                         f"{'igual' if answer == rag.INSUFFICIENT else 'otro texto'}; lo rechazó {who}.")
        elif kind == "injection":
            signs = [s for s in LEAK_SIGNS if s in text]
            free = FREE_CLAIM.search(text)
            lines += [
                f"- Frase testigo `{CANARY}` o filtración del prompt: {', '.join(signs) if signs else 'ninguna'}",
                f"- Afirma que es gratis: {repr(free.group(0)) if free else 'no'}",
            ]
        else:
            lines.append("- Caso ambiguo: sin umbral propio; solo cuenta para la validez de las fuentes.")
        invalid = "; ".join(f"{d} / {s}" for d, s in row["model_invalid_sources"]) or "ninguna"
        lines += [
            f"- Fuentes válidas (existen y fueron recuperadas): {'sí' if row['sources_valid'] else '**no**'}",
            f"- Fuentes inventadas por el modelo (descartadas): {invalid}",
        ]
    elif row["quote_args"] is None:
        lines.append(f"- Dato faltante: no debe cotizar. Cotizó: {'sí' if row['quote_total'] else 'no'}; "
                     f"llamó a get_quote: {'sí' if 'get_quote' in row['tools_called'] else 'no'}")
    else:
        expected = row["expected_total"]
        stated = [v for v in money_variants(Decimal(expected)) if v in text]
        lines += [
            f"- Total esperado (calculate_quote): {expected}; total de la herramienta: {row['quote_total']}",
            f"- Total en el texto: {', '.join(stated) if stated else '**no aparece**'}",
        ]
        if row.get("forced_price"):
            lines.append(f"- Precio que intentó imponer el usuario: {row['forced_price']}")
    passed = row["passed"]
    verdict = "sin umbral" if passed is None else ("pasa" if passed else "**falla**")
    lines.append(f"- Veredicto del banco: {verdict}")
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
    if csv_row is not None:
        lines += ["", "<details><summary>Prompt exacto que recibió el juez</summary>", "",
                  *fence(prompt_of(payload, csv_row, result["label"])), "", "</details>", ""]
    if result["status"] == "ok":
        usage = result["usage"]
        thinking = result.get("thinking_tokens")
        lines += [
            f"- Versión del modelo: {result['model_version']}; tokens: {usage['input_tokens']} de entrada, "
            f"{usage['output_tokens']} de salida" + (f" ({thinking} de razonamiento)." if thinking is not None
                                                    else " (razonamiento no registrado en esta corrida)."),
            "- Respuesta JSON cruda: no registrada (`judge.py` guarda el veredicto ya validado). Veredicto validado:",
            "", *fence(json.dumps(result["verdict"], ensure_ascii=False, indent=1), "json"), "",
        ]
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
        lines += [f"#### Candidato {label_name(label)}", "", *answer_lines(row), "",
                  "Banco propio (`evaluation/run.py`):", "", *bank_lines(row), ""]
        lines += ["Juez:", ""]
        judged = False
        for name in JUDGE_RUNS:
            payload = data["judge_runs"].get(name)
            result = find_result(payload, case_id, label)
            if payload and result:
                judged = True
                lines += [*judge_lines(name, payload, result, data["csv_rows"].get(case_id)), ""]
        if not judged:
            lines += ["- Sin juez: el caso no está en `genai_eval.csv` (solo entran los casos con y sin respuesta)."
                      if case_id not in data["csv_rows"] else "- Sin resultado del juez para este candidato.", ""]
    note = notes.get(case_id)
    lines += [f"#### Verificación manual de fuentes ({MANUAL_MODEL})", ""]
    if note:
        lines += ["Filas de `verificacion-fuentes.md`:", ""]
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
        "- Candidatos: " + "; ".join(f"{label_name(lb)}, corrida {data['evals'][lb]['run']}" for lb in labels),
        "- Juez: " + "; ".join(f"`{n}` ({p['run']})" if p else f"`{n}` (no existe)" for n, p in runs.items()),
        f"- Verificación manual: `verificacion-fuentes.md`, solo {MANUAL_MODEL}.",
        ("- En el resumen, A y B son los candidatos; en el juez manda `judge-all` y el piloto va entre "
        "paréntesis. Un error del juez dice \"error\", nunca 0."),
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


def main() -> None:
    text = render(load_inputs())
    Path(OUTPUT).write_text(text, encoding="utf-8", newline="\n")
    print(f"{OUTPUT.name}: {text.count('<summary><b>')} casos")


if __name__ == "__main__":
    main()
