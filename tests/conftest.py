"""Общие фикстуры интеграционных тестов."""

import os
from collections.abc import Callable, Iterator

import pytest
from cryptography.fernet import Fernet

from shirma import create_app
from shirma.config import normalize_database_url
from shirma.models import TypeRule, User, db
from shirma.spans import DATA_TYPES

TEST_ENCRYPTION_KEY = Fernet.generate_key().decode()
TEST_PASSWORD = "test-password"


@pytest.fixture(autouse=True)
def _required_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Старый тест /health собирает приложение без явного конфига."""
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("ENCRYPTION_KEY", TEST_ENCRYPTION_KEY)
    monkeypatch.setenv("DATABASE_URL", "sqlite://")


@pytest.fixture
def database_url() -> str:
    return normalize_database_url(os.environ.get("TEST_DATABASE_URL") or "sqlite://")


@pytest.fixture
def app(database_url: str) -> Iterator:
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
            "SQLALCHEMY_DATABASE_URI": database_url,
            "WTF_CSRF_ENABLED": False,
        }
    )
    with application.app_context():
        db.drop_all()
        db.create_all()
        _seed_type_rules()
        yield application
        db.session.remove()
        db.drop_all()
        # У каждого приложения свой пул: без dispose соединения копятся в PostgreSQL.
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_user() -> Callable[..., User]:
    def factory(
        login: str = "user",
        password: str = TEST_PASSWORD,
        *,
        role: str = "employee",
        must_change_password: bool = False,
        is_active: bool = True,
    ) -> User:
        from werkzeug.security import generate_password_hash

        user = User(
            login=login,
            password_hash=generate_password_hash(password),
            role=role,
            is_active=is_active,
            must_change_password=must_change_password,
        )
        db.session.add(user)
        db.session.commit()
        return user

    return factory


@pytest.fixture
def login(client) -> Callable[[User, str], object]:
    def factory(user: User, password: str = TEST_PASSWORD):
        return client.post("/login", data={"login": user.login, "password": password})

    return factory


def _seed_type_rules() -> None:
    db.session.add_all(
        [
            TypeRule(data_type=data_type, action="mask")
            for data_type in DATA_TYPES
            if data_type != "other"
        ]
    )
    db.session.commit()
