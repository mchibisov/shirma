"""Тесты замены метками и восстановления."""

from shirma.detection.patterns import find_patterns
from shirma.masking import mask_spans, restore_text
from shirma.spans import Span


def test_mask_example_from_task() -> None:
    text = "Звонил +7 (999) 123-45-67, почта ivan@mail.ru"

    masked, mapping = mask_spans(text, find_patterns(text))

    assert masked == "Звонил [ТЕЛЕФОН_1], почта [EMAIL_1]"
    assert mapping == {
        "[ТЕЛЕФОН_1]": "+7 (999) 123-45-67",
        "[EMAIL_1]": "ivan@mail.ru",
    }


def test_same_value_gets_one_label() -> None:
    text = "ivan@mail.ru и снова ivan@mail.ru"

    masked, mapping = mask_spans(text, find_patterns(text))

    assert masked == "[EMAIL_1] и снова [EMAIL_1]"
    assert mapping == {"[EMAIL_1]": "ivan@mail.ru"}


def test_existing_label_number_is_skipped() -> None:
    text = "[ТЕЛЕФОН_1] +7 (999) 123-45-67"

    masked, mapping = mask_spans(text, find_patterns(text))

    assert masked == "[ТЕЛЕФОН_1] [ТЕЛЕФОН_2]"
    assert mapping == {"[ТЕЛЕФОН_2]": "+7 (999) 123-45-67"}


def test_existing_label_number_is_checked_without_case() -> None:
    text = "[телефон_1] +7 (999) 123-45-67"

    masked, _ = mask_spans(text, find_patterns(text))

    assert masked == "[телефон_1] [ТЕЛЕФОН_2]"


def test_next_number_after_largest_existing() -> None:
    text = "[EMAIL_7] ivan@mail.ru"

    masked, _ = mask_spans(text, find_patterns(text))

    assert masked == "[EMAIL_7] [EMAIL_8]"


def test_numbers_are_separate_for_each_type() -> None:
    text = "8 999 111-11-11, 8 999 222-22-22, a@b.ru"

    masked, mapping = mask_spans(text, find_patterns(text))

    assert masked == "[ТЕЛЕФОН_1], [ТЕЛЕФОН_2], [EMAIL_1]"
    assert list(mapping) == ["[ТЕЛЕФОН_1]", "[ТЕЛЕФОН_2]", "[EMAIL_1]"]


def test_overlapping_span_is_skipped() -> None:
    text = "abcdef"
    spans = [
        Span(0, 4, "phone", "abcd", "pattern"),
        Span(2, 6, "email", "cdef", "pattern"),
    ]

    masked, mapping = mask_spans(text, spans)

    assert masked == "[ТЕЛЕФОН_1]ef"
    assert mapping == {"[ТЕЛЕФОН_1]": "abcd"}


def test_out_of_bounds_span_is_skipped() -> None:
    text = "abc"

    masked, mapping = mask_spans(
        text,
        [
            Span(0, 10, "phone", "abc", "pattern"),
            Span(5, 8, "email", "xyz", "pattern"),
        ],
    )

    assert masked == "abc"
    assert mapping == {}


def test_value_is_taken_from_text() -> None:
    masked, mapping = mask_spans("12345", [Span(0, 5, "phone", "чужое", "pattern")])

    assert masked == "[ТЕЛЕФОН_1]"
    assert mapping == {"[ТЕЛЕФОН_1]": "12345"}


def test_empty_inputs() -> None:
    assert mask_spans("", []) == ("", {})
    assert mask_spans("текст", []) == ("текст", {})


def test_roundtrip_restores_original() -> None:
    text = "Звонил +7 (999) 123-45-67, почта ivan@mail.ru"

    masked, mapping = mask_spans(text, find_patterns(text))
    restored, missing, unknown = restore_text(masked, mapping)

    assert restored == text
    assert missing == []
    assert unknown == []


def test_restore_reports_missing_and_unknown() -> None:
    text = "[ФИО_1] [АДРЕС_2]"
    mapping = {"[ФИО_1]": "Иванов", "[ТЕЛЕФОН_1]": "+7 (999) 123-45-67"}

    restored, missing, unknown = restore_text(text, mapping)

    assert restored == "Иванов [АДРЕС_2]"
    assert missing == ["[ТЕЛЕФОН_1]"]
    assert unknown == ["[АДРЕС_2]"]


def test_unknown_labels_are_unique_and_in_order() -> None:
    text = "[Б_1] [А_2] [Б_1]"

    restored, missing, unknown = restore_text(text, {})

    assert restored == text
    assert missing == []
    assert unknown == ["[Б_1]", "[А_2]"]


def test_restore_without_labels() -> None:
    restored, missing, unknown = restore_text("просто текст", {"[ФИО_1]": "Иванов"})

    assert restored == "просто текст"
    assert missing == ["[ФИО_1]"]
    assert unknown == []


def test_restore_is_single_pass() -> None:
    text = "[ФИО_1]"
    mapping = {"[ФИО_1]": "Петров [EMAIL_1]", "[EMAIL_1]": "a@b.ru"}

    restored, missing, unknown = restore_text(text, mapping)

    assert restored == "Петров [EMAIL_1]"
    assert missing == ["[EMAIL_1]"]
    assert unknown == []


def test_restore_inserts_special_characters_literally() -> None:
    value = r"a\1b & c"

    restored, missing, unknown = restore_text("[ФИО_1]", {"[ФИО_1]": value})

    assert restored == value
    assert missing == []
    assert unknown == []


def test_brackets_that_are_not_labels_are_ignored() -> None:
    text = "см. [пункт 2] и [см. пункт_2]"

    restored, missing, unknown = restore_text(text, {})

    assert restored == text
    assert missing == []
    assert unknown == []


def test_restore_empty_text() -> None:
    restored, missing, unknown = restore_text("", {"[ФИО_1]": "Иванов"})

    assert restored == ""
    assert missing == ["[ФИО_1]"]
    assert unknown == []
