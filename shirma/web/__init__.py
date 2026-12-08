"""Экраны «Обезличить», «Восстановить», «История», /health, /metrics."""

from flask import Blueprint

bp = Blueprint("web", __name__)


@bp.get("/health")
def health() -> dict[str, str]:
    """Проверка, что приложение отвечает."""
    return {"status": "ok"}


from shirma.web import views  # noqa: E402, F401
