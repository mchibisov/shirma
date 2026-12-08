"""Маршруты входа, выхода и смены пароля."""

from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from shirma.auth import bp
from shirma.auth.forms import ChangePasswordForm, LoginForm
from shirma.models import AuditLog, User, db

LOGIN_ERROR = "Неверный логин или пароль. После 5 неудач вход закрыт на 5 минут"
LOCK_LIMIT = 5
LOCK_WINDOW = timedelta(minutes=5)
# Совпадает с минимумом временного пароля в админке.
MIN_PASSWORD_LENGTH = 10
PASSWORD_CHANGE_ENDPOINTS = {"auth.change_password", "auth.logout", "static", "web.health"}


def _now() -> datetime:
    return datetime.now(UTC)


def _safe_next(target: str | None) -> str | None:
    """Разрешить только относительный адрес внутри приложения."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return None
    if "\\" in target:
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return None
    return target


def _find_user(login: str, *, lock: bool) -> User | None:
    statement = select(User).where(func.lower(User.login) == login.strip().lower())
    if lock:
        statement = statement.with_for_update()
    return db.session.scalar(statement)


def _is_locked(user_id: int) -> bool:
    """Пять неудач в пределах окна закрывают вход на 5 минут после пятой."""
    statement = (
        select(AuditLog.created_at)
        .where(AuditLog.user_id == user_id, AuditLog.action == "login_failed")
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(LOCK_LIMIT)
    )
    # SQLite возвращает время без пояса, записано оно в UTC.
    times = [
        item if item.tzinfo else item.replace(tzinfo=UTC) for item in db.session.scalars(statement)
    ]
    if len(times) < LOCK_LIMIT:
        return False
    return times[0] - times[-1] <= LOCK_WINDOW and _now() - times[0] < LOCK_WINDOW


def _redirect_after_login(user: User, next_url: str | None):
    if user.must_change_password:
        if next_url:
            return redirect(url_for("auth.change_password", next=next_url))
        return redirect(url_for("auth.change_password"))
    if next_url:
        return redirect(next_url)
    return redirect(url_for("web.index"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Вход по логину и паролю."""
    if current_user.is_authenticated:
        return _redirect_after_login(current_user, None)

    form = LoginForm()
    if request.method == "GET":
        form.next.data = _safe_next(request.args.get("next")) or ""

    if form.validate_on_submit():
        user = _find_user(form.login.data or "", lock=True)
        if user is not None and _is_locked(user.id):
            return (
                render_template("auth/login.html", form=form, error=LOGIN_ERROR),
                429,
            )

        password_ok = user is not None and check_password_hash(
            user.password_hash, form.password.data or ""
        )
        if user is None or not password_ok or not user.is_active:
            db.session.add(
                AuditLog(user_id=user.id if user is not None else None, action="login_failed")
            )
            db.session.commit()
            return render_template("auth/login.html", form=form, error=LOGIN_ERROR), 200

        db.session.add(AuditLog(user_id=user.id, action="login"))
        db.session.commit()
        login_user(user)
        return _redirect_after_login(user, _safe_next(form.next.data))

    error = "Введите логин и пароль." if form.is_submitted() else None
    return render_template("auth/login.html", form=form, error=error), 200


@bp.post("/logout")
@login_required
def logout():
    """Выйти из учётной записи."""
    db.session.add(AuditLog(user_id=current_user.id, action="logout"))
    db.session.commit()
    logout_user()
    return redirect(url_for("auth.login"))


@bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    """Сменить свой пароль, в том числе временный."""
    forced = bool(current_user.must_change_password)
    form = ChangePasswordForm()
    error = None

    if form.validate_on_submit():
        current_password = form.current_password.data or ""
        new_password = form.new_password.data or ""
        confirmation = form.confirm_password.data or ""

        if not check_password_hash(current_user.password_hash, current_password):
            error = "Текущий пароль неверен."
        elif check_password_hash(current_user.password_hash, new_password):
            error = "Новый пароль не должен совпадать с текущим."
        elif confirmation and confirmation != new_password:
            error = "Пароли не совпадают."
        elif len(new_password) < MIN_PASSWORD_LENGTH or not new_password.strip():
            error = f"Новый пароль должен быть не короче {MIN_PASSWORD_LENGTH} знаков."
        else:
            current_user.password_hash = generate_password_hash(new_password)
            current_user.must_change_password = False
            db.session.add(AuditLog(user_id=current_user.id, action="password_changed"))
            db.session.commit()
            flash("Пароль изменён.", "ok")
            return redirect(_safe_next(request.args.get("next")) or url_for("web.index"))
    elif form.is_submitted():
        error = "Заполните все поля."

    return (
        render_template(
            "auth/change_password.html",
            form=form,
            error=error,
            forced=forced,
        ),
        200,
    )


@bp.before_app_request
def _block_inactive_users():
    """Отключённый пользователь теряет и открытую сессию."""
    if current_user.is_authenticated and not current_user.is_active:
        logout_user()
        return redirect(url_for("auth.login"))
    return None


@bp.before_app_request
def _require_password_change():
    """С временным паролем доступны только смена пароля и выход."""
    if not current_user.is_authenticated or not current_user.must_change_password:
        return None
    if request.endpoint in PASSWORD_CHANGE_ENDPOINTS:
        return None
    return redirect(url_for("auth.change_password"))
