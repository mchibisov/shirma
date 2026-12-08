"""Ошибки API в JSON. Значения из запроса в них не попадают."""

import logging
from collections.abc import Iterable

from flask import jsonify, request
from werkzeug.exceptions import HTTPException

from shirma.api import bp
from shirma.documents.service import (
    BlockedTypeError,
    DamagedRecordError,
    DocumentNotFoundError,
    ModelUnavailableError,
    TextTooLongError,
)

_MESSAGES = {
    400: "Тело запроса должно быть JSON-объектом.",
    401: "Нужен действующий токен в заголовке Authorization: Bearer.",
    404: "Не найдено.",
    405: "Метод не поддерживается.",
    413: "Запрос слишком большой.",
    415: "Нужен Content-Type: application/json.",
    500: "Внутренняя ошибка сервера.",
}

logger = logging.getLogger(__name__)


def error_response(status: int, message: str, types: Iterable[str] | None = None):
    """Ответ вида ``{"error": ..., "types": [...]}``."""
    payload: dict[str, object] = {"error": message}
    if types is not None:
        payload["types"] = list(types)
    response = jsonify(payload)
    response.status_code = status
    if status == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    return response


def _http_error(error: HTTPException):
    status = error.code or 500
    if isinstance(error, DocumentNotFoundError):
        return error_response(status, error.description)
    response = error_response(status, _MESSAGES.get(status, "Запрос отклонён."))
    if status == 405:
        response.headers["Allow"] = ", ".join(getattr(error, "valid_methods", None) or [])
    return response


# Обработчики по коду сильнее общих обработчиков приложения для того же кода.
for _code in _MESSAGES:
    if _code != 500:
        bp.register_error_handler(_code, _http_error)
bp.register_error_handler(HTTPException, _http_error)


@bp.app_errorhandler(HTTPException)
def _unrouted_error(error: HTTPException):
    """404 и 405 вне маршрутов blueprint: JSON для /api/, остальное без изменений."""
    if request.path.startswith("/api/"):
        return _http_error(error)
    return error


@bp.errorhandler(TextTooLongError)
def _too_long(error: TextTooLongError):
    return error_response(413, str(error))


@bp.errorhandler(BlockedTypeError)
def _blocked(error: BlockedTypeError):
    return error_response(422, str(error), error.data_types)


@bp.errorhandler(ModelUnavailableError)
def _model_blocked(error: ModelUnavailableError):
    return error_response(503, str(error), error.data_types)


@bp.errorhandler(DamagedRecordError)
def _damaged(error: DamagedRecordError):
    return error_response(409, str(error))


@bp.errorhandler(Exception)
def _unexpected(error: Exception):
    # Только класс исключения: в сообщении могут оказаться значения.
    logger.error("API: необработанная ошибка (%s)", type(error).__name__)
    return error_response(500, _MESSAGES[500])
