"""API, /metrics и журнал запросов. Модель заменена заглушкой."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import func, select

from shirma.models import ApiToken, Document, TypeRule, db

TOKEN = "synthetic-api-token"
PHONE = "+7 (999) 123-45-67"
PERSON = "Петров Иван"
TEXT = f"{PERSON}, тел. {PHONE}"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class StubClient:
    def __init__(self) -> None:
        self.error: Exception | None = None

    def chat(self, payload):
        if self.error is not None:
            raise self.error
        content = json.dumps([{"type": "person", "value": PERSON}], ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


@pytest.fixture
def model(app) -> StubClient:
    # CSRF включён, как в работе: API должно обходиться без него.
    app.config["WTF_CSRF_ENABLED"] = True
    app.config["MODEL_CLIENT"] = StubClient()
    return app.config["MODEL_CLIENT"]


def _add_token(user, token: str = TOKEN) -> ApiToken:
    record = ApiToken(
        user_id=user.id, name="test", token_hash=hashlib.sha256(token.encode()).hexdigest()
    )
    db.session.add(record)
    db.session.commit()
    return record


@pytest.fixture
def token(make_user, model) -> ApiToken:
    return _add_token(make_user("api-owner", role="admin"))


def _anonymize(client, **body):
    return client.post("/api/v1/anonymize", json={"text": TEXT, **body}, headers=AUTH)


def _documents() -> int:
    return db.session.scalar(select(func.count(Document.id)))


def _set_rule(data_type: str, action: str) -> None:
    db.session.get(TypeRule, data_type).action = action
    db.session.commit()


@pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer wrong", f"Basic {TOKEN}", TOKEN])
def test_unauthorized(client, token, header) -> None:
    headers = {} if header is None else {"Authorization": header}

    response = client.post("/api/v1/anonymize", json={"text": TEXT}, headers=headers)

    assert response.status_code == 401
    assert response.is_json and response.json["error"]
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert _documents() == 0


def test_revoked_token(client, token) -> None:
    token.revoked_at = datetime.now(UTC)
    db.session.commit()

    assert _anonymize(client).status_code == 401
    assert client.post("/api/v1/restore", json={}, headers=AUTH).status_code == 401


def test_token_of_disabled_user(client, make_user, model) -> None:
    _add_token(make_user("off", is_active=False))

    assert _anonymize(client).status_code == 401


def test_session_cookie_is_not_enough(app, client, make_user, login, model) -> None:
    app.config["WTF_CSRF_ENABLED"] = False
    login(make_user())

    response = client.post("/api/v1/anonymize", json={"text": TEXT})

    assert response.status_code == 401


def test_anonymize_and_restore(client, token) -> None:
    response = _anonymize(client)

    assert response.status_code == 200
    body = response.json
    assert body["text"] == "[ФИО_1], тел. [ТЕЛЕФОН_1]"
    assert body["found"] == {"person": 1, "phone": 1}
    assert body["warnings"] == []
    document = db.session.get(Document, body["document_id"])
    assert (document.source, document.user_id) == ("api", token.user_id)

    restored = client.post(
        "/api/v1/restore",
        json={"document_id": body["document_id"], "text": "[ФИО_1] [EMAIL_7]"},
        headers=AUTH,
    )

    assert restored.status_code == 200
    assert restored.json == {
        "text": f"{PERSON} [EMAIL_7]",
        "missing": ["[ТЕЛЕФОН_1]"],
        "unknown": ["[EMAIL_7]"],
    }


@pytest.mark.parametrize("data_type", ["phone", "person"])
def test_blocked_type(client, token, data_type) -> None:
    _set_rule(data_type, "block")

    response = _anonymize(client)

    assert response.status_code == 422
    assert response.json["types"] == [data_type]
    assert PHONE not in response.text and PERSON not in response.text
    assert _documents() == 0


def test_model_unavailable(client, token, model) -> None:
    model.error = TimeoutError()

    response = _anonymize(client)

    assert response.status_code == 503
    assert _documents() == 0


def test_allow_partial(client, token, model) -> None:
    model.error = TimeoutError()

    response = _anonymize(client, allow_partial=True)

    assert response.status_code == 200
    assert response.json["text"] == f"{PERSON}, тел. [ТЕЛЕФОН_1]"
    assert response.json["warnings"]


def test_allow_partial_with_model_type_blocked(client, token, model) -> None:
    model.error = TimeoutError()
    _set_rule("address", "block")

    response = _anonymize(client, allow_partial=True)

    assert response.status_code == 503
    assert response.json["types"] == ["address"]
    assert _documents() == 0


def test_foreign_document_is_not_found(client, token, make_user) -> None:
    document_id = _anonymize(client).json["document_id"]
    _add_token(make_user("other"), "other-token")

    for wanted, bearer in ((document_id, "other-token"), (2**70, TOKEN), (-1, TOKEN)):
        response = client.post(
            "/api/v1/restore",
            json={"document_id": wanted, "text": "[ФИО_1]"},
            headers={"Authorization": f"Bearer {bearer}"},
        )

        assert response.status_code == 404
        assert response.json == {"error": "Запись не найдена"}


@pytest.mark.parametrize("damage", ["key", "table"])
def test_unreadable_record(app, client, token, damage) -> None:
    document_id = _anonymize(client).json["document_id"]
    if damage == "key":
        app.config["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    else:
        db.session.get(Document, document_id).mapping_encrypted = b"broken"
        db.session.commit()

    response = client.post(
        "/api/v1/restore", json={"document_id": document_id, "text": "[ФИО_1]"}, headers=AUTH
    )

    assert response.status_code == 409
    assert response.json == {
        "error": "Не удалось прочитать запись: "
        "таблица замен повреждена или изменён ключ шифрования."
    }


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("anonymize", []),
        ("anonymize", {}),
        ("anonymize", {"text": 5}),
        ("anonymize", {"text": "  "}),
        ("anonymize", {"text": "\ud800"}),
        ("anonymize", {"text": "a", "allow_partial": "false"}),
        ("restore", {"text": "a"}),
        ("restore", {"document_id": True, "text": "a"}),
        ("restore", {"document_id": 1}),
    ],
)
def test_bad_body(client, token, path, body) -> None:
    response = client.post(
        f"/api/v1/{path}", data=json.dumps(body), content_type="application/json", headers=AUTH
    )

    assert response.status_code == 400
    assert response.json["error"]


@pytest.mark.parametrize(
    ("data", "content_type", "status"),
    [
        ("{broken", "application/json", 400),
        ("text=a", "application/x-www-form-urlencoded", 415),
        ("a" * (5 * 1024 * 1024 + 1), "application/json", 413),
        (json.dumps({"text": "a" * 20_001}), "application/json", 413),
    ],
)
def test_errors_are_json(client, token, data, content_type, status) -> None:
    response = client.post("/api/v1/anonymize", data=data, content_type=content_type, headers=AUTH)

    assert response.status_code == status
    assert response.is_json and response.json["error"]


def test_unknown_route_and_method_are_json(client, token) -> None:
    missing = client.post("/api/v1/nothing", headers=AUTH)
    wrong_method = client.get("/api/v1/anonymize", headers=AUTH)

    assert (missing.status_code, missing.is_json) == (404, True)
    assert (wrong_method.status_code, wrong_method.is_json) == (405, True)
    assert "POST" in wrong_method.headers["Allow"]
    assert not client.get("/nothing").is_json


def test_unexpected_error_is_json_without_details(client, token, monkeypatch) -> None:
    def explode(*_args, **_kwargs):
        raise RuntimeError(PHONE)

    monkeypatch.setattr("shirma.documents.service.analyze", explode)

    response = _anonymize(client)

    assert response.status_code == 500
    assert response.json["error"]
    assert PHONE not in response.text


def test_metrics(client, token, make_user) -> None:
    _anonymize(client)

    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.content_type.startswith("text/plain; version=0.0.4")
    lines = response.text.splitlines()
    assert 'shirma_documents{source="api"} 1' in lines
    assert 'shirma_anonymize_total{model="ok"} 1' in lines
    assert 'shirma_findings_total{type="phone"} 1' in lines
    assert 'shirma_api_tokens{state="active"} 1' in lines
    assert 'shirma_users{active="true"} 1' in lines
    for secret in (PHONE, PERSON, "api-owner", TOKEN):
        assert secret not in response.text


def test_request_log(client, token) -> None:
    records: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record.getMessage())
    logger = logging.getLogger("shirma.request")
    logger.addHandler(handler)
    try:
        client.post("/api/v1/anonymize?secret=in-query", json={"text": TEXT}, headers=AUTH)
        client.get(f"/unknown/{PHONE}")
    finally:
        logger.removeHandler(handler)

    first, second = map(json.loads, records)
    assert first.pop("duration_ms") >= 0
    assert first == {
        "event": "request",
        "method": "POST",
        "path": "/api/v1/anonymize",
        "status": 200,
        "user_id": token.user_id,
    }
    assert (second["path"], second["status"], second["user_id"]) == ("<unmatched>", 404, None)
    for secret in (PHONE, PERSON, TOKEN, "in-query"):
        assert secret not in "".join(records)


def test_request_log_has_session_user(app, client, make_user, login, capsys) -> None:
    user = make_user()
    login(user)
    client.get("/health")

    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (last["path"], last["user_id"]) == ("/health", user.id)
