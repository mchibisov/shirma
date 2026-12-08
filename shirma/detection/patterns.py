"""Регулярные выражения и контрольные суммы."""

import re
from collections.abc import Callable, Iterable

from shirma.spans import Span

_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+7|8|7)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)"
)
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+"
    r"(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}(?![A-Za-z0-9\-])"
)

_PASSPORT_RE = re.compile(
    r"(?<!\d)(?P<s1>\d{2})[\s\-]?(?P<s2>\d{2})[\s\-]+"
    r"(?:№|номер|N|no)?[\s\-]*(?P<number>\d{6})(?!\d)(?![\s\-]?\d)",
    re.IGNORECASE,
)
_PASSPORT_KEYWORDS = re.compile(
    r"(?<!\w)(?:паспорт\w*|серия|выдан\w*|код\s+подразделения)(?!\w)",
    re.IGNORECASE,
)

_SNILS_RE = re.compile(
    r"(?<!\d)(?P<a>\d{3})[-\s]?(?P<b>\d{3})[-\s]?(?P<c>\d{3})[-\s]?(?P<control>\d{2})(?!\d)"
)

_INN_RE = re.compile(r"(?<!\d)(?:\d{12}|\d{10})(?!\d)")
_INN_WEIGHTS_10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN_WEIGHTS_11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN_WEIGHTS_12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)

_CARD_RE = re.compile(
    r"(?<!\d)(?<!\d[ -])"
    r"(?:(?:\d{4}[ -]){2,4}\d{1,4}|\d{13,19})"
    r"(?!\d)(?![ -]\d)"
)

_ACCOUNT_RE = re.compile(r"(?<!\d)(?<!\d[ -])\d{20}(?!\d)(?![ -]\d)")
_ACCOUNT_KEYWORDS = re.compile(
    r"(?<!\w)(?:счёт\w*|счет\w*|сч\.|р/с|л/с|расчётн\w*|расчетн\w*|лицев\w*|банковск\w*)",
    re.IGNORECASE,
)

_KEYWORD_WINDOW = 60


def _keyword_before(
    text: str, position: int, pattern: re.Pattern[str], window: int = _KEYWORD_WINDOW
) -> bool:
    """Проверить, есть ли слово-подсказка перед позицией."""
    return pattern.search(text, max(0, position - window), position) is not None


def _luhn_valid(digits: str) -> bool:
    """Проверить номер по алгоритму Луна."""
    total = 0
    for index, char in enumerate(reversed(digits)):
        digit = ord(char) - ord("0")
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _snils_valid(serial: str, control: str) -> bool:
    """Проверить контрольное число СНИЛС."""
    if int(serial) <= 1_001_998:
        return False
    total = sum(int(digit) * (9 - index) for index, digit in enumerate(serial))
    if total < 100:
        expected = total
    elif total in (100, 101):
        expected = 0
    else:
        expected = total % 101
        if expected == 100:
            expected = 0
    return expected == int(control)


def _inn_valid(digits: str) -> bool:
    """Проверить контрольные цифры ИНН из 10 или 12 знаков."""
    if digits[:2] == "00":
        return False

    def check(part: str, weights: tuple[int, ...]) -> int:
        total = sum(int(digit) * weight for digit, weight in zip(part, weights, strict=True))
        return total % 11 % 10

    if len(digits) == 10:
        return check(digits[:9], _INN_WEIGHTS_10) == int(digits[9])
    return check(digits[:10], _INN_WEIGHTS_11) == int(digits[10]) and check(
        digits[:11], _INN_WEIGHTS_12
    ) == int(digits[11])


def _passport_valid(match: re.Match[str]) -> bool:
    """Проверить серию и номер паспорта РФ."""
    region = int(match["s1"])
    form = int(match["s2"])
    number = int(match["number"])
    return 1 <= region <= 99 and 1 <= form <= 99 and number != 0


def find_phones(text: str) -> list[Span]:
    """Найти российские телефоны."""
    return [
        Span(match.start(), match.end(), "phone", match.group(), "pattern")
        for match in _PHONE_RE.finditer(text)
    ]


def find_emails(text: str) -> list[Span]:
    """Найти адреса электронной почты."""
    return [
        Span(match.start(), match.end(), "email", match.group(), "pattern")
        for match in _EMAIL_RE.finditer(text)
    ]


def find_passports(text: str) -> list[Span]:
    """Найти паспорта РФ: формат плюс слово рядом."""
    return [
        Span(match.start(), match.end(), "passport", match.group(), "pattern")
        for match in _PASSPORT_RE.finditer(text)
        if _keyword_before(text, match.start(), _PASSPORT_KEYWORDS) and _passport_valid(match)
    ]


def find_snils(text: str) -> list[Span]:
    """Найти СНИЛС с верной контрольной суммой."""
    return [
        Span(match.start(), match.end(), "snils", match.group(), "pattern")
        for match in _SNILS_RE.finditer(text)
        if _snils_valid(match["a"] + match["b"] + match["c"], match["control"])
    ]


def find_inns(text: str) -> list[Span]:
    """Найти ИНН из 10 или 12 знаков с верной контрольной суммой."""
    return [
        Span(match.start(), match.end(), "inn", match.group(), "pattern")
        for match in _INN_RE.finditer(text)
        if _inn_valid(match.group())
    ]


def find_cards(text: str) -> list[Span]:
    """Найти номера банковских карт, проходящие проверку Луна."""
    spans = []
    for match in _CARD_RE.finditer(text):
        digits = match.group().replace(" ", "").replace("-", "")
        if 13 <= len(digits) <= 19 and _luhn_valid(digits):
            spans.append(Span(match.start(), match.end(), "card", match.group(), "pattern"))
    return spans


def find_accounts(text: str) -> list[Span]:
    """Найти расчётные счета из 20 цифр рядом со словом-подсказкой."""
    return [
        Span(match.start(), match.end(), "account", match.group(), "pattern")
        for match in _ACCOUNT_RE.finditer(text)
        if _keyword_before(text, match.start(), _ACCOUNT_KEYWORDS)
    ]


_FINDERS: tuple[Callable[[str], list[Span]], ...] = (
    find_phones,
    find_emails,
    find_passports,
    find_snils,
    find_inns,
    find_cards,
    find_accounts,
)

# При совпадении отрезков побеждает более специфичный тип: телефон и СНИЛС
# из 11 цифр неразличимы по форме, но верная контрольная сумма делает это СНИЛС.
_OVERLAP_PRIORITY = {"snils": 0}


def resolve_overlaps(spans: Iterable[Span]) -> list[Span]:
    """Оставить непересекающиеся находки: сначала ранние, затем длинные, затем специфичные."""
    ordered = sorted(
        spans,
        key=lambda span: (span.start, -span.end, _OVERLAP_PRIORITY.get(span.type, 1)),
    )
    result: list[Span] = []
    last_end = -1
    for span in ordered:
        if span.start >= last_end:
            result.append(span)
            last_end = span.end
    return result


def find_patterns(text: str) -> list[Span]:
    """Найти все шаблонные данные в тексте."""
    return resolve_overlaps(span for finder in _FINDERS for span in finder(text))
