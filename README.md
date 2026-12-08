# Ширма

Сервис обезличивает текст перед тем, как его отправят в нейросеть. Персональные данные
заменяются метками вроде `[ТЕЛЕФОН_1]`, а после ответа нейросети метки можно вернуть
на исходные значения.

## Что делает сервис

- Ищет в тексте телефоны, email, паспорта, СНИЛС, ИНН, номера карт и счетов. Это делают
  шаблоны, и контрольные суммы (СНИЛС, ИНН, карта) тоже проверяются.
- Ищет слова из словаря секретов, которые ведёт администратор. Регистр не важен.
- Ищет ФИО, адреса и организации через GigaChat.
- По правилам для каждого типа данных маскирует, пропускает или запрещает выдачу результата.
- Даёт сотруднику проверить находки в браузере: снять лишнее или добавить пропущенное.
- Заменяет найденное метками и сохраняет запись. Таблица замен хранится в зашифрованном виде.
- Восстанавливает значения по меткам в ответе нейросети.
- Даёт API с токеном: `POST /api/v1/anonymize` и `POST /api/v1/restore`.

## Чего сервис не делает

- Не гарантирует, что найдено всё. Модель может что-то пропустить, поэтому результат нужно
  проверить человеком.
- Не распознаёт сканы и картинки (нет OCR). Файлы принимаются только с текстовым слоем.
- Не отправляет текст в нейросети сам. Единственный внешний сервис в этой версии
  это GigaChat, и через него уходит только текст, который ищет модель.
- Не хранит исходный текст. Хранятся обезличенный текст и зашифрованная таблица замен.
- Не регистрирует пользователей сам. Первого админа создаёт команда, а остальных заводит админ.
- Не принимает текст длиннее 20 000 знаков и файлы больше 5 МБ.

Подробные ограничения перечислены в `docs/10-support.md` (раздел 4).

## Запуск через docker compose

Нужны Docker с плагином compose и доступ к GigaChat (ключ авторизации).

### 1. Создать файл .env

Положите рядом с `compose.yaml` файл `.env`. Значения секретов создаются командами ниже,
в README и в репозиторий их не пишут. Файл нельзя коммитить.

| Переменная | Что это | Откуда взять |
|---|---|---|
| `SECRET_KEY` | ключ подписи сессий | команда генерации ниже |
| `ENCRYPTION_KEY` | ключ шифрования записей (Fernet). После первого запуска его нельзя менять: старые записи станут нечитаемыми | команда генерации ниже |
| `POSTGRES_PASSWORD` | пароль пользователя `shirma` в PostgreSQL | команда генерации ниже |
| `GIGACHAT_CREDENTIALS` | ключ авторизации GigaChat | личный кабинет GigaChat |
| `GIGACHAT_SCOPE` | область доступа GigaChat | личный кабинет GigaChat |
| `GIGACHAT_MODEL` | модель GigaChat | имя модели, которое вы используете |

Необязательные переменные:

- `SESSION_COOKIE_SECURE=true` включает флаг `Secure` у cookie. Нужен, если доступ идёт
  по HTTPS через прокси. По умолчанию выключен.
- `GIGACHAT_BASE_URL` адрес API GigaChat. Если не задан, используется значение из кода.

`DATABASE_URL` задавать не нужно: `compose.yaml` собирает её из `POSTGRES_PASSWORD`.

### 2. Сгенерировать секреты

```bash
# SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(48))"

# POSTGRES_PASSWORD
python3 -c "import secrets; print(secrets.token_urlsafe(32))"

# ENCRYPTION_KEY (нужен пакет cryptography)
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Если `cryptography` не установлен на хосте, последнюю команду можно выполнить внутри образа
после сборки: `docker compose run --rm --no-deps app python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

### 3. Запустить

```bash
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:8000/health
```

Что должно быть видно:

- `db` работает и становится `healthy`;
- `migrate` выполняет миграции и завершается с кодом 0;
- `app` становится `healthy`;
- `/health` отвечает `{"status": "ok"}`.

