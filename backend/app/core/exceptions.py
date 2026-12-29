from http import HTTPStatus

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


def error_response(request: Request, status: int) -> JSONResponse:
    try:
        message = HTTPStatus(status).phrase
    except ValueError:
        message = "Request failed"
    return JSONResponse(
        {
            "error": {
                "status": status,
                "message": message,
                "request_id": request.state.request_id,
            }
        },
        status_code=status,
    )


async def http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    response = error_response(request, exc.status_code)
    if exc.headers and "Allow" in exc.headers:
        response.headers["Allow"] = exc.headers["Allow"]
    return response


async def validation_error(request: Request, exc: Exception) -> JSONResponse:
    return error_response(request, 422)
