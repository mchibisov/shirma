"""Формы входа и смены пароля."""

from flask_wtf import FlaskForm
from wtforms import HiddenField, PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, Optional


class LoginForm(FlaskForm):
    """Логин и пароль."""

    login = StringField("Логин", validators=[DataRequired(message="Введите логин")])
    password = PasswordField("Пароль", validators=[DataRequired(message="Введите пароль")])
    next = HiddenField()
    submit = SubmitField("Войти")


class ChangePasswordForm(FlaskForm):
    """Текущий пароль, новый пароль и необязательное подтверждение."""

    current_password = PasswordField(
        "Текущий пароль", validators=[DataRequired(message="Введите текущий пароль")]
    )
    new_password = PasswordField(
        "Новый пароль", validators=[DataRequired(message="Введите новый пароль")]
    )
    confirm_password = PasswordField("Повторите новый пароль", validators=[Optional()])
    submit = SubmitField("Сменить пароль")
