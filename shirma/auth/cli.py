"""Создание первого администратора командой ``flask create-admin``."""

import click
from sqlalchemy import func, select
from werkzeug.security import generate_password_hash

from shirma.models import User, db


@click.command("create-admin")
@click.option("--login", prompt="Логин")
@click.option("--password", prompt="Пароль", hide_input=True, confirmation_prompt=True)
def create_admin(login: str, password: str) -> None:
    """Создать администратора с постоянным паролем."""
    login = login.strip()
    if not login:
        raise click.ClickException("Логин не может быть пустым")
    if not password:
        raise click.ClickException("Пароль не может быть пустым")

    existing = db.session.scalar(select(User).where(func.lower(User.login) == login.lower()))
    if existing is not None:
        raise click.ClickException("Пользователь с таким логином уже есть")

    db.session.add(
        User(
            login=login,
            password_hash=generate_password_hash(password),
            role="admin",
            is_active=True,
            must_change_password=False,
        )
    )
    db.session.commit()
    click.echo(f"Админ {login} создан.")
