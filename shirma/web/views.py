"""Экраны сотрудника. Черновик между поиском и подтверждением живёт в браузере."""

import hashlib
import json
import re
from datetime import UTC, datetime

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from flask_wtf.csrf import CSRFError
from itsdangerous import BadData, URLSafeSerializer
from werkzeug.exceptions import RequestEntityTooLarge

from shirma.documents import extract, service
from shirma.model_client import get_model_client
from shirma.spans import DATA_TYPES
from shirma.web import bp

# В порядке DATA_TYPES.
TYPE_NAMES = dict(
    zip(
        DATA_TYPES,
        (
            "ФИО",
            "Адрес",
            "Организация",
            "Телефон",
            "Email",
            "Паспорт",
            "СНИЛС",
            "ИНН",
            "Банковская карта",
            "Банковский счёт",
            "Секретное слово",
            "Другое",
        ),
        strict=True,
    )
)
TYPE_CLASSES = {
    **dict.fromkeys(("phone", "email"), "contact"),
    **dict.fromkeys(("passport", "snils", "inn", "card", "account"), "doc"),
    **dict.fromkeys(("secret",), "secret"),
}
MONTHS = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
FILE_SOURCES = ("txt", "docx", "pdf")
MAX_ID = 2**31 - 1
# Больше этого извлечённый из файла текст не возвращаем в поле ввода.
MAX_PREFILL = 100_000


@bp.after_request
def _no_store(response):
    """На экранах есть тексты и значения: браузер и прокси их не сохраняют."""
    response.headers["Cache-Control"] = "no-store"
    return response


def _draft_origin() -> tuple[str, str]:
    """Источник и имя файла, которые браузер носит вместе с черновиком."""
    source = request.form.get("source", "text")
    if source not in FILE_SOURCES:
        return "text", ""
    return source, request.form.get("title", "")[:200]


def _input_page(
    text: str = "",
    *,
    source: str = "text",
    title: str = "",
    error: tuple[str, str] | None = None,
    model_blocked: str | None = None,
    status: int = 200,
):
    page = render_template(
        "anonymize.html",
        text=text,
        source=source,
        title=title,
        error=error,
        model_blocked=model_blocked,
        max_length=service.MAX_TEXT_LENGTH,
    )
    return page, status


def _proof_parts(text: str) -> tuple[URLSafeSerializer, list]:
    # Браузер получает NUL из атрибута как U+FFFD.
    digest = hashlib.sha256(text.replace("\x00", "\ufffd").encode()).hexdigest()
    signer = URLSafeSerializer(current_app.secret_key, salt="model-proof")
    return signer, [current_user.id, digest]


def _model_proof(text: str) -> str:
    """Подпись сервера: модель ответила на поиске по этому тексту этого пользователя."""
    signer, payload = _proof_parts(text)
    return signer.dumps(payload)


def _verified_status(proof: str, text: str) -> str:
    """Статус модели по подписи. Без верной подписи считается, что модель не отвечала."""
    signer, payload = _proof_parts(text)
    try:
        return "ok" if signer.loads(proof) == payload else "failed"
    except BadData:
        return "failed"


def _review_page(
    text: str,
    spans: list[dict],
    model_status: str,
    *,
    source: str,
    title: str,
    error: tuple[str, str] | None = None,
    model_blocked: str | None = None,
    status: int = 200,
):
    page = render_template(
        "review.html",
        text=text,
        spans=json.dumps(spans, separators=(",", ":")),
        model_status=model_status,
        model_proof=_model_proof(text) if model_status == "ok" else "",
        source=source,
        title=title,
        error=error,
        model_blocked=model_blocked,
        types=[(key, TYPE_NAMES[key], TYPE_CLASSES.get(key, "")) for key in DATA_TYPES],
    )
    return page, status


def _blocked_error(error: service.BlockedTypeError) -> tuple[str, str]:
    names = ", ".join(TYPE_NAMES.get(item, item) for item in error.data_types)
    return (
        f"Результат не выдан: в тексте есть запрещённые данные ({names}).",
        "Правила организации запрещают их передавать. Удалите их из текста и повторите.",
    )


