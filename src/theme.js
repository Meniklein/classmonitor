const STORAGE_KEY = 'classmonitor-theme';
const CHOICES = new Set(['light', 'dark']);

function normalize(value, media) {
  // Нет сохранённого выбора — первый запуск: тема как в системе.
  return CHOICES.has(value) ? value : (media?.matches ? 'dark' : 'light');
}

function savePreference(preference) {
  try {
    localStorage.setItem(STORAGE_KEY, preference);
  } catch {
    // Тема всё равно применится на текущую сессию.
  }
}

function readStoredPreference() {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setupTheme() {
  const root = document.documentElement;
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  const buttons = [...document.querySelectorAll('[data-theme-choice]')];
  const themeColor = document.querySelector('meta[name="theme-color"]');
  let preference = normalize(root.dataset.themePreference || readStoredPreference(), media);
  savePreference(preference);

  const apply = () => {
    const resolved = preference;
    root.dataset.theme = resolved;
    root.dataset.themePreference = preference;
    root.style.colorScheme = resolved;
    if (themeColor) themeColor.content = resolved === 'dark' ? '#071426' : '#102a5c';
    buttons.forEach((button) => {
      const active = button.dataset.themeChoice === preference;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  };

  buttons.forEach((button) => {
    button.addEventListener('click', () => {
      preference = normalize(button.dataset.themeChoice, media);
      savePreference(preference);
      apply();
    });
  });

  apply();
}
