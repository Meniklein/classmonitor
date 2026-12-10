const roleLabels = {
  owner: 'Владелец / администратор',
  department_head: 'Заведующий отделением (legacy)',
  curator: 'Куратор',
  student: 'Студент',
};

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

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function field(label, control) {
  const wrapper = el('label', label);
  wrapper.append(control);
  return wrapper;
}

function textInput(name, { type = 'text', required = false, value = '', minLength } = {}) {
  const input = document.createElement('input');
  input.name = name;
  input.type = type;
  input.required = required;
  input.value = value;
  if (minLength) input.minLength = minLength;
  return input;
}

function selectInput(name, options, value = '') {
  const select = document.createElement('select');
  select.name = name;
  select.required = true;
  for (const [optionValue, label] of options) {
    const option = el('option', label);
    option.value = optionValue;
    select.append(option);
  }
  if (value) select.value = value;
  select.disabled = options.length === 0;
  return select;
}

function checkbox(name, label, checked = false) {
  const wrapper = el('label', null, 'check');
  const input = document.createElement('input');
  input.type = 'checkbox';
  input.name = name;
  input.checked = checked;
  wrapper.append(input, document.createTextNode(label));
  return wrapper;
}

function actionButton(label, handler) {
  const button = el('button', label);
  button.type = 'button';
  button.addEventListener('click', handler);
  return button;
}

