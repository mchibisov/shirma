"""GET /metrics: счётчики из БД в формате Prometheus.

Считается по БД, а не в памяти процесса. Метки берутся только из
фиксированных списков: ни значений, ни логинов в ответе нет.
"""

from collections.abc import Mapping

from flask import Blueprint, Response
from sqlalchemy import func, select

from shirma.models import ApiToken, AuditLog, DetectionStat, Document, User, db
from shirma.spans import DATA_TYPES

bp = Blueprint("metrics", __name__)

_SOURCES = ("text", "txt", "docx", "pdf", "api")


def _grouped(column, value) -> dict:
    return dict(db.session.execute(select(column, value).group_by(column)).all())


def _metric(name: str, kind: str, help_text: str, samples: Mapping[str, int]) -> list[str]:
    return [
        f"# HELP {name} {help_text}",
        f"# TYPE {name} {kind}",
        *(f"{name}{labels} {value}" for labels, value in samples.items()),
    ]


@bp.get("/metrics")
def metrics() -> Response:
    """Отдать текущие счётчики."""
    users = _grouped(User.is_active, func.count(User.id))
    documents = _grouped(Document.source, func.count(Document.id))
    actions = _grouped(AuditLog.action, func.count(AuditLog.id))
    findings = _grouped(DetectionStat.data_type, func.sum(DetectionStat.count))
    tokens = _grouped(ApiToken.revoked_at.is_(None), func.count(ApiToken.id))

    lines = [
        *_metric(
            "shirma_users",
            "gauge",
            "Пользователи.",
            {
                '{active="true"}': users.get(True, 0),
                '{active="false"}': users.get(False, 0),
            },
        ),
        *_metric(
            "shirma_documents",
            "gauge",
            "Записи в истории.",
            {f'{{source="{source}"}}': documents.get(source, 0) for source in _SOURCES},
        ),
        *_metric(
            "shirma_anonymize_total",
            "counter",
            "Успешные обезличивания.",
            {
                '{model="ok"}': actions.get("anonymize", 0),
                '{model="failed"}': actions.get("anonymize_no_model", 0),
            },
        ),
        *_metric(
            "shirma_findings_total",
            "counter",
            "Заменённые находки по типам.",
            {f'{{type="{item}"}}': findings.get(item, 0) for item in DATA_TYPES},
        ),
        *_metric(
            "shirma_login_failed_total",
            "counter",
            "Неудачные входы.",
            {"": actions.get("login_failed", 0)},
        ),
        *_metric(
            "shirma_documents_deleted_total",
            "counter",
            "Удалённые записи.",
            {"": actions.get("document_deleted", 0)},
        ),
        *_metric(
            "shirma_api_tokens",
            "gauge",
            "API-токены.",
            {
                '{state="active"}': tokens.get(True, 0),
                '{state="revoked"}': tokens.get(False, 0),
            },
        ),
    ]
    return Response(
        "\n".join(lines) + "\n", content_type="text/plain; version=0.0.4; charset=utf-8"
    )
