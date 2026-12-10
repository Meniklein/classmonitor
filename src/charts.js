const fmt = v => v == null || Number.isNaN(Number(v)) ? '—' : new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 }).format(Number(v));
function el(tag, text, className) { const n = document.createElement(tag); if (text) n.textContent = text; if (className) n.className = className; return n; }
function svgEl(tag, attrs) { const n = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; }

export function attendanceDonut(totals = {}, rate = null) {
  const present = Number(totals.present_count || 0);
  const excused = Number(totals.excused_count ?? (totals.excused_hours || 0) / 2);
  const unexcused = Number(totals.unexcused_count ?? (totals.unexcused_hours || 0) / 2);
  const total = present + excused + unexcused;
  const shown = rate ?? (total ? Math.round(present / total * 100) : null);
  const wrap = el('div', null, 'donut-wrap');
  const svg = svgEl('svg', { viewBox: '0 0 100 100', class: 'donut', role: 'img', 'aria-label': 'Посещаемость ' + fmt(shown) + '%' });
  const C = 2 * Math.PI * 42; let offset = 0;
  svg.append(svgEl('circle', { cx: 50, cy: 50, r: 42, class: 'donut-track' }));
  for (const [value, cls] of [[present, 'donut-present'], [excused, 'donut-excused'], [unexcused, 'donut-unexcused']]) {
    if (!total || !value) continue;
    const len = value / total * C;
    svg.append(svgEl('circle', { cx: 50, cy: 50, r: 42, class: 'donut-seg ' + cls, 'stroke-dasharray': len + ' ' + (C - len), 'stroke-dashoffset': -offset, transform: 'rotate(-90 50 50)' }));
    offset += len;
  }
  const centre = svgEl('text', { x: 50, y: 48, class: 'donut-centre' }); centre.textContent = shown == null ? '—' : fmt(shown) + '%';
  const sub = svgEl('text', { x: 50, y: 61, class: 'donut-sub' }); sub.textContent = total ? present + ' из ' + total + ' пар' : 'нет отметок';
  svg.append(centre, sub); wrap.append(svg);
  const legend = el('ul', null, 'chart-legend');
  for (const [cls, label, value] of [['present', 'Присутствовал', present + ' пар'], ['excused', 'Уважительно', fmt(totals.excused_hours || 0) + ' ч'], ['unexcused', 'Без уважительной причины', fmt(totals.unexcused_hours || 0) + ' ч']]) {
    const item = el('li'); item.append(el('i', null, 'legend-dot legend-' + cls), el('span', label), el('strong', value)); legend.append(item);
  }
  wrap.append(legend); return wrap;
}

export function gradeMeter(average, count) {
  const wrap = el('div', null, 'grade-meter');
  const head = el('div', null, 'viz-head'); head.append(el('span', 'Общий средний балл'), el('strong', fmt(average) + ' / 5'));
  const track = el('div', null, 'meter-track');
  const fill = el('i', null, 'meter-fill'); fill.style.width = average == null ? '0%' : Math.min(100, Math.max(0, average / 5 * 100)) + '%';
  const threshold = el('i', null, 'meter-threshold'); threshold.title = 'Порог сигнала: 3'; threshold.style.left = '60%';
  track.append(fill, threshold);
  wrap.append(head, track, el('p', count == null ? 'Шкала 1–5, отметка — порог 3' : 'Оценок: ' + count + ' · отметка на шкале — порог 3', 'muted small'));
  return wrap;
}
export function barRows(items, title) {
  const wrap = el('div', null, 'bar-chart');
  if (title) wrap.append(el('h4', title));
  const max = Math.max(1, ...items.map(i => Number(i.value || 0)));
  for (const item of items) {
    const row = el('div', null, 'bar-row');
    const track = el('div', null, 'bar-track');
    const fill = el('i', null, 'bar-fill bar-' + (item.tone || 'brand'));
    fill.style.width = Math.min(100, Math.max(0, Math.round(Number(item.value || 0) / (item.max || max) * 100))) + '%';
    track.append(fill);
    row.append(el('span', item.label, 'bar-label'), track, el('strong', item.display ?? fmt(item.value)));
    wrap.append(row);
  }
  return wrap;
}

