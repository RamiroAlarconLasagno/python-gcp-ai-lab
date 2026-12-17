# app/main.py
"""API HTTP: health, cotizaciones (se guardan), preguntas sobre políticas (/ask) y agente."""

import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app import agent, events, llm, rag
from app.config import get_settings
from app.db import get_engine, get_quote, save_quote
from app.logs import request_id_var, setup_logging, trace_var
from app.quoting import calculate_quote

setup_logging()
logger = logging.getLogger("app.request")

# Un X-Request-ID entrante se reutiliza solo si es corto y sin caracteres raros.
REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")

PositiveDecimal = Annotated[Decimal, Field(gt=0)]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Al apagar la app cierra el pool de conexiones a la base."""
    yield
    await get_engine().dispose()


app = FastAPI(
    title="Shipping quote API",
    description="Fictional shipping quotes in ARS (portfolio lab).",
    lifespan=lifespan,
)


@app.middleware("http")
async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Asigna request_id (y la traza de Cloud Run) a los logs de la solicitud y registra su latencia."""
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if REQUEST_ID_PATTERN.fullmatch(incoming) else uuid.uuid4().hex
    trace_header = request.headers.get("x-cloud-trace-context", "")
    trace = (f"projects/{get_settings().google_cloud_project}/traces/{trace_header.split('/')[0]}"
             if trace_header else None)
    request_token, trace_token = request_id_var.set(request_id), trace_var.set(trace)
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception:
        logger.exception("unhandled error")
        raise
    finally:
        logger.log(
            logging.ERROR if status_code >= 500 else logging.INFO,
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": status_code,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            },
        )
        request_id_var.reset(request_token)
        trace_var.reset(trace_token)


class QuoteRequest(BaseModel):
    """Datos para cotizar: zona, peso real (kg), medidas (cm) y modalidad.

    Acá solo se valida la forma (campos obligatorios y números > 0). Las reglas
    del negocio (zonas, modalidades, límites de peso) las valida el cotizador.
    """

    zone: str
    weight_kg: PositiveDecimal
    length_cm: PositiveDecimal
    width_cm: PositiveDecimal
    height_cm: PositiveDecimal
    mode: str


