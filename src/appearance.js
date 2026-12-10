// Настройки оформления авторизованного пользователя: свои цвета по
// CSS-переменным отдельно для светлой и тёмной темы, пресеты, скругление
// и размер шрифта. Всё хранится в localStorage; index.html применяет
// сохранённое ещё до первой отрисовки, чтобы не было вспышки стандартной темы.
const KEY = 'classmonitor-appearance-v1';
// [переменная, подпись, значение светлой темы, значение тёмной темы]
const VARS = [
  ['--bg', 'Фон страницы', '#ece7da', '#071426'],
  ['--surface', 'Карточки', '#fffdf7', '#0e1d33'],
  ['--surface-2', 'Вложенные блоки', '#f1ead9', '#13263f'],
  ['--surface-3', 'Подложки графиков', '#e3eaf7', '#1b3354'],
  ['--input-bg', 'Поля ввода', '#ffffff', '#0a182b'],
  ['--ink', 'Основной текст', '#17233b', '#f3ecd9'],
  ['--muted', 'Приглушённый текст', '#626b7a', '#aeb9c9'],
  ['--placeholder', 'Подсказки в полях', '#8b93a3', '#71839c'],
  ['--line', 'Рамки', '#d8d0bd', '#29415f'],
  ['--line-strong', 'Сильные рамки', '#b9c2d4', '#3d5a80'],
  ['--navy', 'Тёмный фирменный', '#102a5c', '#08172c'],
  ['--navy-2', 'Основной синий', '#173f8a', '#102a5c'],
  ['--gold', 'Золотой акцент', '#f4c20d', '#f4c20d'],
  ['--header-bg', 'Шапка', '#102a5c', '#08172c'],
  ['--footer-bg', 'Подвал', '#0b214a', '#050f1e'],
  ['--brand', 'Брендовый цвет', '#173f8a', '#9fc0ff'],
  ['--brand-dark', 'Тёмный брендовый', '#0e2c63', '#c7dbff'],
  ['--link', 'Ссылки', '#173f8a', '#9fc0ff'],
  ['--primary-bg', 'Главные кнопки', '#173f8a', '#f4c20d'],
  ['--primary-ink', 'Текст главных кнопок', '#ffffff', '#102a5c'],
  ['--accent', 'Акцент', '#9a7600', '#f4c20d'],
  ['--accent-soft', 'Мягкий акцент', '#fff3bf', '#33300f'],
  ['--warn', 'Предупреждения', '#9a5a08', '#fbbf24'],
  ['--danger', 'Ошибки', '#b8382c', '#f87171'],
  ['--row-hover', 'Подсветка строк', '#f7f1df', '#162a45'],
  ['--own-bg', 'Блок своей группы', '#fff8dc', '#2a2a12'],
  ['--invite-bg', 'Блок приглашений', '#fff8dc', '#2a2a12'],
  ['--invite-ink', 'Текст приглашений', '#594500', '#ffe58a'],
];
// [название, navy, navy-2, gold, brand, accent]
const PRESETS = [
  ['Изумруд', '#064e3b', '#047857', '#f59e0b', '#059669', '#b45309'],
  ['Бордо', '#4c0519', '#9f1239', '#fbbf24', '#be123c', '#b45309'],
  ['Фиолет', '#2e1065', '#6d28d9', '#facc15', '#7c3aed', '#a16207'],
  ['Графит и оранжевый', '#111827', '#374151', '#f97316', '#4b5563', '#c2410c'],
  ['Морская волна', '#082f49', '#0369a1', '#2dd4bf', '#0284c7', '#0f766e'],
  ['Розовая', '#831843', '#be185d', '#f9a8d7', '#db2777', '#9d174d'],
];

function load() {
  try {
    const value = JSON.parse(localStorage.getItem(KEY));
    return value && typeof value === 'object' ? value : {};
  } catch {
    return {};
  }
}

let state = load();
state.light = state.light || {};
state.dark = state.dark || {};

function save() {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    // Оформление всё равно применится на текущую сессию.
  }
}

function resolvedTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

