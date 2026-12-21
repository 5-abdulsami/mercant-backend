"""Domain errors and RFC 9457 / RFC 7807 problem+json responses."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import current_request_id

logger = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"
PROBLEM_TYPE_BASE = "https://mercant.app/problems/"


class DomainError(Exception):
    """Base class for expected, client-visible errors raised by domain services."""

    status: int = 400
    code: str = "bad_request"
    title: str = "Bad request"

    def __init__(self, detail: str | None = None, **extensions: Any) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.extensions = extensions


class NotFoundError(DomainError):
    status, code, title = 404, "not_found", "Resource not found"


class ConflictError(DomainError):
    status, code, title = 409, "conflict", "Conflict"


class ValidationFailedError(DomainError):
    status, code, title = 422, "validation_failed", "Validation failed"


class AuthenticationError(DomainError):
    status, code, title = 401, "unauthenticated", "Authentication required"


class PermissionDeniedError(DomainError):
    status, code, title = 403, "forbidden", "Permission denied"


class OnboardingRequiredError(DomainError):
    status, code, title = 403, "onboarding_required", "Business onboarding required"


class ModuleNotEnabledError(DomainError):
    status, code, title = 403, "module_not_enabled", "Module not enabled for this business"


class TenantSuspendedError(DomainError):
    status, code, title = 403, "tenant_suspended", "This business account is suspended"


class LimitExceededError(DomainError):
    status, code, title = 403, "plan_limit_exceeded", "Subscription plan limit reached"


class IdempotencyConflictError(DomainError):
    status, code, title = 422, "idempotency_key_reused", "Idempotency key reused"


def problem(
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    instance: str | None = None,
    **extensions: Any,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": PROBLEM_TYPE_BASE + code,
        "title": title,
        "status": status,
        "code": code,
    }
    if detail:
        body["detail"] = detail
    if instance:
        body["instance"] = instance
    if request_id := current_request_id():
        body["request_id"] = request_id
    body.update(extensions)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(request: Request, exc: DomainError) -> JSONResponse:
        return problem(
            exc.status, exc.code, exc.title, exc.detail, request.url.path, **exc.extensions
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "loc": list(err.get("loc", [])),
                "msg": err.get("msg"),
                "type": err.get("type"),
            }
            for err in exc.errors()
        ]
        return problem(
            422,
            "validation_failed",
            "Validation failed",
            "The request is invalid.",
            request.url.path,
            errors=errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        phrase = HTTPStatus(exc.status_code).phrase
        code = phrase.lower().replace(" ", "_").replace("-", "_")
        detail = exc.detail if isinstance(exc.detail, str) else None
        response = problem(exc.status_code, code, phrase, detail, request.url.path)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", extra={"path": request.url.path})
        return problem(500, "internal_error", "Internal server error", None, request.url.path)
