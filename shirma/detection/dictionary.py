"""Поиск слов словаря без учёта регистра."""

import re
from collections.abc import Iterable

from shirma.spans import Span


def find_terms(text: str, terms: Iterable[str]) -> list[Span]:
    """Найти слова словаря целыми словами, без учёта регистра."""
    unique = {term.strip() for term in terms if term.strip()}
    if not text or not unique:
        return []
    alternatives = "|".join(re.escape(term) for term in sorted(unique, key=len, reverse=True))
    pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)
    return [
        Span(match.start(), match.end(), "secret", match.group(), "dictionary")
        for match in pattern.finditer(text)
    ]
