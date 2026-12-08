"""Системные тесты: настоящий сервер на SQLite, заглушка модели, браузер без окна."""

import json
import threading
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from shirma import create_app
from shirma.models import TypeRule, User, db
from shirma.spans import DATA_TYPES

PASSWORD = "system-test-password"
PERSON = "Петров Иван Сергеевич"


class StubModel:
    """Вместо GigaChat: называет ФИО, если оно есть в тексте."""

    def chat(self, payload):
        text = payload.messages[-1].content
        found = [{"type": "person", "value": PERSON}] if PERSON in text else []
        message = SimpleNamespace(content=json.dumps(found, ensure_ascii=False))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.fixture
def server(tmp_path) -> Iterator[str]:
    app = create_app(
        {
            "SECRET_KEY": "system-test-secret",
            "ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'system.db'}",
            "MODEL_CLIENT": StubModel(),
        }
    )
    with app.app_context():
        db.create_all()
        db.session.add_all(
            TypeRule(data_type=item, action="mask") for item in DATA_TYPES if item != "other"
        )
        db.session.add_all(
            User(
                login=login,
                password_hash=generate_password_hash(PASSWORD),
                role=role,
                is_active=True,
                must_change_password=False,
            )
            for login, role in (("employee", "employee"), ("boss", "admin"))
        )
        db.session.commit()
    httpd = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    thread.join()
    with app.app_context():
        db.engine.dispose()


@pytest.fixture(scope="session")
def browser() -> Iterator:
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as playwright:
        try:
            instance = playwright.chromium.launch()
        except Error:
            # Свой Chromium не скачан: берём установленный Google Chrome.
            instance = playwright.chromium.launch(channel="chrome")
        yield instance
        instance.close()


@pytest.fixture
def page(browser, server) -> Iterator:
    context = browser.new_context(base_url=server, locale="ru-RU")
    context.set_default_timeout(10_000)
    current = context.new_page()
    errors: list[str] = []
    current.on("pageerror", lambda error: errors.append(str(error)))
    yield current
    context.close()
    assert errors == [], "Ошибки JavaScript на странице"


@pytest.fixture
def sign_in(page):
    def factory(login: str, password: str = PASSWORD) -> None:
        page.goto("/login")
        page.get_by_label("Логин").fill(login)
        page.get_by_label("Пароль").fill(password)
        page.get_by_role("button", name="Войти").click()

    return factory
