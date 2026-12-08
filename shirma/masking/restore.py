"""Восстановление значений по меткам."""

import re
from collections.abc import Mapping

from shirma.spans import LABEL_RE


def restore_text(text: str, mapping: Mapping[str, str]) -> tuple[str, list[str], list[str]]:
    """Подставить значения по меткам за один проход.

    Вернуть текст, пропавшие метки (есть в таблице, нет в тексте)
    и незнакомые метки (есть в тексте, нет в таблице).
    """
    seen: set[str] = set()
    unknown: dict[str, None] = {}

    def replace(match: re.Match[str]) -> str:
        label = match.group()
        if label in mapping:
            seen.add(label)
            return mapping[label]
        unknown.setdefault(label, None)
        return label

    restored = LABEL_RE.sub(replace, text)
    missing = [label for label in mapping if label not in seen]
    return restored, missing, list(unknown)
