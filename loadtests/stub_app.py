"""Копия приложения для нагрузки: вместо GigaChat заглушка.

Нужны переменные SECRET_KEY, ENCRYPTION_KEY, DATABASE_URL (пустая отдельная БД!)
и LOAD_TOKEN. Задержка ответа заглушки в секундах: STUB_DELAY (по умолчанию 0).

    uv run python -m loadtests.stub_app      # один раз: таблицы, правила, токен
    uv run gunicorn --bind 127.0.0.1:8010 --worker-class gthread --workers 2 \
        --threads 8 'loadtests.stub_app:create_stub_app()'
"""

import hashlib
import json
import os
import time
from types import SimpleNamespace

from flask import Flask
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from shirma import create_app
from shirma.models import ApiToken, TypeRule, User, db
from shirma.spans import DATA_TYPES

PERSON = "Петров Иван Сергеевич"


class StubModel:
    """Отвечает как модель, но не ходит в сеть."""

    def __init__(self, delay: float) -> None:
        self.delay = delay

    def chat(self, payload):
        time.sleep(self.delay)
        text = payload.messages[-1].content
        found = [{"type": "person", "value": PERSON}] if PERSON in text else []
        message = SimpleNamespace(content=json.dumps(found, ensure_ascii=False))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def create_stub_app() -> Flask:
    return create_app(
        {
            "SECRET_KEY": os.environ["SECRET_KEY"],
            "ENCRYPTION_KEY": os.environ["ENCRYPTION_KEY"],
            "SQLALCHEMY_DATABASE_URI": os.environ["DATABASE_URL"],
            "SQLALCHEMY_ENGINE_OPTIONS": {"hide_parameters": True},
            "MODEL_CLIENT": StubModel(float(os.environ.get("STUB_DELAY", "0"))),
        }
    )


def _seed() -> None:
    with create_stub_app().app_context():
        db.create_all()
        if db.session.scalar(select(User).where(User.login == "load")):
            return
        db.session.add_all(
            TypeRule(data_type=item, action="mask") for item in DATA_TYPES if item != "other"
        )
        user = User(
            login="load",
            password_hash=generate_password_hash(os.environ["LOAD_TOKEN"]),
            role="admin",
            is_active=True,
            must_change_password=False,
        )
        db.session.add(user)
        db.session.flush()
        token_hash = hashlib.sha256(os.environ["LOAD_TOKEN"].encode()).hexdigest()
        db.session.add(ApiToken(user_id=user.id, name="load", token_hash=token_hash))
        db.session.commit()


if __name__ == "__main__":
    _seed()
