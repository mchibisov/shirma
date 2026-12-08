"""Начальная схема и правила по типам.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-08

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("login", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column(
            "role", sa.String(length=16), server_default=sa.text("'employee'"), nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("role IN ('employee', 'admin')", name="ck_users_role"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_login_lower", "users", [sa.text("lower(login)")], unique=True)

    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("title_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("anonymized_text_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("mapping_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("model_status", sa.String(length=8), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "source IN ('text', 'txt', 'docx', 'pdf', 'api')",
            name="ck_documents_source",
        ),
        sa.CheckConstraint("model_status IN ('ok', 'failed')", name="ck_documents_model_status"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_documents_user_id_created_at",
        "documents",
        ["user_id", sa.text("created_at DESC")],
    )

    op.create_table(
        "detection_stats",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("data_type", sa.String(length=16), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "data_type IN ('person', 'address', 'organization', 'phone', 'email', "
            "'passport', 'snils', 'inn', 'card', 'account', 'secret', 'other')",
            name="ck_detection_stats_data_type",
        ),
        sa.CheckConstraint("count > 0", name="ck_detection_stats_count"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_detection_stats_document_id_data_type",
        "detection_stats",
        ["document_id", "data_type"],
        unique=True,
    )
    op.create_index("ix_detection_stats_created_at", "detection_stats", ["created_at"])

    op.create_table(
        "type_rules",
        sa.Column("data_type", sa.String(length=16), nullable=False),
        sa.Column("action", sa.String(length=8), nullable=False),
        sa.CheckConstraint(
            "data_type IN ('person', 'address', 'organization', 'phone', 'email', "
            "'passport', 'snils', 'inn', 'card', 'account', 'secret')",
            name="ck_type_rules_data_type",
        ),
        sa.CheckConstraint("action IN ('mask', 'block', 'skip')", name="ck_type_rules_action"),
        sa.PrimaryKeyConstraint("data_type"),
    )
    type_rules = sa.table(
        "type_rules",
        sa.column("data_type", sa.String(length=16)),
        sa.column("action", sa.String(length=8)),
    )
    op.bulk_insert(
        type_rules,
        [
            {"data_type": "person", "action": "mask"},
            {"data_type": "address", "action": "mask"},
            {"data_type": "organization", "action": "mask"},
            {"data_type": "phone", "action": "mask"},
            {"data_type": "email", "action": "mask"},
            {"data_type": "passport", "action": "mask"},
            {"data_type": "snils", "action": "mask"},
            {"data_type": "inn", "action": "mask"},
            {"data_type": "card", "action": "mask"},
            {"data_type": "account", "action": "mask"},
            {"data_type": "secret", "action": "mask"},
        ],
    )

    op.create_table(
        "secret_terms",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("term", sa.String(length=200), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_secret_terms_term_lower",
        "secret_terms",
        [sa.text("lower(term)")],
        unique=True,
    )

    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("token_hash", sa.CHAR(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_api_tokens_token_hash"),
    )

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("target_user_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["target_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_audit_log_user_id_action_created_at",
        "audit_log",
        ["user_id", "action", "created_at"],
    )
    op.create_index(
        "ix_audit_log_action_created_at",
        "audit_log",
        ["action", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("audit_log")
    op.drop_table("api_tokens")
    op.drop_table("secret_terms")
    op.drop_table("type_rules")
    op.drop_table("detection_stats")
    op.drop_table("documents")
    op.drop_table("users")
