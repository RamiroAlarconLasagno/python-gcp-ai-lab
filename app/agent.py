# app/agent.py
"""Agente con function calling de Gemini y dos herramientas: search_policies y get_quote.

El modelo decide qué herramienta pedir; el código valida los argumentos con
Pydantic y ejecuta la herramienta. El precio que devuelve la API sale siempre de
get_quote (calculate_quote), nunca del texto del modelo.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final, Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

from app import db, llm, rag
from app.quoting import calculate_quote

MAX_STEPS: Final = 4
STEP_LIMIT_ANSWER: Final = (
    "No pude completar la consulta en los pasos permitidos. Probá reformularla con todos los datos."
)


class SearchPoliciesArgs(BaseModel):
    """Argumentos de search_policies."""

    query: str = Field(min_length=2, max_length=300, description="Qué buscar en las políticas.")


class GetQuoteArgs(BaseModel):
    """Argumentos de get_quote (los números llegan como JSON y se pasan a Decimal)."""

    zone: Literal["local", "amba", "national", "international"]
    weight_kg: float = Field(gt=0, description="Peso real en kg.")
    length_cm: float = Field(gt=0, description="Largo en cm.")
    width_cm: float = Field(gt=0, description="Ancho en cm.")
    height_cm: float = Field(gt=0, description="Alto en cm.")
    mode: Literal["standard", "urgent"]


TOOLS: Final = [
    llm.function_declaration(
        "search_policies",
        "Busca fragmentos de las políticas de envío (zonas, embalaje, entregas, devoluciones, tarifas).",
        SearchPoliciesArgs,
    ),
    llm.function_declaration(
        "get_quote",
        "Calcula el precio exacto de un envío en ARS. Requiere todos los datos.",
        GetQuoteArgs,
    ),
]


CITE_PROMPT_VERSION: Final = "cite_v1"


class CitedSources(BaseModel):
    """Fuentes que respaldan la respuesta final (salida estructurada, sin herramientas)."""

    sources: list[rag.Citation] = Field(default_factory=list)


@dataclass
class AgentResult:
    """Respuesta de /agent y datos para la evaluación."""

    answer: str
    quote: dict[str, Any] | None
    tools_called: list[str] = field(default_factory=list)
    steps: int = 0
    usage: list[llm.Usage] = field(default_factory=list)
    # Fuentes citadas que sí devolvió search_policies; las demás quedan en invalid_sources.
    sources: list[rag.Citation] = field(default_factory=list)
    invalid_sources: list[rag.Citation] = field(default_factory=list)
    retrieved: list[db.RetrievedChunk] = field(default_factory=list)


def _decimal(value: float) -> Decimal:
    """Convierte un número JSON a Decimal sin arrastrar error binario (2.5 -> 2.5)."""
    return Decimal(str(value))


def run_get_quote(args: GetQuoteArgs) -> dict[str, Any]:
    """Ejecuta el cotizador; los errores de negocio vuelven como {"error": ...}."""
    try:
        quote = calculate_quote(
            zone=args.zone,
            weight_kg=_decimal(args.weight_kg),
            length_cm=_decimal(args.length_cm),
            width_cm=_decimal(args.width_cm),
            height_cm=_decimal(args.height_cm),
            mode=args.mode,
        )
    except ValueError as error:
        return {"error": str(error)}
    return {
        "zone": args.zone,
        "mode": args.mode,
        "currency": quote.currency,
        "billable_weight_kg": str(quote.billable_weight_kg),
        "freight": str(quote.freight),
        "urgent_surcharge": str(quote.urgent_surcharge),
        "total": str(quote.total),
        "delivery_days": quote.delivery_days,
    }


async def run_tool(
    client: genai.Client, embedding_model: str, call: types.FunctionCall, result: AgentResult
) -> dict[str, Any]:
    """Valida los argumentos de una llamada y ejecuta la herramienta pedida."""
    name = call.name or ""
    result.tools_called.append(name)
    try:
        if name == "get_quote":
            output = run_get_quote(GetQuoteArgs.model_validate(call.args or {}))
            if "error" not in output:
                result.quote = output  # el precio de la respuesta sale de acá
            return output
        if name == "search_policies":
            args = SearchPoliciesArgs.model_validate(call.args or {})
            chunks, usage = await rag.retrieve(
                client, embedding_model=embedding_model, question=args.query
            )
            result.usage.append(usage)
            result.retrieved.extend(chunks)
            return {
                "fragments": [
                    {"document": c.document, "section": c.section, "content": c.content}
                    for c in chunks
                ]
            }
    except ValidationError as error:
        return {"error": f"Argumentos inválidos: {error.errors(include_url=False)}"}
    return {"error": f"Herramienta desconocida: {name}"}


async def run_agent(
    client: genai.Client, *, model: str, embedding_model: str, message: str, prompt_version: str
) -> AgentResult:
    """Conversa con el modelo hasta una respuesta final o MAX_STEPS llamadas."""
    result = AgentResult(answer=STEP_LIMIT_ANSWER, quote=None)
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=message)])]
    system = rag.load_prompt(prompt_version)
    for _ in range(MAX_STEPS):
        response, usage = await llm.generate_with_tools(
            client, model=model, system=system, contents=contents, tools=TOOLS
        )
        result.steps += 1
        result.usage.append(usage)
        calls = response.function_calls or []
        if not calls:
            result.answer = (response.text or "").strip() or STEP_LIMIT_ANSWER
            if result.retrieved:
                await cite(client, model, result)
            return result
        # Se reenvía el contenido completo del modelo (conserva las firmas de razonamiento).
        if response.candidates and response.candidates[0].content is not None:
            contents.append(response.candidates[0].content)
        parts = [
            types.Part.from_function_response(
                name=call.name or "", response=await run_tool(client, embedding_model, call, result)
            )
            for call in calls
        ]
        contents.append(types.Content(role="user", parts=parts))
    return result


async def cite(client: genai.Client, model: str, result: AgentResult) -> None:
    """Pide las fuentes de la respuesta final y las valida contra lo que devolvió search_policies.

    Es una llamada aparte, sin herramientas: con salida estructurada en el mismo
    bucle de function calling, gemini-3.1-flash-lite no llegaba a responder
    (pedía herramientas hasta MAX_STEPS). Si el JSON no es válido, quedan sin fuentes.
    """
    chunks = list({(c.document, c.section): c for c in result.retrieved}.values())
    prompt = f"{rag.format_chunks(chunks)}\n\n<respuesta>\n{result.answer}\n</respuesta>"
    try:
        cited, usage = await llm.generate_structured(
            client, model=model, system=rag.load_prompt(CITE_PROMPT_VERSION), prompt=prompt,
            schema=CitedSources,
        )
    except ValidationError:
        return
    result.usage.append(usage)
    retrieved = {(c.document, c.section) for c in chunks}
    valid = [s for s in cited.sources if (s.document, s.section) in retrieved]
    result.invalid_sources = [s for s in cited.sources if (s.document, s.section) not in retrieved]
    result.sources = list({(s.document, s.section): s for s in valid}.values())
