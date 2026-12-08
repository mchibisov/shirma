"""Нагрузка на API. Только против копии с заглушкой модели (loadtests/stub_app.py).

    LOAD_TOKEN=... uv run locust -f loadtests/locustfile.py --headless \
        -u 20 -r 20 -t 1m --host http://127.0.0.1:8010
"""

import os

from locust import HttpUser, between, task

# Только вымышленные данные.
SHORT = (
    "Клиент Петров Иван Сергеевич, тел. +7 (999) 123-45-67, почта ivan@example.com, "
    "просит перенести встречу. "
)
LONG = (SHORT + "Остальной текст письма без персональных данных. " * 8) * 40


class ApiUser(HttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self) -> None:
        self.client.headers["Authorization"] = f"Bearer {os.environ['LOAD_TOKEN']}"
        self.record: tuple[int, str] | None = None
        self._anonymize(SHORT, "anonymize короткий")

    def _anonymize(self, text: str, name: str) -> None:
        with self.client.post(
            "/api/v1/anonymize", json={"text": text}, name=name, catch_response=True
        ) as response:
            if response.status_code != 200 or "Петров" in response.json()["text"]:
                response.failure(f"статус {response.status_code} или ФИО не заменено")
                return
            self.record = (response.json()["document_id"], response.json()["text"])

    @task(6)
    def anonymize_short(self) -> None:
        self._anonymize(SHORT, "anonymize короткий")

    @task(1)
    def anonymize_long(self) -> None:
        self._anonymize(LONG[:20_000], "anonymize 20 000 знаков")

    @task(3)
    def restore(self) -> None:
        if self.record is None:
            return
        document_id, text = self.record
        with self.client.post(
            "/api/v1/restore",
            json={"document_id": document_id, "text": text},
            catch_response=True,
        ) as response:
            if response.status_code != 200 or "Петров" not in response.json()["text"]:
                response.failure(f"статус {response.status_code} или значения не вернулись")
