import { visualSummary, dynamicsChart, barRows, signalCards } from './charts.js';
import { fetchScheduleSubjects } from './schedule-subjects.js';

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

async function api(path) {
  let response;
  try {
    response = await fetch(path, { credentials: 'same-origin' });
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

export function setupAnalytics() {
  const card = document.getElementById('analytics-card');
  const root = document.getElementById('analytics-root');
  if (!card || !root) return;

  let user = null;
  let groups = [];
  let departments = [];
  let selectedGroupId = '';
  let selectedDepartmentId = '';
  let groupData = null;
  let deptData = null;
  let loading = false;
  let status = '';
  let subject = '';
  let scheduleSubjects = [];
  let restoreScrollY = null;
  let thresholds = {
    unexcused_hours_threshold: '8',
    total_missed_hours_threshold: '16',
    attendance_rate_threshold: '80',
    average_grade_threshold: '3',
  };

  const isGroupView = () => Boolean(user) && (user.role === 'owner' || user.role === 'curator');
  const isDeptView = () => Boolean(user)
    && (user.role === 'owner' || user.role === 'department_head');
  const isVisible = () => isGroupView() || isDeptView();

  function query() {
    const params = new URLSearchParams();
    if (subject) params.set('subject', subject);
    for (const [key, value] of Object.entries(thresholds)) {
      if (value !== '') params.set(key, value);
    }
    const text = params.toString();
    return text ? '?' + text : '';
  }

  async function refreshSubjects() {
    const names = isGroupView()
      ? [groups.find(group => group.id === selectedGroupId)?.schedule_name].filter(Boolean)
      : groups
        .filter(group => !selectedDepartmentId || group.department_id === selectedDepartmentId)
        .map(group => group.schedule_name)
        .filter(Boolean);
    if (names.length === 0) {
      scheduleSubjects = [];
      subject = '';
      return;
    }
    try {
      const lists = await Promise.all([...new Set(names)].map(fetchScheduleSubjects));
      scheduleSubjects = [...new Set(lists.flat())]
        .sort((a, b) => a.localeCompare(b, 'ru'));
      if (subject && !scheduleSubjects.includes(subject)) subject = '';
    } catch {
      scheduleSubjects = [];
      subject = '';
    }
  }

  async function loadGroup() {
    if (!selectedGroupId) return;
    const hadData = Boolean(groupData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      await refreshSubjects();
      groupData = await api('/api/analytics/groups/' + selectedGroupId + query());
      status = '';
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function loadDept() {
    if (!selectedDepartmentId) return;
    const hadData = Boolean(deptData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      if (!isGroupView()) await refreshSubjects();
      deptData = await api('/api/analytics/departments/' + selectedDepartmentId + query());
      status = '';
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function applyFilters() {
    if (isGroupView()) await loadGroup();
    if (isDeptView()) await loadDept();
  }

  async function loadLists() {
    if (!isVisible()) {
      render();
      return;
    }
    const hadData = Boolean(groupData || deptData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      if (isGroupView()) {
        groups = await api('/api/groups');
        if (!groups.some(group => group.id === selectedGroupId)) {
          selectedGroupId = groups[0]?.id || '';
        }
      }
      if (isDeptView()) {
        departments = await api('/api/departments');
        if (!departments.some(dept => dept.id === selectedDepartmentId)) {
          selectedDepartmentId = departments[0]?.id || '';
        }
        if (groups.length === 0) {
          try {
            groups = await api('/api/groups');
          } catch {
            groups = [];
          }
        }
      }
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
    await applyFilters();
  }

  function metricsLine(data, averageLabel = 'общий средний балл') {
    const totals = data.totals;
    return 'Пропущено: ' + totals.total_missed_hours + ' ч (уважительно '
      + totals.excused_hours + ' ч, неуважительно ' + totals.unexcused_hours
      + ' ч) · посещаемость: ' + (data.attendance_rate ?? '—') + '%'
      + ' · ' + averageLabel + ': ' + (data.average ?? '—')
      + ' · оценок: ' + data.grades_count;
  }

  function signalsList(signals) {
    if (!signals || signals.length === 0) {
      return el('p', 'Сигналов нет.', 'muted small');
    }
    const list = el('ul', null, 'analytics-list analytics-signals');
    for (const signal of signals) list.append(el('li', signal.reason));
    return list;
  }

  function summarySection(title, data, extra = '') {
    const section = el('section', null, 'analytics-block');
    section.append(el('h3', title));
    section.append(visualSummary(data.summary));
    section.append(signalCards(data.summary.signals));
    section.append(el('p', metricsLine(data.summary) + extra, 'muted small'));
    return section;
  }

  function dynamicsSection(data) {
    const section = el('section', null, 'analytics-block');
    section.append(el('h3', 'Динамика по датам'));
    if (data.dynamics.length === 0) {
      section.append(el('p', 'Данных пока нет.', 'empty'));
      return section;
    }
    section.append(dynamicsChart(data.dynamics));
    const list = el('ul', null, 'analytics-list');
    for (const item of data.dynamics) {
      list.append(el('li', item.date + ' · ' + metricsLine(item)));
    }
    section.append(list);
    return section;
  }

  function subjectsSection(data) {
    const section = el('section', null, 'analytics-block');
    section.append(el('h3', 'Сравнение предметов'));
    if (data.subjects.length === 0) {
      section.append(el('p', 'Данных пока нет.', 'empty'));
      return section;
    }
    section.append(barRows(data.subjects.map(item => ({
      label: item.subject,
      value: item.totals.total_missed_hours,
      display: item.totals.total_missed_hours + ' ч · посещаемость ' + (item.attendance_rate ?? '—') + '%',
      tone: item.signals?.length ? 'danger' : 'brand',
    })), 'Пропущено часов по предметам'));
    section.append(barRows(data.subjects.map(item => ({
      label: item.subject,
      value: item.average ?? 0,
      max: 5,
      display: (item.average ?? '—') + ' / 5 · оценок: ' + item.grades_count,
      tone: item.average != null && item.average < 3 ? 'danger' : 'brand',
    })), 'Средний балл по предметам'));
    const list = el('ul', null, 'analytics-list');
    for (const item of data.subjects) {
      list.append(el('li', item.subject + ' · ' + metricsLine(item, 'средний балл по предмету')));
    }
    section.append(list);
    return section;
  }

  function studentsSection(data) {
    const section = el('section', null, 'analytics-block');
    section.append(el('h3', 'Студенты и сигналы'));
    if (data.students.length === 0) {
      section.append(el('p', 'В группе пока нет студентов.', 'empty'));
      return section;
    }
    for (const item of data.students) {
      const block = el('section', null, 'analytics-student');
      block.append(el('h3', item.student.full_name));
      block.append(visualSummary(item));
      block.append(signalCards(item.signals));
      block.append(el('p', metricsLine(item), 'muted small'));
      section.append(block);
    }
    return section;
  }

  function groupsSection(data) {
    const section = el('section', null, 'analytics-block');
    section.append(el('h3', 'Сравнение групп отделения'));
    if (data.groups.length === 0) {
      section.append(el('p', 'В отделении пока нет групп.', 'empty'));
      return section;
    }
    for (const item of data.groups) {
      const block = el('section', null, 'analytics-student');
      block.append(el('h3', item.group.name + ' · студентов: ' + item.student_count));
      block.append(visualSummary(item));
      block.append(signalCards(item.signals));
      block.append(el('p', metricsLine(item), 'muted small'));
      section.append(block);
    }
    return section;
  }

  function numberInput(key, min, max, step) {
    const input = document.createElement('input');
    input.type = 'number';
    input.min = min;
    if (max !== null) input.max = max;
    input.step = step;
    input.value = thresholds[key];
    input.addEventListener('input', () => { thresholds[key] = input.value; });
    return input;
  }

  function filtersForm() {
    const form = el('form', null, 'filters');
    const subjectSelect = document.createElement('select');
    const allSubjects = el('option', 'Все предметы из расписания');
    allSubjects.value = '';
    subjectSelect.append(allSubjects);
    for (const item of scheduleSubjects) {
      const option = el('option', item);
      option.value = item;
      subjectSelect.append(option);
    }
    subjectSelect.value = subject;
    subjectSelect.addEventListener('change', () => { subject = subjectSelect.value; });
    form.append(
      field('Предмет', subjectSelect),
      field('Порог неуважительных пропусков, ч',
        numberInput('unexcused_hours_threshold', '0', null, '1')),
      field('Порог всех пропусков, ч',
        numberInput('total_missed_hours_threshold', '0', null, '1')),
      field('Порог посещаемости, %',
        numberInput('attendance_rate_threshold', '0', '100', '1')),
      field('Порог среднего балла',
        numberInput('average_grade_threshold', '0', '5', '0.1')),
    );
    const submit = el('button', 'Показать аналитику', 'primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      applyFilters();
    });
    return form;
  }

  function selectorForm(label, items, selectedId, onChange, submitText) {
    const form = el('form', null, 'filters section');
    const select = document.createElement('select');
    for (const item of items) {
      const option = el('option', item.name);
      option.value = item.id;
      select.append(option);
    }
    select.value = selectedId;
    select.addEventListener('change', () => onChange(select.value));
    form.append(field(label, select));
    const submit = el('button', submitText, 'primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      onChange(select.value);
    });
    return form;
  }

  function render() {
    card.hidden = !isVisible();
    root.replaceChildren();
    if (card.hidden) return;
    root.append(el('h2', 'Аналитика и объяснимые сигналы'));
    if (status) {
      const statusNode = el('p', status, 'muted small section');
      statusNode.setAttribute('role', 'status');
      root.append(statusNode);
    }
    if (loading && !groupData && !deptData) {
      root.append(el('p', 'Загружаем аналитику…', 'muted section'));
      return;
    }
    if (loading) {
      const loadingNode = el('p', 'Загружаем аналитику…', 'muted small section');
      loadingNode.setAttribute('role', 'status');
      root.append(loadingNode);
    }
    root.append(filtersForm());
    if (isGroupView()) {
      root.append(selectorForm('Группа', groups, selectedGroupId, value => {
        selectedGroupId = value;
        loadGroup();
      }, 'Показать группу'));
      if (!groupData) {
        root.append(el('p', groups.length ? 'Выберите группу, чтобы увидеть аналитику.' : 'Групп в вашем доступе пока нет.', 'empty'));
      } else {
        root.append(summarySection(
          groupData.group.name + ' · студентов: ' + groupData.student_count,
          groupData,
          ' · студентов с сигналами: ' + groupData.students_with_signals,
        ));
        root.append(dynamicsSection(groupData));
        root.append(subjectsSection(groupData));
        root.append(studentsSection(groupData));
      }
    }
    if (isDeptView()) {
      root.append(selectorForm('Отделение', departments, selectedDepartmentId, value => {
        selectedDepartmentId = value;
        loadDept();
      }, 'Показать отделение'));
      if (!deptData) {
        root.append(el('p', departments.length ? 'Выберите отделение, чтобы сравнить группы.' : 'Отделений в вашем доступе пока нет.', 'empty'));
      } else {
        root.append(summarySection(
          deptData.department.name + ' · студентов: ' + deptData.student_count,
          deptData,
        ));
        root.append(dynamicsSection(deptData));
        root.append(subjectsSection(deptData));
        root.append(groupsSection(deptData));
      }
    }
  }

  window.addEventListener('classmonitor-auth', event => {
    user = event.detail;
    groups = [];
    departments = [];
    selectedGroupId = '';
    selectedDepartmentId = '';
    groupData = null;
    deptData = null;
    status = '';
    subject = '';
    scheduleSubjects = [];
    thresholds = {
      unexcused_hours_threshold: '8',
      total_missed_hours_threshold: '16',
      attendance_rate_threshold: '80',
      average_grade_threshold: '3',
    };
    loadLists();
  });
  render();
}