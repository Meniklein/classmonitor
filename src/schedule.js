import { esc, htmlTable } from './shared.js';
import {
  formatScheduleMoment, moscowDateString, parityLabel, weekParityForDate,
} from './date-utils.js';

const preferredGroup = 'Ф-202';

async function get(path, params = {}, signal) {
  const query = new URLSearchParams(params).toString();
  const url = '/api/schedule/' + path + (query ? '?' + query : '');
  const response = await fetch(url, { signal });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || result.error || 'Сервер расписания недоступен.');
  return result;
}

function errorMessage(error) {
  return error instanceof SyntaxError || error instanceof TypeError
    ? 'Сервер расписания недоступен.'
    : error.message;
}

function renderLessons(lessons) {
  return htmlTable(
    ['Пара', 'Время', 'Предмет', 'Преподаватель', 'Кабинет'],
    lessons.map(lesson => [
      esc(lesson.displayNumber || '—'),
      esc(lesson.time || '—'),
      esc(lesson.subject),
      '<span class="schedule-lines">' + esc(lesson.teacher || '—') + '</span>',
      '<span class="schedule-lines">' + esc(lesson.room || '—') + '</span>'
    ]),
    'На выбранную дату пар нет. Выберите другую дату или группу.'
  );
}

export function setupSchedule() {
  const form = document.getElementById('schedule-form');
  const group = document.getElementById('schedule-group');
  const date = document.getElementById('schedule-date');
  const weekButtons = [...document.querySelectorAll('#schedule-week [data-week]')];
  let weekValue = weekParityForDate(moscowDateString());
  const submit = document.getElementById('schedule-submit');
  const groupsStatus = document.getElementById('groups-status');
  const retryGroups = document.getElementById('retry-groups');
  const status = document.getElementById('schedule-status');
  const results = document.getElementById('schedule-results');
  const lede = document.getElementById('schedule-lede');
  const ownCard = document.getElementById('own-group-card');
  const ownText = document.getElementById('own-group-text');
  const showOwn = document.getElementById('show-own-group');
  const otherGroup = document.getElementById('other-group-button');
  const todayButton = document.getElementById('schedule-today');
  let user = null;
  let groups = [];
  let ownGroup = '';

  let pending;

  date.value = moscowDateString();

  function updateWeekButtons() {
    const todayParity = weekParityForDate(moscowDateString());
    for (const button of weekButtons) {
      const isSelected = button.dataset.week === weekValue;
      const isToday = button.dataset.week === todayParity;
      button.classList.toggle('is-selected', isSelected);
      button.classList.toggle('is-today', isToday);
      button.setAttribute('aria-checked', String(isSelected));
      button.querySelector('.week-today').hidden = !isToday;
    }
  }

  function syncWeekToDate() {
    weekValue = weekParityForDate(date.value || moscowDateString());
    updateWeekButtons();
  }

  for (const button of weekButtons) {
    button.addEventListener('click', () => {
      weekValue = button.dataset.week;
      updateWeekButtons();
    });
  }
  syncWeekToDate();

  function updateOwnCard() {
    ownGroup = user?.primary_schedule_name || user?.primary_group_name || '';
    ownCard.hidden = !user || !ownGroup;
    if (user && ownGroup) {
      const displayName = user.primary_group_name || ownGroup;
      ownText.textContent = displayName === ownGroup ? displayName : displayName + ' · в расписании: ' + ownGroup;
    }
    lede.textContent = user
      ? 'Показано расписание вашей группы на сегодня. Кнопка «Другая группа» открывает расписание любой группы.'
      : 'Выберите любую группу и дату — расписание доступно без входа. Посещаемость и персональные данные видны только после авторизации.';
  }

  function showOwnToday() {
    if (!user || !ownGroup || !groups.length) return false;
    date.value = moscowDateString();
    syncWeekToDate();
    if (!groups.includes(ownGroup)) {
      status.textContent = 'Ваша группа «' + ownGroup + '» не найдена в источнике расписания. Выберите группу вручную.';
      return false;
    }
    group.value = ownGroup;
    loadSchedule();
    return true;
  }

  async function loadGroups() {
    group.disabled = submit.disabled = true;
    retryGroups.hidden = true;
    groupsStatus.textContent = 'Загружаем список групп…';
    try {
      const result = await get('groups');
      groups = result.groups;
      if (!groups.length) throw new Error('В источнике расписания нет групп.');
      group.replaceChildren(...groups.map(name => new Option(name, name)));
      // Группа по умолчанию: своя у авторизованного пользователя, иначе предпочтительная.
      groupsStatus.textContent = '';
      group.disabled = submit.disabled = false;
      if (!showOwnToday()) {
        if (groups.includes(preferredGroup)) group.value = preferredGroup;
        loadSchedule();
      }
    } catch (error) {
      group.replaceChildren(new Option('Группы недоступны', ''));
      groupsStatus.textContent = errorMessage(error);
      retryGroups.hidden = false;
    }
  }

  retryGroups.addEventListener('click', loadGroups);
  form.addEventListener('change', event => {
    if (event.target === date) syncWeekToDate();
  });
  form.addEventListener('input', event => {
    if (event.target === date && date.value) syncWeekToDate();
  });
  otherGroup.addEventListener('click', () => {
    group.focus();
    status.textContent = 'Выберите другую группу и нажмите «Показать расписание».';
  });
  todayButton.addEventListener('click', () => {
    date.value = moscowDateString();
    syncWeekToDate();
    loadSchedule();
  });
  showOwn.addEventListener('click', showOwnToday);
  window.addEventListener('classmonitor-auth', event => {
    user = event.detail;
    updateOwnCard();
    if (user && groups.length) showOwnToday();
  });

  async function loadSchedule() {
    if (!group.value) return;
    pending?.abort();
    const controller = new AbortController();
    pending = controller;
    submit.disabled = true;
    const query = { group: group.value, date: date.value, week: weekValue };
    status.textContent = 'Загружаем расписание…';
    try {
      const result = await get('day', query, controller.signal);
      if (controller.signal.aborted) return;
      const ownLabel = user && query.group === ownGroup ? 'Ваша группа: ' + query.group : query.group;
      status.textContent = [
        ownLabel,
        parityLabel(query.week, query.date),
        'Актуальное расписание на '
          + formatScheduleMoment(query.date, result.syncedAt || result.snapshotAt),
      ].join(' · ');
      results.innerHTML = renderLessons(result.lessons);
      results.hidden = false;
    } catch (error) {
      if (!controller.signal.aborted) status.textContent = errorMessage(error);
    } finally {
      if (pending === controller) {
        pending = null;
        submit.disabled = group.disabled;
      }
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    syncWeekToDate();
    loadSchedule();
  });

  updateOwnCard();
  loadGroups();
}
