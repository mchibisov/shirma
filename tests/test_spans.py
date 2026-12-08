"""Тесты общего типа находки и меток."""

import pytest

from shirma.spans import DATA_TYPES, LABELS, Span, label_for, label_name


@pytest.mark.parametrize("start,end", [(-1, 2), (1, 1), (3, 2)])
def test_span_rejects_bad_bounds(start: int, end: int) -> None:
    with pytest.raises(ValueError):
        Span(start, end, "phone", "x", "pattern")


def test_span_keeps_fields() -> None:
    span = Span(0, 5, "phone", "+7 99", "manual")

    assert (span.start, span.end, span.type, span.value, span.source) == (
        0,
        5,
        "phone",
        "+7 99",
        "manual",
    )


def test_label_for_every_type() -> None:
    for data_type in DATA_TYPES:
        assert label_for(data_type, 1) == f"[{LABELS[data_type]}_1]"
        assert label_name(data_type) == LABELS[data_type]


def test_label_rejects_unknown_type() -> None:
    with pytest.raises(ValueError):
        label_for("unknown", 1)


@pytest.mark.parametrize("number", [0, -1])
def test_label_rejects_bad_number(number: int) -> None:
    with pytest.raises(ValueError):
        label_for("phone", number)
