"""analyze, anonymize, restore, история, удаление."""

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

from flask import current_app
from sqlalchemy import select
from werkzeug.exceptions import NotFound

from shirma.crypto import Cipher, CryptoError
from shirma.detection.dictionary import find_terms
from shirma.detection.gigachat import MODEL_TYPES, ChatClient, ModelStatus
from shirma.detection.merge import detect
from shirma.detection.patterns import find_patterns
from shirma.masking import mask_spans, restore_text
from shirma.models import AuditLog, DetectionStat, Document, SecretTerm, TypeRule, db
from shirma.spans import DATA_TYPES, LABELS, Span

MAX_TEXT_LENGTH: Final = 20_000
MODEL_BLOCK_MESSAGE: Final = (
    "GigaChat недоступен или ответ не разобран, а для ФИО, адресов или организаций "
    "в правилах стоит запрет. Повторите поиск."
)
SKIPPED_WARNING: Final = (
    "Результат получен только по шаблонам и словарю: GigaChat недоступен или ответ не разобран."
)
DAMAGED_RECORD_MESSAGE: Final = (
    "Не удалось прочитать запись: таблица замен повреждена или изменён ключ шифрования."
)
SOURCES: Final = frozenset({"text", "txt", "docx", "pdf", "api"})


class DocumentError(Exception):
    """Ошибка сценария работы с записью."""


class TextTooLongError(DocumentError):
    """Текст длиннее допустимого."""


class InvalidSpanError(DocumentError):
    """Границы или типы присланных находок некорректны."""


class BlockedTypeError(DocumentError):
    """Правило типа данных запрещает выдавать результат."""

    def __init__(self, data_types: Iterable[str]) -> None:
        self.data_types = tuple(sorted(set(data_types)))
        self.labels = tuple(LABELS.get(item, item) for item in self.data_types)
        super().__init__("Запрещено передавать данные типа: " + ", ".join(self.labels))


class ModelUnavailableError(DocumentError):
    """Модель недоступна, а для её типов стоит запрет."""

    def __init__(self, data_types: Iterable[str]) -> None:
        self.data_types = tuple(sorted(set(data_types)))
        self.labels = tuple(LABELS.get(item, item) for item in self.data_types)
        super().__init__(MODEL_BLOCK_MESSAGE + " Запрещённые типы: " + ", ".join(self.labels) + ".")


class DamagedRecordError(DocumentError):
    """Таблицу замен нельзя расшифровать или разобрать."""

    def __init__(self) -> None:
        super().__init__(DAMAGED_RECORD_MESSAGE)


class DocumentNotFoundError(NotFound):
    """Запись не найдена или принадлежит другому пользователю."""

    def __init__(self) -> None:
        super().__init__(description="Запись не найдена")


@dataclass(frozen=True, slots=True)
class AnalyzeResult:
    """Находки по исходному тексту и статус модели."""

    text: str
    spans: list[Span]
    model_status: ModelStatus
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AnonymizeResult:
    """Сохранённая запись и обезличенный текст."""

    document_id: int
    text: str
    found: dict[str, int]
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class RestoreResult:
    """Восстановленный текст и сведения о метках."""

    text: str
    missing: list[str]
    unknown: list[str]


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """Строка истории без значений из таблицы замен."""

    document_id: int
    title: str
    source: str
    model_status: str
    created_at: datetime
    found: dict[str, int]
    readable: bool