def _model_blocked_message(error: service.ModelUnavailableError) -> str:
    names = ", ".join(TYPE_NAMES.get(item, item) for item in error.data_types)
    return (
        f"Правила организации запрещают передавать: {names}. Без GigaChat проверить это "
        "нельзя, поэтому результат не выдаётся. Повторите поиск позже."
    )


@bp.route("/", methods=["GET", "POST"])
@login_required
def index():
    """Шаг 1: ввод текста. POST возвращает черновик с проверки."""
    if request.method == "POST":
        source, title = _draft_origin()
        text = service.normalize_text(request.form.get("text", ""))
        return _input_page(text, source=source, title=title)
    return _input_page()


@bp.post("/analyze")
@login_required
def analyze():
    """Шаг 2: найти данные в тексте или файле и показать на проверку."""
    upload = request.files.get("file")
    if upload is not None and upload.filename:
        title = re.split(r"[/\\]", upload.filename)[-1][:200]
        suffix = title.rpartition(".")[2].lower()
        source = suffix if suffix in FILE_SOURCES else "text"
        try:
            text = extract.extract_text(upload.filename, upload.read())
        except extract.ExtractError as exc:
            return _input_page(
                request.form.get("text", ""), error=("Файл не прочитан.", str(exc)), status=400
            )
    else:
        source, title = _draft_origin()
        text = request.form.get("text", "")

    text = service.normalize_text(text)
    draft = {"source": source, "title": title}
    if not text.strip():
        return _input_page(error=("Нет текста.", "Вставьте текст или выберите файл."), status=400)

    try:
        result = service.analyze(text, get_model_client())
    except service.TextTooLongError:
        limit = f"{service.MAX_TEXT_LENGTH:,}".replace(",", " ")
        length = f"{len(text):,}".replace(",", " ")
        error = (
            "Текст слишком длинный.",
            f"В нём {length} знаков, а можно не больше {limit}. Разделите его на части.",
        )
        kept = text if len(text) <= MAX_PREFILL else ""
        return _input_page(kept, **draft, error=error, status=400)
    except service.BlockedTypeError as exc:
        return _input_page(text, **draft, error=_blocked_error(exc), status=422)
    except service.ModelUnavailableError as exc:
        return _input_page(text, **draft, model_blocked=_model_blocked_message(exc), status=503)

    spans = [{"start": s.start, "end": s.end, "type": s.type, "on": True} for s in result.spans]
    return _review_page(result.text, spans, result.model_status, **draft)


def _parse_spans(raw: str, length: int) -> list[dict] | None:
    """Разобрать список из браузера: только границы, тип и отметка."""
    try:
        items = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(items, list):
        return None
    spans = []
    for item in items:
        if not isinstance(item, dict):
            return None
        start, end, data_type = item.get("start"), item.get("end"), item.get("type")
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= length
            or data_type not in DATA_TYPES
        ):
            return None
        spans.append(
            {"start": start, "end": end, "type": data_type, "on": item.get("on", True) is True}
        )
    return spans


def _bad_spans(text: str, source: str, title: str):
    error = ("Не удалось разобрать отметки.", "Запустите поиск ещё раз.")
    return _input_page(text, source=source, title=title, error=error, status=400)


@bp.post("/anonymize")
@login_required
def anonymize():
    """Шаг 3: заменить отмеченное метками и показать результат."""
    source, title = _draft_origin()
    text = service.normalize_text(request.form.get("text", ""))
    spans = _parse_spans(request.form.get("spans", ""), len(text))
    if spans is None or not text.strip():
        return _bad_spans(text, source, title)

    model_status = _verified_status(request.form.get("model_proof", ""), text)
    selected = [{key: s[key] for key in ("start", "end", "type")} for s in spans if s["on"]]
    draft = {"source": source, "title": title}
    try:
        result = service.anonymize(
            text,
            selected,
            current_user.id,
            model_status=model_status,
            source=source,
            title=title or None,
        )
    except service.BlockedTypeError as exc:
        return _review_page(
            text, spans, model_status, **draft, error=_blocked_error(exc), status=422
        )
    except service.ModelUnavailableError as exc:
        return _review_page(
            text,
            spans,
            model_status,
            **draft,
            model_blocked=_model_blocked_message(exc),
            status=503,
        )
    except (service.InvalidSpanError, service.TextTooLongError):
        return _bad_spans(text, source, title)

    # Нечётные элементы разбиения это метки, их выделяем на экране.
    parts = re.split(r"(\[\w{1,32}_\d+\])", result.text)
    return render_template(
        "result.html",
        result=result,
        parts=parts,
        replaced=sum(result.found.values()),
        model_status=model_status,
    )


