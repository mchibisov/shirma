"""Один клиент модели на запрос: настоящий GigaChat или заглушка из конфига."""

from flask import current_app

from shirma.config import gigachat_settings
from shirma.detection.gigachat import ChatClient, build_client


def get_model_client() -> ChatClient:
    """Клиент модели. Тесты кладут заглушку в ``app.config["MODEL_CLIENT"]``."""
    return current_app.config.get("MODEL_CLIENT") or build_client(gigachat_settings())