export function visualSummary(data) {
  const totals = data.totals || {};
  const grid = el('div', null, 'viz-grid');
  const att = el('div', null, 'viz-card');
  att.append(el('h4', 'Посещаемость'), attendanceDonut(totals, data.attendance_rate));
  const grade = el('div', null, 'viz-card');
  grade.append(gradeMeter(data.average, data.grades_count));
  const missed = el('div', null, 'viz-card');
  missed.append(barRows([
    { label: 'Уважительно', value: totals.excused_hours || 0, display: fmt(totals.excused_hours || 0) + ' ч', tone: 'gold' },
    { label: 'Без уважительной причины', value: totals.unexcused_hours || 0, display: fmt(totals.unexcused_hours || 0) + ' ч', tone: 'danger' },
    { label: 'Всего пропущено', value: totals.total_missed_hours || 0, display: fmt(totals.total_missed_hours || 0) + ' ч', tone: 'brand' }
  ], 'Пропуски, часы'));
  grid.append(att, grade, missed);
  return grid;
}

export function dynamicsChart(items) {
  const wrap = el('div', null, 'dyn-chart');
  for (const item of items) {
    const col = el('div', null, 'dyn-col');
    const bar = el('i', null, 'dyn-bar');
    bar.style.height = (item.attendance_rate == null ? 4 : Math.max(4, item.attendance_rate)) + '%';
    bar.title = item.date + ': посещаемость ' + fmt(item.attendance_rate) + '%, пропущено ' + fmt(item.totals?.total_missed_hours || 0) + ' ч';
    col.append(el('strong', item.attendance_rate == null ? '—' : fmt(item.attendance_rate) + '%'), bar, el('span', item.date.slice(8, 10) + '.' + item.date.slice(5, 7)));
    wrap.append(col);
  }
  return wrap;
}

export function signalCards(signals = []) {
  const level = signals.length === 0 ? 0 : signals.length === 1 ? 1 : 2;
  const card = el('div', null, 'risk-card');
  card.dataset.level = level;
  card.append(el('strong', ['В норме', 'На грани', 'Риск'][level] + (signals.length ? ' · сигналов: ' + signals.length : ' · сигналов нет')));
  if (signals.length) {
    const list = el('ul');
    for (const s of signals) list.append(el('li', s.reason));
    card.append(list);
  } else {
    card.append(el('p', 'Пороги посещаемости, пропусков и среднего балла не нарушены.', 'muted small'));
  }
  return card;
}

export function subjectAbsenceBars(absences = []) {
  const bySubject = new Map();
  for (const a of absences) bySubject.set(a.subject, (bySubject.get(a.subject) || 0) + Number(a.missed_hours || 0));
  return barRows([...bySubject].sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value, display: fmt(value) + ' ч', tone: 'danger' })), 'Пропуски по предметам');
}

export function gradeBars(grades = []) {
  return barRows([...grades].sort((a, b) => a.date.localeCompare(b.date)).map(g => ({ label: g.date.slice(8, 10) + '.' + g.date.slice(5, 7) + ' · ' + g.subject, value: g.value, max: 5, display: fmt(g.value), tone: g.value < 3 ? 'danger' : 'brand' })), 'Оценки по датам');
}

export function subjectGradeAverages(grades = []) {
  const bySubject = new Map();
  for (const grade of grades) {
    const entry = bySubject.get(grade.subject) || { total: 0, count: 0 };
    entry.total += Number(grade.value || 0);
    entry.count += 1;
    bySubject.set(grade.subject, entry);
  }
  const items = [...bySubject]
    .sort((a, b) => a[0].localeCompare(b[0], 'ru'))
    .map(([subject, entry]) => {
      const average = entry.count ? entry.total / entry.count : null;
      return {
        label: subject,
        value: average ?? 0,
        max: 5,
        display: fmt(average) + ' / 5 · оценок: ' + entry.count,
        tone: average != null && average < 3 ? 'danger' : 'brand',
      };
    });
  return barRows(items, 'Средний балл по предметам');
}
