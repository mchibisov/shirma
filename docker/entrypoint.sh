#!/bin/sh
# Точка входа образа.
#   migrate        выполнить миграции БД (flask db upgrade) и выйти
#   любая команда  выполнить как есть (по умолчанию gunicorn из CMD)
set -eu

if [ "${1:-}" = "migrate" ]; then
    shift
    exec flask --app shirma db upgrade "$@"
fi

exec "$@"
