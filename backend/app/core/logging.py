import json
import logging
from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.exceptions import error_response

current_request_id: ContextVar[str | None] = ContextVar(
    "current_request_id", default=None
)


def configure_logging(level: str) -> logging.Logger:
    logger = logging.getLogger("opv_ai_connect.requests")
    logger.setLevel(level)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    return logger


class RequestLog(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        started = perf_counter()
        request_id = uuid4().hex
        request.state.request_id = request_id
        context_token = current_request_id.set(request_id)
        try:
            response = await call_next(request)
        except Exception:
            response = error_response(request, 500)
        finally:
            current_request_id.reset(context_token)
        response.headers["X-Request-ID"] = request_id
        status = response.status_code
        request.app.state.logger.log(
            logging.ERROR if status >= 500 else logging.INFO,
            json.dumps(
                dict(
                    event="http_request",
                    request_id=request_id,
                    status=status,
                    duration_ms=round((perf_counter() - started) * 1000, 3),
                )
            ),
        )
        return response
