"""Экраны сотрудника: обезличивание, проверка, восстановление, история."""

import json
import re
from html.parser import HTMLParser
from io import BytesIO
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import func, select

from shirma.documents import extract
from shirma.models import Document, TypeRule, db

PHONE = "+7 (999) 123-45-67"
PERSON = "Петров Иван"
TEXT = f"😀 Клиент {PERSON}\nтелефон {PHONE} <script>alert(1)</script>"
UNREADABLE_RECORD = (
    "Не удалось прочитать запись: таблица замен повреждена или изменён ключ шифрования."
)


class StubClient:
    def __init__(self) -> None:
        self.fail = False

    def chat(self, payload):
        if self.fail:
            raise TimeoutError
        content = json.dumps([{"type": "person", "value": PERSON}], ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


class Fields(HTMLParser):
    """Значения полей формы так, как их увидит браузер."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.values: dict[str, str] = {}
        self.feed(page)

    def handle_starttag(self, tag, attrs) -> None:
        attributes = dict(attrs)
        if tag == "input" and attributes.get("type") == "hidden":
            key = attributes.get("name") or attributes.get("id")
            self.values[key] = attributes.get("value", "")


@pytest.fixture
def model(app) -> StubClient:
    app.config["MODEL_CLIENT"] = StubClient()
    return app.config["MODEL_CLIENT"]


@pytest.fixture
def user(make_user, login):
    account = make_user(login="ivan")
    login(account)
    return account


def set_rule(data_type: str, action: str) -> None:
    db.session.get(TypeRule, data_type).action = action
    db.session.commit()


def document_count() -> int:
    return db.session.scalar(select(func.count(Document.id)))


def review(client, text: str = TEXT):
    return client.post("/analyze", data={"text": text})


def confirm(client, page: str, **changes):
    fields = Fields(page).values
    fields.update(changes)
    # Браузер отправляет переводы строк как \r\n.
    fields["text"] = fields["text"].replace("\n", "\r\n")
    return client.post("/anonymize", data=fields)


@pytest.mark.parametrize("path", ["/", "/restore", "/history"])
def test_pages_require_login(client, path) -> None:
    assert client.get(path).status_code == 302


@pytest.mark.parametrize("path", ["/", "/restore", "/history"])
def test_pages_are_not_cached(client, user, path) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"


def test_admin_link_only_for_admin(client, make_user, login) -> None:
    login(make_user(login="worker"))
    assert 'href="/admin/"' not in client.get("/").text

    client.post("/logout")
    login(make_user(login="boss", role="admin"))
    assert 'href="/admin/"' in client.get("/").text


def test_review_positions_count_unicode_characters(client, user, model) -> None:
    response = review(client, TEXT.replace("\n", "\r\n"))
    fields = Fields(response.text).values

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert fields["text"] == TEXT
    found = {fields["text"][s["start"] : s["end"]] for s in json.loads(fields["spans"])}
    assert found == {PERSON, PHONE}
    assert "<script>alert(1)" not in response.text
    assert "Заменить метками" in response.text
    assert document_count() == 0


def test_anonymize_restore_and_delete(client, user, model) -> None:
    result = confirm(client, review(client).text)

    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    anonymized = Fields(result.text).values["copy-source"]
    assert anonymized.startswith("😀 Клиент [ФИО_1]\nтелефон [ТЕЛЕФОН_1]")
    assert '<span class="tag">[ФИО_1]</span>' in result.text
    record = db.session.scalar(select(Document.id))

    restored = client.post(
        "/restore", data={"record": record, "text": "Добрый день, [ФИО_1]! [АДРЕС_7]"}
    )

    assert restored.status_code == 200
    assert restored.headers["Cache-Control"] == "no-store"
    assert f"Добрый день, {PERSON}!" in restored.text
    assert '<span class="tag">[ТЕЛЕФОН_1]</span>' in restored.text
    assert "Незнакомые метки" in restored.text

    history = client.get("/history")
    assert f"/history/{record}/delete" in history.text

    assert "Удалить запись?" in client.get(f"/history/{record}/delete").text
    assert document_count() == 1
    deleted = client.post(f"/history/{record}/delete", follow_redirects=True)
    assert "Запись удалена." in deleted.text
    assert document_count() == 0


def test_unchecked_finding_stays_in_text(client, user, model) -> None:
    page = review(client).text
    spans = json.loads(Fields(page).values["spans"])
    for span in spans:
        span["on"] = span["type"] != "person"

    result = confirm(client, page, spans=json.dumps(spans))

    anonymized = Fields(result.text).values["copy-source"]
    assert PERSON in anonymized
    assert PHONE not in anonymized


def test_foreign_record_is_not_visible(client, make_user, login, user, model) -> None:
    confirm(client, review(client).text)
    record = db.session.scalar(select(Document.id))
    client.post("/logout")
    login(make_user(login="petr"))

    assert f"/history/{record}/delete" not in client.get("/history").text
    assert client.get(f"/history/{record}/delete").status_code == 404
    assert client.post(f"/history/{record}/delete").status_code == 404
    response = client.post("/restore", data={"record": record, "text": "[ФИО_1]"})
    assert response.status_code == 404
    assert PERSON not in response.text
    assert document_count() == 1


def test_model_failure_is_announced(client, user, model) -> None:
    model.fail = True

    page = review(client).text

    assert "ФИО, адреса и организации не искались." in page
    assert "Получить без поиска ФИО" in page
    assert "Повторить поиск" in page
    assert Fields(page).values["model_proof"] == ""


def test_model_failure_with_model_block_offers_only_retry(client, user, model) -> None:
    model.fail = True
    set_rule("person", "block")

    response = review(client)

    assert response.status_code == 503
    assert "Повторить поиск" in response.text
    assert "Получить без поиска ФИО" not in response.text


def test_blocked_type_is_named(client, user, model) -> None:
    set_rule("phone", "block")

    response = review(client)

    assert response.status_code == 422
    assert "запрещённые данные (Телефон)" in response.text
    assert document_count() == 0


def test_blocked_manual_type_keeps_review(client, user, model) -> None:
    set_rule("card", "block")
    page = review(client).text
    spans = [{"start": 0, "end": 1, "type": "card", "on": True}]

    response = confirm(client, page, spans=json.dumps(spans))

    assert response.status_code == 422
    assert "Банковская карта" in response.text
    assert json.loads(Fields(response.text).values["spans"]) == spans
    assert document_count() == 0


@pytest.mark.parametrize(
    "spans",
    [
        "не json",
        "{}",
        '[{"start": 0, "end": 999, "type": "person"}]',
        '[{"start": 0, "end": 3, "type": []}]',
        '[{"start":0,"end":3,"type":"person"},{"start":2,"end":4,"type":"person"}]',
    ],
)
def test_bad_spans_are_rejected(client, user, spans) -> None:
    response = client.post("/anonymize", data={"text": TEXT, "spans": spans})

    assert response.status_code == 400
    assert document_count() == 0


def test_too_long_text(client, user, model) -> None:
    response = review(client, "а" * 20_001)

    assert response.status_code == 400
    assert "Текст слишком длинный." in response.text
    assert "20 001" in response.text


@pytest.mark.parametrize("csrf", [False, True])
def test_oversized_request_has_clear_message(app, client, user, csrf) -> None:
    app.config["WTF_CSRF_ENABLED"] = csrf
    app.config["MAX_CONTENT_LENGTH"] = 1024

    response = client.post(
        "/analyze",
        data={"file": (BytesIO(b"a" * 2048), "big.txt")},
    )

    assert response.status_code == 413
    assert "не больше 5 МБ" in response.text


def test_stale_page_keeps_text(app, client, user) -> None:
    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post("/analyze", data={"text": "черновик письма"})

    assert response.status_code == 400
    assert "Страница устарела." in response.text
    assert "черновик письма</textarea>" in response.text


def test_file_name_becomes_title(client, user, model) -> None:
    upload = (BytesIO(f"Клиент {PERSON}".encode()), "заявка.txt")
    page = client.post("/analyze", data={"file": upload}).text
    fields = Fields(page).values
    assert (fields["source"], fields["title"]) == ("txt", "заявка.txt")

    confirm(client, page)

    assert db.session.scalar(select(Document.source)) == "txt"
    assert "заявка.txt" in client.get("/history").text


def test_file_error_is_shown(client, user, monkeypatch) -> None:
    def fail(filename: str, data: bytes) -> str:
        raise extract.ExtractError("В этом PDF нет текста, похоже на скан.")

    monkeypatch.setattr(extract, "extract_text", fail)

    response = client.post("/analyze", data={"file": (BytesIO(b"%PDF"), "scan.pdf")})

    assert response.status_code == 400
    assert "похоже на скан" in response.text


def test_templates_and_scripts_avoid_unsafe_html(app) -> None:
    root = app.root_path
    for name in ("static/app.js", "static/theme.js"):
        with open(f"{root}/{name}", encoding="utf-8") as source:
            assert "innerHTML" not in source.read()
    for name in app.jinja_env.list_templates():
        template = app.jinja_env.loader.get_source(app.jinja_env, name)[0]
        assert not re.search(r"\|\s*safe\b", template), name


@pytest.mark.parametrize("forged", [{"model_status": "ok"}, {"model_proof": "ok"}])
def test_forged_model_status_does_not_bypass_block(client, user, model, forged) -> None:
    model.fail = True
    set_rule("person", "block")

    response = client.post("/anonymize", data={"text": TEXT, "spans": "[]", **forged})

    assert response.status_code == 503
    assert "copy-source" not in response.text
    assert document_count() == 0


def test_model_proof_does_not_fit_another_text(client, user, model) -> None:
    page = review(client).text
    set_rule("person", "block")

    response = confirm(client, page, text="Другой клиент Сидоров", spans="[]")

    assert response.status_code == 503
    assert document_count() == 0


def test_model_proof_does_not_fit_another_user(client, user, model, make_user, login) -> None:
    page = review(client).text
    client.post("/logout")
    login(make_user(login="petr"))
    set_rule("person", "block")

    response = confirm(client, page, spans="[]")

    assert response.status_code == 503
    assert document_count() == 0


def test_successful_search_passes_model_block(client, user, model) -> None:
    # Модель ответила, ФИО в этом тексте нет: запрет не мешает получить результат.
    set_rule("person", "block")
    page = review(client, f"Первая строка\x00\nтелефон {PHONE}").text

    response = confirm(client, page)

    assert response.status_code == 200
    assert db.session.scalar(select(Document.model_status)) == "ok"


@pytest.mark.parametrize("damage", ["key", "table"])
def test_unreadable_record_is_explained(app, client, user, model, damage) -> None:
    confirm(client, review(client).text)
    document = db.session.scalar(select(Document))
    assert UNREADABLE_RECORD not in client.get("/history").text
    if damage == "key":
        app.config["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    else:
        document.mapping_encrypted = b"broken"
        db.session.commit()

    restored = client.post("/restore", data={"record": document.id, "text": "[ФИО_1]"})
    history = client.get("/history")

    assert restored.status_code == 409
    assert UNREADABLE_RECORD in restored.text
    assert history.status_code == 200
    assert UNREADABLE_RECORD in history.text
    assert f"/history/{document.id}/delete" in history.text
