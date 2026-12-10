import { gradeMeter, gradeBars, subjectGradeAverages } from './charts.js';
import { moscowDateString } from './date-utils.js';
import { fetchScheduleSubjects } from './schedule-subjects.js';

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
  const comment = values.comment ? ' (' + values.comment + ')' : '';
  return values.subject + ' · ' + values.date + ' · ' + values.value + comment;
}

export function setupGrades() {
  const card = document.getElementById('grades-card');
  const root = document.getElementById('grades-root');
  if (!card || !root) return;

  let user = null;
  let groups = [];
  let selectedGroupId = '';
  let selectedStudentId = '';
  let groupData = null;
  let myData = null;
  let loading = false;
  let status = '';
  let historyCache = {};
  let historyOpen = {};
  let drafts = {};
  let scheduleSubjects = [];
  let subjectsError = '';
  let period = 'all';
  let periodDate = moscowDateString();
  let restoreScrollY = null;

  function periodStart() {
    if (period === 'today') return periodDate;
    const today = new Date(periodDate + 'T12:00:00');
    const start = new Date(today);
    start.setDate(start.getDate() - (period === 'week' ? 6 : 29));
    return start.toISOString().slice(0, 10);
  }

  function filteredGrades(grades) {
    if (period === 'all') return grades;
    if (period === 'date') return grades.filter(grade => grade.date === periodDate);
    const start = periodStart();
    return grades.filter(grade => grade.date >= start && grade.date <= periodDate);
  }

  function averageOf(grades) {
    if (!grades.length) return null;
    return Math.round(grades.reduce((sum, grade) => sum + Number(grade.value || 0), 0) / grades.length * 100) / 100;
  }

  function periodFilter() {
    const wrap = el('div', null, 'filters section');
    for (const [value, label] of [['today', 'Сегодня'], ['week', 'Неделя'], ['month', 'Месяц'], ['all', 'Всё время'], ['date', 'Дата']]) {
      const button = el('button', label);
      button.type = 'button';
      button.classList.toggle('is-selected', period === value);
      button.setAttribute('aria-pressed', String(period === value));
      button.addEventListener('click', () => {
        restoreScrollY = window.scrollY;
        period = value;
        render();
        window.scrollTo(0, restoreScrollY);
      });
      wrap.append(button);
    }
    if (period === 'today' || period === 'date') {
      const input = document.createElement('input');
      input.type = 'date';
      input.required = true;
      input.value = periodDate;
      input.addEventListener('change', () => {
        periodDate = input.value || moscowDateString();
        render();
      });
      wrap.append(field('Дата', input));
    }
    return wrap;
  }

  const isManager = () => Boolean(user) && (user.role === 'owner' || user.role === 'curator'
    || Boolean(user.starosta_permissions?.can_manage_grades));
  const isStudentView = () => user?.role === 'student' && !isManager();

  function draftFor(grade) {
    const key = String(grade.id);
    if (!drafts[key]) {
      drafts[key] = {
        subject: grade.subject,
        date: grade.date,
        value: String(grade.value),
        comment: grade.comment || '',
      };
    }
    return drafts[key];
  }

  function subjectSelect(name, value) {
    const select = document.createElement('select');
    if (name) select.name = name;
    select.required = true;
    const placeholder = el('option', scheduleSubjects.length
      ? 'Выберите предмет из расписания'
      : 'В расписании группы нет предметов');
    placeholder.value = '';
    placeholder.disabled = true;
    select.append(placeholder);
    const options = [...scheduleSubjects];
    if (value && !options.includes(value)) options.unshift(value);
    for (const subject of options) {
      const label = subject === value && !scheduleSubjects.includes(subject)
        ? subject + ' (нет в текущем расписании)'
        : subject;
      const option = el('option', label);
      option.value = subject;
      select.append(option);
    }
    select.value = value || '';
    select.disabled = scheduleSubjects.length === 0 && !value;
    return select;
  }

  async function loadGroupGrades(message = '') {
    if (!selectedGroupId) {
      groupData = null;
      status = message;
      loading = false;
      render();
      return;
    }
    const hadData = Boolean(groupData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      groupData = await api('/api/grades/groups/' + selectedGroupId);
      const scheduleName = groupData.group.schedule_name
        || groups.find(group => group.id === selectedGroupId)?.schedule_name
        || '';
      subjectsError = '';
      if (scheduleName) {
        try {
          scheduleSubjects = await fetchScheduleSubjects(scheduleName);
        } catch (error) {
          scheduleSubjects = [];
          subjectsError = error.message;
        }
      } else {
        scheduleSubjects = [];
        subjectsError = 'Группа не привязана к расписанию, поэтому список предметов недоступен.';
      }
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

  async function loadMyGrades() {
    const hadData = Boolean(myData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      myData = await api('/api/grades/me');
      status = '';
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function loadGroups() {
    if (!user || user.role === 'department_head') {
      render();
      return;
    }
    if (isStudentView()) {
      await loadMyGrades();
      return;
    }
    const hadData = groups.length > 0 || Boolean(groupData) || Boolean(myData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      groups = await api('/api/groups');
      if (!groups.some(group => group.id === selectedGroupId)) {
        selectedGroupId = groups[0]?.id || '';
      }
      await loadGroupGrades();
    } catch (error) {
      status = error.message;
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function createGrade(form) {
    const data = new FormData(form);
    const subject = String(data.get('subject') || '').trim();
    const value = Number(data.get('value'));
    if (!data.get('student_profile_id') || !subject || !data.get('date')
      || !Number.isInteger(value) || value < 1 || value > 5) {
      status = 'Укажите студента, предмет, дату и оценку от 1 до 5.';
      render();
      return;
    }
    status = 'Сохраняем оценку…';
    render();
    try {
      await api('/api/grades/groups/' + selectedGroupId, {
        method: 'POST',
        body: JSON.stringify({
          student_profile_id: data.get('student_profile_id'),
          subject,
          date: data.get('date'),
          value,
          comment: String(data.get('comment') || '').trim() || null,
        }),
      });
      await loadGroupGrades('Оценка сохранена.');
    } catch (error) {
      status = error.message;
      render();
    }
  }

  async function updateGrade(grade) {
    const draft = draftFor(grade);
    const subject = String(draft.subject || '').trim();
    const value = Number(draft.value);
    if (!subject || !draft.date || !Number.isInteger(value) || value < 1 || value > 5) {
      status = 'Укажите предмет, дату и оценку от 1 до 5.';
      render();
      return;
    }
    restoreScrollY = window.scrollY;
    status = 'Сохраняем исправление…';
    render();
    window.scrollTo(0, restoreScrollY);
    try {
      await api('/api/grades/' + grade.id, {
        method: 'PATCH',
        body: JSON.stringify({
          subject,
          date: draft.date,
          value,
          comment: String(draft.comment || '').trim() || null,
        }),
      });
      await loadGroupGrades('Оценка исправлена.');
    } catch (error) {
      status = error.message;
      render();
    }
    if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
  }

  async function deleteGrade(grade) {
    if (!window.confirm('Удалить оценку ' + grade.subject + ' · ' + grade.value + ' (' + (grade.student_name || 'студент') + ', ' + grade.date + ')? Это действие нельзя отменить.')) return;
    restoreScrollY = window.scrollY;
    status = 'Удаляем оценку…';
    render();
    window.scrollTo(0, restoreScrollY);
    try {
      await api('/api/grades/' + grade.id, { method: 'DELETE' });
      delete drafts[String(grade.id)];
      await loadGroupGrades('Оценка удалена.');
    } catch (error) {
      status = error.message;
      render();
    }
    if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
  }

  async function toggleHistory(grade) {
    const key = String(grade.id);
    historyOpen[key] = !historyOpen[key];
    if (historyOpen[key] && !historyCache[key]) {
      historyCache[key] = null;
      render();
      try {
        historyCache[key] = await api('/api/grades/' + grade.id + '/history');
      } catch (error) {
        historyCache[key] = [];
        status = error.message;
      }
    }
    render();
  }

  function gradeSection(grade) {
    const section = el('section', null, 'grades-grade');
    section.append(el('h3', (grade.student_name || 'Студент') + ' · ' + grade.value));
    section.append(el('p', grade.subject + ' · ' + grade.date
      + ' · добавил: ' + (grade.created_by_name || '—')
      + (grade.updated_by_name ? ' · исправил: ' + grade.updated_by_name : ''), 'muted small'));
    if (grade.comment) section.append(el('p', grade.comment, 'muted small'));
    const draft = draftFor(grade);
    const form = el('form', null, 'filters section');
    const subjectInput = subjectSelect('', draft.subject);
    subjectInput.addEventListener('change', () => { draft.subject = subjectInput.value; });
    const dateInput = document.createElement('input');
    dateInput.type = 'date';
    dateInput.required = true;
    dateInput.value = draft.date;
    dateInput.addEventListener('change', () => { draft.date = dateInput.value; });
    const valueInput = document.createElement('input');
    valueInput.type = 'number';
    valueInput.min = '1';
    valueInput.max = '5';
    valueInput.step = '1';
    valueInput.required = true;
    valueInput.value = draft.value;
    valueInput.addEventListener('input', () => { draft.value = valueInput.value; });
    const commentInput = document.createElement('input');
    commentInput.type = 'text';
    commentInput.placeholder = 'Комментарий (необязательно)';
    commentInput.value = draft.comment;
    commentInput.addEventListener('input', () => { draft.comment = commentInput.value; });
    form.append(
      field('Предмет', subjectInput),
      field('Дата', dateInput),
      field('Оценка (1–5)', valueInput),
      field('Комментарий', commentInput),
    );
    const save = el('button', 'Исправить', 'primary');
    save.type = 'submit';
    form.append(save);
    const remove = el('button', 'Удалить', 'danger');
    remove.type = 'button';
    remove.addEventListener('click', () => deleteGrade(grade));
    form.append(remove);
    form.addEventListener('submit', event => {
      event.preventDefault();
      updateGrade(grade);
    });
    section.append(form);
    const historyButton = el('button', historyOpen[String(grade.id)] ? 'Скрыть историю' : 'История');
    historyButton.type = 'button';
    historyButton.setAttribute('aria-expanded', String(Boolean(historyOpen[String(grade.id)])));
    historyButton.setAttribute('aria-label', 'История оценки: ' + (grade.student_name || 'студент') + ' · ' + grade.subject);
    historyButton.addEventListener('click', () => toggleHistory(grade));
    section.append(historyButton);
    const key = String(grade.id);
    if (historyOpen[key]) {
      const history = historyCache[key];
      if (history === null || history === undefined) {
        section.append(el('p', 'Загружаем историю…', 'muted small section'));
      } else if (history.length === 0) {
        section.append(el('p', 'История пуста.', 'empty'));
      } else {
        const list = el('ul', null, 'grades-history');
        for (const item of history) {
          list.append(el('li',
            (item.created_at || '').slice(0, 16).replace('T', ' ')
            + ' · ' + (item.actor_name || '—')
            + ': ' + formatValues(item.old_values) + ' → ' + formatValues(item.new_values)));
        }
        section.append(list);
      }
    }
    return section;
  }

  function render() {
    card.hidden = !user || user.role === 'department_head';
    root.replaceChildren();
    if (card.hidden) return;
    root.append(el('h2', 'Оценки'));
    if (status) {
      const statusNode = el('p', status, 'muted small section');
      statusNode.setAttribute('role', 'status');
      root.append(statusNode);
    }
    if (loading && !groupData && !myData) {
      root.append(el('p', 'Загружаем оценки…', 'muted section'));
      return;
    }
    if (loading) {
      const loadingNode = el('p', 'Загружаем оценки…', 'muted small section');
      loadingNode.setAttribute('role', 'status');
      root.append(loadingNode);
    }
    if (isStudentView()) {
      if (!myData) {
        root.append(el('p', 'Войдите, чтобы увидеть свои оценки.', 'empty'));
        return;
      }
      root.append(periodFilter());
      const shown = filteredGrades(myData.grades);
      root.append(gradeMeter(averageOf(shown), shown.length));
      if (shown.length) root.append(subjectGradeAverages(shown));
      if (shown.length) root.append(gradeBars(shown));
      if (shown.length === 0) {
        root.append(el('p', 'Оценок за выбранный период пока нет.', 'empty'));
        return;
      }
      for (const grade of shown) {
        const item = el('section', null, 'grades-grade');
        item.append(el('h3', grade.subject + ' · ' + grade.value));
        item.append(el('p', grade.date + (grade.comment ? ' · ' + grade.comment : ''), 'muted small'));
        root.append(item);
      }
      return;
    }
    if (!isManager()) return;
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
      const option = el('option', group.name);
      option.value = group.id;
      groupSelect.append(option);
    }
    groupSelect.value = selectedGroupId;
    groupSelect.addEventListener('change', () => {
      selectedGroupId = groupSelect.value;
      selectedStudentId = '';
      loadGroupGrades();
    });
    form.append(field('Группа', groupSelect));
    const submit = el('button', 'Показать оценки', 'primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      loadGroupGrades();
    });
    root.append(form);
    if (!groupData) {
      root.append(el('p', 'Выберите группу, чтобы увидеть оценки.', 'empty'));
      return;
    }
    root.append(periodFilter());
    const studentFilter = el('div', null, 'filters section');
    const studentFilterSelect = document.createElement('select');
    studentFilterSelect.setAttribute('aria-label', 'Студент');
    const allOption = el('option', 'Все студенты');
    allOption.value = '';
    studentFilterSelect.append(allOption);
    for (const member of groupData.members) {
      const option = el('option', member.full_name);
      option.value = member.student_profile_id;
      studentFilterSelect.append(option);
    }
    studentFilterSelect.value = selectedStudentId;
    studentFilterSelect.addEventListener('change', () => {
      restoreScrollY = window.scrollY;
      selectedStudentId = studentFilterSelect.value;
      render();
      window.scrollTo(0, restoreScrollY);
    });
    studentFilter.append(field('Студент', studentFilterSelect));
    root.append(studentFilter);
    const shownGrades = filteredGrades(groupData.grades)
      .filter(grade => !selectedStudentId || String(grade.student_profile_id) === selectedStudentId);
    root.append(el('p', groupData.group.name + ' · оценок за период: ' + shownGrades.length
      + ' · общий средний балл: ' + (averageOf(shownGrades) ?? '—'), 'muted small section'));
    root.append(gradeMeter(averageOf(shownGrades), shownGrades.length));
    if (shownGrades.length) root.append(subjectGradeAverages(shownGrades));
    if (subjectsError) root.append(el('p', subjectsError, 'muted small section'));
    const createForm = el('form', null, 'filters section');
    const studentSelect = document.createElement('select');
    studentSelect.name = 'student_profile_id';
    studentSelect.required = true;
    for (const member of groupData.members) {
      const option = el('option', member.full_name);
      option.value = member.student_profile_id;
      studentSelect.append(option);
    }
    const subjectInput = subjectSelect('subject', '');
    const dateInput = document.createElement('input');
    dateInput.name = 'date';
    dateInput.type = 'date';
    dateInput.required = true;
    dateInput.value = moscowDateString();
    const valueInput = document.createElement('input');
    valueInput.name = 'value';
    valueInput.type = 'number';
    valueInput.min = '1';
    valueInput.max = '5';
    valueInput.step = '1';
    valueInput.required = true;
    const commentInput = document.createElement('input');
    commentInput.name = 'comment';
    commentInput.type = 'text';
    commentInput.placeholder = 'Комментарий (необязательно)';
    createForm.append(
      field('Студент', studentSelect),
      field('Предмет', subjectInput),
      field('Дата', dateInput),
      field('Оценка (1–5)', valueInput),
      field('Комментарий', commentInput),
    );
    const createSubmit = el('button', 'Добавить оценку', 'primary');
    createSubmit.type = 'submit';
    createForm.append(createSubmit);
    createForm.addEventListener('submit', event => {
      event.preventDefault();
      createGrade(createForm);
    });
    root.append(createForm);
    if (shownGrades.length === 0) {
      root.append(el('p', 'Оценок за выбранный период пока нет.', 'empty'));
      return;
    }
    for (const grade of shownGrades) root.append(gradeSection(grade));
  }

  window.addEventListener('classmonitor-auth', event => {
    user = event.detail;
    groups = [];
    selectedGroupId = '';
    selectedStudentId = '';
    groupData = null;
    myData = null;
    drafts = {};
    scheduleSubjects = [];
    subjectsError = '';
    historyCache = {};
    historyOpen = {};
    status = '';
    loadGroups();
  });
  render();
}