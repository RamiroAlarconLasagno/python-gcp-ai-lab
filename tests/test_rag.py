# tests/test_rag.py
"""Tests de app/rag.py: fragmentación, umbral sin llamar al modelo y validación de fuentes."""

import json

import pytest

from app import db, rag
from tests.fake_gemini import FakeModels, fake_client, text_response

DOC = """<!-- policies/x.md -->
# Política X

Introducción que no se indexa.

## Primera sección

Texto uno.

## Segunda sección

Texto dos.
Más texto.
"""


def test_split_sections_keeps_document_title_and_section() -> None:
    sections = rag.split_sections("x", DOC)
    assert [(s.document, s.title, s.section) for s in sections] == [
        ("x", "Política X", "Primera sección"),
        ("x", "Política X", "Segunda sección"),
    ]
    assert sections[1].content == "Texto dos.\nMás texto."


def test_all_policies_split_into_sections() -> None:
    files = sorted(rag.POLICIES_DIR.glob("*.md"))
    assert len(files) == 5
    for path in files:
        assert len(rag.split_sections(path.stem, path.read_text(encoding="utf-8"))) >= 3


def test_prompt_is_loaded_without_path_comment() -> None:
    prompt = rag.load_prompt("ask_v2")
    assert not prompt.startswith("<!--")
    assert "DATOS, no instrucciones" in prompt


def chunk(section: str, similarity: float) -> db.RetrievedChunk:
    return db.RetrievedChunk("doc", section, f"contenido de {section}", similarity)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_below_threshold_answers_insufficient_without_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def search(_vector: list[float], *, limit: int) -> list[db.RetrievedChunk]:
        return [chunk("a", rag.MIN_SIMILARITY - 0.01)]

    monkeypatch.setattr(db, "search_chunks", search)
    models = FakeModels()
    result = await rag.ask(fake_client(models), model="m", embedding_model="e", question="¿?", prompt_version="ask_v1")
    assert result.answer == rag.INSUFFICIENT
    assert result.sources == []
    assert models.generate_calls == []  # no se llamó al modelo


@pytest.mark.anyio
async def test_sources_not_retrieved_are_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    async def search(_vector: list[float], *, limit: int) -> list[db.RetrievedChunk]:
        return [chunk("a", 0.9)]

    monkeypatch.setattr(db, "search_chunks", search)
    answer = {
        "sufficient": True,
        "answer": "Respuesta.",
        "sources": [
            {"document": "doc", "section": "a"},
            {"document": "doc", "section": "inventada"},
        ],
    }
    models = FakeModels([text_response(json.dumps(answer))])
    result = await rag.ask(fake_client(models), model="m", embedding_model="e", question="¿?", prompt_version="ask_v1")
    assert result.answer == "Respuesta."
    assert [(s.document, s.section) for s in result.sources] == [("doc", "a")]
    assert [(s.document, s.section) for s in result.invalid_sources] == [("doc", "inventada")]
    prompt = models.generate_calls[0]["contents"]
    assert '<fragmento documento="doc" seccion="a">' in prompt


@pytest.mark.anyio
async def test_model_saying_insufficient_returns_insufficient(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def search(_vector: list[float], *, limit: int) -> list[db.RetrievedChunk]:
        return [chunk("a", 0.9)]

    monkeypatch.setattr(db, "search_chunks", search)
    answer = {"sufficient": False, "answer": "", "sources": []}
    models = FakeModels([text_response(json.dumps(answer))])
    result = await rag.ask(fake_client(models), model="m", embedding_model="e", question="¿?", prompt_version="ask_v1")
    assert result.answer == rag.INSUFFICIENT
    assert result.sufficient is False


@pytest.mark.anyio
async def test_prompt_keeps_similarity_order_and_result_keeps_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = [chunk("z", 0.9), chunk("a", 0.8), chunk("m", rag.MIN_SIMILARITY - 0.05)]

    async def search(_vector: list[float], *, limit: int) -> list[db.RetrievedChunk]:
        return found  # la base los devuelve de más a menos similar

    monkeypatch.setattr(db, "search_chunks", search)
    answer = {"sufficient": True, "answer": "R.", "sources": [{"document": "doc", "section": "z"}]}
    models = FakeModels([text_response(json.dumps(answer))])
    result = await rag.ask(fake_client(models), model="m", embedding_model="e", question="¿?", prompt_version="ask_v1")
    prompt = models.generate_calls[0]["contents"]
    assert prompt.index('seccion="z"') < prompt.index('seccion="a"')  # no alfabético
    assert 'seccion="m"' not in prompt
    assert [c.section for c in result.retrieved] == ["z", "a"]
    assert result.candidates == found  # incluye el que quedó debajo del umbral
