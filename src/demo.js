// Демо-режим внутри единственного сайта: ?demo-role=student|starosta|curator —
// автовход в демо-аккаунты, которые seed создаёт в той же базе при запуске
// docker compose. Кнопки показываем только локально и в локальной сети:
// на публичном домене демо-вход не нужен, а seed в production не работает.
const DEMO_ROLE_LABELS = { student: 'студента', starosta: 'старосту', curator: 'куратора' };

export function setupDemo() {
  const hostname = location.hostname;
  const isLocalOrLan = ['localhost', '127.0.0.1'].includes(hostname)
    || /^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)/.test(hostname)
    || hostname.endsWith('.local');
  const block = document.querySelector('.demo-try');
  if (!isLocalOrLan) {
    if (block) block.hidden = true;
    return;
  }
  for (const link of document.querySelectorAll('[data-demo-role]')) {
    link.href = '/?demo-role=' + link.dataset.demoRole;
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
      if (status) status.textContent = 'Демо недоступно. Перезапустите сайт: docker compose up -d --build';
    });
}
