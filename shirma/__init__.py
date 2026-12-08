"""«Ширма»: обезличивание текста перед отправкой в нейросети."""

from collections.abc import Mapping
from typing import Any

from flask import Flask, Response
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect

from shirma.admin import bp as admin_bp
from shirma.api import bp as api_bp
from shirma.auth import bp as auth_bp
from shirma.auth import login_manager
from shirma.auth.cli import create_admin
from shirma.config import load_settings, normalize_database_url
from shirma.crypto import Cipher
from shirma.logging_setup import init_request_logging
from shirma.metrics import bp as metrics_bp
from shirma.models import db
from shirma.web import bp as web_bp

migrate = Migrate()
csrf = CSRFProtect()


def _required_setting(app: Flask, name: str) -> str:
    value = app.config.get(name)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"Не задана обязательная настройка {name}")
    return value


def _security_headers(response: Response) -> Response:
    """Запретить встраивание во фрейм и угадывание типа содержимого."""
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def create_app(config: Mapping[str, Any] | None = None) -> Flask:
    """Собрать приложение.

    Без ``SECRET_KEY`` и ``ENCRYPTION_KEY`` приложение не стартует.
    Явно переданный конфиг используется в тестах и не читает ``.env``.
    """
    app = Flask(__name__)
    if config is None:
        settings = load_settings()
        app.config.update(
            SECRET_KEY=settings.secret_key,
            ENCRYPTION_KEY=settings.encryption_key,
            SQLALCHEMY_DATABASE_URI=settings.database_url,
            SESSION_COOKIE_SECURE=settings.session_cookie_secure,
        )
    else:
        app.config.update(config)

    _required_setting(app, "SECRET_KEY")
    encryption_key = _required_setting(app, "ENCRYPTION_KEY")
    Cipher(encryption_key)

    database_url = app.config.get("SQLALCHEMY_DATABASE_URI") or "sqlite://"
    app.config["SQLALCHEMY_DATABASE_URI"] = normalize_database_url(database_url)
    app.config.setdefault("SQLALCHEMY_TRACK_MODIFICATIONS", False)
    app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"hide_parameters": True})
    app.config.setdefault("SESSION_COOKIE_HTTPONLY", True)
    # У Flask эти ключи уже есть со значением None, поэтому setdefault не работает.
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config.setdefault("REMEMBER_COOKIE_HTTPONLY", True)
    app.config.setdefault("REMEMBER_COOKIE_SAMESITE", "Lax")
    # Файл до 5 МБ плюс обвязка multipart.
    app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
    app.json.ensure_ascii = False

    db.init_app(app)
    migrate.init_app(app, db)
    init_request_logging(app)
    app.after_request(_security_headers)
    csrf.init_app(app)
    csrf.exempt(api_bp)
    login_manager.init_app(app)

    app.register_blueprint(web_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(metrics_bp)
    app.cli.add_command(create_admin)
    return app
