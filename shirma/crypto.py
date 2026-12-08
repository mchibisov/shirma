"""Шифрование и расшифровка (Fernet)."""

from cryptography.fernet import Fernet, InvalidToken


class CryptoError(ValueError):
    """Ключ или шифртекст непригодны."""


def _key_bytes(key: str | bytes) -> bytes:
    if isinstance(key, bytes):
        return key
    return key.encode("ascii")


class Cipher:
    """Обёртка над Fernet: шифрует строки и возвращает байты."""

    def __init__(self, key: str | bytes) -> None:
        try:
            self._fernet = Fernet(_key_bytes(key))
        except (TypeError, ValueError) as exc:
            raise CryptoError("Некорректный ключ шифрования") from exc

    def encrypt(self, value: str) -> bytes:
        """Зашифровать строку."""
        return self._fernet.encrypt(value.encode("utf-8"))

    def decrypt(self, token: bytes) -> str:
        """Расшифровать строку."""
        try:
            return self._fernet.decrypt(token).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise CryptoError("Не удалось расшифровать данные") from exc


def encrypt(value: str, key: str | bytes) -> bytes:
    """Зашифровать значение ключом Fernet."""
    return Cipher(key).encrypt(value)


def decrypt(token: bytes, key: str | bytes) -> str:
    """Расшифровать значение ключом Fernet."""
    return Cipher(key).decrypt(token)
