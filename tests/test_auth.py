"""Вход, роли, временный пароль, лимит попыток и CSRF."""

from datetime import UTC, datetime, timedelta

from cryptography.fernet import Fernet
from sqlalchemy import func, select, update

from shirma import create_app
from shirma.auth.views import LOGIN_ERROR
from shirma.models import AuditLog, User, db

PASSWORD = "test-password"


def test_login_success_opens_main_page(client, make_user, login) -> None:
    user = make_user(login="ivan")

    response = login(user)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")
    assert client.get("/").status_code == 200
    assert b"ivan" in client.get("/").data


def test_login_is_case_insensitive(client, make_user) -> None:
    make_user(login="Ivan")

    response = client.post("/login", data={"login": "ivan", "password": PASSWORD})

    assert response.status_code == 302


def test_wrong_password_gives_generic_message(client, make_user) -> None:
    make_user(login="ivan")

    response = client.post("/login", data={"login": "ivan", "password": "wrong"})

    assert response.status_code == 200
    assert LOGIN_ERROR.encode() in response.data
    assert "не существует" not in response.text


def test_unknown_login_gives_same_message(client) -> None:
    response = client.post("/login", data={"login": "nobody", "password": "wrong"})

    assert response.status_code == 200
    assert LOGIN_ERROR.encode() in response.data


def test_five_failures_lock_login_for_five_minutes(client, make_user) -> None:
    make_user(login="ivan", password="right")

    for _ in range(5):
        response = client.post("/login", data={"login": "ivan", "password": "wrong"})
        assert response.status_code == 200

    blocked = client.post("/login", data={"login": "ivan", "password": "right"})

    assert blocked.status_code == 429
    assert LOGIN_ERROR.encode() in blocked.data


def test_login_unlocks_after_window(client, make_user) -> None:
    make_user(login="ivan", password="right")
    for _ in range(5):
        client.post("/login", data={"login": "ivan", "password": "wrong"})

    old = datetime.now(UTC) - timedelta(minutes=6)
    db.session.execute(
        update(AuditLog).where(AuditLog.action == "login_failed").values(created_at=old)
    )
    db.session.commit()

    response = client.post("/login", data={"login": "ivan", "password": "right"})

    assert response.status_code == 302


def test_failed_attempts_are_written_without_values(client, make_user) -> None:
    user = make_user(login="ivan")

    client.post("/login", data={"login": "ivan", "password": "wrong"})

    count = db.session.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.user_id == user.id, AuditLog.action == "login_failed"
        )
    )
    assert count == 1


def test_inactive_user_cannot_login(client, make_user) -> None:
    make_user(login="ivan", is_active=False)

    response = client.post("/login", data={"login": "ivan", "password": PASSWORD})

    assert response.status_code == 200
    assert LOGIN_ERROR.encode() in response.data
    assert client.get("/").status_code == 302


def test_disabled_user_loses_open_session(client, make_user, login) -> None:
    user = make_user(login="ivan")
    login(user)

    stored = db.session.get(User, user.id)
    stored.is_active = False
    db.session.commit()

    response = client.get("/")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_employee_gets_403_on_admin(client, make_user, login) -> None:
    employee = make_user(login="employee", role="employee")
    login(employee)

    assert client.get("/admin/").status_code == 403


def test_admin_opens_admin(client, make_user, login) -> None:
    admin = make_user(login="admin", role="admin")
    login(admin)

    assert client.get("/admin/").status_code == 200


def test_temporary_password_allows_only_change_and_logout(client, make_user, login) -> None:
    user = make_user(login="ivan", must_change_password=True)

    response = login(user)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/change-password")
    redirected = client.get("/")
    assert redirected.status_code == 302
    assert redirected.headers["Location"].endswith("/change-password")
    assert client.get("/health").status_code == 200


def test_change_temporary_password(client, make_user, login) -> None:
    user = make_user(login="ivan", must_change_password=True)
    login(user)

    wrong = client.post(
        "/change-password",
        data={
            "current_password": "wrong",
            "new_password": "new-password",
            "confirm_password": "new-password",
        },
    )
    assert wrong.status_code == 200
    assert "Текущий пароль неверен".encode() in wrong.data

    same = client.post(
        "/change-password",
        data={
            "current_password": PASSWORD,
            "new_password": PASSWORD,
            "confirm_password": PASSWORD,
        },
    )
    assert same.status_code == 200
    assert "не должен совпадать".encode() in same.data

    changed = client.post(
        "/change-password",
        data={
            "current_password": PASSWORD,
            "new_password": "new-password",
            "confirm_password": "new-password",
        },
    )
    assert changed.status_code == 302
    assert db.session.get(User, user.id).must_change_password is False
    assert client.get("/").status_code == 200


