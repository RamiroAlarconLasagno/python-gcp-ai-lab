# app/logs.py
"""Logs JSON de una línea con los campos que reconoce Cloud Logging.

Cloud Run toma cada línea JSON de stdout como un jsonPayload: "severity" fija el nivel,
"message" el texto y "logging.googleapis.com/trace" la asocia a la solicitud. Los campos
pasados en extra= (tokens de Gemini, latencia...) van como claves propias, y el
request_id de la solicitud en curso se agrega a cada línea.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
trace_var: ContextVar[str | None] = ContextVar("trace", default=None)

# Atributos propios de LogRecord: no son extras del usuario. color_message lo agrega
# uvicorn con códigos de color de terminal, que no sirven en Cloud Logging.
_RECORD_FIELDS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message", "asctime", "taskName", "color_message"}


class CloudJsonFormatter(logging.Formatter):
    """Formatea un registro como una línea JSON para Cloud Logging."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "logger": record.name,
        }
        request_id = request_id_var.get()
        if request_id:
            entry["request_id"] = request_id
        trace = trace_var.get()
        if trace:
            entry["logging.googleapis.com/trace"] = trace
        for key, value in vars(record).items():
            if key not in _RECORD_FIELDS and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging(level: int = logging.INFO) -> None:
    """Un solo handler JSON a stdout en el logger raíz; uvicorn también pasa por él.

    El access log de uvicorn se silencia: lo reemplaza el log "request" del middleware,
    que lleva request_id y latencia.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(CloudJsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
