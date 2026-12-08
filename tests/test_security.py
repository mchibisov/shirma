"""Чек-лист безопасности: CSRF на всех формах, хэши паролей, нет значений в БД."""

import pytest
from sqlalchemy import select

from shirma.models import User, db

PHONE = "+7 (999) 123-45-67"
EMAIL = "ivan@example.com"


def test_every_post_outside_api_requires_csrf(app, client, make_user, login) -> None:
    """Новый POST-маршрут без защиты уронит этот тест."""
    login(make_user(role="admin"))
    app.config["WTF_CSRF_ENABLED"] = True
    rules = [
        rule
        for rule in app.url_map.iter_rules()
        if "POST" in rule.methods and not rule.rule.startswith("/api/")
    ]
    assert len(rules) >= 10

    for rule in rules:
        _, path = rule.build({name: 1 for name in rule.arguments})
        response = client.post(path, data={})
        assert response.status_code == 400, rule.rule


def test_password_is_stored_as_salted_hash(app, make_user) -> None:
    make_user("first", "the-same-password")
    make_user("second", "the-same-password")

    hashes = db.session.scalars(select(User.password_hash)).all()

    assert all(item.startswith(("scrypt:", "pbkdf2:")) for item in hashes)
    assert all("the-same-password" not in item for item in hashes)
    assert len(set(hashes)) == 2


@pytest.mark.parametrize("value", [PHONE, EMAIL])
def test_values_are_not_in_any_table(app, client, make_user, login, value) -> None:
    login(make_user())
    text = f"Связь: {value}"
    spans = f'[{{"start":{text.index(value)},"end":{len(text)},"type":"other","on":true}}]'

    response = client.post("/anonymize", data={"text": text, "spans": spans, "model_status": "ok"})

    assert response.status_code == 200
    dump = ""
    for table in db.metadata.sorted_tables:
        for row in db.session.execute(table.select()):
            dump += " ".join(
                item.decode("latin-1") if isinstance(item, bytes) else str(item) for item in row
            )
    assert value not in dump


@pytest.mark.parametrize("path", ["/login", "/health", "/api/v1/restore", "/no-such-page"])
def test_pages_cannot_be_framed(client, path) -> None:
    response = client.get(path)

    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "same-origin"
