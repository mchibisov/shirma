"""Интеграционные тесты analyze, anonymize, restore, истории и удаления."""

import json
import logging
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import func, select
from werkzeug.exceptions import NotFound

from shirma.crypto import Cipher
from shirma.documents.service import (
    BlockedTypeError,
    DocumentNotFoundError,
    InvalidSpanError,
    ModelUnavailableError,
    TextTooLongError,
    analyze,
    anonymize,
    delete_document,
    list_history,
    restore,
)
from shirma.models import AuditLog, DetectionStat, Document, SecretTerm, TypeRule, db
from shirma.spans import Span

PHONE = "+7 (999) 123-45-67"
PERSON = "Петров Иван"


class StubClient:
    """Заглушка GigaChat без сети."""

    def __init__(
        self,
        fragments: list[dict[str, str]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.fragments = fragments or []
        self.error = error
        self.calls = 0
        self.user_message: Any = None

    def chat(self, payload):
        self.calls += 1
        self.user_message = payload.messages[1].content
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(self.fragments, ensure_ascii=False))
                )
            ]
        )


def _set_rule(data_type: str, action: str) -> None:
    rule = db.session.get(TypeRule, data_type)
    assert rule is not None
    rule.action = action
    db.session.commit()


def _add_term(term: str, user) -> None:
    db.session.add(SecretTerm(term=term, created_by=user.id))
    db.session.commit()


def _document_count() -> int:
    return int(db.session.scalar(select(func.count(Document.id))) or 0)


def test_analyze_combines_patterns_and_model(app) -> None:
    client = StubClient([{"type": "person", "value": PERSON}])

    result = analyze(f"{PERSON}, тел. {PHONE}\r\nПисьмо", client)

    assert "\r" not in result.text
    assert result.model_status == "ok"
    assert [(span.type, span.value) for span in result.spans] == [
        ("person", PERSON),
        ("phone", PHONE),
    ]
    assert PHONE not in client.user_message
    assert "[ТЕЛЕФОН_1]" in client.user_message


def test_analyze_does_not_persist_text(app) -> None:
    analyze(f"тел. {PHONE}", StubClient([]))

    assert _document_count() == 0


def test_analyze_blocks_local_type_before_model(app) -> None:
    _set_rule("phone", "block")
    client = StubClient([])

    with pytest.raises(BlockedTypeError) as error:
        analyze(f"тел. {PHONE}", client)

    assert "ТЕЛЕФОН" in str(error.value)
    assert client.calls == 0


def test_analyze_blocks_model_type_found_by_model(app) -> None:
    _set_rule("person", "block")
    client = StubClient([{"type": "person", "value": PERSON}])

    with pytest.raises(BlockedTypeError) as error:
        analyze(PERSON, client)

    assert "ФИО" in str(error.value)


def test_analyze_model_failure_with_model_block_gives_no_result(app) -> None:
    _set_rule("person", "block")
    client = StubClient(error=TimeoutError())

    with pytest.raises(ModelUnavailableError) as error:
        analyze("Иванов Иван", client)

    assert "ФИО" in str(error.value)
    assert client.calls == 1


def test_analyze_model_failure_without_block_warns(app) -> None:
    client = StubClient(error=TimeoutError())

    result = analyze(f"тел. {PHONE}", client)

    assert result.model_status == "failed"
    assert [(span.type, span.value) for span in result.spans] == [("phone", PHONE)]
    assert result.warnings


def test_analyze_skip_removes_type_from_result_but_hides_it_from_model(app) -> None:
    _set_rule("phone", "skip")
    client = StubClient([])

    result = analyze(f"тел. {PHONE}", client)

    assert result.spans == []
    assert PHONE not in client.user_message
    assert "[ТЕЛЕФОН_1]" in client.user_message


def test_analyze_finds_dictionary_term(app, make_user) -> None:
    user = make_user()
    _add_term("Орион", user)

    result = analyze("Проект Орион готов", StubClient([]))

    assert [(span.type, span.value) for span in result.spans] == [("secret", "Орион")]


def test_analyze_positions_are_unicode(app) -> None:
    client = StubClient([{"type": "person", "value": PERSON}])

    result = analyze(f"🙂 {PERSON}", client)

    assert [(span.start, span.end) for span in result.spans] == [(2, 13)]


def test_analyze_rejects_too_long_text(app) -> None:
    with pytest.raises(TextTooLongError):
        analyze("а" * 20_001, StubClient([]))


