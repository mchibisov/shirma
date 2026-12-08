"""Поиск фрагментов модели и объединение находок."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from shirma.detection.dictionary import find_terms
from shirma.detection.gigachat import (
    ChatClient,
    ModelFragment,
    ModelStatus,
    find_named_entities,
)
from shirma.detection.patterns import find_patterns
from shirma.spans import LABEL_RE, DataType, Source, Span, label_for

# Падежные окончания русских ФИО. Нужны только для поиска других форм уже
# найденного имени: модель часто возвращает именительный падеж вместо формы
# из документа. Длинные окончания идут первыми, чтобы основа отрезалась верно.
_CASE_ENDINGS: Final[tuple[str, ...]] = (
    "ыми",
    "ими",
    "ого",
    "его",
    "ому",
    "ему",
    "ами",
    "ями",
    "ой",
    "ей",
    "ом",
    "ем",
    "ым",
    "им",
    "ам",
    "ям",
    "ах",
    "ях",
    "а",
    "я",
    "у",
    "ю",
    "е",
    "и",
    "ы",
    "о",
    "ь",
    "й",
)
_CASE_ALTERNATION: Final[str] = "|".join([*(re.escape(item) for item in _CASE_ENDINGS), ""])
_NAME_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"[А-ЯЁA-Z][А-ЯЁA-Zа-яёa-z-]+")
_QUOTE_CHARS: Final[str] = "«»„“”\"'"
_QUOTE_CLASS: Final[str] = rf"[{re.escape(_QUOTE_CHARS)}]"
_SEPARATOR_CLASS: Final[str] = rf"[\s{re.escape(_QUOTE_CHARS)}]"
_VOWELS: Final[str] = "аеёиоуыэюяь"
_QUOTED_RE: Final[re.Pattern[str]] = re.compile(r"[«„“\"]([^«»„“”\"\n]{2,})[»“”\"]")


@dataclass(frozen=True, slots=True)
class DetectionResult:
    """Непересекающиеся находки в координатах исходного текста и статус модели."""

    spans: list[Span]
    model_status: ModelStatus


def detect(text: str, terms: Iterable[str], client: ChatClient) -> DetectionResult:
    """Запустить шаблоны, словарь и модель, объединить находки.

    Модель получает текст, где шаблонные данные и слова словаря заменены
    метками. Найденные ею фрагменты ищутся в исходном тексте целыми словами,
    все вхождения, а ФИО ещё и в других падежных формах; выдуманные
    фрагменты отбрасываются.
    """
    local = _merge_overlaps(text, [*find_patterns(text), *find_terms(text, terms)])
    if not text.strip():
        return DetectionResult(local, "ok")

    answer = find_named_entities(_text_for_model(text, local), client)
    model_spans = _find_model_spans(text, answer.fragments)
    return DetectionResult(_combine(text, local, model_spans), answer.status)


def _text_for_model(text: str, local: list[Span]) -> str:
    """Скрыть локальные находки метками перед отправкой модели."""
    pieces: list[str] = []
    cursor = 0
    numbers: dict[str, int] = {}
    for span in local:
        pieces.append(text[cursor : span.start])
        number = numbers.get(span.type, 0) + 1
        numbers[span.type] = number
        pieces.append(label_for(span.type, number))
        cursor = span.end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _find_model_spans(text: str, fragments: Iterable[ModelFragment]) -> list[Span]:
    """Найти названные моделью фрагменты в тексте: целиком, все вхождения.

    Для ФИО дополнительно ищутся другие падежные формы: модель может вернуть
    имя в именительном падеже, которого в документе нет. Организация без
    точного совпадения ищется по названию в кавычках, если модель ошиблась
    с организационно-правовой формой.
    """
    result: list[Span] = []
    seen: set[tuple[int, int, str]] = set()
    for fragment in fragments:
        for part in _split_by_labels(fragment.value):
            part = part.strip()
            if not part or not re.search(r"\w", part):
                continue
            patterns = [_literal_pattern(part)]
            if fragment.type == "person":
                case_pattern = _person_case_pattern(part)
                if case_pattern is not None:
                    patterns.append(case_pattern)
            found = False
            for pattern in patterns:
                for match in pattern.finditer(text):
                    found = True
                    _add_model_span(result, seen, match, fragment.type)
            if not found and fragment.type == "organization":
                core_pattern = _quoted_core_pattern(part)
                if core_pattern is not None:
                    for match in core_pattern.finditer(text):
                        _add_model_span(result, seen, match, fragment.type)
    return result


def _add_model_span(
    result: list[Span],
    seen: set[tuple[int, int, str]],
    match: re.Match[str],
    data_type: DataType,
) -> None:
    """Добавить совпадение один раз, сохранив координаты исходного текста."""
    key = (match.start(), match.end(), data_type)
    if key in seen:
        return
    seen.add(key)
    result.append(Span(match.start(), match.end(), data_type, match.group(), "model"))


def _literal_pattern(value: str) -> re.Pattern[str]:
    """Собрать шаблон точного фрагмента с гибкими пробелами и кавычками."""
    return re.compile(rf"(?<!\w){_flexible_body(value)}(?!\w)", re.IGNORECASE)


def _flexible_body(value: str) -> str:
    """Экранировать фрагмент, разрешив любые пробелы и кавычки между словами."""
    pieces: list[str] = []
    for char in value:
        if char.isspace():
            separator = _SEPARATOR_CLASS + "+"
            if not pieces or pieces[-1] != separator:
                pieces.append(separator)
        elif char in _QUOTE_CHARS:
            pieces.append(_QUOTE_CLASS + "?")
        else:
            pieces.append(re.escape(char))
    return "".join(pieces)


def _person_case_pattern(value: str) -> re.Pattern[str] | None:
    """Собрать шаблон других падежных форм ФИО, если фрагмент похож на имя."""
    tokens = value.split()
    if not tokens or any(_NAME_TOKEN_RE.fullmatch(token) is None for token in tokens):
        return None
    minimum = 3 if len(tokens) > 1 else 4
    parts: list[str] = []
    for token in tokens:
        stem = _person_stem(token, minimum)
        if stem is None:
            return None
        parts.append(_stem_pattern(stem))
    body = r"\s+".join(parts)
    return re.compile(rf"(?<!\w){body}(?!\w)")


def _person_stem(token: str, minimum: int) -> str | None:
    """Отрезать падежное окончание, оставив основу не короче ``minimum``."""
    lowered = token.lower()
    for ending in _CASE_ENDINGS:
        if not lowered.endswith(ending):
            continue
        stem = lowered[: -len(ending)]
        if len(stem) < minimum:
            continue
        if ending == "ей" and stem[-1] not in _VOWELS:
            # Андрей, Сергей: здесь «ей» часть основы, падежное окончание — «й».
            continue
        return stem
    if len(lowered) >= minimum:
        return lowered
    return None


def _stem_pattern(stem: str) -> str:
    """Шаблон слова с той же основой и любым падежным окончанием."""
    first, rest = stem[0], stem[1:]
    return rf"[{re.escape(first.upper())}](?i:{re.escape(rest)}(?:{_CASE_ALTERNATION}))"


def _quoted_core_pattern(value: str) -> re.Pattern[str] | None:
    """Шаблон названия в кавычках без организационно-правовой формы."""
    match = _QUOTED_RE.search(value)
    if match is None:
        return None
    core = match.group(1).strip()
    if not core:
        return None
    return re.compile(rf"[«„“\"]{_flexible_body(core)}[»“”\"]", re.IGNORECASE)


def _split_by_labels(value: str) -> list[str]:
    """Разрезать фрагмент по служебным меткам: части ищутся отдельно."""
    parts: list[str] = []
    cursor = 0
    for match in LABEL_RE.finditer(value):
        parts.append(value[cursor : match.start()])
        cursor = match.end()
    parts.append(value[cursor:])
    return parts


def _combine(text: str, local: list[Span], model_spans: Iterable[Span]) -> list[Span]:
    """Локальные находки главнее: модель обрезается по их границам, а не теряется."""
    pieces: list[Span] = []
    for span in model_spans:
        pieces.extend(_subtract(text, span, local))
    combined = [*local, *_merge_overlaps(text, pieces)]
    return sorted(combined, key=lambda span: (span.start, span.end))


def _subtract(text: str, span: Span, blockers: list[Span]) -> list[Span]:
    """Убрать из находки модели части, занятые локальными находками."""
    pieces: list[Span] = []
    cursor = span.start
    for block in blockers:
        if block.end <= cursor:
            continue
        if block.start >= span.end:
            break
        if block.start > cursor:
            piece = _trim_span(text, cursor, block.start, span.type, "model")
            if piece is not None:
                pieces.append(piece)
        cursor = max(cursor, block.end)
        if cursor >= span.end:
            break
    if cursor < span.end:
        piece = _trim_span(text, cursor, span.end, span.type, "model")
        if piece is not None:
            pieces.append(piece)
    return pieces


def _trim_span(text: str, start: int, end: int, data_type: DataType, source: Source) -> Span | None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if start >= end:
        return None
    return Span(start, end, data_type, text[start:end], source)


def _merge_overlaps(text: str, spans: Iterable[Span]) -> list[Span]:
    """Слить пересекающиеся находки в общий отрезок с типом более длинной."""
    ordered = sorted(spans, key=lambda span: (span.start, span.end))
    result: list[Span] = []
    for span in ordered:
        if not result or span.start >= result[-1].end:
            result.append(span)
            continue
        previous = result[-1]
        start = min(previous.start, span.start)
        end = max(previous.end, span.end)
        winner = previous if previous.end - previous.start >= span.end - span.start else span
        result[-1] = Span(start, end, winner.type, text[start:end], winner.source)
    return result
