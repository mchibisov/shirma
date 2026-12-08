"""Админка: правила, словарь, пользователи, токены, статистика."""

from flask import Blueprint, Response

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.after_request
def _no_store(response: Response) -> Response:
    """Страницы админки не кэшируются: на них бывают словарь и новый токен."""
    response.headers["Cache-Control"] = "no-store"
    return response


from shirma.admin import views  # noqa: E402, F401