export function setupManagement() {
  const card = document.getElementById('management-card');
  const root = document.getElementById('management-root');
  if (!card || !root) return;

  let user = null;
  let departments = [];
  let groups = [];
  let users = [];
  let members = [];
  let summaries = [];
  let selectedGroupId = '';
  let status = '';
  let loading = false;
  let restoreScrollY = null;

  const isOwner = () => user?.role === 'owner';
  const canManage = () => user?.role === 'owner' || user?.role === 'curator';
  const selectedGroup = () => groups.find(group => group.id === selectedGroupId);

  async function load(message = '') {
    if (!user || user.role === 'student') {
      render();
      return;
    }
    const hadData = departments.length > 0 || groups.length > 0 || users.length > 0 || members.length > 0;
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      departments = await api('/api/departments');
      groups = await api('/api/groups');
      users = isOwner() ? await api('/api/users') : [];
      if (!groups.some(group => group.id === selectedGroupId)) {
        selectedGroupId = groups[0]?.id || '';
      }
      members = selectedGroupId ? await api('/api/groups/' + selectedGroupId + '/members') : [];
      summaries = user.role === 'department_head'
        ? await Promise.all(departments.map(dept => api('/api/departments/' + dept.id + '/summary')))
        : [];
      status = message;
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function act(action, message) {
    try {
      await action();
      await load(message);
    } catch (error) {
      status = error.message;
      render();
    }
  }

  function makeForm(title, controls, submitLabel, handler, extraButtons = []) {
    const section = el('section', null, 'management-block');
    section.append(el('h3', title));
    const form = el('form', null, 'filters');
    form.append(...controls);
    const submit = el('button', submitLabel, 'primary');
    submit.type = 'submit';
    form.append(submit, ...extraButtons.map(make => make(form)));
    form.addEventListener('submit', event => {
      event.preventDefault();
      handler(new FormData(form));
    });
    section.append(form);
    return section;
  }

  function emptyOrList(items, renderItem, emptyText) {
    if (items.length === 0) return el('p', emptyText, 'empty');
    const list = el('ul', null, 'management-list');
    for (const item of items) list.append(renderItem(item));
    return list;
  }

  function ownerSection() {
    const fragment = document.createDocumentFragment();
    fragment.append(el('h3', 'Отделения'));
    fragment.append(emptyOrList(
      departments,
      dept => el('li', dept.name + ' (' + dept.code + ')'),
      'Отделений пока нет. Создайте первое отделение ниже.',
    ));
    fragment.append(makeForm('Создать отделение', [
      field('Название', textInput('name', { required: true })),
      field('Код', textInput('code', { required: true })),
    ], 'Создать отделение', data => act(
      () => api('/api/departments', {
        method: 'POST',
        body: JSON.stringify({ name: data.get('name'), code: data.get('code') }),
      }),
      'Отделение создано.',
    )));
    fragment.append(makeForm('Создать группу', [
      field('Отделение', selectInput('department_id', departments.map(d => [d.id, d.name]))),
      field('Название группы', textInput('name', { required: true })),
      field('Имя в расписании', textInput('schedule_name')),
    ], 'Создать группу', data => act(
      () => api('/api/groups', {
        method: 'POST',
        body: JSON.stringify({
          department_id: data.get('department_id'),
          name: data.get('name'),
          schedule_name: data.get('schedule_name') || null,
        }),
      }),
      'Группа создана.',
    )));
    const group = selectedGroup();
    if (group) {
      fragment.append(makeForm('Привязка группы к расписанию', [
        field('Имя в расписании', textInput('schedule_name', { value: group.schedule_name || '' })),
        checkbox('is_active', 'Группа активна', group.is_active),
      ], 'Сохранить привязку', data => act(
        () => api('/api/groups/' + group.id, {
          method: 'PATCH',
          body: JSON.stringify({
            schedule_name: data.get('schedule_name') || null,
            is_active: data.get('is_active') === 'on',
          }),
        }),
        'Группа обновлена.',
      )));
    }
    fragment.append(makeForm('Создать аккаунт', [
      field('Email', textInput('email', { type: 'email', required: true })),
      field('ФИО', textInput('full_name', { required: true })),
      field('Пароль', textInput('password', { type: 'password', required: true, minLength: 8 })),
      field('Роль', selectInput('role', [
        ['department_head', roleLabels.department_head],
        ['curator', roleLabels.curator],
        ['student', roleLabels.student],
      ])),
    ], 'Создать аккаунт', data => act(
      () => api('/api/users', {
        method: 'POST',
        body: JSON.stringify({
          email: data.get('email'),
          full_name: data.get('full_name'),
          password: data.get('password'),
          role: data.get('role'),
        }),
      }),
      'Аккаунт создан.',
    )));
    fragment.append(el('h3', 'Аккаунты'));
    fragment.append(emptyOrList(users, account => {
      const item = el('li');
      const label = account.full_name + ' · ' + (account.username ? 'логин: ' + account.username : account.email) + ' · '
        + (roleLabels[account.role] || account.role)
        + (account.is_blocked ? ' · заблокирован' : '');
      item.append(el('span', label));
      if (account.role !== 'owner') {
        const path = '/api/users/' + account.id + (account.is_blocked ? '/unblock' : '/block');
        item.append(actionButton(account.is_blocked ? 'Разблокировать' : 'Заблокировать', () => act(
          () => api(path, { method: 'POST' }),
          account.is_blocked ? 'Аккаунт разблокирован.' : 'Аккаунт заблокирован.',
        )));
      }
      return item;
    }, 'Аккаунтов пока нет.'));
    const heads = users.filter(account => account.role === 'department_head');
    fragment.append(makeForm('Назначить заведующего', [
      field('Отделение', selectInput('department_id', departments.map(d => [d.id, d.name]))),
      field('Заведующий', selectInput('user_id', heads.map(u => [u.id, u.full_name]))),
    ], 'Назначить заведующего', data => act(
      () => api('/api/departments/' + data.get('department_id') + '/head', {
        method: 'POST',
        body: JSON.stringify({ user_id: data.get('user_id') }),
      }),
      'Заведующий назначен.',
    )));
    if (group) {
      const curators = users.filter(account => account.role === 'curator');
      fragment.append(makeForm('Назначить куратора выбранной группы', [
        field('Куратор', selectInput('user_id', curators.map(u => [u.id, u.full_name]))),
      ], 'Назначить куратора', data => act(
        () => api('/api/groups/' + group.id + '/curator', {
          method: 'POST',
          body: JSON.stringify({ user_id: data.get('user_id') }),
        }),
        'Куратор назначен.',
      )));
      const students = users.filter(account => account.role === 'student');
      fragment.append(makeForm('Привязать аккаунт студента к карточке', [
        field('Аккаунт студента', selectInput('user_id', students.map(u => [u.id, u.full_name]))),
        field('Карточка из состава группы', selectInput(
          'student_profile_id', members.map(m => [m.student_profile_id, m.full_name]),
        )),
      ], 'Привязать карточку', data => act(
        () => api('/api/users/' + data.get('user_id') + '/link-profile', {
          method: 'POST',
          body: JSON.stringify({ student_profile_id: data.get('student_profile_id') }),
        }),
        'Карточка привязана к аккаунту.',
      )));
    }
    return fragment;
  }

  function groupSection() {
    const fragment = document.createDocumentFragment();
    fragment.append(el('h3', 'Группы'));
    if (groups.length === 0) {
      fragment.append(el('p', 'Групп в вашем доступе пока нет.', 'empty'));
      return fragment;
    }
    const picker = selectInput('group_id', groups.map(group => [
      group.id,
      group.name + (group.schedule_name ? ' · расписание: ' + group.schedule_name : ''),
    ]), selectedGroupId);
    picker.addEventListener('change', () => {
      selectedGroupId = picker.value;
      load();
    });
    const pickerForm = el('form', null, 'filters');
    pickerForm.append(field('Выбранная группа', picker));
    fragment.append(pickerForm);
    fragment.append(el('h3', 'Состав группы'));
    fragment.append(emptyOrList(members, member => {
      const item = el('li');
      const label = member.full_name
        + (member.is_starosta ? ' · староста' : '')
        + (member.has_account ? ' · аккаунт выдан' : ' · без аккаунта');
      item.append(el('span', label));
      if (canManage()) {
        item.append(actionButton('Убрать из группы', () => act(
          () => api(
            '/api/groups/' + selectedGroupId + '/members/' + member.student_profile_id + '/remove',
            { method: 'POST' },
          ),
          'Студент убран из группы.',
        )));
      }
      return item;
    }, 'Состав группы пока пуст.'));
    if (canManage()) {
      fragment.append(makeForm('Добавить студента в группу', [
        field('Фамилия', textInput('last_name', { required: true })),
        field('Имя', textInput('first_name', { required: true })),
        field('Отчество', textInput('middle_name')),
      ], 'Добавить студента', data => act(
        () => api('/api/groups/' + selectedGroupId + '/members', {
          method: 'POST',
          body: JSON.stringify({
            last_name: data.get('last_name'),
            first_name: data.get('first_name'),
            middle_name: data.get('middle_name') || null,
          }),
        }),
        'Студент добавлен в группу.',
      )));
      const permissions = data => ({
        can_mark_attendance: data.get('can_mark_attendance') === 'on',
        can_mark_excused: data.get('can_mark_excused') === 'on',
        can_manage_grades: data.get('can_manage_grades') === 'on',
      });
      fragment.append(makeForm('Староста и её разрешения', [
        field('Староста из состава группы', selectInput(
          'student_profile_id', members.map(m => [m.student_profile_id, m.full_name]),
        )),
        checkbox('can_mark_attendance', 'Отметки посещаемости'),
        checkbox('can_mark_excused', 'Уважительные причины'),
        checkbox('can_manage_grades', 'Оценки'),
      ], 'Назначить старосту', data => act(
        () => api('/api/groups/' + selectedGroupId + '/starosta', {
          method: 'POST',
          body: JSON.stringify({
            student_profile_id: data.get('student_profile_id'),
            ...permissions(data),
          }),
        }),
        'Староста назначена, прежние полномочия отозваны.',
      ), [
        form => actionButton('Обновить разрешения', () => act(
          () => api('/api/groups/' + selectedGroupId + '/starosta', {
            method: 'PATCH',
            body: JSON.stringify(permissions(new FormData(form))),
          }),
          'Разрешения старосты обновлены.',
        )),
        () => actionButton('Отозвать старосту', () => act(
          () => api('/api/groups/' + selectedGroupId + '/starosta/revoke', { method: 'POST' }),
          'Полномочия старосты отозваны.',
        )),
      ]));
    }
    return fragment;
  }

  function headSection() {
    const fragment = document.createDocumentFragment();
    fragment.append(el('h3', 'Сводка отделения'));
    if (summaries.length === 0) {
      fragment.append(el('p', 'Отделение за вами пока не закреплено.', 'empty'));
      return fragment;
    }
    for (const summary of summaries) {
      fragment.append(el('p', summary.department.name + ' · студентов: ' + summary.student_count));
      fragment.append(emptyOrList(
        summary.groups,
        group => el('li', group.name + (group.schedule_name ? ' · расписание: ' + group.schedule_name : '')),
        'Групп в отделении пока нет.',
      ));
    }
    return fragment;
  }

  function render() {
    card.hidden = !user || user.role === 'student';
    root.replaceChildren();
    if (card.hidden) return;
    const titles = {
      owner: 'Управление: владелец',
      curator: 'Управление: куратор',
      department_head: 'Сводка: заведующий отделением',
    };
    root.append(el('h2', titles[user.role] || 'Управление'));
    if (status) {
      const statusNode = el('p', status, 'muted small section');
      statusNode.setAttribute('role', 'status');
      root.append(statusNode);
    }
    if (loading && departments.length === 0 && groups.length === 0 && users.length === 0 && members.length === 0) {
      root.append(el('p', 'Загружаем данные…', 'muted section'));
      return;
    }
    if (loading) {
      const loadingNode = el('p', 'Загружаем данные…', 'muted small section');
      loadingNode.setAttribute('role', 'status');
      root.append(loadingNode);
    }
    root.append(actionButton('Обновить данные', () => load()));
    if (isOwner()) root.append(ownerSection());
    if (user.role === 'department_head') root.append(headSection());
    root.append(groupSection());
  }

  window.addEventListener('classmonitor-auth', event => {
    user = event.detail;
    departments = [];
    groups = [];
    users = [];
    members = [];
    summaries = [];
    selectedGroupId = '';
    status = '';
    load();
  });
  render();
}