def test_change_password_later(client, make_user, login) -> None:
    user = make_user(login="ivan")
    login(user)

    response = client.post(
        "/change-password",
        data={"current_password": PASSWORD, "new_password": "another-password"},
    )

    assert response.status_code == 302
    client.post("/logout")
    assert client.post("/login", data={"login": "ivan", "password": PASSWORD}).status_code == 200
    assert (
        client.post("/login", data={"login": "ivan", "password": "another-password"}).status_code
        == 302
    )


def test_password_confirmation_must_match(client, make_user, login) -> None:
    login(make_user(login="ivan"))

    response = client.post(
        "/change-password",
        data={
            "current_password": PASSWORD,
            "new_password": "new-password",
            "confirm_password": "other-password",
        },
    )

    assert response.status_code == 200
    assert "Пароли не совпадают".encode() in response.data


def test_logout(client, make_user, login) -> None:
    login(make_user(login="ivan"))

    response = client.post("/logout")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert client.get("/").status_code == 302


def test_create_admin_command(app) -> None:
    runner = app.test_cli_runner()

    result = runner.invoke(args=["create-admin", "--login", "root", "--password", "root-password"])

    assert result.exit_code == 0
    admin = db.session.scalar(select(User).where(User.login == "root"))
    assert admin is not None
    assert admin.role == "admin"
    assert admin.must_change_password is False
    client = app.test_client()
    assert (
        client.post("/login", data={"login": "root", "password": "root-password"}).status_code
        == 302
    )
    assert client.get("/admin/").status_code == 200


def test_create_admin_rejects_duplicate(app, make_user) -> None:
    make_user(login="root", role="admin")
    runner = app.test_cli_runner()

    result = runner.invoke(args=["create-admin", "--login", "root", "--password", "root-password"])

    assert result.exit_code != 0
    assert "уже есть" in result.output


def test_csrf_is_required(database_url: str) -> None:
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "SQLALCHEMY_DATABASE_URI": database_url,
            "WTF_CSRF_ENABLED": True,
        }
    )
    client = application.test_client()

    response = client.post("/login", data={"login": "a", "password": "b"})

    assert response.status_code == 400
    page = client.get("/login")
    assert page.status_code == 200
    assert b"csrf_token" in page.data


def test_lock_lasts_five_minutes_after_fifth_failure(client, make_user) -> None:
    make_user(login="ivan", password="right")
    for _ in range(5):
        client.post("/login", data={"login": "ivan", "password": "wrong"})
    # Четыре неудачи растянуты: первой уже больше 5 минут, пятой всего 2 минуты.
    ages = (6, 5, 4, 3, 2)
    rows = db.session.scalars(
        select(AuditLog).where(AuditLog.action == "login_failed").order_by(AuditLog.id)
    ).all()
    for row, minutes in zip(rows, ages, strict=True):
        row.created_at = datetime.now(UTC) - timedelta(minutes=minutes)
    db.session.commit()

    response = client.post("/login", data={"login": "ivan", "password": "right"})

    assert response.status_code == 429


def test_rare_failures_do_not_lock(client, make_user) -> None:
    make_user(login="ivan", password="right")
    for _ in range(5):
        client.post("/login", data={"login": "ivan", "password": "wrong"})
    rows = db.session.scalars(
        select(AuditLog).where(AuditLog.action == "login_failed").order_by(AuditLog.id)
    ).all()
    for row, minutes in zip(rows, (40, 30, 20, 10, 1), strict=True):
        row.created_at = datetime.now(UTC) - timedelta(minutes=minutes)
    db.session.commit()

    assert client.post("/login", data={"login": "ivan", "password": "right"}).status_code == 302


def test_new_password_must_not_be_short(client, make_user, login) -> None:
    user = make_user(login="ivan", must_change_password=True)
    login(user)

    response = client.post(
        "/change-password", data={"current_password": PASSWORD, "new_password": "1"}
    )

    assert response.status_code == 200
    assert "не короче 10 знаков".encode() in response.data
    assert db.session.get(User, user.id).must_change_password is True
