"""Маршруты админки. Тексты и записи пользователей здесь не читаются."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Final

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from shirma.admin import bp
from shirma.auth.decorators import admin_required
from shirma.models import ApiToken, AuditLog, DetectionStat, SecretTerm, TypeRule, User, db

# Тип данных: название и кто ищет. Порядок как в макете.
RULE_TYPES: Final = {
    "person": ("ФИО", "GigaChat"),
    "address": ("Адрес", "GigaChat"),
    "organization": ("Организация", "GigaChat"),
    "phone": ("Телефон", "шаблон"),
    "email": ("Email", "шаблон"),
    "passport": ("Паспорт РФ", "шаблон"),
    "snils": ("СНИЛС", "шаблон"),
    "inn": ("ИНН", "шаблон"),
    "card": ("Банковская карта", "шаблон"),
    "account": ("Расчётный счёт", "шаблон"),
    "secret": ("Секретное слово", "словарь"),
}
ACTIONS: Final = {"mask": "Маскировать", "block": "Запрещать", "skip": "Пропускать"}
ROLES: Final = {"employee": "Сотрудник", "admin": "Админ"}
MIN_PASSWORD_LENGTH: Final = 10
MAX_LOGIN_LENGTH: Final = 64
MAX_TERM_LENGTH: Final = 200
MAX_TOKEN_NAME_LENGTH: Final = 100
TOKEN_PREFIX: Final = "shirma_"
STATS_DAYS: Final = 30


def _back(endpoint: str, message: str, category: str = "err"):
    flash(message, category)
    return redirect(url_for(endpoint))


# Правила


@bp.get("/")
@admin_required
def index():
    """Первый раздел админки: правила по типам данных."""
    actions = {rule.data_type: rule.action for rule in db.session.scalars(select(TypeRule))}
    return render_template(
        "admin/index.html", types=RULE_TYPES, actions=ACTIONS, current=actions, section="rules"
    )


@bp.post("/rules")
@admin_required
def save_rules():
    """Сохранить все правила разом или не менять ничего."""
    chosen = {data_type: request.form.get(data_type) for data_type in RULE_TYPES}
    if any(action not in ACTIONS for action in chosen.values()):
        abort(400)
    for data_type, action in chosen.items():
        db.session.merge(TypeRule(data_type=data_type, action=action))
    db.session.commit()
    return _back("admin.index", "Правила сохранены.", "ok")


# Словарь


@bp.get("/dictionary")
@admin_required
def dictionary():
    """Секретные слова и кто их добавил."""
    rows = db.session.execute(
        select(SecretTerm, User.login)
        .join(User, User.id == SecretTerm.created_by)
        .order_by(SecretTerm.created_at.desc(), SecretTerm.id.desc())
    ).all()
    return render_template(
        "admin/dictionary.html", rows=rows, max_length=MAX_TERM_LENGTH, section="dictionary"
    )


@bp.post("/dictionary")
@admin_required
def add_term():
    """Добавить слово или фразу, дубликат без учёта регистра не принимается."""
    term = " ".join(request.form.get("term", "").split())
    if not term or len(term) > MAX_TERM_LENGTH:
        return _back("admin.dictionary", f"Введите от 1 до {MAX_TERM_LENGTH} знаков.")
    # Сравнение в Python: lower() в SQLite не меняет регистр кириллицы.
    known = {item.casefold() for item in db.session.scalars(select(SecretTerm.term))}
    duplicate = "Такое слово уже есть в словаре."
    if term.casefold() in known:
        return _back("admin.dictionary", duplicate)
    db.session.add(SecretTerm(term=term, created_by=current_user.id))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _back("admin.dictionary", duplicate)
    return _back("admin.dictionary", "Слово добавлено.", "ok")


@bp.post("/dictionary/<int:term_id>/delete")
@admin_required
def delete_term(term_id: int):
    """Удалить слово из словаря."""
    db.session.delete(db.get_or_404(SecretTerm, term_id))
    db.session.commit()
    return _back("admin.dictionary", "Слово удалено.", "ok")


# Пользователи


def _password_error(password: str) -> str | None:
    if len(password) < MIN_PASSWORD_LENGTH or not password.strip():
        return f"Временный пароль должен быть не короче {MIN_PASSWORD_LENGTH} знаков."
    return None


@bp.get("/users")
@admin_required
def users():
    """Учётные записи без их документов и текстов."""
    return render_template(
        "admin/users.html",
        users=db.session.scalars(select(User).order_by(User.id)).all(),
        roles=ROLES,
        min_password=MIN_PASSWORD_LENGTH,
        max_login=MAX_LOGIN_LENGTH,
        section="users",
    )


@bp.post("/users")
@admin_required
def create_user():
    """Создать пользователя с временным паролем."""
    login = request.form.get("login", "").strip()
    password = request.form.get("password", "")
    role = request.form.get("role", "")
    if role not in ROLES:
        abort(400)
    if not login or len(login) > MAX_LOGIN_LENGTH:
        return _back("admin.users", f"Логин: от 1 до {MAX_LOGIN_LENGTH} знаков.")
    if error := _password_error(password):
        return _back("admin.users", error)
    duplicate = "Пользователь с таким логином уже есть."
    known = {item.casefold() for item in db.session.scalars(select(User.login))}
    if login.casefold() in known:
        return _back("admin.users", duplicate)
    db.session.add(
        User(
            login=login,
            password_hash=generate_password_hash(password),
            role=role,
            is_active=True,
            must_change_password=True,
        )
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _back("admin.users", duplicate)
    return _back("admin.users", "Пользователь создан. Передайте ему временный пароль.", "ok")


@bp.post("/users/<int:user_id>/disable")
@admin_required
def disable_user(user_id: int):
    """Отключить пользователя, но не себя."""
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        return _back("admin.users", "Нельзя отключить самого себя.")
    user.is_active = False
    db.session.commit()
    return _back("admin.users", "Пользователь отключён.", "ok")


@bp.post("/users/<int:user_id>/enable")
@admin_required
def enable_user(user_id: int):
    """Вернуть доступ."""
    db.get_or_404(User, user_id).is_active = True
    db.session.commit()
    return _back("admin.users", "Пользователь включён.", "ok")


@bp.post("/users/<int:user_id>/reset-password")
@admin_required
def reset_password(user_id: int):
    """Задать временный пароль и записать сброс в ``audit_log``."""
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        # Свой пароль меняется только с указанием текущего (F1).
        return _back("admin.users", "Свой пароль меняется на странице смены пароля.")
    password = request.form.get("password", "")
    if error := _password_error(password):
        return _back("admin.users", error)
    user.password_hash = generate_password_hash(password)
    user.must_change_password = True
    db.session.add(
        AuditLog(user_id=current_user.id, target_user_id=user.id, action="password_reset")
    )
    db.session.commit()
    return _back("admin.users", "Пароль сброшен. Передайте пользователю временный.", "ok")


# API-токены


def _tokens_page(new_token: str | None = None):
    rows = db.session.execute(
        select(ApiToken, User.login, User.is_active)
        .join(User, User.id == ApiToken.user_id)
        .order_by(ApiToken.created_at.desc(), ApiToken.id.desc())
    ).all()
    return render_template(
        "admin/tokens.html",
        rows=rows,
        new_token=new_token,
        max_length=MAX_TOKEN_NAME_LENGTH,
        section="tokens",
    )


@bp.get("/tokens")
@admin_required
def tokens():
    """Список токенов без самих значений."""
    return _tokens_page()


@bp.post("/tokens")
@admin_required
def create_token():
    """Выпустить токен и показать его в этом единственном ответе.

    Без перенаправления: значение не должно попасть ни в URL, ни в cookie сессии.
    В БД остаётся SHA-256 от всей строки токена, вместе с префиксом.
    """
    name = request.form.get("name", "").strip()
    if not name or len(name) > MAX_TOKEN_NAME_LENGTH:
        return _back("admin.tokens", f"Название: от 1 до {MAX_TOKEN_NAME_LENGTH} знаков.")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    db.session.add(
        ApiToken(
            user_id=current_user.id,
            name=name,
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
        )
    )
    db.session.commit()
    return _tokens_page(token)


@bp.post("/tokens/<int:token_id>/revoke")
@admin_required
def revoke_token(token_id: int):
    """Отозвать токен; запись остаётся."""
    token = db.get_or_404(ApiToken, token_id)
    if token.revoked_at is None:
        token.revoked_at = datetime.now(UTC)
        db.session.commit()
    return _back("admin.tokens", "Токен отозван.", "ok")


# Статистика


@bp.get("/stats")
@admin_required
def stats():
    """Только количества за период: ни значений, ни текстов."""
    since = datetime.now(UTC) - timedelta(days=STATS_DAYS)
    requests_by_action = dict(
        db.session.execute(
            select(AuditLog.action, func.count(AuditLog.id))
            .where(
                AuditLog.action.in_(("anonymize", "anonymize_no_model")),
                AuditLog.created_at >= since,
            )
            .group_by(AuditLog.action)
        ).all()
    )
    total = func.sum(DetectionStat.count)
    found = db.session.execute(
        select(DetectionStat.data_type, total)
        .where(DetectionStat.created_at >= since)
        .group_by(DetectionStat.data_type)
        .order_by(total.desc(), DetectionStat.data_type)
    ).all()
    return render_template(
        "admin/stats.html",
        days=STATS_DAYS,
        records=sum(requests_by_action.values()),
        without_model=requests_by_action.get("anonymize_no_model", 0),
        found=found,
        found_total=sum(count for _, count in found),
        titles={key: title for key, (title, _) in RULE_TYPES.items()} | {"other": "Другое"},
        section="stats",
    )
