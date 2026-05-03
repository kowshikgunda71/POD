import logging
import time
import uuid
from typing import Any

import structlog
from fastapi import FastAPI, Request
from structlog.contextvars import bind_contextvars, clear_contextvars

REQUEST_ID_HEADER = "X-Request-ID"


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO))
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
    )


def _request_id_from_headers(request: Request) -> str:
    return request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())


def install_request_logging(
    app: FastAPI, *, service_name: str, level: str = "INFO"
) -> None:
    """Install JSON request/exception logging for a FastAPI application."""
    configure_logging(level=level)
    log = structlog.get_logger()

    @app.middleware("http")
    async def request_logging_middleware(request: Request, call_next: Any):
        request_id = _request_id_from_headers(request)
        started = time.perf_counter()
        clear_contextvars()
        bind_contextvars(
            request_id=request_id,
            service=service_name,
            method=request.method,
            path=request.url.path,
        )

        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            log.exception(
                "http.request.failed",
                duration_ms=duration_ms,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            clear_contextvars()
            raise

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id
        log.info(
            "http.request.completed",
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        clear_contextvars()
        return response
