"""Structured JSON logging (Cloud Logging compatible) with trace/session correlation and PII masking."""
from __future__ import annotations

import contextvars
import json
import logging
import sys
import time
import uuid

from .guardrails.pii import mask

trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="-")
session_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("session_id", default="-")
span_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("span_id", default="-")

_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def new_id(n: int = 16) -> str:
    return uuid.uuid4().hex[:n]


class JsonFormatter(logging.Formatter):
    def __init__(self, project: str = ""):
        super().__init__()
        self.project = project

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "severity": record.levelname,
            "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "logger": record.name,
            "message": mask(record.getMessage()),
            "trace_id": trace_id_var.get(),
            "session_id": session_id_var.get(),
        }
        if self.project and trace_id_var.get() != "-":
            payload["logging.googleapis.com/trace"] = f"projects/{self.project}/traces/{trace_id_var.get()}"
        for k, v in record.__dict__.items():
            if k not in _RESERVED and not k.startswith("_"):
                payload[k] = mask(v) if isinstance(v, str) else v
        if record.exc_info:
            payload["exception"] = mask(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


def setup_logging(level: str = "INFO", project: str = "") -> None:
    root = logging.getLogger()
    root.handlers.clear()
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter(project))
    root.addHandler(h)
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpcore", "websockets", "google_genai", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"loanlens.{name}")
