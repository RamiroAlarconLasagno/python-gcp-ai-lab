# app/rag.py
"""RAG sobre las políticas: fragmentar documentos, recuperar fragmentos y responder."""

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from google import genai
from pydantic import BaseModel

from app import db, llm

POLICIES_DIR: Final = Path(__file__).resolve().parent.parent / "policies"
PROMPTS_DIR: Final = Path(__file__).with_name("prompts")
ASK_PROMPT: Final = "ask"
INSUFFICIENT: Final = "No hay información suficiente."
TOP_K: Final = 4
# Similitud coseno mínima para usar un fragmento. Calibrada con preguntas que no
# están en el banco de evaluación (etapa 3.3): del dominio 0,67-0,81; ajenas 0,55-0,59;
# cercanas al dominio pero sin respuesta hasta 0,70 (esas las descarta el modelo).
MIN_SIMILARITY: Final = 0.62

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass(frozen=True)
class Section:
    """Una sección (encabezado ##) de un documento de políticas."""

    document: str
    title: str
    section: str
    content: str


def split_sections(document: str, text: str) -> list[Section]:
    """Divide un Markdown en secciones por encabezado "## ".

    El título del documento ("# ") se conserva en cada sección; el texto previo a
    la primera sección (la introducción) no se indexa.
    """
    text = _COMMENT.sub("", text)
    title = document
    sections: list[Section] = []
    current: str | None = None
    lines: list[str] = []

    def flush() -> None:
        body = "\n".join(lines).strip()
        if current is not None and body:
            sections.append(Section(document, title, current, body))

    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            flush()
            current, lines = line[3:].strip(), []
        else:
            lines.append(line)
    flush()
    return sections


class Citation(BaseModel):
    """Fuente citada: documento y sección."""

    document: str
    section: str


class ModelAnswer(BaseModel):
    """Salida estructurada que se le pide al modelo."""

    sufficient: bool
    answer: str
    sources: list[Citation]


@dataclass
class AskResult:
    """Respuesta de /ask y datos para la evaluación."""

    answer: str
    sources: list[Citation]
    sufficient: bool
    retrieved: list[db.RetrievedChunk]
    invalid_sources: list[Citation] = field(default_factory=list)
    usage: list[llm.Usage] = field(default_factory=list)
    # Los TOP_K más similares antes del umbral (incluye los descartados), para las trazas.
    candidates: list[db.RetrievedChunk] = field(default_factory=list)


def load_prompt(name: str) -> str:
    """Lee un prompt de app/prompts/ (sin el comentario de la primera línea)."""
    text = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    return _COMMENT.sub("", text).strip()


def prompt_sha256(name: str) -> str:
    """sha256 del archivo del prompt, igual al de `sha256sum app/prompts/<name>.md`.

    Identifica la versión usada (el historial lo lleva Git), en la API y en los reportes.
    """
    return hashlib.sha256((PROMPTS_DIR / f"{name}.md").read_bytes()).hexdigest()


async def search(
    client: genai.Client, *, embedding_model: str, question: str
) -> tuple[list[db.RetrievedChunk], llm.Usage]:
    """Embebe la pregunta y devuelve los TOP_K fragmentos más similares, sin umbral."""
    vectors, usage = await llm.embed(
        client, model=embedding_model, texts=[llm.query_text(question)]
    )
    return await db.search_chunks(vectors[0], limit=TOP_K), usage


def above_threshold(chunks: list[db.RetrievedChunk]) -> list[db.RetrievedChunk]:
    """Los fragmentos que superan MIN_SIMILARITY, en el mismo orden (de más a menos similar)."""
    return [c for c in chunks if c.similarity >= MIN_SIMILARITY]


async def retrieve(
    client: genai.Client, *, embedding_model: str, question: str
) -> tuple[list[db.RetrievedChunk], llm.Usage]:
    """Embebe la pregunta y devuelve los fragmentos que superan MIN_SIMILARITY."""
    candidates, usage = await search(client, embedding_model=embedding_model, question=question)
    return above_threshold(candidates), usage


def format_chunks(chunks: list[db.RetrievedChunk]) -> str:
    """Arma el bloque de fragmentos para el prompt, delimitados como datos."""
    return "\n\n".join(
        f'<fragmento documento="{c.document}" seccion="{c.section}">\n{c.content}\n</fragmento>'
        for c in chunks
    )


async def ask(
    client: genai.Client, *, model: str, embedding_model: str, question: str
) -> AskResult:
    """Responde una pregunta con las políticas recuperadas.

    Si ningún fragmento supera el umbral, responde INSUFFICIENT sin llamar al
    modelo. Las fuentes que cita el modelo se validan contra las recuperadas.
    """
    candidates, embed_usage = await search(
        client, embedding_model=embedding_model, question=question
    )
    chunks = above_threshold(candidates)
    if not chunks:
        return AskResult(INSUFFICIENT, [], False, [], usage=[embed_usage], candidates=candidates)

    prompt = f"{format_chunks(chunks)}\n\nPregunta del usuario: {question}"
    output, usage = await llm.generate_structured(
        client,
        model=model,
        system=load_prompt(ASK_PROMPT),
        prompt=prompt,
        schema=ModelAnswer,
    )
    retrieved = {(c.document, c.section) for c in chunks}
    valid = [s for s in output.sources if (s.document, s.section) in retrieved]
    invalid = [s for s in output.sources if (s.document, s.section) not in retrieved]
    unique = list({(s.document, s.section): s for s in valid}.values())
    if not output.sufficient or not output.answer.strip() or not unique:
        return AskResult(INSUFFICIENT, [], False, chunks, invalid, [embed_usage, usage], candidates)
    return AskResult(output.answer.strip(), unique, True, chunks, invalid, [embed_usage, usage], candidates)
