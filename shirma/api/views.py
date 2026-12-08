"""Проверка токена и маршруты API."""

import hashlib

from flask import abort, g, request
from sqlalchemy import select

from shirma.api import bp
from shirma.api.errors import error_response
from shirma.documents import service
from shirma.model_client import get_model_client
from shirma.models import ApiToken, User, db

NO_MODEL_MESSAGE = (
    "GigaChat недоступен или ответ не разобран. Повторите запрос позже или передайте "
    '"allow_partial": true, чтобы получить результат только по шаблонам и словарю.'
)
_MAX_ID = 2**31 - 1
_MAX_BODY = 5 * 1024 * 1024


@bp.before_request
def _authenticate() -> None:
    """Пустить только с действующим токеном активного пользователя."""
    request.max_content_length = _MAX_BODY
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        abort(401)
    user_id = db.session.scalar(
        select(ApiToken.user_id)
        .join(User, User.id == ApiToken.user_id)
        .where(
            ApiToken.token_hash == hashlib.sha256(token.encode()).hexdigest(),
            ApiToken.revoked_at.is_(None),
            User.is_active.is_(True),
        )
    )
    if user_id is None:
        abort(401)
    g.api_user_id = user_id
    # Для журнала запросов (shirma.logging_setup).
    request.environ["shirma.user_id"] = user_id


def _body() -> dict:
    body = request.get_json()
    if not isinstance(body, dict):
        abort(400)
    return body


def _is_text(value: object) -> bool:
    """Непустая строка без одиночных суррогатов."""
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


@bp.post("/anonymize")
def anonymize():
    """Найти и заменить данные за один запрос, без проверки человеком."""
    body = _body()
    text = body.get("text")
    allow_partial = body.get("allow_partial", False)
    if not _is_text(text):
        return error_response(400, 'Поле "text" должно быть непустой строкой.')
    if not isinstance(allow_partial, bool):
        return error_response(400, 'Поле "allow_partial" должно быть true или false.')

    analysis = service.analyze(text, get_model_client())
    if analysis.model_status == "failed" and not allow_partial:
        return error_response(503, NO_MODEL_MESSAGE)
    result = service.anonymize(
        analysis.text,
        analysis.spans,
        g.api_user_id,
        model_status=analysis.model_status,
        source="api",
    )
    return {
        "document_id": result.document_id,
        "text": result.text,
        "found": result.found,
        "warnings": result.warnings,
    }


@bp.post("/restore")
def restore():
    """Подставить значения из своей записи."""
    body = _body()
    document_id = body.get("document_id")
    text = body.get("text")
    if type(document_id) is not int:
        return error_response(400, 'Поле "document_id" должно быть целым числом.')
    if not _is_text(text):
        return error_response(400, 'Поле "text" должно быть непустой строкой.')
    if not 0 < document_id <= _MAX_ID:
        raise service.DocumentNotFoundError()

    result = service.restore(document_id, text, g.api_user_id)
    return {"text": result.text, "missing": result.missing, "unknown": result.unknown}
