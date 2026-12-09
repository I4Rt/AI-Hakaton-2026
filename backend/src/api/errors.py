"""Массовая обработка ошибок приложения.

Исключения сервиса переводятся в HTTP-коды централизованно, поэтому роутеры не
обрастают одинаковыми `try/except`. Тело ответа всегда имеет форму
`BaseResponseDTO`, в том числе для ошибок.
"""

from fastapi import FastAPI, HTTPException, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request

from src.dto.api_core_dto import BaseResponseDTO
from src.services.service_protocol import ServiceProtocol

# 422 задан числом: имя константы в starlette переименовывалось между версиями
HTTP_422_UNPROCESSABLE = 422

SERVICE_EXCEPTION_STATUS: dict[type[Exception], int] = {
    ServiceProtocol.AuthenticationException: status.HTTP_401_UNAUTHORIZED,
    ServiceProtocol.AccessDeniedException:   status.HTTP_403_FORBIDDEN,
    ServiceProtocol.NotFoundException:       status.HTTP_404_NOT_FOUND,
    ServiceProtocol.AlreadyExistsException:  status.HTTP_409_CONFLICT,
    ServiceProtocol.ValidationException:     HTTP_422_UNPROCESSABLE,
    ServiceProtocol.StorageException:        status.HTTP_502_BAD_GATEWAY,
    ServiceProtocol.PaymentRequiredException: status.HTTP_402_PAYMENT_REQUIRED,
}

def __error_response(request: Request, status_code: int, context: str) -> JSONResponse:
    body = BaseResponseDTO(
        route   = request.url.path,
        success = False,
        context = context
    )
    return JSONResponse(status_code=status_code, content=body.model_dump())

def register_exception_handlers(app: FastAPI) -> None:

    @app.exception_handler(ServiceProtocol.ServiceException)
    async def service_exception_handler(request: Request, exc: Exception):
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        for exception_type, code in SERVICE_EXCEPTION_STATUS.items():
            if isinstance(exc, exception_type):
                status_code = code
                break
        return __error_response(request, status_code, str(exc))

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        response = __error_response(request, exc.status_code, str(exc.detail))
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        problems = '; '.join(
            f"{'.'.join(str(part) for part in error['loc'][1:])}: {error['msg']}"
            for error in exc.errors()
        )
        return __error_response(
            request,
            HTTP_422_UNPROCESSABLE,
            problems or 'Request validation failed'
        )
