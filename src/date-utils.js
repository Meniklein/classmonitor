export function moscowDateString(now = new Date()) {
  const parts = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Europe/Moscow', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(now);
  return parts.map(part => part.value).join('');
}

export function weekParityForDate(value) {
  const [year, month, day] = String(value).split('-').map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  const weekday = date.getUTCDay() || 7;
  date.setUTCDate(date.getUTCDate() + 4 - weekday);
  const yearStart = Date.UTC(date.getUTCFullYear(), 0, 1);
  const week = Math.ceil((((date - yearStart) / 86400000) + 1) / 7);
  return week % 2 === 0 ? 'even' : 'odd';
}

export function parityLabel(value, dateValue) {
  const label = value === 'even' ? 'чётная неделя' : 'нечётная неделя';
  const isToday = dateValue === moscowDateString() && value === weekParityForDate(dateValue);
  return label + (isToday ? ' · сегодня' : '');
}

export function formatScheduleMoment(dateValue, syncedAt) {
  const parsed = new Date(dateValue + 'T12:00:00');
  const datePart = Number.isNaN(parsed.getTime())
    ? dateValue
    : new Intl.DateTimeFormat('ru-RU', {
      weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
    }).format(parsed);
  const synced = typeof syncedAt === 'string' && syncedAt.includes('T')
    ? new Date(syncedAt)
    : null;
  const moment = synced && !Number.isNaN(synced.getTime()) ? synced : new Date();
  const timePart = new Intl.DateTimeFormat('ru-RU', {
    timeZone: 'Europe/Moscow', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).format(moment);
  return datePart + ' · ' + timePart + ' МСК';
}
