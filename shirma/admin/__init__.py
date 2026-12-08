"""Админка: правила, словарь, пользователи, токены, статистика."""

from flask import Blueprint, render_template

from shirma.auth.decorators import admin_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.get("/")
@admin_required
def index():
    """Заглушка админки до появления разделов."""
    return render_template("admin/index.html")
