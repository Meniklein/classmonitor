const roleLabels = {
  owner: 'Владелец / администратор',
  department_head: 'Заведующий отделением',
  curator: 'Куратор',
  starosta: 'Староста',
  student: 'Студент',
  guest: 'Гость',
};

const permissionLabels = {
  can_mark_attendance: 'отметки посещаемости',
  can_mark_excused: 'уважительные причины',
  can_manage_grades: 'оценки',
};

function cookieValue(name) {
  const prefix = name + '=';
  const part = document.cookie.split('; ').find(item => item.startsWith(prefix));
  return part ? decodeURIComponent(part.slice(prefix.length)) : '';
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, { credentials: 'same-origin', ...options });
  } catch {
    throw new Error('Не удалось связаться с сервером. Проверьте подключение и повторите попытку.');
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(result.error?.message || 'Сервер недоступен.');
    error.status = response.status;
    throw error;
  }
  return result;
}

function maskEmail(email) {
  if (!email || !email.includes('@')) return '';
  const [local, domain] = email.split('@');
  const maskPart = value => {
    if (value.length <= 1) return '*';
    const visible = Math.ceil(value.length / 2);
    return value.slice(0, visible) + '*'.repeat(value.length - visible);
  };
  const domainParts = domain.split('.');
  domainParts[0] = maskPart(domainParts[0]);
  return maskPart(local) + '@' + domainParts.join('.');
}

function describeUser(user) {
  const effectiveRole = user.effective_role || user.role;
  const parts = [
    user.full_name,
    roleLabels[effectiveRole] || effectiveRole,
    user.username ? 'логин: ' + user.username : '',
    user.email ? 'email: ' + maskEmail(user.email) : '',
  ].filter(Boolean);
  if (user.primary_group_name) parts.push('группа: ' + user.primary_group_name);
  if (user.is_starosta) {
    const allowed = Object.entries(user.starosta_permissions || {})
      .filter(([, value]) => value)
      .map(([key]) => permissionLabels[key] || key);
    if (allowed.length) parts.push('разрешения: ' + allowed.join(', '));
  }
  return parts.join(' · ');
}

export function setupAuth() {
  const $ = id => document.getElementById(id);
  const section = $('auth-section');
  const eyebrow = section.querySelector('.eyebrow');
  const title = $('auth-title');
  const lede = $('auth-lede');
  const tabs = section.querySelector('.auth-tabs');
  const loginTab = $('auth-tab-login');
  const registerTab = $('auth-tab-register');
  const form = $('auth-form');
  const login = $('auth-login');
  const password = $('auth-password');
  const submit = $('auth-submit');
  const registerForm = $('register-form');
  const registerSubmit = $('register-submit');
  const status = $('auth-status');
  const userBlock = $('auth-user');
  const userText = $('auth-user-text');
  const logout = $('auth-logout');
  const headerRole = $('header-role');
  const headerLogin = $('header-login');
  const headerRegister = $('header-register');
  let mode = 'login';
  let currentUser = null;

  function showMode(nextMode, focus = false) {
    mode = nextMode;
    const isLogin = mode === 'login';
    loginTab.setAttribute('aria-selected', String(isLogin));
    registerTab.setAttribute('aria-selected', String(!isLogin));
    form.hidden = Boolean(currentUser) || !isLogin;
    registerForm.hidden = Boolean(currentUser) || isLogin;
    eyebrow.textContent = currentUser ? 'Настройки' : 'Аккаунт';
    title.textContent = currentUser
      ? 'Настройки'
      : isLogin ? 'Вход в ClassMonitor' : 'Регистрация по коду приглашения';
    lede.hidden = Boolean(currentUser);
    lede.textContent = isLogin
      ? 'Войдите, чтобы видеть расписание своей группы, оценки и посещаемость.'
      : 'Введите одноразовый код из приглашения — имя, роль и группа подставятся автоматически.';
    if (focus && !currentUser) (isLogin ? login : $('register-code')).focus();
  }

  function render(user) {
    currentUser = user;
    userBlock.hidden = !user;
    tabs.hidden = Boolean(user);
    headerLogin.hidden = Boolean(user);
    headerRegister.hidden = Boolean(user);
    headerRole.hidden = !user;
    if (user) {
      const effectiveRole = user.effective_role || user.role;
      headerRole.dataset.role = effectiveRole;
      headerRole.textContent = (roleLabels[effectiveRole] || effectiveRole) + ' · ' + user.full_name;
    }
    userText.textContent = user ? describeUser(user) : '';
    if (!user) {
      password.value = '';
      $('register-password').value = '';
    }
    showMode(mode);
    window.dispatchEvent(new CustomEvent('classmonitor-auth', { detail: user }));
  }

  async function loadMe() {
    status.textContent = 'Проверяем вход…';
    try {
      render(await api('/api/auth/me'));
      status.textContent = '';
    } catch (error) {
      render(null);
      status.textContent = error.status === 401
        ? 'Вы смотрите расписание как гость. Войдите, чтобы видеть данные своей роли.'
        : error.message;
    }
  }

  loginTab.addEventListener('click', () => showMode('login', true));
  registerTab.addEventListener('click', () => showMode('register', true));
  headerLogin.addEventListener('click', () => {
    showMode('login', true);
    section.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  headerRegister.addEventListener('click', () => {
    showMode('register', true);
    section.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    submit.disabled = true;
    status.textContent = 'Выполняем вход…';
    try {
      const result = await api('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ login: login.value.trim(), password: password.value }),
      });
      render(result.user);
      status.textContent = 'Вы вошли. Расписание вашей группы на сегодня показано выше.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });

  registerForm.addEventListener('submit', async event => {
    event.preventDefault();
    registerSubmit.disabled = true;
    status.textContent = 'Проверяем код и создаём аккаунт…';
    try {
      const result = await api('/api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          code: $('register-code').value.trim(),
          username: $('register-username').value.trim(),
          email: $('register-email').value.trim(),
          password: $('register-password').value,
        }),
      });
      render(result.user);
      status.textContent = 'Аккаунт создан по коду приглашения. Добро пожаловать в ClassMonitor.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      registerSubmit.disabled = false;
    }
  });

  logout.addEventListener('click', async () => {
    logout.disabled = true;
    try {
      await api('/api/auth/logout', {
        method: 'POST',
        headers: { 'X-CSRF-Token': cookieValue('classmonitor_csrf') },
      });
      render(null);
      status.textContent = 'Вы вышли из аккаунта. Расписание по-прежнему доступно как гостю.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      logout.disabled = false;
    }
  });

  loadMe();
}