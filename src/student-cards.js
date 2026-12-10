import { visualSummary, subjectAbsenceBars, gradeBars, subjectGradeAverages } from './charts.js';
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

export function setupStudentCards() {
  const card = document.getElementById('student-cards-card');
  const root = document.getElementById('student-cards-root');
  if (!card || !root) return;

  let user = null;
  let groups = [];
  let departments = [];
  let selectedGroupId = '';
  let selectedDepartmentId = '';
  let groupData = null;
  let cardData = null;
  let deptData = null;
  let myData = null;
  let loading = false;
  let status = '';
  let subject = '';
  let scheduleSubjects = [];
  let searchQuery = '';
  let restoreScrollY = null;

  const isStudent = () => user?.role === 'student';
  const isCuratorView = () => Boolean(user) && (user.role === 'owner' || user.role === 'curator');
  const isHeadView = () => user?.role === 'department_head';
  const canSeeDept = () => Boolean(user) && (user.role === 'owner' || user.role === 'department_head');

  function query() {
    const params = new URLSearchParams();
    if (subject) params.set('subject', subject);
    const text = params.toString();
    return text ? '?' + text : '';
  }

  async function refreshSubjects() {
    const scheduleName = isStudent()
      ? user?.primary_schedule_name || user?.primary_group_name || ''
      : groups.find(group => group.id === selectedGroupId)?.schedule_name
        || groupData?.group?.schedule_name
        || '';
    if (!scheduleName) {
      scheduleSubjects = [];
      subject = '';
      return;
    }
    try {
      scheduleSubjects = await fetchScheduleSubjects(scheduleName);
      if (subject && !scheduleSubjects.includes(subject)) subject = '';
    } catch {
      scheduleSubjects = [];
      subject = '';
    }
  }

  async function loadMy() {
    const hadData = Boolean(myData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      await refreshSubjects();
      myData = await api('/api/cards/me' + query());
      status = '';
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function loadGroup() {
    if (!selectedGroupId) {
      groupData = null;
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
      await refreshSubjects();
      groupData = await api('/api/cards/groups/' + selectedGroupId + query());
      cardData = null;
      status = '';
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function loadCard(profileId) {
    restoreScrollY = window.scrollY;
    loading = true;
    render();
    try {
      cardData = await api('/api/cards/students/' + profileId + query());
      status = '';
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
      const opened = document.getElementById('opened-student-card');
      if (opened) opened.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  async function loadDept() {
    if (!selectedDepartmentId) {
      deptData = null;
      loading = false;
      render();
      return;
    }
    const hadData = Boolean(deptData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      deptData = await api('/api/cards/departments/' + selectedDepartmentId + query());
      status = '';
    } catch (error) {
      status = error.message;
    } finally {
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  async function loadLists() {
    if (!user) {
      render();
      return;
    }
    if (isStudent()) {
      await loadMy();
      return;
    }
    const hadData = Boolean(groupData || myData || deptData);
    if (hadData) restoreScrollY = window.scrollY;
    loading = !hadData;
    render();
    if (hadData) window.scrollTo(0, restoreScrollY);
    try {
      if (isCuratorView()) {
        groups = await api('/api/groups');
        if (!groups.some(group => group.id === selectedGroupId)) {
          selectedGroupId = groups[0]?.id || '';
        }
        await loadGroup();
      }
      if (canSeeDept()) {
        departments = await api('/api/departments');
        if (!departments.some(dept => dept.id === selectedDepartmentId)) {
          selectedDepartmentId = departments[0]?.id || '';
        }
        if (isHeadView()) {
          await loadDept();
        } else {
          loading = false;
          render();
          if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
        }
      }
    } catch (error) {
      status = error.message;
      loading = false;
      render();
      if (restoreScrollY != null) window.scrollTo(0, restoreScrollY);
    }
  }

  function totalsLine(totals) {
    return 'Пропущено: ' + totals.total_missed_hours + ' ч (уважительно ' + totals.excused_hours + ' ч, неуважительно ' + totals.unexcused_hours + ' ч) · присутствовал: ' + totals.present_count;
  }

  function cardSection(data, title) {
    const section = el('section', null, 'student-card');
    section.append(el('h3', title));
    const marked = (data.totals.present_count || 0) + data.absences.length;
    section.append(visualSummary({ ...data, attendance_rate: marked ? Math.round((data.totals.present_count || 0) / marked * 100) : null }));
    if (data.absences.length) section.append(subjectAbsenceBars(data.absences));
    if (data.grades.length) section.append(subjectGradeAverages(data.grades));
    if (data.grades.length) section.append(gradeBars(data.grades));
    section.append(el('p', totalsLine(data.totals) + ' · общий средний балл: ' + (data.average ?? '—') + ' · оценок: ' + data.grades_count, 'muted small'));
    if (data.absences.length === 0) {
      section.append(el('p', 'Пропусков нет.', 'empty'));
    } else {
      const list = el('ul', null, 'student-card-list');
      for (const item of data.absences) {
        list.append(el('li', item.date + ' · пара ' + item.lesson_number + ' · ' + item.subject + ' · ' + (item.status === 'excused' ? 'Уважительная причина' : 'Неуважительная причина') + ' · ' + item.missed_hours + ' ч' + (item.comment ? ' · ' + item.comment : '')));
      }
      section.append(list);
    }
    if (data.grades.length) {
      section.append(el('h3', 'Оценки'));
      const list = el('ul', null, 'student-card-list');
      for (const grade of data.grades) {
        list.append(el('li', grade.date + ' · ' + grade.subject + ' · ' + grade.value + (grade.comment ? ' · ' + grade.comment : '')));
      }
      section.append(list);
    }
    return section;
  }

  function filtersForm(onApply) {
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
    form.append(field('Предмет', subjectSelect));
    const submit = el('button', 'Показать', 'primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      onApply();
    });
    return form;
  }

  function render() {
    card.hidden = !user;
    root.replaceChildren();
    if (card.hidden) return;
    root.append(el('h2', 'Личные кабинеты и карточки студентов'));
    if (status) {
      const statusNode = el('p', status, 'muted small section');
      statusNode.setAttribute('role', 'status');
      root.append(statusNode);
    }
    if (loading && !groupData && !cardData && !myData && !deptData) {
      root.append(el('p', 'Загружаем…', 'muted section'));
      return;
    }
    if (loading) {
      const loadingNode = el('p', 'Загружаем…', 'muted small section');
      loadingNode.setAttribute('role', 'status');
      root.append(loadingNode);
    }
    if (isStudent()) {
      root.append(filtersForm(loadMy));
      if (!myData) {
        root.append(el('p', 'Войдите, чтобы увидеть свой кабинет.', 'empty'));
        return;
      }
      root.append(cardSection(myData, myData.student?.full_name || 'Мой кабинет'));
      return;
    }
    if (isCuratorView()) {
      root.append(filtersForm(loadGroup));
      if (groups.length) {
        const groupForm = el('form', null, 'filters section');
        const groupSelect = document.createElement('select');
        for (const group of groups) {
          const option = el('option', group.name);
          option.value = group.id;
          groupSelect.append(option);
        }
        groupSelect.value = selectedGroupId;
        groupSelect.addEventListener('change', () => {
          selectedGroupId = groupSelect.value;
          loadGroup();
        });
        groupForm.append(field('Группа', groupSelect));
        groupForm.addEventListener('submit', event => event.preventDefault());
        root.append(groupForm);
        const searchWrap = el('div', null, 'filters section');
        const searchInput = document.createElement('input');
        searchInput.type = 'search';
        searchInput.placeholder = 'Найти студента…';
        searchInput.setAttribute('aria-label', 'Найти студента');
        searchInput.value = searchQuery;
        searchInput.addEventListener('input', () => {
          searchQuery = searchInput.value;
          const needle = searchQuery.trim().toLowerCase();
          let visible = 0;
          for (const section of root.querySelectorAll('section.student-card[data-student-name]')) {
            const match = !needle || section.dataset.studentName.toLowerCase().includes(needle);
            section.hidden = !match;
            if (match) visible += 1;
          }
          const empty = root.querySelector('[data-search-empty]');
          if (empty) empty.hidden = visible !== 0;
        });
        searchWrap.append(field('Найти студента', searchInput));
        root.append(searchWrap);
      }
      if (!groupData) {
        root.append(el('p', groups.length ? 'Выберите группу, чтобы увидеть карточки.' : 'Групп в вашем доступе пока нет.', 'empty'));
      } else {
        root.append(el('p', groupData.group.name + ' · студентов: ' + groupData.students.length, 'muted small section'));
        for (const item of groupData.students) {
          const section = el('section', null, 'student-card');
          section.dataset.studentName = item.student.full_name;
          section.append(el('h3', item.student.full_name));
          section.append(el('p', totalsLine(item.totals) + ' · общий средний балл: ' + (item.average ?? '—'), 'muted small'));
          const button = el('button', 'Открыть карточку');
          button.type = 'button';
          button.setAttribute('aria-label', 'Открыть карточку: ' + item.student.full_name);
          button.addEventListener('click', () => loadCard(item.student.id));
          section.append(button);
          root.append(section);
        }
        const searchEmpty = el('p', 'По запросу ничего не найдено.', 'empty');
        searchEmpty.dataset.searchEmpty = '';
        searchEmpty.hidden = true;
        root.append(searchEmpty);
        if (searchQuery.trim()) {
          const needle = searchQuery.trim().toLowerCase();
          let visible = 0;
          for (const section of root.querySelectorAll('section.student-card[data-student-name]')) {
            const match = section.dataset.studentName.toLowerCase().includes(needle);
            section.hidden = !match;
            if (match) visible += 1;
          }
          searchEmpty.hidden = visible !== 0;
        }
        if (cardData) {
          const openedSection = cardSection(cardData, cardData.student.full_name);
          openedSection.id = 'opened-student-card';
          root.append(openedSection);
        }
      }
    }
    if (canSeeDept()) {
      const deptForm = el('form', null, 'filters section');
      const select = document.createElement('select');
      for (const dept of departments) {
        const option = el('option', dept.name);
        option.value = dept.id;
        select.append(option);
      }
      select.value = selectedDepartmentId;
      select.addEventListener('change', () => {
        selectedDepartmentId = select.value;
        loadDept();
      });
      deptForm.append(field('Отделение', select));
      const submit = el('button', 'Показать сводку', 'primary');
      submit.type = 'submit';
      deptForm.append(submit);
      deptForm.addEventListener('submit', event => {
        event.preventDefault();
        loadDept();
      });
      root.append(deptForm);
      if (deptData) {
        root.append(el('p', deptData.department.name + ' · студентов: ' + deptData.student_count + ' · пропущено: ' + deptData.totals.total_missed_hours + ' ч (уважительно ' + deptData.totals.excused_hours + ' ч, неуважительно ' + deptData.totals.unexcused_hours + ' ч) · общий средний балл: ' + (deptData.average ?? '—'), 'muted small section'));
        for (const group of deptData.groups) {
          root.append(el('p', group.group.name + ' · студентов: ' + group.student_count + ' · пропущено: ' + group.totals.total_missed_hours + ' ч · общий средний балл: ' + (group.average ?? '—'), 'muted small'));
        }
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
    cardData = null;
    deptData = null;
    myData = null;
    status = '';
    subject = '';
    scheduleSubjects = [];
    loadLists();
  });
  render();
}