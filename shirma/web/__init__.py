"""Экраны «Обезличить», «Восстановить», «История», /health, /metrics."""

from flask import Blueprint

bp = Blueprint("web", __name__)


@bp.get("/health")
def health() -> dict[str, str]:
    """Проверка, что приложение отвечает."""
    return {"status": "ok"}
