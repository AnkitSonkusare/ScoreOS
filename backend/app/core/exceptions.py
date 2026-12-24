from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ScoreOSError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "scoreos_error",
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details


class NotFoundError(ScoreOSError):
    def __init__(self, entity: str, identifier: str | None = None) -> None:
        msg = f"{entity} not found" if not identifier else f"{entity} '{identifier}' not found"
        super().__init__(msg, code="not_found", status_code=status.HTTP_404_NOT_FOUND)


class ConflictError(ScoreOSError):
    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__(message, code="conflict", status_code=status.HTTP_409_CONFLICT, details=details)


def register_exception_handlers(app: Any) -> None:
    @app.exception_handler(ScoreOSError)
    async def _scoreos_handler(_request: Request, exc: ScoreOSError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
        )

    @app.exception_handler(HTTPException)
    async def _http_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": f"http_{exc.status_code}", "message": str(exc.detail), "details": None}},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Invalid request parameters",
                    "details": exc.errors(),
                }
            },
        )
