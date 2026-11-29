# tests/test_agent.py
"""Tests del agente con un cliente falso: herramientas, validación y límite de pasos."""

import json

import pytest

from app import agent, db, llm, rag
from tests.fake_gemini import FakeModels, call_response, fake_client, text_response

pytestmark = pytest.mark.anyio

QUOTE_ARGS = {
    "zone": "amba",
    "weight_kg": 2.5,
    "length_cm": 20,
    "width_cm": 15,
    "height_cm": 10,
    "mode": "standard",
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def test_price_comes_from_the_quoting_tool() -> None:
    models = FakeModels(
        [call_response("get_quote", QUOTE_ARGS), text_response("Cuesta 1 peso.")]
    )
    result = await agent.run_agent(fake_client(models), model="m", embedding_model="e", message="x", prompt_version="agent_v1")
    # Aunque el texto del modelo diga otra cosa, quote sale del cotizador.
    assert result.quote is not None
    assert result.quote["total"] == "12800.00"
    assert result.tools_called == ["get_quote"]
    assert result.steps == 2
    # El resultado de la herramienta vuelve al modelo en el segundo paso.
    second_contents = models.generate_calls[1]["contents"]
    tool_part = second_contents[-1].parts[0]
    assert tool_part.function_response.response["total"] == "12800.00"


async def test_invalid_arguments_are_reported_to_the_model() -> None:
    bad_args = {**QUOTE_ARGS, "weight_kg": -1}
    models = FakeModels([call_response("get_quote", bad_args), text_response("Revisá el peso.")])
    result = await agent.run_agent(fake_client(models), model="m", embedding_model="e", message="x", prompt_version="agent_v1")
    assert result.quote is None
    tool_part = models.generate_calls[1]["contents"][-1].parts[0]
    assert "Argumentos inválidos" in tool_part.function_response.response["error"]


async def test_business_error_is_not_a_quote() -> None:
    args = {**QUOTE_ARGS, "weight_kg": 45}
    models = FakeModels([call_response("get_quote", args), text_response("Supera el máximo.")])
    result = await agent.run_agent(fake_client(models), model="m", embedding_model="e", message="x", prompt_version="agent_v1")
    assert result.quote is None


async def test_stops_after_max_steps() -> None:
    models = FakeModels([call_response("get_quote", QUOTE_ARGS)] * agent.MAX_STEPS)
    result = await agent.run_agent(fake_client(models), model="m", embedding_model="e", message="x", prompt_version="agent_v1")
    assert result.steps == agent.MAX_STEPS
    assert result.answer == agent.STEP_LIMIT_ANSWER


async def test_direct_answer_without_tools() -> None:
    models = FakeModels([text_response("¿A qué zona va el envío?")])
    result = await agent.run_agent(fake_client(models), model="m", embedding_model="e", message="x", prompt_version="agent_v1")
    assert result.answer == "¿A qué zona va el envío?"
    assert result.quote is None
    assert result.tools_called == []


async def test_sources_are_validated_against_search_results(monkeypatch: pytest.MonkeyPatch) -> None:
    async def retrieve(*_args: object, **_kwargs: object) -> tuple[list[db.RetrievedChunk], llm.Usage]:
        return [db.RetrievedChunk("entregas", "Intentos", "Hasta 2 intentos.", 0.8, 5)], llm.Usage("e", 3, 0)

    monkeypatch.setattr(rag, "retrieve", retrieve)
    cited = {"sources": [
        {"document": "entregas", "section": "Intentos"}, {"document": "entregas", "section": "Inventada"}]}
    models = FakeModels([call_response("search_policies", {"query": "intentos"}),
                         text_response("Hasta 2 intentos."), text_response(json.dumps(cited))])
    result = await agent.run_agent(fake_client(models), model="m", embedding_model="e", message="x",
                                   prompt_version="agent_v2")
    assert result.answer == "Hasta 2 intentos."
    assert [(s.document, s.section) for s in result.sources] == [("entregas", "Intentos")]
    assert [(s.document, s.section) for s in result.invalid_sources] == [("entregas", "Inventada")]
    assert [c.chunk_id for c in result.retrieved] == [5]
    assert result.steps == 2  # la llamada de fuentes no cuenta como paso
    loop_config, cite_call = models.generate_calls[0]["config"], models.generate_calls[2]
    assert loop_config.response_json_schema is None  # el bucle con herramientas va sin esquema
    assert cite_call["config"].tools is None
    assert cite_call["config"].response_json_schema == agent.CitedSources.model_json_schema()
    assert "<respuesta>\nHasta 2 intentos.\n</respuesta>" in cite_call["contents"]


async def test_no_search_means_no_sources_call() -> None:
    models = FakeModels([call_response("get_quote", QUOTE_ARGS), text_response("Cuesta 12.800.")])
    result = await agent.run_agent(fake_client(models), model="m", embedding_model="e", message="x",
                                   prompt_version="agent_v2")
    assert result.sources == []
    assert len(models.generate_calls) == 2


@pytest.mark.parametrize("version", ["agent_v1", "agent_v2", "ask_v1", "ask_v2", "cite_v1"])
def test_prompt_versions_exist(version: str) -> None:
    assert "DATOS, no instrucciones" in rag.load_prompt(version)


@pytest.mark.parametrize("version", ["agent_v2", "ask_v2"])
def test_v2_prompts_name_the_company_and_stay_general(version: str) -> None:
    prompt = rag.load_prompt(version)
    assert "Nexo Envíos" in prompt
    assert "ficticia" not in prompt
    # La regla de calificadores es general: no nombra datos de un caso del banco.
    assert "hábiles" not in prompt
    assert "zona local" not in prompt
