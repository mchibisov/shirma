// Тема из настроек системы, выбор пользователя запоминается. Подключается в head, чтобы не мигало.
(() => {
  const root = document.documentElement;
  const system = matchMedia('(prefers-color-scheme: dark)');
  let saved = null;
  try { saved = localStorage.getItem('theme'); } catch {}
  const apply = () => { root.dataset.theme = saved || (system.matches ? 'dark' : 'light'); };
  apply();
  system.addEventListener('change', apply);
  addEventListener('click', (event) => {
    if (!event.target.closest('[data-toggle-theme]')) return;
    saved = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('theme', saved); } catch {}
    apply();
  });
})();
