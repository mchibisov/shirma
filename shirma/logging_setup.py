"""Структурный журнал запросов: одна JSON-строка без тел и параметров."""

import json
import logging
import sys
import time

from flask import Flask, Response, request, session

logger = logging.getLogger("shirma.request")


class _StdoutHandler(logging.StreamHandler):
    """Берёт ``sys.stdout`` в момент записи, а не при создании приложения."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self):
        return sys.stdout


def _without_request_line(record: logging.LogRecord) -> bool:
    """Сервер разработки пишет строку запроса вместе с параметрами: убрать."""
    return "HTTP/" not in record.getMessage()


def _configure_loggers() -> None:
    if not any(isinstance(handler, _StdoutHandler) for handler in logger.handlers):
        handler = _StdoutHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logging.getLogger("werkzeug").addFilter(_without_request_line)
    # Предупреждения pypdf цитируют содержимое файла.
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def _session_user_id() -> int | None:
    """Пользователь из сессии Flask-Login без запроса к БД."""
    try:
        return int(session["_user_id"])
    except (KeyError, TypeError, ValueError):
        return None


def init_request_logging(app: Flask) -> None:
    """Подключить журнал. Вызывать до остальных ``before_request``."""
    _configure_loggers()

    @app.before_request
    def _start() -> None:
        request.environ["shirma.started"] = time.perf_counter()
        # Запоминаем заранее: после выхода сессия уже пуста.
        request.environ["shirma.session_user_id"] = _session_user_id()

    @app.after_request
    def _log(response: Response) -> Response:
        if request.path.startswith("/api/"):
            user_id = request.environ.get("shirma.user_id")
        else:
            user_id = _session_user_id() or request.environ.get("shirma.session_user_id")
        started = request.environ.get("shirma.started")
        duration = None if started is None else round((time.perf_counter() - started) * 1000, 1)
        logger.info(
            json.dumps(
                {
                    "event": "request",
                    "method": request.method,
                    # Незнакомый адрес может содержать что угодно, его не пишем.
                    "path": request.path if request.url_rule else "<unmatched>",
                    "status": response.status_code,
                    "duration_ms": duration,
                    "user_id": user_id,
                },
                ensure_ascii=False,
            )
        )
        return response
