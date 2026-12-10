import { esc } from './shared.js';

const roleLabels = { curator: 'Куратор', starosta: 'Староста', student: 'Студент' };

function cookieValue(name) {
  const prefix = name + '=';
  const part = document.cookie.split('; ').find(item => item.startsWith(prefix));
  return part ? decodeURIComponent(part.slice(prefix.length)) : '';
}

async function api(path, options = {}) {
  const method = options.method || 'GET';
  const headers = { ...(options.headers || {}) };
  if (method !== 'GET') headers['X-CSRF-Token'] = cookieValue('classmonitor_csrf');
  if (options.body) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(path, { credentials: 'same-origin', ...options, headers });
  } catch {
    throw new Error('Не удалось связаться с сервером. Проверьте подключение и повторите попытку.');
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error?.message || 'Сервер недоступен.');
  return result;
}

function formatDate(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
}

export function setupInvites() {
  const card = document.getElementById('invites-card');
  const root = document.getElementById('invites-root');
  if (!card || !root) return;
  let user = null;
  let groups = [];
  let invites = [];
  let audit = [];

  root.innerHTML = `
    <p class="eyebrow">Доступ по приглашениям</p>
    <h2 id="invite-title">Приглашения</h2>
    <p class="lede" id="invite-lede"></p>
    <form class="filters section" id="invite-form">
      <label>Группа<select id="invite-group" required></select></label>
      <label>Фамилия<input id="invite-last-name" required maxlength="100"></label>
      <label>Имя<input id="invite-first-name" required maxlength="100"></label>
      <label>Отчество<input id="invite-middle-name" maxlength="100"></label>
      <label id="invite-email-label">Email<input id="invite-email" type="email" maxlength="255"></label>
      <label>Срок кода, дней<input id="invite-days" type="number" min="1" max="30" value="7" required></label>
      <button class="primary" id="invite-submit" type="submit">Создать код</button>
    </form>
    <div class="invite-code" id="invite-created" role="status" hidden></div>
    <p class="muted small section" id="invite-status" role="status"></p>
    <div class="invite-block">
      <h3>Выданные коды</h3>
      <ul class="invite-list" id="invite-list"></ul>
    </div>
    <div class="invite-block" id="audit-block" hidden>
      <h3>Аудит действий</h3>
      <ul class="invite-list" id="audit-list"></ul>
    </div>`;

  const form = root.querySelector('#invite-form');
  const status = root.querySelector('#invite-status');
  const created = root.querySelector('#invite-created');
  const list = root.querySelector('#invite-list');
  const auditBlock = root.querySelector('#audit-block');
  const auditList = root.querySelector('#audit-list');

  function config() {
    if (!user) return null;
    if (user.role === 'owner') return {
      role: 'curator',
      title: 'Создать аккаунт куратора',
      lede: 'Укажите куратора и его группу. Код одноразовый: куратор сам задаст логин и пароль при регистрации.',
      submit: 'Создать код куратора',
    };
    if (user.role === 'curator') return {
      role: 'starosta',
      title: 'Приглашение старосты',
      lede: 'Укажите имя и фамилию старосты вашей группы и передайте ему одноразовый код.',
      submit: 'Создать код старосты',
    };
    if (user.is_starosta || user.effective_role === 'starosta') return {
      role: 'student',
      title: 'Приглашения студентов',
      lede: 'Для каждого студента вашей группы создаётся отдельный одноразовый код.',
      submit: 'Создать код студента',
    };
    return null;
  }

  function renderForm() {
    const current = config();
    if (!current) return;
    root.querySelector('#invite-title').textContent = current.title;
    root.querySelector('#invite-lede').textContent = current.lede;
    root.querySelector('#invite-submit').textContent = current.submit;
    const groupSelect = root.querySelector('#invite-group');
    groupSelect.replaceChildren(...groups.map(group => new Option(
      group.schedule_name && group.schedule_name !== group.name
        ? group.name + ' · расписание: ' + group.schedule_name
        : group.name,
      group.id,
    )));
    if (user.primary_group_id && groups.some(group => group.id === user.primary_group_id)) {
      groupSelect.value = user.primary_group_id;
    }
    const emailLabel = root.querySelector('#invite-email-label');
    const emailInput = root.querySelector('#invite-email');
    emailLabel.hidden = current.role !== 'curator';
    emailInput.required = current.role === 'curator';
    if (current.role !== 'curator') emailInput.value = '';
  }

  function renderList() {
    if (!invites.length) {
      list.innerHTML = '<li class="muted">Приглашений пока нет.</li>';
      return;
    }
    list.replaceChildren(...invites.map(invite => {
      const item = document.createElement('li');
      const tone = invite.status === 'active' ? 'ok' : invite.status === 'expired' ? 'warn' : '';
      item.innerHTML = `<span><strong>${esc(invite.full_name)}</strong> · ${esc(roleLabels[invite.role] || invite.role)} · ${esc(invite.group_name || '')}<br><span class="muted small">Код ${esc(invite.code_prefix)} · создан ${esc(formatDate(invite.created_at))} · до ${esc(formatDate(invite.expires_at))}${invite.email ? ' · ' + esc(invite.email) : ''}</span></span><span class="badge" data-tone="${tone}">${esc(invite.status_label)}</span>`;
      if (invite.status === 'active') {
        const revoke = document.createElement('button');
        revoke.type = 'button';
        revoke.textContent = 'Отозвать';
        revoke.addEventListener('click', async () => {
          revoke.disabled = true;
          status.textContent = 'Отзываем код…';
          try {
            await api('/api/invites/' + invite.id + '/revoke', { method: 'POST' });
            status.textContent = 'Код отозван. Теперь можно выпустить новый.';
            await loadData(false);
          } catch (error) {
            status.textContent = error.message;
            revoke.disabled = false;
          }
        });
        item.append(revoke);
      }
      return item;
    }));
  }

  function renderAudit() {
    auditBlock.hidden = !(user && user.role === 'owner');
    if (auditBlock.hidden) return;
    if (!audit.length) {
      auditList.innerHTML = '<li class="muted">Записей аудита пока нет.</li>';
      return;
    }
    auditList.replaceChildren(...audit.map(entry => {
      const item = document.createElement('li');
      item.innerHTML = `<span><strong>${esc(entry.action)}</strong> · ${esc(entry.entity_type)}<br><span class="muted small">${esc(entry.actor_name || 'система')} · ${esc(formatDate(entry.created_at))}</span></span>`;
      return item;
    }));
  }

  async function loadData(showStatus = true) {
    if (!config()) return;
    if (showStatus) status.textContent = 'Загружаем группы и приглашения…';
    try {
      const requests = [api('/api/groups'), api('/api/invites')];
      if (user.role === 'owner') requests.push(api('/api/audit?limit=50'));
      const [loadedGroups, loadedInvites, loadedAudit] = await Promise.all(requests);
      groups = loadedGroups;
      invites = loadedInvites;
      audit = loadedAudit || [];
      renderForm();
      renderList();
      renderAudit();
      if (showStatus) {
        status.textContent = groups.length
          ? ''
          : 'Сначала создайте группу в разделе «Управление» и привяжите её к расписанию.';
      }
    } catch (error) {
      status.textContent = error.message;
    }
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const current = config();
    if (!current) return;
    const submit = root.querySelector('#invite-submit');
    submit.disabled = true;
    status.textContent = 'Создаём код приглашения…';
    created.hidden = true;
    try {
      const invite = await api('/api/invites', {
        method: 'POST',
        body: JSON.stringify({
          role: current.role,
          group_id: root.querySelector('#invite-group').value,
          last_name: root.querySelector('#invite-last-name').value.trim(),
          first_name: root.querySelector('#invite-first-name').value.trim(),
          middle_name: root.querySelector('#invite-middle-name').value.trim() || null,
          email: root.querySelector('#invite-email').value.trim() || null,
          expires_in_days: Number(root.querySelector('#invite-days').value),
        }),
      });
      created.hidden = false;
      created.innerHTML = `Код приглашения для <b>${esc(invite.full_name)}</b> (${esc(roleLabels[invite.role] || invite.role)}, ${esc(invite.group_name || '')}). Сохраните и передайте его лично: повторно полный код не показывается.<strong>${esc(invite.code)}</strong><span class="small">Статус: ${esc(invite.status_label)} · действует до ${esc(formatDate(invite.expires_at))}</span>`;
      form.reset();
      root.querySelector('#invite-days').value = '7';
      status.textContent = 'Код создан.';
      await loadData(false);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });

  window.addEventListener('classmonitor-auth', event => {
    user = event.detail;
    groups = [];
    invites = [];
    audit = [];
    created.hidden = true;
    card.hidden = !config();
    if (!card.hidden) loadData();
  });
}
