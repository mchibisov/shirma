"""Тесты поиска слов словаря."""

from shirma.detection.dictionary import find_terms


def test_terms_found_case_insensitive() -> None:
    spans = find_terms("ООО «РОМАШКА» и проект аврора", ["Ромашка", "Аврора"])

    assert [(span.value, span.type, span.source) for span in spans] == [
        ("РОМАШКА", "secret", "dictionary"),
        ("аврора", "secret", "dictionary"),
    ]


def test_whole_words_only() -> None:
    spans = find_terms("кот, котёнок и котик", ["кот"])

    assert [span.value for span in spans] == ["кот"]


def test_longer_term_wins() -> None:
    spans = find_terms("Иван Петров подписал", ["Иван", "Иван Петров"])

    assert [span.value for span in spans] == ["Иван Петров"]


def test_all_occurrences_found() -> None:
    spans = find_terms("Ромашка, ромашка и РОМАШКА", ["ромашка"])

    assert [span.start for span in spans] == [0, 9, 19]


def test_latin_and_digits() -> None:
    spans = find_terms("Код PROMO-2026 и promocode", ["promo-2026"])

    assert [span.value for span in spans] == ["PROMO-2026"]


def test_special_characters_are_escaped() -> None:
    spans = find_terms("Марка «Ромашка+» здесь", ["«Ромашка+»"])

    assert [span.value for span in spans] == ["«Ромашка+»"]


def test_empty_inputs() -> None:
    assert find_terms("", ["Ромашка"]) == []
    assert find_terms("Ромашка", []) == []
    assert find_terms("Ромашка", ["", "   "]) == []


def test_positions_are_unicode() -> None:
    spans = find_terms("🙂 Ромашка", ["ромашка"])

    assert (spans[0].start, spans[0].end) == (2, 9)
