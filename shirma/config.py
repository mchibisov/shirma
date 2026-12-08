"""Настройки из переменных окружения."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


class ConfigError(RuntimeError):
    """Не хватает обязательной настройки."""


# Корневой сертификат НУЦ Минцифры: нужен только для запросов к GigaChat.
_CA_BUNDLE = Path(__file__).resolve().parent.parent / "certs" / "russian_trusted_root_ca.pem"


@dataclass(frozen=True, slots=True)
class GigaChatSettings:
    """Параметры подключения к GigaChat."""

    credentials: str
    scope: str
    base_url: str
    model: str
    ca_bundle_file: str | None = None


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Настройки приложения, нужные при старте."""

    secret_key: str
    encryption_key: str
    database_url: str
    session_cookie_secure: bool = False


def _required(env: Mapping[str, str], name: str) -> str:
    value = (env.get(name) or "").strip()
    if not value:
        raise ConfigError(f"Не задана обязательная переменная окружения {name}")
    return value


def _as_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def normalize_database_url(url: str) -> str:
    """Привести URL PostgreSQL к драйверу psycopg 3."""
    url = url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def load_settings(environ: Mapping[str, str] | None = None) -> AppSettings:
    """Прочитать обязательные настройки и параметры запуска."""
    env = os.environ if environ is None else environ
    return AppSettings(
        secret_key=_required(env, "SECRET_KEY"),
        encryption_key=_required(env, "ENCRYPTION_KEY"),
        database_url=normalize_database_url(env.get("DATABASE_URL") or "sqlite:///shirma.db"),
        session_cookie_secure=_as_bool(env.get("SESSION_COOKIE_SECURE")),
    )


def gigachat_settings(environ: Mapping[str, str] | None = None) -> GigaChatSettings:
    """Собрать настройки GigaChat из окружения."""
    env = os.environ if environ is None else environ
    return GigaChatSettings(
        credentials=env.get("GIGACHAT_CREDENTIALS", ""),
        scope=env.get("GIGACHAT_SCOPE") or "GIGACHAT_API_PERS",
        base_url=env.get("GIGACHAT_BASE_URL") or "https://api.giga.chat/v1",
        model=env.get("GIGACHAT_MODEL") or "GigaChat-2",
        ca_bundle_file=env.get("GIGACHAT_CA_BUNDLE_FILE") or str(_CA_BUNDLE),
    )