def normalize_text(text: str) -> str:
    """Привести переводы строк к ``\\n``."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _cipher(key: str | None = None) -> Cipher:
    return Cipher(key or current_app.config["ENCRYPTION_KEY"])


def _rules() -> dict[str, str]:
    return {rule.data_type: rule.action for rule in db.session.scalars(select(TypeRule))}


def _terms() -> list[str]:
    return list(db.session.scalars(select(SecretTerm.term)))


def _action(rules: dict[str, str], data_type: str) -> str:
    return rules.get(data_type, "mask")


def _local_spans(text: str, terms: Iterable[str]) -> list[Span]:
    return [*find_patterns(text), *find_terms(text, terms)]


def _raise_for_blocked(spans: Iterable[Span], rules: dict[str, str]) -> None:
    blocked = {span.type for span in spans if _action(rules, span.type) == "block"}
    if blocked:
        raise BlockedTypeError(blocked)


def _model_blocked(rules: dict[str, str]) -> set[str]:
    return {data_type for data_type in MODEL_TYPES if _action(rules, data_type) == "block"}


def _span_field(span: Span | Mapping[str, object], name: str, default: object = None) -> object:
    if isinstance(span, Mapping):
        return span.get(name, default)
    return getattr(span, name, default)


def _selected_spans(text: str, spans: Iterable[Span | Mapping[str, object]]) -> list[Span]:
    """Проверить присланные границы и взять значения из текста."""

    def order(span: Span | Mapping[str, object]) -> tuple[int, int]:
        start = _span_field(span, "start", -1)
        end = _span_field(span, "end", -1)
        return (
            start if isinstance(start, int) else -1,
            end if isinstance(end, int) else -1,
        )

    ordered = sorted(spans, key=order)
    result: list[Span] = []
    last_end = -1
    for span in ordered:
        start = _span_field(span, "start")
        end = _span_field(span, "end")
        data_type = _span_field(span, "type")
        if (
            not isinstance(start, int)
            or not isinstance(end, int)
            or not isinstance(data_type, str)
            or start < 0
            or end > len(text)
            or end <= start
        ):
            raise InvalidSpanError("Некорректные границы находки")
        if start < last_end:
            raise InvalidSpanError("Находки пересекаются")
        if data_type not in DATA_TYPES:
            raise InvalidSpanError("Неизвестный тип данных")
        source = _span_field(span, "source", "manual")
        result.append(
            Span(
                start,
                end,
                data_type,
                text[start:end],
                source if isinstance(source, str) else "manual",
            )
        )
        last_end = end
    return result


def _normalize_status(model_status: str | None) -> ModelStatus:
    return "ok" if model_status == "ok" else "failed"


def _check_length(text: str) -> str:
    if len(text) > MAX_TEXT_LENGTH:
        raise TextTooLongError(f"Текст длиннее {MAX_TEXT_LENGTH} знаков")
    return text


def analyze(text: str, client: ChatClient) -> AnalyzeResult:
    """Найти данные по шаблонам, словарю и с помощью GigaChat.

    Запрещённый тип не отдаёт результат. Если модель недоступна,
    а для её типов стоит запрет, результат тоже не отдаётся.
    """
    text = _check_length(normalize_text(text))
    rules = _rules()
    terms = _terms()
    _raise_for_blocked(_local_spans(text, terms), rules)

    result = detect(text, terms, client)
    if result.model_status == "failed":
        blocked = _model_blocked(rules)
        if blocked:
            raise ModelUnavailableError(blocked)
    _raise_for_blocked(result.spans, rules)

    visible = [span for span in result.spans if _action(rules, span.type) != "skip"]
    warnings = [SKIPPED_WARNING] if result.model_status == "failed" else []
    return AnalyzeResult(text, visible, result.model_status, warnings)


def anonymize(
    text: str,
    spans: Iterable[Span | Mapping[str, object]],
    user_id: int,
    *,
    model_status: str | None = "failed",
    source: str = "text",
    title: str | None = None,
    key: str | None = None,
) -> AnonymizeResult:
    """Заменить выбранные находки метками и сохранить запись.

    Исходный текст не сохраняется. Значения попадают только в шифрованные
    поля записи. При запрещённом типе запись не создаётся.
    """
    if source not in SOURCES:
        raise ValueError("Неизвестный источник записи")
    text = _check_length(normalize_text(text))
    status = _normalize_status(model_status)
    rules = _rules()
    selected = _selected_spans(text, spans)

    _raise_for_blocked(_local_spans(text, _terms()), rules)
    _raise_for_blocked(selected, rules)
    if status == "failed":
        blocked = _model_blocked(rules)
        if blocked:
            raise ModelUnavailableError(blocked)

    to_mask = [span for span in selected if _action(rules, span.type) != "skip"]
    anonymized, mapping = mask_spans(text, to_mask)
    found = dict(Counter(span.type for span in to_mask))
    warnings = [SKIPPED_WARNING] if status == "failed" else []
    cipher = _cipher(key)
    title_value = (title or "").strip() or _default_title(anonymized)

    document = Document(
        user_id=user_id,
        title_encrypted=cipher.encrypt(title_value),
        source=source,
        anonymized_text_encrypted=cipher.encrypt(anonymized),
        mapping_encrypted=cipher.encrypt(
            json.dumps(mapping, ensure_ascii=False, separators=(",", ":"))
        ),
        model_status=status,
    )
    action = "anonymize" if status == "ok" else "anonymize_no_model"

    try:
        db.session.add(document)
        db.session.flush()
        for data_type, count in found.items():
            db.session.add(
                DetectionStat(
                    user_id=user_id,
                    document_id=document.id,
                    data_type=data_type,
                    count=count,
                )
            )
        db.session.add(AuditLog(user_id=user_id, action=action))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return AnonymizeResult(document.id, anonymized, found, warnings)


def _get_document(document_id: int, user_id: int) -> Document:
    document = db.session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None:
        raise DocumentNotFoundError()
    return document


def _load_mapping(document: Document, cipher: Cipher) -> dict[str, str]:
    try:
        raw = json.loads(cipher.decrypt(document.mapping_encrypted))
    except (CryptoError, json.JSONDecodeError) as exc:
        raise DamagedRecordError() from exc
    if not isinstance(raw, dict):
        raise DamagedRecordError()
    mapping: dict[str, str] = {}
    for label, value in raw.items():
        if not isinstance(label, str) or not isinstance(value, str):
            raise DamagedRecordError()
        mapping[label] = value
    return mapping


def _is_readable(document: Document, cipher: Cipher) -> bool:
    try:
        _load_mapping(document, cipher)
    except DamagedRecordError:
        return False
    return True


def restore(
    document_id: int,
    text: str,
    user_id: int,
    *,
    key: str | None = None,
) -> RestoreResult:
    """Подставить значения из своей записи в ответ нейросети."""
    document = _get_document(document_id, user_id)
    mapping = _load_mapping(document, _cipher(key))
    restored, missing, unknown = restore_text(normalize_text(text), mapping)
    return RestoreResult(restored, missing, unknown)


def list_history(user_id: int, *, limit: int | None = None) -> list[HistoryEntry]:
    """Свои записи от новых к старым. Таблица замен только проверяется на читаемость."""
    statement = (
        select(Document)
        .where(Document.user_id == user_id)
        .order_by(Document.created_at.desc(), Document.id.desc())
    )
    if limit is not None:
        statement = statement.limit(limit)
    documents = list(db.session.scalars(statement))
    if not documents:
        return []

    ids = [document.id for document in documents]
    rows = db.session.execute(
        select(DetectionStat.document_id, DetectionStat.data_type, DetectionStat.count).where(
            DetectionStat.document_id.in_(ids)
        )
    ).all()
    counts: dict[int, dict[str, int]] = defaultdict(dict)
    for document_id, data_type, count in rows:
        if document_id is not None:
            counts[document_id][data_type] = count

    cipher = _cipher()
    history: list[HistoryEntry] = []
    for document in documents:
        try:
            title = cipher.decrypt(document.title_encrypted)
        except CryptoError:
            title = "Запись"
        history.append(
            HistoryEntry(
                document_id=document.id,
                title=title,
                source=document.source,
                model_status=document.model_status,
                created_at=document.created_at,
                found=dict(counts[document.id]),
                readable=_is_readable(document, cipher),
            )
        )
    return history


def delete_document(document_id: int, user_id: int) -> None:
    """Удалить свою запись; статистика остаётся с ``document_id = NULL``."""
    document = _get_document(document_id, user_id)
    try:
        db.session.add(AuditLog(user_id=user_id, action="document_deleted"))
        db.session.delete(document)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def _default_title(anonymized_text: str) -> str:
    line = next(
        (item.strip() for item in anonymized_text.splitlines() if item.strip()),
        "",
    )
    if len(line) > 80:
        return line[:79].rstrip() + "…"
    return line or "Без названия"
