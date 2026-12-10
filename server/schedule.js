import { date, iso } from '../src/shared.js';

export const API_BASE = 'https://rasp.br.ru.net/api/v1';
const days = ['Воскресенье','Понедельник','Вторник','Среда','Четверг','Пятница','Суббота'];
export const liveSnapshot = new URL('./schedule-captured.json', import.meta.url);

export function scheduleQuery(group, day, week) {
  if (!group || group.length > 80 || !['even','odd'].includes(week)) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day ?? '') || !Number.isFinite(+date(day)) || iso(date(day)) !== day) return null;
  return { group, date: day, week, day: days[date(day).getUTCDay()] };
}

export function normalizeGroups(body) {
  if (!Array.isArray(body?.groups) || !body.groups.every(group => typeof group === 'string' && group.trim())) {
    throw new Error('В ответе API отсутствует список названий групп.');
  }
  return { groups: [...new Set(body.groups.map(group => group.trim()))] };
}

export function normalizeSchedule(body) {
  if (!Array.isArray(body?.lessons)) throw new Error('В ответе API отсутствует массив lessons.');
  return {
    type: typeof body.type === 'string' ? body.type : 'schedule',
    lessons: body.lessons.map(lesson => {
      const rawNumber = lesson?.display_number;
      const number = /^\d+$/.test(String(rawNumber)) ? Number(rawNumber) : null;
      if (!lesson || typeof lesson.subject !== 'string' || !lesson.subject.trim()) {
        throw new Error('В ответе API есть пара без названия предмета.');
      }
      return {
        lessonNumber: Number.isSafeInteger(number) && number > 0 ? number : null,
        displayNumber: String(rawNumber ?? ''),
        subject: lesson.subject,
        time: String(lesson.time ?? ''),
        teacher: String(lesson.teacher ?? ''),
        room: String(lesson.room ?? '')
      };
    })
  };
}

export async function fetchUpstream(path, query, fetcher = fetch) {
  const url = new URL(API_BASE + (path === 'groups' ? '/get_groups' : '/get_schedule'));
  if (query) {
    const { group, week, day, date } = query;
    url.search = new URLSearchParams({ group, week, day, date: date.slice(8) + '.' + date.slice(5,7) });
  }
  const response = await fetcher(url, { signal: AbortSignal.timeout(3500) });
  if (!response.ok) throw new Error(`API расписания вернул HTTP ${response.status}.`);
  return response.json();
}