def test_anonymize_saves_encrypted_record_and_restores(app, make_user) -> None:
    user = make_user()
    source = f"{PERSON}, тел. {PHONE}"
    analyzed = analyze(source, StubClient([{"type": "person", "value": PERSON}]))

    result = anonymize(analyzed.text, analyzed.spans, user.id, model_status="ok")

    assert result.text == "[ФИО_1], тел. [ТЕЛЕФОН_1]"
    assert result.found == {"person": 1, "phone": 1}
    assert result.warnings == []
    document = db.session.get(Document, result.document_id)
    assert document is not None
    cipher = Cipher(app.config["ENCRYPTION_KEY"])
    assert cipher.decrypt(document.anonymized_text_encrypted) == result.text
    blob = (
        document.title_encrypted + document.anonymized_text_encrypted + document.mapping_encrypted
    )
    assert PERSON.encode() not in blob
    assert PHONE.encode() not in blob

    stats = list(
        db.session.scalars(
            select(DetectionStat).where(DetectionStat.document_id == result.document_id)
        )
    )
    assert {(row.data_type, row.count) for row in stats} == {("person", 1), ("phone", 1)}
    assert (
        db.session.scalar(
            select(AuditLog.action).where(
                AuditLog.user_id == user.id, AuditLog.action == "anonymize"
            )
        )
        == "anonymize"
    )

    restored = restore(
        result.document_id,
        "Здравствуйте, [ФИО_1]! Перезвоним по [ТЕЛЕФОН_1].",
        user.id,
    )
    assert restored.text == f"Здравствуйте, {PERSON}! Перезвоним по {PHONE}."
    assert restored.missing == []
    assert restored.unknown == []


def test_anonymize_blocked_local_type_creates_nothing(app, make_user) -> None:
    user = make_user()
    _set_rule("phone", "block")

    with pytest.raises(BlockedTypeError):
        anonymize(PHONE, [Span(0, len(PHONE), "phone", PHONE, "manual")], user.id)

    assert _document_count() == 0


def test_anonymize_blocked_selected_manual_creates_nothing(app, make_user) -> None:
    user = make_user()
    _set_rule("phone", "block")

    with pytest.raises(BlockedTypeError):
        anonymize("abc", [Span(0, 3, "phone", "abc", "manual")], user.id)

    assert _document_count() == 0


def test_anonymize_model_failure_with_model_block_creates_nothing(app, make_user) -> None:
    user = make_user()
    _set_rule("person", "block")

    with pytest.raises(ModelUnavailableError):
        anonymize(
            "abc",
            [Span(0, 3, "other", "abc", "manual")],
            user.id,
            model_status="failed",
        )

    assert _document_count() == 0


def test_anonymize_skip_keeps_value(app, make_user) -> None:
    user = make_user()
    _set_rule("phone", "skip")

    result = anonymize(
        f"тел. {PHONE}",
        [Span(5, 5 + len(PHONE), "phone", PHONE, "manual")],
        user.id,
        model_status="ok",
    )

    assert result.text == f"тел. {PHONE}"
    assert result.found == {}
    assert _document_count() == 1
    stats = db.session.scalar(
        select(func.count(DetectionStat.id)).where(DetectionStat.document_id == result.document_id)
    )
    assert stats == 0


def test_anonymize_accepts_only_start_end_and_type(app, make_user) -> None:
    user = make_user()

    result = anonymize(
        "abc",
        [{"start": 0, "end": 3, "type": "email"}],
        user.id,
        model_status="ok",
    )

    assert result.text == "[EMAIL_1]"
    assert result.found == {"email": 1}


def test_anonymize_other_is_always_masked(app, make_user) -> None:
    user = make_user()

    result = anonymize(
        "abcde",
        [Span(0, 5, "other", "abcde", "manual")],
        user.id,
        model_status="ok",
    )

    assert result.text == "[ДРУГОЕ_1]"
    assert result.found == {"other": 1}


def test_anonymize_rejects_bad_bounds_and_overlaps(app, make_user) -> None:
    user = make_user()

    with pytest.raises(InvalidSpanError):
        anonymize("abc", [Span(0, 10, "phone", "abc", "manual")], user.id)
    with pytest.raises(InvalidSpanError):
        anonymize(
            "abcdef",
            [
                Span(0, 4, "phone", "abcd", "manual"),
                Span(2, 6, "email", "cdef", "manual"),
            ],
            user.id,
        )

    assert _document_count() == 0


def test_anonymize_uses_filename_as_title_and_api_source(app, make_user) -> None:
    user = make_user()

    result = anonymize(
        "abcde",
        [Span(0, 5, "other", "abcde", "manual")],
        user.id,
        title="договор.docx",
        source="api",
    )

    document = db.session.get(Document, result.document_id)
    assert document is not None
    assert document.source == "api"
    assert list_history(user.id)[0].title == "договор.docx"


