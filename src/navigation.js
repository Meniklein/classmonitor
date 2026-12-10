// Разделы личного кабинета и видимость гостевых блоков.
// Модули сами решают по роли, какие карточки доступны (card.hidden);
// этот модуль регистрируется последним, поэтому на событии авторизации
// видит уже готовый набор доступных разделов и показывает один из них.
const SECTIONS = [
  ['student-cards-card', user => user.role === 'student' ? 'Мой кабинет' : 'Карточки'],
  ['schedule-section', () => 'Расписание'],
  ['grades-card', () => 'Оценки'],
  ['attendance-card', () => 'Журнал'],
  ['analytics-card', () => 'Аналитика'],
  ['invites-card', () => 'Приглашения'],
  ['management-card', () => 'Управление'],
  ['auth-section', () => 'Настройки'],
];

export function setupNavigation() {
  const nav = document.getElementById('cabinet-nav');
  const hero = document.getElementById('hero-section');
  const stats = document.getElementById('uni-stats');
  const sections = SECTIONS
    .map(([id, label]) => ({ id, label, el: document.getElementById(id) }))
    .filter(section => section.el);
  let user = null;
  let allowed = [];
  let active = null;

  function apply() {
    // Приветственный экран и статистика университета — только для гостя.
    hero.hidden = Boolean(user);
    stats.hidden = Boolean(user);
    nav.hidden = !user;
    if (!user) {
      for (const section of sections) {
        section.el.hidden = section.id !== 'schedule-section' && section.id !== 'auth-section';
      }
      return;
    }
    for (const section of sections) {
      section.el.hidden = section.id !== active;
    }
    for (const button of nav.querySelectorAll('button')) {
      button.setAttribute('aria-selected', String(button.dataset.section === active));
    }
  }

  function activate(id, focus = false) {
    if (!allowed.some(section => section.id === id)) return;
    active = id;
    apply();
    history.replaceState(null, '', '#' + id);
    if (focus) {
      const section = sections.find(item => item.id === id);
      section.el.setAttribute('tabindex', '-1');
      section.el.focus({ preventScroll: true });
      section.el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  function renderTabs() {
    nav.replaceChildren(...allowed.map(section => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'cabinet-tab';
      button.dataset.section = section.id;
      button.setAttribute('role', 'tab');
      button.setAttribute('aria-controls', section.id);
      button.textContent = section.label(user);
      button.addEventListener('click', () => activate(section.id, true));
      section.el.setAttribute('role', 'tabpanel');
      return button;
    }));
  }

  // Ссылки вида #schedule-section внутри страницы переключают раздел,
  // а не ведут в скрытую карточку.
  document.addEventListener('click', event => {
    if (!user) return;
    const link = event.target.closest('a[href^="#"]');
    if (!link) return;
    const id = link.getAttribute('href').slice(1);
    if (!allowed.some(section => section.id === id)) return;
    event.preventDefault();
    activate(id, true);
  });

  window.addEventListener('classmonitor-auth', event => {
    user = event.detail;
    if (!user) {
      allowed = [];
      active = null;
      apply();
      return;
    }
    allowed = sections.filter(section => !section.el.hidden);
    const fromHash = location.hash.slice(1);
    const fromHashAllowed = fromHash !== 'auth-section' && allowed.some(section => section.id === fromHash) ? fromHash : null;
    active = fromHashAllowed ?? allowed.find(section => section.id !== 'auth-section')?.id ?? (allowed[0]?.id ?? null);
    renderTabs();
    apply();
    history.replaceState(null, '', active ? '#' + active : location.pathname);
    const activeSection = sections.find(section => section.id === active);
    if (activeSection) activeSection.el.scrollIntoView({ block: 'start' });
  });
}
