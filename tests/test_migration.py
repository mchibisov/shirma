"""Начальная миграция создаёт таблицы и 11 правил."""

from cryptography.fernet import Fernet
from flask_migrate import downgrade, upgrade
from sqlalchemy import func, inspect, select, text

from shirma import create_app
from shirma.models import TypeRule, db
from shirma.spans import DATA_TYPES


def test_initial_migration_creates_tables_and_rules(tmp_path, database_url: str) -> None:
    url = database_url
    if url == "sqlite://":
        url = f"sqlite:///{tmp_path / 'migration.db'}"
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "SQLALCHEMY_DATABASE_URI": url,
            "WTF_CSRF_ENABLED": False,
        }
    )
    with application.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        db.drop_all()
        try:
            upgrade(directory="migrations")

            tables = set(inspect(db.engine).get_table_names())
            assert {
                "users",
                "documents",
                "detection_stats",
                "type_rules",
                "secret_terms",
                "api_tokens",
                "audit_log",
            } <= tables
            expected = set(DATA_TYPES) - {"other"}
            assert set(db.session.scalars(select(TypeRule.data_type))) == expected
            assert db.session.scalar(select(func.count()).select_from(TypeRule)) == 11
        finally:
            # Открытая транзакция сессии держит блокировку type_rules, а downgrade
            # удаляет таблицу с другого соединения: PostgreSQL ждал бы бесконечно.
            db.session.remove()
            downgrade(directory="migrations", revision="base")
            with db.engine.begin() as connection:
                connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
            db.drop_all()
            db.engine.dispose()