class QuoteResponse(BaseModel):
    """Cotización guardada: id, vigencia, lo pedido y el desglose.

    Los Decimal viajan como texto para no perder precisión.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    zone: str
    mode: str
    length_cm: Decimal
    width_cm: Decimal
    height_cm: Decimal
    currency: str
    actual_weight_kg: Decimal
    volumetric_weight_kg: Decimal
    billable_weight_kg: Decimal
    freight: Decimal
    urgent_surcharge: Decimal
    total: Decimal
    delivery_days: int


def error_detail(loc: list[str], msg: str, error_type: str) -> list[dict[str, object]]:
    """Arma el detail de un error con el mismo formato que usa Pydantic."""
    return [{"loc": loc, "msg": msg, "type": error_type}]


@app.get("/health")
async def health() -> dict[str, str]:
    """Indica que el servicio responde (no consulta la base)."""
    return {"status": "ok"}


@app.post("/quotes")
async def create_quote(request: QuoteRequest) -> QuoteResponse:
    """Calcula una cotización, la guarda, publica «quote.created» y la devuelve con su id y vencimiento.

    Un error de negocio del cotizador responde 422 con el mismo formato que los
    errores de Pydantic: una lista de {loc, msg, type}.
    """
    try:
        quote = calculate_quote(
            zone=request.zone,
            weight_kg=request.weight_kg,
            length_cm=request.length_cm,
            width_cm=request.width_cm,
            height_cm=request.height_cm,
            mode=request.mode,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=error_detail(["body"], str(error), "business_rule"),
        ) from error
    record = await save_quote(
        zone=request.zone,
        mode=request.mode,
        length_cm=request.length_cm,
        width_cm=request.width_cm,
        height_cm=request.height_cm,
        quote=quote,
    )
    # Después de confirmar la persistencia; si falla, se registra y se responde igual.
    await events.publish_quote_created(record)
    return QuoteResponse.model_validate(record)


@app.get("/quotes/{quote_id}")
async def read_quote(quote_id: uuid.UUID) -> QuoteResponse:
    """Devuelve una cotización guardada; 404 si el id no existe."""
    record = await get_quote(quote_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail=error_detail(
                ["path", "quote_id"],
                f"No existe una cotización con id {quote_id}",
                "not_found",
            ),
        )
    return QuoteResponse.model_validate(record)


class AskRequest(BaseModel):
    """Pregunta sobre las políticas de envío."""

    question: str = Field(min_length=3, max_length=500)


class AskResponse(BaseModel):
    """Respuesta con sus fuentes (documento y sección) validadas contra las recuperadas."""

    answer: str
    sources: list[rag.Citation]
    model: str
    prompt_version: str = Field(
        description="Prompt usado: <nombre>@<primeros 12 caracteres del sha256 de app/prompts/<nombre>.md>."
    )


class AgentRequest(BaseModel):
    """Mensaje para el agente (cotizar o preguntar por políticas)."""

    message: str = Field(min_length=2, max_length=1000)


class AgentResponse(BaseModel):
    """Respuesta del agente; quote sale del cotizador, no del texto del modelo."""

    answer: str
    quote: dict[str, object] | None
    sources_consulted: list[rag.Citation] = Field(
        description=(
            "Documento y sección de cada fragmento que devolvió search_policies: fuentes "
            "consultadas por el agente, no citadas por el modelo."
        )
    )
    tools_called: list[str]
    steps: int
    model: str
    prompt_version: str = Field(
        description="Prompt usado: <nombre>@<primeros 12 caracteres del sha256 de app/prompts/<nombre>.md>."
    )


def llm_unavailable(error: Exception) -> HTTPException:
    """Error de Gemini (cuota, timeout, 5xx) como 503 con el formato de errores de la API."""
    reason = getattr(error, "code", None) or type(error).__name__
    logger.error("llm unavailable", extra={"reason": str(reason), "error_type": type(error).__name__})
    return HTTPException(
        status_code=503,
        detail=error_detail(["llm"], f"El modelo no respondió: {reason}", "llm_unavailable"),
    )


@app.post("/ask")
async def ask(request: AskRequest) -> AskResponse:
    """Responde una pregunta con las políticas; sin contexto suficiente no llama al modelo."""
    settings = get_settings()
    try:
        result = await rag.ask(
            llm.get_client(),
            model=settings.generation_model,
            embedding_model=settings.embedding_model,
            question=request.question,
        )
    except llm.UNAVAILABLE_ERRORS as error:
        raise llm_unavailable(error) from error
    return AskResponse(
        answer=result.answer,
        sources=result.sources,
        model=settings.generation_model,
        prompt_version=f"{rag.ASK_PROMPT}@{rag.prompt_sha256(rag.ASK_PROMPT)[:12]}",
    )


@app.post("/agent")
async def run_agent(request: AgentRequest) -> AgentResponse:
    """Agente con dos herramientas; máximo agent.MAX_STEPS llamadas al modelo."""
    settings = get_settings()
    try:
        result = await agent.run_agent(
            llm.get_client(),
            model=settings.generation_model,
            embedding_model=settings.embedding_model,
            message=request.message,
        )
    except llm.UNAVAILABLE_ERRORS as error:
        raise llm_unavailable(error) from error
    return AgentResponse(
        answer=result.answer,
        quote=result.quote,
        sources_consulted=result.sources_consulted,
        tools_called=result.tools_called,
        steps=result.steps,
        model=settings.generation_model,
        prompt_version=f"{agent.AGENT_PROMPT}@{rag.prompt_sha256(agent.AGENT_PROMPT)[:12]}",
    )