def _when(value: datetime) -> dict[str, str]:
    """Время для <time>: браузер переведёт в свой пояс, без JavaScript видно UTC."""
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    shown = f"{value.day} {MONTHS[value.month - 1]}, {value:%H:%M} UTC"
    return {"iso": value.isoformat(), "text": shown}


def _history_rows() -> list[dict]:
    rows = []
    for entry in service.list_history(current_user.id):
        if entry.model_status != "ok":
            names = "не искались"
        elif {"person", "address"} & entry.found.keys():
            names = "найдены"
        else:
            names = "не найдены"
        rows.append(
            {
                "id": entry.document_id,
                "title": entry.title,
                "when": _when(entry.created_at),
                "count": sum(entry.found.values()),
                "names": names,
                "error": None if entry.readable else service.DAMAGED_RECORD_MESSAGE,
            }
        )
    return rows


def _restore_page(
    *, record: int | None = None, answer: str = "", result=None, error=None, status: int = 200
):
    page = render_template(
        "restore.html",
        records=_history_rows(),
        record=record,
        answer=answer,
        result=result,
        error=error,
    )
    return page, status


@bp.route("/restore", methods=["GET", "POST"])
@login_required
def restore():
    """Подставить значения из своей записи в ответ нейросети."""
    if request.method == "GET":
        return _restore_page(record=request.args.get("record", type=int))

    record = request.form.get("record", type=int)
    answer = service.normalize_text(request.form.get("text", ""))
    if record is None or not 0 < record <= MAX_ID:
        return _restore_page(answer=answer, error="Запись не найдена.", status=404)
    if not answer.strip():
        return _restore_page(record=record, error="Вставьте ответ нейросети.", status=400)
    try:
        result = service.restore(record, answer, current_user.id)
    except service.DocumentNotFoundError:
        return _restore_page(answer=answer, error="Запись не найдена.", status=404)
    except service.DamagedRecordError as exc:
        return _restore_page(record=record, answer=answer, error=str(exc), status=409)
    return _restore_page(record=record, answer=answer, result=result)


@bp.get("/history")
@login_required
def history():
    """Свои записи."""
    return render_template("history.html", records=_history_rows())


@bp.route(f"/history/<int(max={MAX_ID}):document_id>/delete", methods=["GET", "POST"])
@login_required
def delete(document_id: int):
    """GET спрашивает подтверждение, POST удаляет."""
    if request.method == "POST":
        service.delete_document(document_id, current_user.id)
        flash("Запись удалена.", "ok")
        return redirect(url_for("web.history"))
    record = next((row for row in _history_rows() if row["id"] == document_id), None)
    if record is None:
        abort(404)
    return render_template("delete.html", record=record)


@bp.errorhandler(RequestEntityTooLarge)
def _too_large(_error):
    if request.endpoint == "web.restore":
        return _restore_page(error="Ответ слишком большой. Вставьте его по частям.", status=413)
    error = (
        "Слишком большой объём.",
        "Файл должен быть не больше 5 МБ, текст не длиннее 20 000 знаков. Разделите на части.",
    )
    return _input_page(error=error, status=413)


@bp.errorhandler(CSRFError)
def _stale_page(_error):
    """Страница открыта слишком давно: ничего не делаем, но текст не теряем."""
    error = ("Страница устарела.", "Проверьте текст и повторите действие.")
    if request.endpoint == "web.restore":
        return _restore_page(answer=request.form.get("text", ""), error=" ".join(error), status=400)
    return _input_page(request.form.get("text", ""), error=error, status=400)
