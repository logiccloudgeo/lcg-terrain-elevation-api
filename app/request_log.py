"""Structured JSON logging with one line per request."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.client_address import client_address

MAX_LOGGED_PATH_LENGTH = 200

request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)
logger = logging.getLogger(__name__)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
            "request_id": request_id_context.get(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def configure_logging() -> None:
    app_logger = logging.getLogger("app")
    if app_logger.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)


class RequestLogMiddleware:
    """Log each request without its body or query string."""

    def __init__(self, app: ASGIApp, trusted_proxy_count: int) -> None:
        self.app = app
        self.trusted_proxy_count = trusted_proxy_count

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid.uuid4().hex
        token = request_id_context.set(request_id)
        started = time.perf_counter()
        status = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            self._log(scope, status, time.perf_counter() - started)
            request_id_context.reset(token)

    def _log(self, scope: Scope, status: int, elapsed_seconds: float) -> None:
        if scope["path"] == "/health" and status == 200:
            return
        level = logging.WARNING if status == 429 or status >= 500 else logging.INFO
        fields = {
            "method": scope["method"],
            "path": scope["path"][:MAX_LOGGED_PATH_LENGTH],
            "status": status,
            "duration_ms": round(elapsed_seconds * 1000, 1),
            "client": client_address(scope, self.trusted_proxy_count),
            "point_count": scope.get("state", {}).get("point_count"),
        }
        logger.log(level, "request", extra={"fields": fields})
