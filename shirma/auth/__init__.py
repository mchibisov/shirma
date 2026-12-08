"""Вход, выход, смена пароля, роли, токены, создание первого админа."""

from flask import Blueprint
from flask_login import LoginManager

from shirma.models import User, db

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Войдите, чтобы продолжить."
login_manager.login_message_category = "warn"

bp = Blueprint("auth", __name__)


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    """Загрузить пользователя из сессии."""
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


from shirma.auth import views  # noqa: E402, F401
