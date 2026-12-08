"""Тесты поиска по шаблонам."""

import time
from itertools import pairwise

import pytest

from shirma.detection.patterns import (
    find_accounts,
    find_cards,
    find_emails,
    find_inns,
    find_passports,
    find_patterns,
    find_phones,
    find_snils,
    resolve_overlaps,
)
from shirma.spans import Span


def types_of(text: str) -> list[str]:
    return [span.type for span in find_patterns(text)]


@pytest.mark.parametrize(
    "text",
    [
        "+7 (999) 123-45-67",
        "8 (999) 123-45-67",
        "+79991234567",
        "89991234567",
        "8 999 123 45 67",
        "7-999-123-45-67",
        "тел. +7(999)1234567.",
    ],
)
def test_phones_found(text: str) -> None:
    spans = find_phones(text)
    assert len(spans) == 1
    assert spans[0].type == "phone"


@pytest.mark.parametrize(
    "text",
    [
        "999 123-45-67",
        "7999123456",
        "799912345678",
        "12345678901",
    ],
)
def test_phones_not_found(text: str) -> None:
    assert find_phones(text) == []


def test_phone_is_not_part_of_longer_number() -> None:
    assert find_phones("код 8999123456701") == []


@pytest.mark.parametrize("text", ["ivan@mail.ru", "a.b+tag@sub.example.org"])
def test_emails_found(text: str) -> None:
    spans = find_emails(text)
    assert len(spans) == 1
    assert spans[0].value == text


@pytest.mark.parametrize("text", ["ivan@mail", "ivan@.ru", "@mail.ru"])
def test_emails_not_found(text: str) -> None:
    assert find_emails(text) == []


def test_email_stops_before_trailing_dot() -> None:
    span = find_emails("почта ivan@mail.ru.")[0]
    assert span.value == "ivan@mail.ru"


@pytest.mark.parametrize(
    "text,value",
    [
        ("Паспорт 45 06 123456", "45 06 123456"),
        ("паспорт серия 45-06 № 123456", "45-06 № 123456"),
        ("Серия 4506 Номер 123456", "4506 Номер 123456"),
    ],
)
def test_passports_found(text: str, value: str) -> None:
    spans = find_passports(text)
    assert len(spans) == 1
    assert spans[0].value == value


@pytest.mark.parametrize(
    "text",
    [
        "Номер 45 06 123456",
        "Паспорт 00 06 123456",
        "Паспорт 45 00 123456",
        "Паспорт 45 06 000000",
    ],
)
def test_passports_not_found(text: str) -> None:
    assert find_passports(text) == []


@pytest.mark.parametrize(
    "text,value",
    [
        ("СНИЛС 112-233-445 95", "112-233-445 95"),
        ("СНИЛС 12345678964", "12345678964"),
        ("СНИЛС 001-002-001 16", "001-002-001 16"),
    ],
)
def test_snils_found(text: str, value: str) -> None:
    spans = find_snils(text)
    assert len(spans) == 1
    assert spans[0].value == value


@pytest.mark.parametrize(
    "text",
    [
        "СНИЛС 112-233-445 94",
        "СНИЛС 123-456-789 65",
        "СНИЛС 001-001-998 64",
        "СНИЛС 112-233-445",
    ],
)
def test_snils_not_found(text: str) -> None:
    assert find_snils(text) == []


@pytest.mark.parametrize(
    "text,value",
    [
        ("СНИЛС 80012345627", "80012345627"),
        ("СНИЛС 70012345618", "70012345618"),
    ],
)
def test_snils_wins_over_phone_on_same_digits(text: str, value: str) -> None:
    assert types_of(text) == ["snils"]
    assert find_patterns(text)[0].value == value


@pytest.mark.parametrize(
    "text",
    [
        "89991234567",
        "+79991234567",
        "+7 (999) 123-45-67",
        "8 (999) 123-45-67",
        "7-999-123-45-67",
    ],
)
def test_phones_stay_phones_in_find_patterns(text: str) -> None:
    assert types_of(text) == ["phone"]


