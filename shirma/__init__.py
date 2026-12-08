"""«Ширма»: обезличивание текста перед отправкой в нейросети."""

from flask import Flask

from shirma.web import bp as web_bp


def create_app() -> Flask:
    """Собрать приложение."""
    app = Flask(__name__)
    app.register_blueprint(web_bp)
    return app
