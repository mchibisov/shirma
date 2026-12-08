"""Тесты объединения находок шаблонов, словаря и модели."""

import json
from types import SimpleNamespace
from typing import Any

from shirma.detection.merge import detect


class StubClient:
    """Заглушка клиента GigaChat."""

    def __init__(self, content: str | None = None, error: Exception | None = None) -> None:
        self.content = content
        self.error = error
        self.payload: Any = None

    def chat(self, payload):
        self.payload = payload
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))]
        )


def model_client(*fragments: dict[str, str]) -> StubClient:
    return StubClient(json.dumps(list(fragments), ensure_ascii=False))


def test_patterns_and_model_are_combined() -> None:
    text = "Петров Иван, тел. +7 (999) 123-45-67"
    client = model_client({"type": "person", "value": "Петров Иван"})

    result = detect(text, [], client)

    assert result.model_status == "ok"
    assert [(span.type, span.value) for span in result.spans] == [
        ("person", "Петров Иван"),
        ("phone", "+7 (999) 123-45-67"),
    ]


def test_model_does_not_see_local_values() -> None:
    text = "Петров Иван, тел. +7 (999) 123-45-67"
    client = model_client({"type": "person", "value": "Петров Иван"})

    detect(text, [], client)

    user_message = client.payload.messages[1].content
    assert "+7 (999) 123-45-67" not in user_message
    assert "[ТЕЛЕФОН_1]" in user_message


def test_invented_fragment_is_dropped() -> None:
    client = model_client({"type": "person", "value": "Петров Иван"})

    result = detect("Договор подписан", [], client)

    assert result.model_status == "ok"
    assert result.spans == []


def test_fragment_is_matched_as_whole_words() -> None:
    client = model_client({"type": "person", "value": "Петров"})

    result = detect("Петровский район", [], client)

    assert result.spans == []


def test_repeated_name_gets_all_occurrences() -> None:
    text = "Иванов Иван писал, затем Иванов Иван ответил"
    client = model_client({"type": "person", "value": "Иванов Иван"})

    result = detect(text, [], client)

    assert [(span.start, span.end, span.value) for span in result.spans] == [
        (0, 11, "Иванов Иван"),
        (25, 36, "Иванов Иван"),
    ]


def test_person_in_nominative_finds_all_case_forms() -> None:
    text = (
        "Письмо Белоусову Олегу Ильичу. "
        "Ответ Белоусовым Олегом Ильичом. "
        "Копия Белоусова Олега Ильича."
    )
    client = model_client({"type": "person", "value": "Белоусов Олег Ильич"})

    result = detect(text, [], client)

    assert [(span.type, span.value) for span in result.spans] == [
        ("person", "Белоусову Олегу Ильичу"),
        ("person", "Белоусовым Олегом Ильичом"),
        ("person", "Белоусова Олега Ильича"),
    ]


def test_female_name_finds_all_case_forms() -> None:
    text = "Сорокиной Валентине Петровне передали документы. Сорокина Валентина Петровна подписала."
    client = model_client({"type": "person", "value": "Сорокина Валентина Петровна"})

    result = detect(text, [], client)

    assert [span.value for span in result.spans] == [
        "Сорокиной Валентине Петровне",
        "Сорокина Валентина Петровна",
    ]


def test_person_case_forms_do_not_match_other_stems() -> None:
    text = "Петров и Петрова, но Петровский район"
    client = model_client({"type": "person", "value": "Петров"})

    result = detect(text, [], client)

    assert [span.value for span in result.spans] == ["Петров", "Петрова"]


def test_organization_with_other_legal_form_is_found_by_name() -> None:
    text = "Договор подписан с ПАО «Вектор»."
    client = model_client({"type": "organization", "value": "АО «Вектор»"})

    result = detect(text, [], client)

    assert [(span.type, span.value) for span in result.spans] == [("organization", "«Вектор»")]


def test_organization_fallback_does_not_mask_bare_word() -> None:
    text = "Вектор — это направление. Договор с ПАО «Вектор»."
    client = model_client({"type": "organization", "value": "АО «Вектор»"})

    result = detect(text, [], client)

    assert [span.value for span in result.spans] == ["«Вектор»"]


def test_organization_quotes_are_optional() -> None:
    text = "Договор с ПАО Вектор подписан."
    client = model_client({"type": "organization", "value": "ПАО «Вектор»"})

    result = detect(text, [], client)

    assert [span.value for span in result.spans] == ["ПАО Вектор"]


def test_partially_overlapping_local_spans_are_united() -> None:
    text = "+7 (999) 123-45-67"
    client = StubClient("[]")

    result = detect(text, ["(999) 123"], client)

    assert len(result.spans) == 1
    span = result.spans[0]
    assert (span.start, span.end) == (0, len(text))
    assert (span.type, span.value) == ("phone", text)


def test_partially_overlapping_model_spans_are_united() -> None:
    text = "Иван Петров Сергей"
    client = model_client(
        {"type": "person", "value": "Иван Петров"},
        {"type": "person", "value": "Петров Сергей"},
    )

    result = detect(text, [], client)

    assert len(result.spans) == 1
    span = result.spans[0]
    assert (span.start, span.end) == (0, len(text))
    assert span.value == text


def test_model_span_over_local_is_cut_not_dropped() -> None:
    text = "Петров Иван, тел. +7 (999) 123-45-67"
    phone_start = text.index("+7")
    client = model_client({"type": "person", "value": text})

    result = detect(text, [], client)

    assert [(span.type, span.value) for span in result.spans] == [
        ("person", "Петров Иван, тел."),
        ("phone", "+7 (999) 123-45-67"),
    ]
    assert (result.spans[0].start, result.spans[0].end) == (0, phone_start - 1)
    assert result.spans[1].start == phone_start


def test_model_failure_keeps_local_findings() -> None:
    text = "тел. +7 (999) 123-45-67"
    client = StubClient(error=TimeoutError())

    result = detect(text, [], client)

    assert result.model_status == "failed"
    assert [(span.type, span.value) for span in result.spans] == [("phone", "+7 (999) 123-45-67")]


def test_positions_are_unicode() -> None:
    text = "🙂 Иванов Иван"
    client = model_client({"type": "person", "value": "Иванов Иван"})

    result = detect(text, [], client)

    assert [(span.start, span.end) for span in result.spans] == [(2, 13)]


def test_fragment_with_label_is_searched_in_parts() -> None:
    text = "ООО «Ромашка» и Иван Петров"
    client = model_client({"type": "organization", "value": "ООО [СЕКРЕТ_1]"})

    result = detect(text, ["Ромашка"], client)

    assert [(span.type, span.value) for span in result.spans] == [
        ("organization", "ООО"),
        ("secret", "Ромашка"),
    ]