@pytest.mark.parametrize(
    "text,value",
    [
        ("ИНН 5001007329", "5001007329"),
        ("ИНН 770123456703", "770123456703"),
    ],
)
def test_inn_found(text: str, value: str) -> None:
    spans = find_inns(text)
    assert len(spans) == 1
    assert spans[0].value == value


@pytest.mark.parametrize(
    "text",
    [
        "ИНН 5001007328",
        "ИНН 770123456702",
        "ИНН 1234567890",
        "ИНН 50010073290",
    ],
)
def test_inn_not_found(text: str) -> None:
    assert find_inns(text) == []


@pytest.mark.parametrize(
    "text,value",
    [
        ("Карта 4111111111111111", "4111111111111111"),
        ("Карта 4111 1111 1111 1111", "4111 1111 1111 1111"),
        ("Карта 5555-5555-5555-4444", "5555-5555-5555-4444"),
        ("Карта 378282246310005", "378282246310005"),
    ],
)
def test_cards_found(text: str, value: str) -> None:
    spans = find_cards(text)
    assert len(spans) == 1
    assert spans[0].value == value


@pytest.mark.parametrize(
    "text",
    [
        "Карта 4111111111111112",
        "Карта 411111111111111",
        "Карта 41111111111111111111",
    ],
)
def test_cards_not_found(text: str) -> None:
    assert find_cards(text) == []


@pytest.mark.parametrize(
    "text,value",
    [
        ("Расчётный счёт 40817810099910004312", "40817810099910004312"),
        ("р/с 40817810099910004312", "40817810099910004312"),
        ("сч. 40817810099910004312", "40817810099910004312"),
    ],
)
def test_accounts_found(text: str, value: str) -> None:
    spans = find_accounts(text)
    assert len(spans) == 1
    assert spans[0].value == value


@pytest.mark.parametrize(
    "text",
    [
        "40817810099910004312",
        "Номер 40817810099910004312",
        "Счёт 4081781009991000431",
        "Счёт 408178100999100043123",
    ],
)
def test_accounts_not_found(text: str) -> None:
    assert find_accounts(text) == []


def test_all_patterns_in_one_text() -> None:
    text = (
        "Телефон +7 (999) 123-45-67, почта ivan@mail.ru. "
        "Паспорт 45 06 123456, СНИЛС 112-233-445 95, ИНН 5001007329. "
        "Карта 4111 1111 1111 1111, расчётный счёт 40817810099910004312."
    )
    spans = find_patterns(text)

    assert types_of(text) == [
        "phone",
        "email",
        "passport",
        "snils",
        "inn",
        "card",
        "account",
    ]
    assert all(span.value == text[span.start : span.end] for span in spans)
    for previous, current in pairwise(spans):
        assert previous.end <= current.start


def test_empty_text() -> None:
    assert find_patterns("") == []


def test_unicode_positions() -> None:
    span = find_patterns("🙂 +7 (999) 123-45-67")[0]
    assert (span.start, span.end) == (2, 20)


def test_resolve_overlaps_keeps_earlier_span() -> None:
    phone = Span(0, 10, "phone", "x" * 10, "pattern")
    email = Span(5, 15, "email", "x" * 10, "pattern")

    assert resolve_overlaps([email, phone]) == [phone]


def test_resolve_overlaps_prefers_longer_span_at_same_start() -> None:
    short = Span(0, 5, "phone", "x" * 5, "pattern")
    long = Span(0, 10, "account", "x" * 10, "pattern")

    assert resolve_overlaps([short, long]) == [long]


def test_resolve_overlaps_keeps_adjacent_spans() -> None:
    first = Span(0, 5, "phone", "x" * 5, "pattern")
    second = Span(5, 10, "email", "x" * 5, "pattern")

    assert resolve_overlaps([second, first]) == [first, second]


def test_patterns_are_fast_on_20k_text() -> None:
    chunk = "Звонил +7 (999) 123-45-67, почта ivan@mail.ru, ИНН 5001007329. "
    text = (chunk * (20_000 // len(chunk) + 1))[:20_000]

    started = time.perf_counter()
    find_patterns(text)
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0
