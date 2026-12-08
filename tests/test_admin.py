"""Админка: доступ, CSRF, правила, словарь, пользователи, токены, статистика."""

import ast
import hashlib
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from werkzeug.security import check_password_hash

from shirma.documents.service import BlockedTypeError, anonymize
from shirma.models import (
    ApiToken,
    AuditLog,
    DetectionStat,
    Document,
    SecretTerm,
    TypeRule,
    User,
    db,
)

PAGES = ["/admin/", "/admin/dictionary", "/admin/users", "/admin/tokens", "/admin/stats"]
TEMPORARY = "temporary-password"


@pytest.fixture
def admin(make_user, login) -> User:
    user = make_user(login="boss", role="admin")
    login(user)
    return user


def _post_urls(app) -> list[str]:
    return [
        re.sub(r"<int:\w+>", "1", rule.rule)
        for rule in app.url_map.iter_rules()
        if rule.endpoint.startswith("admin.") and "POST" in rule.methods
    ]


def _rules_form(**changes: str) -> dict[str, str]:
    form = {rule.data_type: rule.action for rule in db.session.scalars(select(TypeRule))}
    return form | changes


def _as_other(app, client, method: str, url: str, **kwargs):
    """Запрос другого клиента: у фикстуры общий ``g``, а в нём кэш ``current_user``."""
    with app.app_context():
        return client.open(url, method=method, **kwargs)


def _count(model) -> int:
    return db.session.scalar(select(func.count()).select_from(model))


def test_employee_gets_403_everywhere(app, client, make_user, login) -> None:
    login(make_user(login="worker"))

    for url in PAGES:
        assert client.get(url).status_code == 403, url
    assert len(_post_urls(app)) >= 9
    for url in _post_urls(app):
        assert client.post(url).status_code == 403, url


def test_anonymous_is_sent_to_login(app, client) -> None:
    for url in PAGES:
        assert "/login" in client.get(url).headers["Location"], url
    for url in _post_urls(app):
        assert "/login" in client.post(url).headers["Location"], url


def test_pages_open_for_admin_and_are_not_cached(client, admin) -> None:
    for url in PAGES:
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["Cache-Control"] == "no-store"


def test_every_post_requires_csrf(app, client, admin) -> None:
    app.config["WTF_CSRF_ENABLED"] = True

    for url in _post_urls(app):
        assert client.post(url).status_code == 400, url


def test_every_form_carries_csrf_token(app, client, admin, make_user) -> None:
    make_user(login="worker")
    client.post("/admin/dictionary", data={"term": "Орион"})
    client.post("/admin/tokens", data={"name": "бот"})
    app.config["WTF_CSRF_ENABLED"] = True

    for url in PAGES:
        page = client.get(url).text
        assert page.count('method="post"') == page.count('name="csrf_token"'), url


def test_csrf_token_from_page_is_accepted(app, client, admin) -> None:
    app.config["WTF_CSRF_ENABLED"] = True
    page = client.get("/admin/dictionary").text
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)

    response = client.post("/admin/dictionary", data={"term": "Орион", "csrf_token": token})

    assert response.status_code == 302
    assert _count(SecretTerm) == 1


def test_rules_apply_from_next_request(client, admin) -> None:
    response = client.post("/admin/rules", data=_rules_form(email="block"))

    assert response.status_code == 302
    assert db.session.get(TypeRule, "email").action == "block"
    with pytest.raises(BlockedTypeError):
        anonymize("test@example.com", [], admin.id)


def test_invalid_rule_changes_nothing(client, admin) -> None:
    response = client.post("/admin/rules", data=_rules_form(person="block", email="nonsense"))

    assert response.status_code == 400
    assert db.session.get(TypeRule, "person").action == "mask"


@pytest.mark.parametrize("duplicate", ["проект орион", "ПРОЕКТ   ОРИОН ", "Проект Орион"])
def test_dictionary_rejects_duplicate_ignoring_case(client, admin, duplicate: str) -> None:
    client.post("/admin/dictionary", data={"term": "Проект Орион"})

    response = client.post("/admin/dictionary", data={"term": duplicate}, follow_redirects=True)

    assert "уже есть в словаре" in response.text
    assert _count(SecretTerm) == 1


@pytest.mark.parametrize("term", ["", "   ", "я" * 201])
def test_dictionary_rejects_empty_and_long(client, admin, term: str) -> None:
    client.post("/admin/dictionary", data={"term": term})

    assert _count(SecretTerm) == 0


def test_dictionary_add_and_delete(client, admin) -> None:
    client.post("/admin/dictionary", data={"term": "<b>Орион</b>"})
    term = db.session.scalar(select(SecretTerm))
    page = client.get("/admin/dictionary").text

    assert term.created_by == admin.id
    assert "&lt;b&gt;Орион" in page
    client.post(f"/admin/dictionary/{term.id}/delete")
    assert _count(SecretTerm) == 0


def test_created_user_must_change_temporary_password(app, client, admin) -> None:
    client.post("/admin/users", data={"login": "newbie", "password": TEMPORARY, "role": "employee"})

    user = db.session.scalar(select(User).where(User.login == "newbie"))
    assert user.must_change_password is True
    assert user.is_active is True
    assert user.role == "employee"
    assert check_password_hash(user.password_hash, TEMPORARY)
    credentials = {"login": "newbie", "password": TEMPORARY}
    response = _as_other(app, app.test_client(), "POST", "/login", data=credentials)
    assert response.headers["Location"].endswith("/change-password")


