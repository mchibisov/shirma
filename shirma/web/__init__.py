"""Экраны «Обезличить», «Восстановить», «История», /health, /metrics."""

from flask import Blueprint, render_template
from flask_login import login_required

bp = Blueprint("web", __name__)


@bp.get("/")
@login_required
def index():
    """Главная страница до появления экранов."""
    return render_template("index.html")


@bp.get("/health")
def health() -> dict[str, str]:
    """Проверка, что приложение отвечает."""
    return {"status": "ok"}
