"""Системные сценарии в браузере: вход, обезличить и восстановить, словарь."""

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.system

PERSON = "Петров Иван Сергеевич"  # то же ФИО, что называет заглушка
PHONE = "+7 (999) 123-45-67"


def _analyze(page, text: str) -> None:
    page.get_by_label("Текст", exact=True).fill(text)
    page.get_by_role("button", name="Найти данные").click()
    expect(page.get_by_role("heading", name="Проверьте находки")).to_be_visible()


def test_login_and_logout(page, sign_in) -> None:
    sign_in("employee", "wrong-password")
    expect(page.get_by_role("alert")).to_contain_text("Неверный логин или пароль")

    sign_in("employee")
    expect(page.get_by_role("heading", name="Обезличить")).to_be_visible()
    expect(page.get_by_role("link", name="Админка")).to_have_count(0)

    page.get_by_role("button", name="Выйти").click()
    expect(page.get_by_role("heading", name="Вход")).to_be_visible()
    page.goto("/")
    expect(page.get_by_role("heading", name="Вход")).to_be_visible()


def test_anonymize_and_restore(page, sign_in) -> None:
    sign_in("employee")
    _analyze(page, f"Клиент {PERSON}, телефон {PHONE}, проект Заря.")

    found = page.locator("#found")
    expect(found).to_contain_text(PERSON)
    expect(found).to_contain_text(PHONE)

    # Находку можно снять и вернуть.
    phone = found.get_by_role("checkbox").nth(1)
    phone.uncheck()
    phone.check()

    # Фрагмент, выделенный в тексте, добавляется с выбранным типом.
    page.evaluate(
        """(word) => {
          const nodes = document.createTreeWalker(document.getElementById('sheet'), 4);
          for (let node = nodes.nextNode(); node; node = nodes.nextNode()) {
            const at = node.data.indexOf(word);
            if (at < 0) continue;
            const range = document.createRange();
            range.setStart(node, at);
            range.setEnd(node, at + word.length);
            getSelection().removeAllRanges();
            getSelection().addRange(range);
            return;
          }
        }""",
        "Заря",
    )
    page.get_by_label("Выделенное:").select_option("secret")
    page.get_by_role("button", name="Добавить").click()
    expect(found.get_by_role("listitem")).to_have_count(3)

    page.get_by_role("button", name="Заменить метками").click()
    expect(page.get_by_role("heading", name="Готовый текст")).to_be_visible()
    result = page.locator(".sheet").inner_text()
    assert PERSON not in result and PHONE not in result and "Заря" not in result
    labels = page.locator(".sheet .tag").all_inner_texts()
    assert len(labels) == 3

    page.get_by_role("link", name="Восстановить ответ").click()
    page.get_by_label("Ответ нейросети").fill(f"Позвонить {labels[0]} по {labels[1]}. [ФИО_9]")
    page.get_by_role("button", name="Восстановить данные").click()
    restored = page.locator(".sheet")
    expect(restored).to_contain_text(f"Позвонить {PERSON} по {PHONE}")
    expect(page.get_by_text("В ответе нет меток:")).to_contain_text(labels[2])
    expect(page.get_by_text("Незнакомые метки:")).to_contain_text("[ФИО_9]")


def test_admin_adds_dictionary_word(page, sign_in) -> None:
    sign_in("boss")
    page.get_by_role("link", name="Админка").click()
    page.get_by_role("link", name="Словарь").click()

    page.get_by_label("Новое слово или фраза").fill("Бореалис")
    page.get_by_role("button", name="Добавить").click()
    expect(page.get_by_role("cell", name="Бореалис")).to_be_visible()

    page.get_by_label("Новое слово или фраза").fill("БОРЕАЛИС")
    page.get_by_role("button", name="Добавить").click()
    expect(page.get_by_text("Такое слово уже есть в словаре.")).to_be_visible()

    # Слово действует со следующего запроса и без учёта регистра.
    page.get_by_role("link", name="Обезличить").click()
    _analyze(page, "Сроки по проекту бореалис сдвинулись.")
    expect(page.locator("#found")).to_contain_text("бореалис")


@pytest.mark.parametrize("login", ["employee", "boss"])
def test_pages_fit_360px(page, sign_in, login) -> None:
    page.set_viewport_size({"width": 360, "height": 740})
    sign_in(login)
    paths = ["/", "/restore", "/history", "/change-password"]
    if login == "boss":
        paths += ["/admin/", "/admin/dictionary", "/admin/users", "/admin/tokens", "/admin/stats"]
    for path in paths:
        page.goto(path)
        width = page.evaluate("document.documentElement.scrollWidth")
        assert width <= 360, f"{path}: горизонтальная прокрутка, ширина {width}"