Порт приложения опубликован только на `127.0.0.1:8000`. PostgreSQL наружу не открыт.
Для доступа пользователей поставьте перед приложением HTTPS-прокси (см. `docs/09-deployment.md`).

Логи: `docker compose logs -f app`.

## Первый админ

Саморегистрации нет. Первого администратора создаёт команда внутри контейнера:

```bash
docker compose exec app flask --app shirma create-admin
```

Команда спросит логин и пароль. Дальше пользователей заводит админ в разделе «Пользователи».

## Разработка

Нужны Python 3.13 и [uv](https://docs.astral.sh/uv/).

```bash
uv sync

# переменные нужны при каждом запуске; без SECRET_KEY и ENCRYPTION_KEY приложение не стартует
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export ENCRYPTION_KEY="$(uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"

uv run flask --app shirma db upgrade     # без DATABASE_URL база SQLite в shirma.db
uv run flask --app shirma create-admin
uv run flask --app shirma run            # по умолчанию http://127.0.0.1:5000
```

Без `GIGACHAT_CREDENTIALS` сервис работает, но поиск ФИО, адресов и организаций через
GigaChat не выполняется: ответ приходит с предупреждением.

### Тесты и проверки

```bash
uv run pytest                    # тесты на SQLite; GigaChat заменён заглушкой
uv run ruff check
uv run ruff format --check
uv run bandit -r shirma
```

Для тестов на PostgreSQL задайте `TEST_DATABASE_URL` (так делает CI).

## Пример запроса к API

Токен выпускает администратор на странице `/admin/tokens`. Он показывается один раз.
Текст до 20 000 знаков, тело запроса до 5 МБ.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/anonymize \
  -H "Authorization: Bearer <ваш_токен>" \
  -H "Content-Type: application/json" \
  -d '{"text": "Паспорт 4510 123456, тел. +7 900 123-45-67", "allow_partial": false}'
```

Ответ:

```json
{
  "document_id": 1,
  "found": {"passport": 1, "phone": 1},
  "text": "Паспорт [ПАСПОРТ_1], тел. [ТЕЛЕФОН_1]",
  "warnings": []
}
```

- Если GigaChat недоступен и `allow_partial` равен `false`, ответ будет `503`. Со значением
  `true` вернётся результат только по шаблонам и словарю, и в `warnings` появится предупреждение.
- Восстановление ответа нейросети:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/restore \
  -H "Authorization: Bearer <ваш_токен>" \
  -H "Content-Type: application/json" \
  -d '{"document_id": 1, "text": "Ответ: [ТЕЛЕФОН_1] в договоре"}'
```

Ответ содержит `text`, а также списки `missing` (метки из записи, которых нет в тексте) и
`unknown` (метки, которых нет в записи).

Без токена или с отозванным токеном API отвечает `401`.

## Структура папок

```
compose.yaml, Dockerfile   запуск в Docker
docker/entrypoint.sh       точка входа образа: миграции или команда (по умолчанию gunicorn)
shirma/                    код приложения
  __init__.py              create_app: сборка приложения
  detection/               поиск: шаблоны, словарь, GigaChat, объединение находок
  masking/                 замена метками и восстановление
  documents/               сценарии, извлечение текста из файлов, история
  auth/, web/, api/, admin/ вход, экраны, API, админка
  templates/, static/      HTML и стили
migrations/                миграции БД (Alembic)
tests/                     тесты
accuracy/                  набор данных и скрипт замера точности
certs/                     корневой сертификат НУЦ Минцифры для GigaChat
docs/                      документы проекта
```

## Документы

- `SPEC.md`: спецификация и план в одном файле.
- `docs/01-analysis.md`: анализ задачи.
- `docs/02-requirements.md`: требования, критерии приёмки, роли.
- `docs/03-architecture.md`: архитектура и правила импорта.
- `docs/04-plan.md`: план работ.
- `docs/09-deployment.md`: развёртывание на сервере, `.env`, HTTPS, резервные копии, обновление.
- `docs/10-support.md`: замечания, известные ограничения, релизы.
- `docs/mockups/`: макеты экранов.
