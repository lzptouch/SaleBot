from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.data = data


def ok(data: Any = None, message: str = "ok") -> dict[str, Any]:
    return {"code": 1, "message": message, "data": data}


def error_body(code: str, message: str, status: int, request: Request, data: Any = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "code": code,
            "message": message,
            "data": data,
            "http_status": status,
            "path": request.url.path,
            "method": request.method,
            "trace_id": getattr(request.state, "trace_id", ""),
        },
    )


def register_errors(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        return error_body(exc.code, exc.message, exc.status, request, exc.data)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = "AUTH_REQUIRED" if exc.status_code == 401 else "FORBIDDEN" if exc.status_code == 403 else "HTTP_ERROR"
        return error_body(code, str(exc.detail), exc.status_code, request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return error_body("VALIDATION_ERROR", "请求参数不合法", 422, request, exc.errors())

    @app.exception_handler(ValueError)
    @app.exception_handler(KeyError)
    async def bad_input_error(request: Request, exc: Exception):
        return error_body("VALIDATION_ERROR", str(exc)[:200] or "请求参数不合法", 422, request)

    from sqlalchemy.exc import IntegrityError

    @app.exception_handler(IntegrityError)
    async def integrity_error(request: Request, exc: IntegrityError):
        return error_body("CONFLICT", "数据唯一性或关联约束冲突", 409, request)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        import logging

        logging.getLogger("salebot").exception("unhandled error: %s", exc)
        return error_body("INTERNAL_ERROR", "服务内部错误", 500, request)
