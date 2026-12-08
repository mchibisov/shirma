"""Span, типы данных, названия меток."""

import re
from dataclasses import dataclass
from typing import Final, Literal

DataType = Literal[
    "person",
    "address",
    "organization",
    "phone",
    "email",
    "passport",
    "snils",
    "inn",
    "card",
    "account",
    "secret",
    "other",
]

Source = Literal["pattern", "dictionary", "model", "manual"]

DATA_TYPES: Final[tuple[DataType, ...]] = (
    "person",
    "address",
    "organization",
    "phone",
    "email",
    "passport",
    "snils",
    "inn",
    "card",
    "account",
    "secret",
    "other",
)

LABELS: Final[dict[str, str]] = {
    "person": "ФИО",
    "address": "АДРЕС",
    "organization": "ОРГАНИЗАЦИЯ",
    "phone": "ТЕЛЕФОН",
    "email": "EMAIL",
    "passport": "ПАСПОРТ",
    "snils": "СНИЛС",
    "inn": "ИНН",
    "card": "КАРТА",
    "account": "СЧЁТ",
    "secret": "СЕКРЕТ",  # nosec B105
    "other": "ДРУГОЕ",
}


LABEL_RE: Final[re.Pattern[str]] = re.compile(r"\[(\w{1,32})_(\d+)\]")


@dataclass(frozen=True, slots=True)
class Span:
    """Найденный фрагмент ``text[start:end]`` с типом и источником."""

    start: int
    end: int
    type: DataType
    value: str
    source: Source

    def __post_init__(self) -> None:
        if self.start < 0 or self.end <= self.start:
            raise ValueError("Некорректные границы находки")


def label_name(data_type: str) -> str:
    """Название метки для типа данных, например ``ФИО``."""
    try:
        return LABELS[data_type]
    except KeyError:
        raise ValueError(f"Неизвестный тип данных: {data_type}") from None


def label_for(data_type: str, number: int) -> str:
    """Собрать метку вида ``[ФИО_1]``."""
    if number < 1:
        raise ValueError("Номер метки должен быть положительным")
    return f"[{label_name(data_type)}_{number}]"