function apply() {
  const root = document.documentElement;
  const vars = state[resolvedTheme()] || {};
  for (const [name] of VARS) {
    if (vars[name]) root.style.setProperty(name, vars[name]);
    else root.style.removeProperty(name);
  }
  if (state.radius != null) {
    const radius = Number(state.radius);
    root.style.setProperty('--radius-lg', radius + 'px');
    root.style.setProperty('--radius', Math.max(0, radius - 2) + 'px');
    root.style.setProperty('--radius-sm', Math.max(0, radius - 4) + 'px');
  } else {
    root.style.removeProperty('--radius-lg');
    root.style.removeProperty('--radius');
    root.style.removeProperty('--radius-sm');
  }
  if (state.fontSize != null) {
    root.style.setProperty('--font-size', Number(state.fontSize) + 'px');
  } else {
    root.style.removeProperty('--font-size');
  }
}
export function setupAppearance() {
  const box = document.getElementById('appearance-settings');
  const mount = document.getElementById('appearance-root');
  if (!box || !mount) return;
  mount.hidden = true;
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'secondary';
  toggle.textContent = 'Показать оформление';
  toggle.setAttribute('aria-expanded', 'false');
  toggle.addEventListener('click', () => {
    mount.hidden = !mount.hidden;
    toggle.textContent = mount.hidden ? 'Показать оформление' : 'Скрыть оформление';
    toggle.setAttribute('aria-expanded', String(!mount.hidden));
  });
  box.insertBefore(toggle, mount);
  let editing = resolvedTheme();

  mount.innerHTML =
    '<p class="muted small">Готовые палитры:</p>' +
    '<div class="appearance-presets">' +
    PRESETS.map((preset, index) => '<button type="button" data-preset="' + index + '">' + preset[0] + '</button>').join('') +
    '</div>' +
    '<p class="muted small">Цвета для темы:</p>' +
    '<div class="appearance-editing" role="group" aria-label="Какую тему редактировать">' +
    '<button type="button" data-editing="light">Светлая</button>' +
    '<button type="button" data-editing="dark">Тёмная</button></div>' +
    '<div class="appearance-colors"></div>' +
    '<div class="appearance-sliders">' +
    '<label>Скругление углов: <span data-radius-value></span>' +
    '<input type="range" min="0" max="24" step="1" data-radius></label>' +
    '<label>Размер шрифта: <span data-font-value></span>' +
    '<input type="range" min="13" max="18" step="1" data-font></label>' +
    '</div>' +
    '<div class="appearance-actions">' +
    '<button type="button" data-reset-theme>Сбросить цвета этой темы</button>' +
    '<button type="button" class="secondary" data-reset-all>Сбросить всё к теме РГЭУ</button>' +
    '</div>';

  const colors = mount.querySelector('.appearance-colors');
  const radiusInput = mount.querySelector('[data-radius]');
  const fontInput = mount.querySelector('[data-font]');

  function syncSliders() {
    radiusInput.value = state.radius != null ? state.radius : 10;
    fontInput.value = state.fontSize != null ? state.fontSize : 15;
    mount.querySelector('[data-radius-value]').textContent = radiusInput.value + ' px';
    mount.querySelector('[data-font-value]').textContent = fontInput.value + ' px';
  }

  function renderColors() {
    mount.querySelectorAll('[data-editing]').forEach(button => {
      button.classList.toggle('is-active', button.dataset.editing === editing);
    });
    colors.innerHTML = VARS.map(([name, label, light, dark]) => {
      const value = state[editing][name] || (editing === 'dark' ? dark : light);
      return '<label class="appearance-color"><span>' + label + '</span>' +
        '<span class="appearance-swatch">' +
        '<input type="color" data-var="' + name + '" value="' + value + '">' +
        '<code>' + value + '</code></span></label>';
    }).join('');
    colors.querySelectorAll('input[type="color"]').forEach(input => {
      input.addEventListener('input', () => {
        state[editing][input.dataset.var] = input.value;
        input.nextElementSibling.textContent = input.value;
        save();
        apply();
      });
    });
  }
  mount.querySelectorAll('[data-editing]').forEach(button => {
    button.addEventListener('click', () => {
      editing = button.dataset.editing;
      renderColors();
    });
  });

  mount.querySelectorAll('[data-preset]').forEach(button => {
    button.addEventListener('click', () => {
      const [, navy, navy2, gold, brand, accent] = PRESETS[Number(button.dataset.preset)];
      for (const theme of ['light', 'dark']) {
        Object.assign(state[theme], {
          '--navy': navy,
          '--navy-2': navy2,
          '--gold': gold,
          '--header-bg': navy,
          '--footer-bg': navy,
          '--brand': brand,
          '--link': brand,
          '--primary-bg': navy2,
          '--primary-ink': '#ffffff',
          '--accent': accent,
        });
      }
      save();
      apply();
      renderColors();
    });
  });

  radiusInput.addEventListener('input', () => {
    state.radius = Number(radiusInput.value);
    save();
    apply();
    syncSliders();
  });
  fontInput.addEventListener('input', () => {
    state.fontSize = Number(fontInput.value);
    save();
    apply();
    syncSliders();
  });

  mount.querySelector('[data-reset-theme]').addEventListener('click', () => {
    state[editing] = {};
    save();
    apply();
    renderColors();
  });
  mount.querySelector('[data-reset-all]').addEventListener('click', () => {
    state = { light: {}, dark: {} };
    save();
    apply();
    renderColors();
    syncSliders();
  });

  // Переключение светлой/тёмной темы: применяем цвета новой темы
  // и показываем в редакторе именно её.
  new MutationObserver(() => {
    editing = resolvedTheme();
    apply();
    renderColors();
  }).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme'],
  });

  // Настройки оформления видны только авторизованному пользователю.
  window.addEventListener('classmonitor-auth', event => {
    box.hidden = !event.detail;
  });

  syncSliders();
  renderColors();
  apply();
}
