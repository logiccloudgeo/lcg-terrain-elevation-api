"""Validation error responses that never echo the submitted input."""

from __future__ import annotations

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import get_settings


async def validation_error_response(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    if any(
        error["type"] == "too_long" and tuple(error["loc"]) == ("body", "points")
        for error in errors
    ):
        maximum = get_settings().max_batch_size
        return JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            content={
                "detail": {
                    "code": "batch_too_large",
                    "message": f"request exceeds the maximum batch size of {maximum} points",
                    "maximum": maximum,
                }
            },
        )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": [
                {"type": error["type"], "loc": list(error["loc"]), "msg": error["msg"]}
                for error in errors
            ]
        },
    )
