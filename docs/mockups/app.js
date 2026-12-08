// Тема: из настроек системы, выбор пользователя запоминается. Остальное: демонстрация для макетов.
const root = document.documentElement;
let saved = null;
try { saved = localStorage.getItem('theme'); } catch {}
const asked = new URLSearchParams(location.search).get('theme');
root.dataset.theme = asked || saved || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
addEventListener('click', (event) => {
  if (event.target.closest('[data-toggle-theme]')) {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('theme', root.dataset.theme); } catch {}
  }
});
addEventListener('change', (event) => {
  const id = event.target.dataset.mark;
  if (id) document.querySelectorAll(`mark[data-id="${id}"]`).forEach((m) => m.classList.toggle('off', !event.target.checked));
});