@pytest.mark.parametrize(
    "data",
    [
        {"login": "BOSS", "password": TEMPORARY, "role": "employee"},
        {"login": "newbie", "password": "short", "role": "employee"},
        {"login": "newbie", "password": " " * 12, "role": "employee"},
        {"login": "  ", "password": TEMPORARY, "role": "employee"},
        {"login": "newbie", "password": TEMPORARY, "role": "root"},
    ],
)
def test_invalid_user_is_not_created(client, admin, data: dict[str, str]) -> None:
    client.post("/admin/users", data=data)

    assert _count(User) == 1


def test_disable_closes_session_and_enable_restores(app, client, admin, make_user) -> None:
    worker = make_user(login="worker")
    worker_client = app.test_client()
    credentials = {"login": "worker", "password": "test-password"}
    _as_other(app, worker_client, "POST", "/login", data=credentials)
    assert _as_other(app, worker_client, "GET", "/").status_code == 200

    client.post(f"/admin/users/{worker.id}/disable")

    assert _as_other(app, worker_client, "GET", "/").status_code == 302
    refused = _as_other(app, app.test_client(), "POST", "/login", data=credentials)
    assert refused.status_code == 200
    client.post(f"/admin/users/{worker.id}/enable")
    accepted = _as_other(app, app.test_client(), "POST", "/login", data=credentials)
    assert accepted.status_code == 302


def test_admin_cannot_disable_himself(client, admin) -> None:
    response = client.post(f"/admin/users/{admin.id}/disable", follow_redirects=True)

    assert "Нельзя отключить самого себя" in response.text
    assert db.session.get(User, admin.id).is_active is True
    assert f"/admin/users/{admin.id}/disable" not in response.text


def test_reset_password_is_audited(client, admin, make_user) -> None:
    worker = make_user(login="worker")

    client.post(f"/admin/users/{worker.id}/reset-password", data={"password": TEMPORARY})

    stored = db.session.get(User, worker.id)
    assert stored.must_change_password is True
    assert check_password_hash(stored.password_hash, TEMPORARY)
    entry = db.session.scalar(select(AuditLog).where(AuditLog.action == "password_reset"))
    assert (entry.user_id, entry.target_user_id) == (admin.id, worker.id)


def test_rejected_reset_changes_nothing(client, admin, make_user) -> None:
    worker = make_user(login="worker")
    hashes = (worker.password_hash, admin.password_hash)

    client.post(f"/admin/users/{worker.id}/reset-password", data={"password": "short"})
    client.post(f"/admin/users/{admin.id}/reset-password", data={"password": TEMPORARY})

    assert (
        db.session.get(User, worker.id).password_hash,
        db.session.get(User, admin.id).password_hash,
    ) == hashes
    assert db.session.scalar(select(AuditLog).where(AuditLog.action == "password_reset")) is None


def test_token_is_shown_once_and_stored_as_hash(client, admin) -> None:
    response = client.post("/admin/tokens", data={"name": "Бот поддержки"})

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    token = re.search(r"shirma_[\w-]{43}", response.text).group()
    stored = db.session.scalar(select(ApiToken))
    assert stored.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert stored.user_id == admin.id
    page = client.get("/admin/tokens").text
    assert token not in page
    assert stored.token_hash not in page
    with client.session_transaction() as session:
        assert token not in str(dict(session))


def test_token_revoke_keeps_first_date(client, admin) -> None:
    client.post("/admin/tokens", data={"name": "бот"})
    token_id = db.session.scalar(select(ApiToken.id))

    client.post(f"/admin/tokens/{token_id}/revoke")
    first = db.session.get(ApiToken, token_id).revoked_at
    client.post(f"/admin/tokens/{token_id}/revoke")

    assert first is not None
    assert db.session.get(ApiToken, token_id).revoked_at == first
    assert "отозван" in client.get("/admin/tokens").text


@pytest.mark.parametrize("url", ["/admin/users/999/disable", "/admin/tokens/999/revoke"])
def test_unknown_id_gives_404(client, admin, url: str) -> None:
    assert client.post(url).status_code == 404


def test_stats_show_counts_without_values(client, admin, make_user) -> None:
    worker = make_user(login="worker")
    text = "Секретный отчёт: test@example.com"
    start = text.index("test@")
    anonymize(
        text,
        [{"start": start, "end": len(text), "type": "email"}],
        worker.id,
        title="Чужой заголовок",
    )
    db.session.add(
        DetectionStat(
            user_id=worker.id,
            data_type="phone",
            count=77,
            created_at=datetime.now(UTC) - timedelta(days=31),
        )
    )
    db.session.commit()

    page = client.get("/admin/stats").text

    assert "Записей: 1, находок: 1, запросов без GigaChat: 1." in page
    assert "Email" in page
    assert "77" not in page
    assert _count(Document) == 1
    for url in PAGES:
        body = client.get(url).text
        for secret in ("test@example.com", "Секретный отчёт", "Чужой заголовок"):
            assert secret not in body, url


def test_admin_does_not_import_documents_or_crypto() -> None:
    root = Path(__file__).resolve().parent.parent / "shirma" / "admin"
    allowed = ("shirma.admin", "shirma.auth", "shirma.models", "shirma.spans")
    for path in root.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                assert not name.startswith("shirma") or name.startswith(allowed), name