def test_anonymize_writes_no_model_audit_on_failure(app, make_user) -> None:
    user = make_user()

    result = anonymize(
        f"тел. {PHONE}",
        [Span(5, 5 + len(PHONE), "phone", PHONE, "manual")],
        user.id,
        model_status="failed",
    )

    action = db.session.scalar(
        select(AuditLog.action).where(
            AuditLog.user_id == user.id, AuditLog.action == "anonymize_no_model"
        )
    )
    assert action == "anonymize_no_model"
    assert result.warnings


def test_restore_foreign_document_is_not_found(app, make_user) -> None:
    owner = make_user(login="owner")
    stranger = make_user(login="stranger")
    result = anonymize(
        "abcde",
        [Span(0, 5, "other", "abcde", "manual")],
        owner.id,
        model_status="ok",
    )

    with pytest.raises(DocumentNotFoundError):
        restore(result.document_id, "[ДРУГОЕ_1]", stranger.id)
    with pytest.raises(NotFound):
        restore(result.document_id, "[ДРУГОЕ_1]", stranger.id)


def test_delete_foreign_document_is_not_found(app, make_user) -> None:
    owner = make_user(login="owner")
    stranger = make_user(login="stranger")
    result = anonymize(
        "abcde",
        [Span(0, 5, "other", "abcde", "manual")],
        owner.id,
        model_status="ok",
    )

    with pytest.raises(DocumentNotFoundError):
        delete_document(result.document_id, stranger.id)

    assert db.session.get(Document, result.document_id) is not None


def test_delete_removes_document_and_keeps_stats(app, make_user) -> None:
    user = make_user()
    result = anonymize(
        f"тел. {PHONE}",
        [Span(5, 5 + len(PHONE), "phone", PHONE, "manual")],
        user.id,
        model_status="ok",
    )
    stat = db.session.scalar(
        select(DetectionStat).where(DetectionStat.document_id == result.document_id)
    )

    delete_document(result.document_id, user.id)

    assert db.session.get(Document, result.document_id) is None
    stored_stat = db.session.get(DetectionStat, stat.id)
    assert stored_stat is not None
    assert stored_stat.document_id is None
    assert (
        db.session.scalar(
            select(AuditLog.action).where(
                AuditLog.user_id == user.id, AuditLog.action == "document_deleted"
            )
        )
        == "document_deleted"
    )


def test_history_shows_only_own_records(app, make_user) -> None:
    owner = make_user(login="owner")
    stranger = make_user(login="stranger")
    anonymize(
        "abcde",
        [Span(0, 5, "other", "abcde", "manual")],
        owner.id,
        title="моя запись",
    )
    anonymize(
        "fghij",
        [Span(0, 5, "other", "fghij", "manual")],
        stranger.id,
        title="чужая запись",
    )

    own = list_history(owner.id)
    other = list_history(stranger.id)

    assert [item.title for item in own] == ["моя запись"]
    assert [item.title for item in other] == ["чужая запись"]
    assert own[0].document_id != other[0].document_id
    assert own[0].found == {"other": 1}


def test_history_limit(app, make_user) -> None:
    user = make_user()
    for title in ("первая", "вторая"):
        anonymize(
            "abcde",
            [Span(0, 5, "other", "abcde", "manual")],
            user.id,
            title=title,
        )

    assert [item.title for item in list_history(user.id, limit=1)] == ["вторая"]


def test_restore_reports_missing_and_unknown(app, make_user) -> None:
    user = make_user()
    result = anonymize(
        "abcde",
        [Span(0, 5, "other", "abcde", "manual")],
        user.id,
    )

    restored = restore(result.document_id, "[ДРУГОЕ_1] [ФИО_1]", user.id)
    missing = restore(result.document_id, "", user.id)

    assert restored.text == "abcde [ФИО_1]"
    assert restored.missing == []
    assert restored.unknown == ["[ФИО_1]"]
    assert missing.missing == ["[ДРУГОЕ_1]"]


def test_values_do_not_reach_logs(app, make_user, caplog) -> None:
    user = make_user()
    with caplog.at_level(logging.DEBUG):
        analyzed = analyze(
            f"{PERSON}, тел. {PHONE}",
            StubClient([{"type": "person", "value": PERSON}]),
        )
        anonymize(analyzed.text, analyzed.spans, user.id, model_status="ok")
        restore(
            list_history(user.id)[0].document_id,
            "[ФИО_1] [ТЕЛЕФОН_1]",
            user.id,
        )

    assert PERSON not in caplog.text
    assert PHONE not in caplog.text
