import {
  moscowDateString, parityLabel, weekParityForDate,
} from './date-utils.js';

const statusLabels = {
  present: 'Присутствовал',
  late: 'Опоздал',
  excused: 'Уважительная причина',
  unexcused: 'Неуважительная причина',
};

const markLabels = {
  present: '+', late: 'оп', excused: 'ув', unexcused: 'н', unmarked: '?', cancelled: 'отм',
};

const stateLabels = {
  unmarked: 'Не отмечено',
  marked: 'Отмечено',
  partial: 'Отмечено частично',
  cancelled: 'Пара отменена',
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
  if (!response.ok) {
    const error = new Error(result.error?.message || 'Сервер недоступен.');
    error.status = response.status;
    error.code = result.error?.code;
    error.details = result.error?.details;
    throw error;
  }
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

function formatValues(values) {
  if (!values) return 'нет записи';
  const status = statusLabels[values.status] || values.status || '—';
  const comment = values.comment ? ' (' + values.comment + ')' : '';
  const hours = values.missed_hours ? ' · пропущено ' + values.missed_hours + ' ч' : '';
  return status + comment + hours;
}

export function setupAttendance() {
  const card = document.getElementById('attendance-card');
  const root = document.getElementById('attendance-root');
  if (!card || !root) return;

  let user = null;
  let groups = [];
  let selectedGroupId = '';
  let dateValue = moscowDateString();
  let weekValue = weekParityForDate(dateValue);
  let dayData = null;
  let loading = false;
  let restoreScrollY = null;
  let status = '';
  let drafts = {};
  let historyCache = {};
  let historyOpen = {};
  let markMenu = null;
  let exportFromValue = '';
  let exportToValue = '';

  const canMark = () => Boolean(dayData?.permissions?.can_mark_attendance);
  const canExcuse = () => Boolean(dayData?.permissions?.can_mark_excused);

  function draftFor(lesson) {
    const key = String(lesson.lesson_number);
    if (!drafts[key]) {
      drafts[key] = {};
      for (const entry of lesson.entries) {
        drafts[key][entry.student_profile_id] = {
          status: entry.status || 'unmarked',
          comment: entry.comment || '',
        };
      }
    }
    return drafts[key];
  }

  async function loadDay(message = '') {
    if (!selectedGroupId) {
      dayData = null;
      status = message;
      loading = false;
      render();
      return;
    }
    const hadData = Boolean(dayData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      dayData = await api(
        '/api/attendance/groups/' + selectedGroupId + '/day'
        + '?date=' + encodeURIComponent(dateValue)
        + '&week=' + encodeURIComponent(weekValue),
      );
      drafts = {};
      historyCache = {};
      historyOpen = {};
      status = message;
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function loadGroups() {
    if (!user || (user.role === 'student' && !user.is_starosta)) {
      render();
      return;
    }
    const hadData = groups.length > 0 || Boolean(dayData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      groups = await api('/api/groups');
      if (!groups.some(group => group.id === selectedGroupId)) {
        selectedGroupId = groups[0]?.id || '';
      }
      await loadDay();
    } catch (error) {
      status = error.message;
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function saveLesson(lesson, override = null) {
    const scrollY = window.scrollY;
    const draft = draftFor(lesson);
    const absent = [];
    const present = [];
    const unmarked = [];
    const memberIds = new Set(dayData.members.map(member => member.student_profile_id));
    if (!override?.cancelled) {
      for (const entry of lesson.entries) {
        if (!memberIds.has(entry.student_profile_id)) continue;
        const item = override?.bulkStatus
          ? { status: override.bulkStatus, comment: override.bulkComment || '' }
          : draft[entry.student_profile_id] || { status: 'unmarked', comment: '' };
        if (item.status === 'present') {
          present.push(entry.student_profile_id);
          continue;
        }
        if (item.status === 'unmarked') {
          unmarked.push(entry.student_profile_id);
          continue;
        }
        const comment = (item.comment || '').trim();
        if (item.status === 'excused' && !comment) {
          status = 'Для уважительной причины обязателен комментарий.';
          render();
          window.scrollTo(0, scrollY);
          return;
        }
        absent.push({
          student_profile_id: entry.student_profile_id,
          status: item.status,
          comment: comment || null,
        });
      }
    }
    status = override?.cancelled ? 'Отмечаем пару отменённой…' : 'Сохраняем отметку…';
    render();
    window.scrollTo(0, scrollY);
    try {
      dayData = await api(
        '/api/attendance/groups/' + selectedGroupId + '/lessons/' + lesson.lesson_number,
        {
          method: 'PUT',
          body: JSON.stringify({
            date: dateValue,
            week: weekValue,
            expected_version: lesson.version,
            absent,
            present,
            unmarked,
            cancelled: Boolean(override?.cancelled),
            cancel_reason: override?.cancelReason || null,
          }),
        },
      );
      drafts = {};
      status = override?.cancelled
        ? 'Пара отмечена как отменённая.'
        : override?.bulkStatus === 'excused'
          ? 'Всем поставлена уважительная причина.'
          : override?.bulkStatus === 'unexcused'
            ? 'Всем поставлен пропуск без уважительной причины.'
            : override?.bulkStatus === 'unmarked'
              ? 'Отмена пары снята, отметки очищены.'
              : 'Отметка сохранена.';
    } catch (error) {
      status = error.code === 'attendance_version_conflict'
        ? error.message + ' Нажмите «Обновить данные», чтобы загрузить актуальные данные.'
        : error.message;
    } finally {
      render();
      window.scrollTo(0, scrollY);
    }
  }

  async function markAllExcused(lesson) {
    const reason = await askExcusedReason({ full_name: 'Вся группа' }, lesson, '');
    if (reason === null) return;
    await saveLesson(lesson, { bulkStatus: 'excused', bulkComment: reason });
  }

  async function markAllUnexcused(lesson) {
    if (!window.confirm('Поставить пропуск без уважительной причины (н) всем студентам на паре «' + lesson.subject + '»?')) return;
    await saveLesson(lesson, { bulkStatus: 'unexcused' });
  }

  async function cancelLesson(lesson) {
    if (!window.confirm('Отметить пару «' + lesson.subject + '» как отменённую? Отметки студентов по этой паре будут сняты, пропуски не засчитаются.')) return;
    await saveLesson(lesson, { cancelled: true });
  }

  async function applyExcusedDay(form) {
    const data = new FormData(form);
    const studentId = data.get('student_profile_id');
    const comment = String(data.get('comment') || '').trim();
    if (!studentId || !comment) {
      status = 'Для уважительной причины обязателен комментарий.';
      render();
      return;
    }
    const expectedVersions = {};
    for (const lesson of dayData.lessons) {
      if (lesson.lesson_number != null) expectedVersions[String(lesson.lesson_number)] = lesson.version;
    }
    status = 'Ставим уважительную причину на весь день…';
    render();
    try {
      dayData = await api('/api/attendance/groups/' + selectedGroupId + '/excused-day', {
        method: 'POST',
        body: JSON.stringify({
          date: dateValue,
          week: weekValue,
          student_profile_id: studentId,
          comment,
          expected_versions: expectedVersions,
        }),
      });
      drafts = {};
      status = 'Уважительная причина поставлена на весь день.';
    } catch (error) {
      status = error.code === 'attendance_version_conflict'
        ? error.message + ' Нажмите «Обновить», чтобы загрузить актуальные данные.'
        : error.message;
    } finally {
      render();
    }
  }

  async function toggleHistory(lesson) {
    const key = String(lesson.lesson_number);
    historyOpen[key] = !historyOpen[key];
    if (historyOpen[key] && !historyCache[key]) {
      historyCache[key] = null;
      render();
      try {
        historyCache[key] = await api(
          '/api/attendance/groups/' + selectedGroupId + '/lessons/' + lesson.lesson_number
          + '/history?date=' + encodeURIComponent(dateValue),
        );
      } catch (error) {
        historyCache[key] = [];
        status = error.message;
      }
    }
    render();
  }

  function lessonSection(lesson) {
    const section = el('section', null, 'attendance-lesson attendance-lesson--compact');
    const number = lesson.display_number || lesson.lesson_number || '—';
    section.append(el('h3', 'Пара ' + number + ' · ' + lesson.subject));
    const meta = [
      stateLabels[lesson.state] || lesson.state,
      'версия ' + lesson.version,
      lesson.hours + ' ч',
      lesson.time || '',
      lesson.teacher || '',
      lesson.room || '',
    ].filter(Boolean).join(' · ');
    section.append(el('p', meta + (lesson.in_schedule ? '' : ' · пара не в текущем расписании'), 'muted small'));
    if (lesson.lesson_number == null) {
      section.append(el('p', 'Номер пары не указан в расписании, отметить её нельзя.', 'empty'));
      return section;
    }
    if (lesson.is_cancelled) {
      section.append(el('p', 'Пара отменена' + (lesson.cancel_reason ? ': ' + lesson.cancel_reason : '') + '. Пропуски по ней не считаются.', 'muted small'));
    }
    const actions = el('div', null, 'section');
    const historyButton = el('button', historyOpen[String(lesson.lesson_number)] ? 'Скрыть историю' : 'История');
    historyButton.type = 'button';
    historyButton.setAttribute('aria-expanded', String(Boolean(historyOpen[String(lesson.lesson_number)])));
    historyButton.setAttribute('aria-label', 'История исправлений пары ' + number + ' · ' + lesson.subject);
    historyButton.addEventListener('click', () => toggleHistory(lesson));
    if (lesson.is_cancelled) {
      const restore = el('button', 'Пара состоялась', 'primary');
      restore.type = 'button';
      restore.disabled = !canMark();
      restore.addEventListener('click', () => saveLesson(lesson, { bulkStatus: 'unmarked' }));
      actions.append(restore, ' ', historyButton);
    } else {
      const cancelButton = el('button', 'Пара отменена', 'danger');
      cancelButton.type = 'button';
      cancelButton.disabled = !canMark();
      cancelButton.addEventListener('click', () => cancelLesson(lesson));
      const allExcused = el('button', 'Все ув', 'primary');
      allExcused.type = 'button';
      allExcused.disabled = !canMark() || !canExcuse();
      allExcused.addEventListener('click', () => markAllExcused(lesson));
      const allUnexcused = el('button', 'Всем н');
      allUnexcused.type = 'button';
      allUnexcused.disabled = !canMark();
      allUnexcused.addEventListener('click', () => markAllUnexcused(lesson));
      actions.append(cancelButton, ' ', allExcused, ' ', allUnexcused, ' ', historyButton);
    }
    section.append(actions);
    const key = String(lesson.lesson_number);
    if (historyOpen[key]) {
      const history = historyCache[key];
      if (history === null || history === undefined) {
        section.append(el('p', 'Загружаем историю…', 'muted small section'));
      } else if (history.length === 0) {
        section.append(el('p', 'История пуста.', 'empty'));
      } else {
        const list = el('ul', null, 'attendance-history');
        for (const item of history) {
          list.append(el('li',
            (item.created_at || '').slice(0, 16).replace('T', ' ')
            + ' · ' + (item.actor_name || '—')
            + ' · ' + (item.student_name || '—')
            + ': ' + formatValues(item.old_values) + ' → ' + formatValues(item.new_values)));
        }
        section.append(list);
      }
    }
    return section;
  }

  function shiftDay(value, days) {
    const date = new Date(value + 'T12:00:00');
    date.setDate(date.getDate() + days);
    return date.toISOString().slice(0, 10);
  }

  function formatJournalDate(value) {
    const parsed = new Date(value + 'T12:00:00');
    if (Number.isNaN(parsed.getTime())) return value;
    return new Intl.DateTimeFormat('ru-RU', {
      weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
    }).format(parsed);
  }

  function closeMarkMenu() {
    markMenu?.remove();
    markMenu = null;
  }

  function applyMark(button, lesson, member, next, comment = '') {
    const item = draftFor(lesson)[member.student_profile_id];
    item.status = next;
    item.comment = next === 'excused' ? comment : '';
    button.dataset.status = next;
    button.textContent = markLabels[next];
    button.className = 'journal-cell journal-cell--' + next;
    button.title = member.full_name + ' · ' + lesson.subject + ': '
      + (statusLabels[next] || 'Не отмечено') + (comment ? ' — ' + comment : '');
  }

  function askExcusedReason(member, lesson, currentComment) {
    return new Promise(resolve => {
      const dialog = document.createElement('dialog');
      dialog.className = 'journal-reason-dialog';
      const form = el('form', null, 'journal-reason-form');
      form.append(el('h3', 'Уважительная причина'));
      form.append(el('p', member.full_name + ' · ' + lesson.subject, 'muted small'));
      const input = document.createElement('textarea');
      input.required = true;
      input.rows = 3;
      input.maxLength = 1000;
      input.placeholder = 'Например: справка, соревнования, семейные обстоятельства';
      input.value = currentComment || '';
      form.append(field('Причина', input));
      const actions = el('div', null, 'journal-reason-actions');
      const cancel = el('button', 'Отмена');
      cancel.type = 'button';
      const submit = el('button', 'Поставить «ув»', 'primary');
      submit.type = 'submit';
      actions.append(cancel, submit);
      form.append(actions);
      dialog.append(form);
      const finish = value => {
        dialog.close();
        dialog.remove();
        resolve(value);
      };
      cancel.addEventListener('click', () => finish(null));
      dialog.addEventListener('cancel', event => {
        event.preventDefault();
        finish(null);
      });
      form.addEventListener('submit', event => {
        event.preventDefault();
        const value = input.value.trim();
        if (!value) {
          input.focus();
          return;
        }
        finish(value);
      });
      document.body.append(dialog);
      dialog.showModal();
      input.focus();
      input.select();
    });
  }

  function openMarkMenu(button, lesson, member) {
    closeMarkMenu();
    const current = button.dataset.status || 'unmarked';
    const menu = el('div', null, 'journal-mark-menu');
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', 'Отметка: ' + member.full_name + ', ' + lesson.subject);
    const options = [
      ['present', '+', 'Был'],
      ['late', 'оп', 'Опоздал'],
      ['unexcused', 'н', 'Не был'],
      ['excused', 'ув', 'Уважительная причина'],
      ['unmarked', '?', 'Снять отметку'],
    ];
    for (const [value, mark, label] of options) {
      const option = el('button', null,
        'journal-mark-option journal-mark-option--' + value + (value === current ? ' is-current' : ''));
      option.type = 'button';
      option.setAttribute('role', 'menuitem');
      option.append(el('strong', mark), el('span', label));
      option.disabled = value === 'excused' && !canExcuse();
      option.addEventListener('click', async () => {
        closeMarkMenu();
        if (value === 'excused') {
          const existing = draftFor(lesson)[member.student_profile_id]?.comment || '';
          const reason = await askExcusedReason(member, lesson, existing);
          if (reason === null) return;
          applyMark(button, lesson, member, value, reason);
          await saveLesson(lesson);
          return;
        }
        applyMark(button, lesson, member, value);
        await saveLesson(lesson);
      });
      menu.append(option);
    }
    document.body.append(menu);
    markMenu = menu;
    const rect = button.getBoundingClientRect();
    menu.style.left = Math.max(12, Math.min(rect.left, window.innerWidth - menu.offsetWidth - 12)) + 'px';
    const below = rect.bottom + 6;
    menu.style.top = (below + menu.offsetHeight > window.innerHeight - 12
      ? Math.max(12, rect.top - menu.offsetHeight - 6)
      : below) + 'px';
  }

  async function exportJournal() {
    const from = document.getElementById('journal-export-from')?.value || exportFromValue || dateValue;
    const to = document.getElementById('journal-export-to')?.value || exportToValue || dateValue;
    exportFromValue = from;
    exportToValue = to;
    if (from > to) {
      status = 'Начало периода позже его конца.';
      render();
      return;
    }
    status = 'Готовим Excel…';
    render();
    try {
      const response = await fetch('/api/attendance/groups/' + selectedGroupId + '/export?date_from=' + encodeURIComponent(from) + '&date_to=' + encodeURIComponent(to), { credentials: 'same-origin' });
      if (!response.ok) {
        const data = await response.clone().json().catch(() => ({}));
        throw new Error(data.error?.message || data.detail || ('Не удалось выгрузить журнал (HTTP ' + response.status + ').'));
      }
      const contentType = response.headers.get('content-type') || '';
      if (!contentType.includes('spreadsheet')) {
        throw new Error('Сервер вернул не Excel-файл. Перезапустите бэкенд с актуальным кодом и повторите.');
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'journal-' + (dayData?.group.name || 'group') + '-' + from + '-' + to + '.xlsx';
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      status = 'Excel-файл журнала сохранён.';
    } catch (error) {
      status = error.message;
    }
    render();
  }

  function journalTable() {
    const lessons = dayData.lessons.filter(item => item.lesson_number != null);
    const wrap = el('div', null, 'scroll section journal-wrap');
    const table = document.createElement('table');
    table.className = 'journal-table';
    const head = document.createElement('thead');
    const headRow = document.createElement('tr');
    headRow.append(el('th', 'Студент'));
    for (const lesson of lessons) {
      const th = el('th', (lesson.display_number || lesson.lesson_number) + ' · ' + lesson.subject + (lesson.time ? ' · ' + lesson.time : ''));
      th.title = lesson.subject + (lesson.time ? ' · ' + lesson.time : '');
      headRow.append(th);
    }
    head.append(headRow);
    table.append(head);
    const body = document.createElement('tbody');
    for (const member of dayData.members) {
      const row = document.createElement('tr');
      row.append(el('td', member.full_name));
      for (const lesson of lessons) {
        const cell = document.createElement('td');
        const entry = lesson.entries.find(item => item.student_profile_id === member.student_profile_id);
        const draftStatus = drafts[String(lesson.lesson_number)]?.[member.student_profile_id]?.status;
        const current = lesson.is_cancelled ? 'cancelled' : draftStatus || entry?.status || 'unmarked';
        const button = el('button', markLabels[current] || '?', 'journal-cell journal-cell--' + current);
        button.type = 'button';
        button.dataset.status = current;
        button.disabled = !canMark() || lesson.is_cancelled;
        button.title = member.full_name + ' · ' + lesson.subject + ': ' + (current === 'cancelled' ? 'Пара отменена' : statusLabels[current] || 'Не отмечено');
        button.addEventListener('click', () => openMarkMenu(button, lesson, member));
        cell.append(button);
        row.append(cell);
      }
      body.append(row);
    }
    table.append(body);
    wrap.append(table);
    return wrap;
  }

  function render() {
    closeMarkMenu();
    card.hidden = !user || (user.role === 'student' && !user.is_starosta);
    root.replaceChildren();
    if (card.hidden) return;
    root.append(el('h2', 'Журнал посещаемости'));
    if (status) {
      const statusNode = el('p', status, 'muted small section');
      statusNode.setAttribute('role', 'status');
      root.append(statusNode);
    }
    if (loading && !dayData) {
      root.append(el('p', 'Загружаем журнал…', 'muted section'));
      return;
    }
    if (loading) {
      const loadingNode = el('p', 'Загружаем журнал…', 'muted small section');
      loadingNode.setAttribute('role', 'status');
      root.append(loadingNode);
    }
    if (groups.length === 0) {
      const retry = el('button', 'Обновить данные');
      retry.type = 'button';
      retry.addEventListener('click', () => loadGroups());
      root.append(retry);
      if (!status) root.append(el('p', 'Групп в вашем доступе пока нет.', 'empty'));
      return;
    }
    const form = el('form', null, 'filters');
    const groupSelect = document.createElement('select');
    groupSelect.required = true;
    for (const group of groups) {
      const option = el('option', group.name + (group.schedule_name ? ' · расписание: ' + group.schedule_name : ''));
      option.value = group.id;
      groupSelect.append(option);
    }
    groupSelect.value = selectedGroupId;
    groupSelect.addEventListener('change', () => {
      selectedGroupId = groupSelect.value;
      loadDay();
    });
    const dateInput = document.createElement('input');
    dateInput.type = 'date';
    dateInput.required = true;
    dateInput.value = dateValue;
    const weekToggle = el('div', null, 'week-toggle');
    weekToggle.setAttribute('role', 'radiogroup');
    weekToggle.setAttribute('aria-label', 'Чётность недели');
    const todayParity = weekParityForDate(moscowDateString());
    const weekButtons = [];
    function updateWeekButtons() {
      for (const button of weekButtons) {
        const isSelected = button.dataset.week === weekValue;
        const isToday = button.dataset.week === todayParity;
        button.classList.toggle('is-selected', isSelected);
        button.classList.toggle('is-today', isToday);
        button.setAttribute('aria-checked', String(isSelected));
        button.querySelector('.week-today').hidden = !isToday;
      }
    }
    for (const [value, label] of [['even', 'Чётная'], ['odd', 'Нечётная']]) {
      const button = el('button', label);
      button.type = 'button';
      button.dataset.week = value;
      button.setAttribute('role', 'radio');
      const badge = el('span', 'сегодня', 'week-today');
      badge.hidden = true;
      button.append(' ', badge);
      button.addEventListener('click', () => {
        weekValue = value;
        updateWeekButtons();
      });
      weekButtons.push(button);
      weekToggle.append(button);
    }
    updateWeekButtons();
    const syncDateParity = () => {
      if (!dateInput.value) return;
      dateValue = dateInput.value;
      weekValue = weekParityForDate(dateValue);
      updateWeekButtons();
    };
    dateInput.addEventListener('change', syncDateParity);
    dateInput.addEventListener('input', syncDateParity);
    const weekField = el('div', null, 'filter-field');
    weekField.append(el('span', 'Чётность недели'), weekToggle);
    form.append(field('Группа', groupSelect), field('Дата', dateInput), weekField);
    const submit = el('button', 'Показать журнал', 'primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      dateValue = dateInput.value || moscowDateString();
      weekValue = weekParityForDate(dateValue);
      updateWeekButtons();
      loadDay();
    });
    root.append(form);
    const refresh = el('button', 'Обновить данные');
    refresh.type = 'button';
    refresh.addEventListener('click', () => loadDay());
    root.append(refresh);
    if (!dayData) {
      root.append(el('p', 'Выберите группу и дату, чтобы увидеть журнал.', 'empty'));
      return;
    }
    root.append(el('p',
      dayData.group.name + ' · ' + parityLabel(weekValue, dayData.date)
      + ' · ' + formatJournalDate(dayData.date)
      + ' · не отмечено пар: ' + dayData.unmarked_lesson_numbers.length,
      'muted small section'));
    if (!canMark()) {
      root.append(el('p', 'У вас нет разрешения отмечать посещаемость. Журнал доступен только для чтения.', 'muted small'));
    }
    if (canExcuse() && dayData.members.length && dayData.lessons.some(item => item.lesson_number != null)) {
      const excusedForm = el('form', null, 'filters section');
      const studentSelect = document.createElement('select');
      studentSelect.name = 'student_profile_id';
      studentSelect.required = true;
      for (const member of dayData.members) {
        const option = el('option', member.full_name);
        option.value = member.student_profile_id;
        studentSelect.append(option);
      }
      const commentInput = document.createElement('input');
      commentInput.name = 'comment';
      commentInput.type = 'text';
      commentInput.required = true;
      commentInput.placeholder = 'Комментарий — обязателен';
      excusedForm.append(
        field('Студент', studentSelect),
        field('Уважительная причина на весь день', commentInput),
      );
      const excusedSubmit = el('button', 'Поставить на весь день', 'primary');
      excusedSubmit.type = 'submit';
      excusedForm.append(excusedSubmit);
      excusedForm.addEventListener('submit', event => {
        event.preventDefault();
        applyExcusedDay(excusedForm);
      });
      root.append(excusedForm);
    }
    const dateNav = el('div', null, 'journal-date-nav section');
    const goToDate = value => {
      dateValue = value;
      weekValue = weekParityForDate(dateValue);
      loadDay();
    };
    const prev = el('button', '‹');
    prev.type = 'button';
    prev.setAttribute('aria-label', 'Предыдущий день');
    prev.addEventListener('click', () => goToDate(shiftDay(dateValue, -1)));
    const today = moscowDateString();
    const dayButtons = el('div', null, 'journal-day-buttons');
    for (const [label, offset] of [['Вчера', -1], ['Сегодня', 0], ['Завтра', 1]]) {
      const target = shiftDay(today, offset);
      const dayButton = el('button', label, target === dateValue ? 'is-selected' : '');
      dayButton.type = 'button';
      dayButton.setAttribute('aria-pressed', String(target === dateValue));
      dayButton.addEventListener('click', () => goToDate(target));
      dayButtons.append(dayButton);
    }
    const next = el('button', '›');
    next.type = 'button';
    next.setAttribute('aria-label', 'Следующий день');
    next.addEventListener('click', () => goToDate(shiftDay(dateValue, 1)));
    dateNav.append(prev, dayButtons, next);
    root.append(dateNav);
    root.append(el('p', formatJournalDate(dayData.date), 'journal-date-label'));
    root.append(el('p', 'Отметки: + был · оп опоздал · н не был · ув уважительная причина · ? отметка снята · отм пара отменена. Нажмите ячейку и выберите отметку — она сохранится сразу; для «ув» попросим причину. Под таблицей: «Пара отменена», «Все ув» с одной причиной на всех и «Всем н».', 'muted small section'));
    if (dayData.lessons.length === 0) {
      root.append(el('p', 'В этот день пар нет в расписании.', 'empty section'));
    } else {
      root.append(journalTable());
      for (const lesson of dayData.lessons) root.append(lessonSection(lesson));
    }
    const exportForm = el('div', null, 'filters section journal-export');
    const exportFrom = document.createElement('input');
    exportFrom.type = 'date';
    exportFrom.id = 'journal-export-from';
    exportFrom.value = exportFromValue || shiftDay(dateValue, -((new Date(dateValue + 'T12:00:00').getDay() + 6) % 7));
    exportFrom.addEventListener('change', () => { exportFromValue = exportFrom.value; });
    const exportTo = document.createElement('input');
    exportTo.type = 'date';
    exportTo.id = 'journal-export-to';
    exportTo.value = exportToValue || dateValue;
    exportTo.addEventListener('change', () => { exportToValue = exportTo.value; });
    const exportButton = el('button', 'Выгрузить в Excel', 'primary');
    exportButton.type = 'button';
    exportButton.addEventListener('click', () => exportJournal());
    exportForm.append(field('Выгрузка с', exportFrom), field('по', exportTo), exportButton);
    root.append(exportForm);
  }

  document.addEventListener('click', event => {
    if (markMenu && !markMenu.contains(event.target) && !event.target.closest?.('.journal-cell')) {
      closeMarkMenu();
    }
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') closeMarkMenu();
  });
  window.addEventListener('resize', closeMarkMenu);
  window.addEventListener('classmonitor-auth', event => {
    user = event.detail;
    groups = [];
    selectedGroupId = '';
    dayData = null;
    drafts = {};
    historyCache = {};
    historyOpen = {};
    status = '';
    loadGroups();
  });
  render();
}