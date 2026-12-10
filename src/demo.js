// Демо-режим: ?demo-role=student|starosta|curator — автовход в демо-стенд.
// Демо живёт в отдельном стеке docker-compose.demo.yml со своими БД и Redis,
// поэтому демо-данные физически не попадают в обычный режим. Кнопки в hero
// ведут на VITE_DEMO_URL; локально по умолчанию — http://127.0.0.1:8081,
// внутри самого демо-стенда сборка задаёт VITE_DEMO_URL=/ (вход на месте).
const DEMO_ROLE_LABELS = { student: 'студента', starosta: 'старосту', curator: 'куратора' };

export function setupDemo() {
  const configured = import.meta.env.VITE_DEMO_URL;
  const isLocal = ['localhost', '127.0.0.1'].includes(location.hostname);
  const demoBase = configured || (isLocal ? 'http://127.0.0.1:8081' : '');
  const block = document.querySelector('.demo-try');
  if (!demoBase) {
    // Production без настроенного демо-адреса: не показываем битые ссылки.
    if (block) block.hidden = true;
    return;
  }
  for (const link of document.querySelectorAll('[data-demo-role]')) {
    link.href = demoBase.replace(/\/$/, '') + '/?demo-role=' + link.dataset.demoRole;
  }
  const role = new URLSearchParams(location.search).get('demo-role');
  if (!Object.hasOwn(DEMO_ROLE_LABELS, role)) return;
  const status = document.getElementById('demo-status');
  if (status) status.textContent = 'Входим в демо как ' + DEMO_ROLE_LABELS[role] + '…';
  fetch('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify({ login: role, password: 'demo-password' }) })
    .then(response => {
      if (!response.ok) throw new Error('demo unavailable');
      const url = new URL(location.href);
      url.searchParams.delete('demo-role');
      history.replaceState(null, '', url);
      location.reload();
    })
    .catch(() => {
      if (status) status.textContent = 'Демо-стенд недоступен. Запустите его: docker compose -f docker-compose.demo.yml up -d --build';
    });
}
