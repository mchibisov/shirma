"""Объект SQLAlchemy и таблицы."""

import sqlite3
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Базовый класс моделей."""


db = SQLAlchemy(model_class=Base)


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection: object, _record: object) -> None:
    """Включить внешние ключи в SQLite: тесты и локальный запуск."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


class User(db.Model):
    """Пользователь «Ширмы»."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('employee', 'admin')", name="ck_users_role"),
        Index("ix_users_login_lower", text("lower(login)"), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    login: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, default="employee", server_default=text("'employee'")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    @property
    def is_authenticated(self) -> bool:
        """Flask-Login: пользователь прошёл вход."""
        return True

    @property
    def is_anonymous(self) -> bool:
        """Flask-Login: это не анонимный пользователь."""
        return False

    def get_id(self) -> str:
        """Flask-Login: идентификатор в сессии."""
        return str(self.id)


class Document(db.Model):
    """Сохранённый результат обезличивания."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "source IN ('text', 'txt', 'docx', 'pdf', 'api')", name="ck_documents_source"
        ),
        CheckConstraint("model_status IN ('ok', 'failed')", name="ck_documents_model_status"),
        Index(
            "ix_documents_user_id_created_at",
            "user_id",
            text("created_at DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    anonymized_text_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    mapping_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    model_status: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DetectionStat(db.Model):
    """Сколько находок каждого типа было в записи."""

    __tablename__ = "detection_stats"
    __table_args__ = (
        CheckConstraint(
            "data_type IN ('person', 'address', 'organization', 'phone', 'email', "
            "'passport', 'snils', 'inn', 'card', 'account', 'secret', 'other')",
            name="ck_detection_stats_data_type",
        ),
        CheckConstraint("count > 0", name="ck_detection_stats_count"),
        Index(
            "ix_detection_stats_document_id_data_type",
            "document_id",
            "data_type",
            unique=True,
        ),
        Index("ix_detection_stats_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    data_type: Mapped[str] = mapped_column(String(16), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TypeRule(db.Model):
    """Правило обработки типа данных."""

    __tablename__ = "type_rules"
    __table_args__ = (
        CheckConstraint(
            "data_type IN ('person', 'address', 'organization', 'phone', 'email', "
            "'passport', 'snils', 'inn', 'card', 'account', 'secret')",
            name="ck_type_rules_data_type",
        ),
        CheckConstraint("action IN ('mask', 'block', 'skip')", name="ck_type_rules_action"),
    )

    data_type: Mapped[str] = mapped_column(String(16), primary_key=True)
    action: Mapped[str] = mapped_column(String(8), nullable=False)


class SecretTerm(db.Model):
    """Секретное слово организации."""

    __tablename__ = "secret_terms"
    __table_args__ = (Index("ix_secret_terms_term_lower", text("lower(term)"), unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    term: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ApiToken(db.Model):
    """Токен API; хранится только SHA-256."""

    __tablename__ = "api_tokens"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_api_tokens_token_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    token_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(db.Model):
    """Действия без значений и текстов."""

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_user_id_action_created_at", "user_id", "action", "created_at"),
        Index("ix_audit_log_action_created_at", "action", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    target_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
