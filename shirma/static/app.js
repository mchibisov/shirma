// Экраны сотрудника. Пользовательский текст вставляется только через textContent и текстовые узлы.
// Позиции находок считаются в символах Unicode (как в Python), а не в UTF-16.
(() => {
  const MAX_FILE = 5 * 1024 * 1024;
  const byId = (id) => document.getElementById(id);
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const length = (text) => Array.from(text).length;

  // Время записей в поясе пользователя.
  const when = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  document.querySelectorAll('time[datetime]').forEach((node) => {
    node.textContent = when.format(new Date(node.dateTime));
  });
  document.querySelectorAll('option[data-time]').forEach((option) => {
    option.textContent = `${option.dataset.title}, ${when.format(new Date(option.dataset.time))}`;
  });

  // Ожидание ответа модели и защита от двойной отправки.
  document.querySelectorAll('form[method="post"]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (event.defaultPrevented) return;
      if (form.dataset.sent) { event.preventDefault(); return; }
      form.dataset.sent = '1';
      const search = form.hasAttribute('data-search') || event.submitter?.hasAttribute('data-search');
      if (search && byId('busy')) byId('busy').hidden = false;
    });
  });
  addEventListener('pageshow', () => {
    document.querySelectorAll('form[data-sent]').forEach((form) => delete form.dataset.sent);
    if (byId('busy')) byId('busy').hidden = true;
  });

  // Шаг 1: счётчик знаков и размер файла.
  const input = byId('input-form');
  if (input) {
    const text = byId('text');
    const max = Number(text.dataset.max);
    const format = (number) => number.toLocaleString('ru-RU');
    const count = () => {
      const total = length(text.value);
      byId('counter').textContent = `${format(total)} из ${format(max)} знаков`;
      byId('counter').classList.toggle('over', total > max);
    };
    text.addEventListener('input', () => {
      // Изменённый руками текст больше не считается содержимым файла.
      input.elements.source.value = 'text';
      input.elements.title.value = '';
      count();
    });
    count();
    const file = byId('file');
    const tooBig = () => Boolean(file.files[0] && file.files[0].size > MAX_FILE);
    file.addEventListener('change', () => { byId('file-error').hidden = !tooBig(); });
    // Фаза захвата на window: отмена срабатывает раньше обработчика отправки на самой форме.
    addEventListener('submit', (event) => {
      if (event.target === input && tooBig()) {
        event.preventDefault();
        byId('file-error').hidden = false;
      }
    }, true);
  }

  // Копирование. По HTTP clipboard API недоступен, поэтому есть запасной путь.
  const copy = byId('copy');
  if (copy) {
    const fallback = (value) => {
      const area = element('textarea');
      area.value = value;
      document.body.append(area);
      area.select();
      const done = document.execCommand('copy');
      area.remove();
      return done;
    };
    copy.addEventListener('click', async () => {
      const value = byId('copy-source').value;
      let done = false;
      try {
        await navigator.clipboard.writeText(value);
        done = true;
      } catch {
        done = fallback(value);
      }
      byId('copy-status').textContent = done ? 'Скопировано' : 'Не получилось: выделите текст и скопируйте вручную';
    });
  }

  // Шаг 2: проверка находок.
  const review = byId('review-form');
  if (!review) return;

  const chars = Array.from(review.elements.text.value);
  const slice = (start, end) => chars.slice(start, end).join('');
  const sheet = byId('sheet');
  const list = byId('found');
  const select = byId('type');
  const add = byId('add');
  const types = new Map(Array.from(select.options, (o) => [o.value, { name: o.text, css: o.dataset.css }]));
  let items = JSON.parse(review.elements.spans.value).sort((a, b) => a.start - b.start);
  let starts = new Map(); // текстовый узел -> позиция его начала
  let chosen = null;

  const save = () => { review.elements.spans.value = JSON.stringify(items); };

  const textNode = (start, end) => {
    const node = document.createTextNode(slice(start, end));
    starts.set(node, start);
    return node;
  };

  const render = () => {
    starts = new Map();
    const parts = [];
    const rows = [];
    let position = 0;
    items.forEach((item, index) => {
      if (item.start < position) return;
      const type = types.get(item.type);
      if (item.start > position) parts.push(textNode(position, item.start));

      const mark = element('mark');
      mark.className = type.css;
      mark.classList.toggle('off', !item.on);
      mark.append(textNode(item.start, item.end), element('sup', type.name));

      const box = element('input');
      box.type = 'checkbox';
      box.id = `found-${index}`;
      box.checked = item.on;
      const label = element('label', slice(item.start, item.end));
      label.htmlFor = box.id;
      label.append(element('small', type.name));
      const row = element('li');
      row.append(box, label);

      const toggle = (on) => {
        item.on = on;
        box.checked = on;
        mark.classList.toggle('off', !on);
        save();
      };
      box.addEventListener('change', () => toggle(box.checked));
      mark.addEventListener('click', () => {
        if (getSelection().isCollapsed) toggle(!item.on);
      });

      parts.push(mark);
      rows.push(row);
      position = item.end;
    });
    if (position < chars.length) parts.push(textNode(position, chars.length));
    sheet.replaceChildren(...parts);
    list.replaceChildren(...rows);
    byId('found-title').textContent = `Найдено: ${items.length}`;
    save();
  };

  const choose = (range) => {
    chosen = range;
    add.disabled = !range;
    byId('selected').textContent = range ? `Выделено: «${slice(range.start, range.end).slice(0, 80)}»` : '';
  };

  // Границы выделения в символах Unicode; подписи типов (sup) не считаются.
  const selectedRange = (range) => {
    let start = Infinity;
    let end = -1;
    starts.forEach((offset, node) => {
      if (!range.intersectsNode(node)) return;
      const from = node === range.startContainer ? range.startOffset : 0;
      const to = node === range.endContainer ? range.endOffset : node.data.length;
      if (to <= from) return;
      start = Math.min(start, offset + length(node.data.slice(0, from)));
      end = Math.max(end, offset + length(node.data.slice(0, to)));
    });
    while (start < end && /\s/.test(chars[start])) start += 1;
    while (end > start && /\s/.test(chars[end - 1])) end -= 1;
    return start < end ? { start, end } : null;
  };

  document.addEventListener('selectionchange', () => {
    const selection = getSelection();
    // Выделение вне текста не сбрасывает выбранное: иначе оно пропадёт при выборе типа.
    if (!selection.rangeCount || !(sheet.contains(selection.anchorNode) || sheet.contains(selection.focusNode))) return;
    choose(selection.isCollapsed ? null : selectedRange(selection.getRangeAt(0)));
  });

  add.addEventListener('click', () => {
    if (!chosen) return;
    let { start, end } = chosen;
    const overlapping = items.filter((item) => item.start < end && item.end > start);
    // Отмеченное не должно открыться: новая находка растягивается на все пересечения с ним.
    overlapping.filter((item) => item.on).forEach((item) => {
      start = Math.min(start, item.start);
      end = Math.max(end, item.end);
    });
    items = items.filter((item) => !overlapping.includes(item));
    items.push({ start, end, type: select.value, on: true });
    items.sort((a, b) => a.start - b.start);
    getSelection().removeAllRanges();
    render();
    choose(null);
    byId('selected').textContent = overlapping.length ? 'Добавлено и объединено с пересекающимися находками.' : 'Добавлено.';
  });

  render();
})();
