"""Замер точности распознавания: прогон accuracy/dataset.json через shirma.detection.merge.detect.

Запуск из корня проекта:
    python accuracy/run.py --no-model   # только шаблоны, клиент-заглушка
    python accuracy/run.py              # полный режим, настройки из .env
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shirma.detection.merge import detect  # noqa: E402
from shirma.spans import DATA_TYPES  # noqa: E402

DATASET = Path(__file__).resolve().parent / "dataset.json"


class StubClient:
    """Заглушка GigaChat: модель всегда отвечает пустым списком."""

    def chat(self, payload: object) -> object:
        message = SimpleNamespace(content="[]")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def build_real_client():
    from dotenv import load_dotenv

    from shirma.config import gigachat_settings
    from shirma.detection.gigachat import build_client

    load_dotenv(ROOT / ".env")
    return build_client(gigachat_settings())


def ratio(part: int, whole: int) -> str:
    return f"{part / whole:.2f}" if whole else "n/a"


def main() -> int:
    parser = argparse.ArgumentParser(description="Точность распознавания Ширмы")
    parser.add_argument("--no-model", action="store_true", help="не звать модель, клиент-заглушка")
    args = parser.parse_args()

    client = StubClient() if args.no_model else build_real_client()
    mode = "только шаблоны (клиент-заглушка)" if args.no_model else "шаблоны и GigaChat"

    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    gold_count: Counter[str] = Counter()
    errors: list[str] = []

    for item in dataset:
        text = item["text"]
        result = detect(text, [], client)
        predicted = Counter((span.type, span.value) for span in result.spans)
        gold = Counter((ent["type"], ent["value"]) for ent in item["entities"])
        for (data_type, _value), count in gold.items():
            gold_count[data_type] += count
        for key in set(predicted) | set(gold):
            matched = min(predicted[key], gold[key])
            tp[key[0]] += matched
            fp[key[0]] += predicted[key] - matched
            fn[key[0]] += gold[key] - matched
            for value in [key[1]] * (predicted[key] - matched):
                errors.append(f"№{item['id']} лишнее: {key[0]} «{value}»")
            for value in [key[1]] * (gold[key] - matched):
                errors.append(f"№{item['id']} пропущено: {key[0]} «{value}»")

    print(
        f"Режим: {mode}. Текстов: {len(dataset)}, эталонных находок: {sum(gold_count.values())}\n"
    )
    print("| Тип | Эталон | TP | FP | FN | Точность | Полнота |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for data_type in DATA_TYPES:
        if not (gold_count[data_type] or fp[data_type] or tp[data_type]):
            continue
        print(
            f"| {data_type} | {gold_count[data_type]} | {tp[data_type]} | {fp[data_type]} | "
            f"{fn[data_type]} | {ratio(tp[data_type], tp[data_type] + fp[data_type])} | "
            f"{ratio(tp[data_type], gold_count[data_type])} |"
        )
    total_tp = sum(tp.values())
    total_fp = sum(fp.values())
    total_gold = sum(gold_count.values())
    print(
        f"| **всего** | {total_gold} | {total_tp} | {total_fp} | {sum(fn.values())} | "
        f"{ratio(total_tp, total_tp + total_fp)} | {ratio(total_tp, total_gold)} |"
    )

    if errors:
        print("\nОшибки:")
        for line in errors:
            print(f"- {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
