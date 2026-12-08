"""Настройки, шифрование и обязательные ключи при старте."""

import pytest
from cryptography.fernet import Fernet

from shirma import create_app
from shirma.config import ConfigError, load_settings, normalize_database_url
from shirma.crypto import Cipher, CryptoError, decrypt, encrypt


def test_load_settings_requires_both_keys() -> None:
    key = Fernet.generate_key().decode()
    settings = load_settings({"SECRET_KEY": "secret", "ENCRYPTION_KEY": key})

    assert settings.secret_key == "secret"
    assert settings.encryption_key == key
    assert settings.database_url == "sqlite:///shirma.db"
    assert settings.session_cookie_secure is False


def test_load_settings_rejects_missing_secret_key() -> None:
    with pytest.raises(ConfigError, match="SECRET_KEY"):
        load_settings({"ENCRYPTION_KEY": Fernet.generate_key().decode()})


def test_load_settings_rejects_missing_encryption_key() -> None:
    with pytest.raises(ConfigError, match="ENCRYPTION_KEY"):
        load_settings({"SECRET_KEY": "secret"})


def test_postgresql_url_uses_psycopg() -> None:
    assert (
        normalize_database_url("postgresql://u:p@db:5432/shirma")
        == "postgresql+psycopg://u:p@db:5432/shirma"
    )
    assert (
        normalize_database_url("postgres://u:p@db:5432/shirma")
        == "postgresql+psycopg://u:p@db:5432/shirma"
    )
    assert normalize_database_url("sqlite://") == "sqlite://"


def test_cipher_roundtrip() -> None:
    key = Fernet.generate_key().decode()
    token = encrypt("[ФИО_1]", key)

    assert token != "[ФИО_1]".encode()
    assert decrypt(token, key) == "[ФИО_1]"


def test_cipher_uses_random_nonce() -> None:
    key = Fernet.generate_key().decode()
    cipher = Cipher(key)

    assert cipher.encrypt("одно и то же") != cipher.encrypt("одно и то же")


def test_cipher_rejects_wrong_key() -> None:
    first = Fernet.generate_key().decode()
    second = Fernet.generate_key().decode()
    token = encrypt("значение", first)

    with pytest.raises(CryptoError):
        decrypt(token, second)


def test_app_does_not_start_without_keys() -> None:
    key = Fernet.generate_key().decode()

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app({"SECRET_KEY": "", "ENCRYPTION_KEY": key})

    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY"):
        create_app({"SECRET_KEY": "secret", "ENCRYPTION_KEY": ""})


def test_app_does_not_start_with_bad_encryption_key() -> None:
    with pytest.raises(CryptoError, match="ключ"):
        create_app({"SECRET_KEY": "secret", "ENCRYPTION_KEY": "not-a-fernet-key"})
