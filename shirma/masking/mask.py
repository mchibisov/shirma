"""Замена находок метками."""

from collections.abc import Iterable

from shirma.spans import LABEL_RE, Span, label_for, label_name


def mask_spans(text: str, spans: Iterable[Span]) -> tuple[str, dict[str, str]]:
    """Заменить находки метками. Вернуть текст и таблицу «метка → значение»."""
    reserved: dict[str, int] = {}
    for match in LABEL_RE.finditer(text):
        name, number = match.group(1).upper(), int(match.group(2))
        reserved[name] = max(reserved.get(name, 0), number)

    next_number = dict(reserved)
    value_labels: dict[str, str] = {}
    mapping: dict[str, str] = {}
    pieces: list[str] = []
    cursor = 0

    for span in sorted(spans, key=lambda item: (item.start, -item.end)):
        if span.start < cursor or span.end > len(text):
            continue
        value = text[span.start : span.end]
        if not value:
            continue
        label = value_labels.get(value)
        if label is None:
            name = label_name(span.type)
            number = next_number.get(name, 0) + 1
            next_number[name] = number
            label = label_for(span.type, number)
            value_labels[value] = label
            mapping[label] = value
        pieces.append(text[cursor : span.start])
        pieces.append(label)
        cursor = span.end

    pieces.append(text[cursor:])
    return "".join(pieces), mapping
