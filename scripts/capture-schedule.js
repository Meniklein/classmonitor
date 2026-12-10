import { rename, writeFile } from 'node:fs/promises';
import { fetchUpstream, liveSnapshot, normalizeGroups, normalizeSchedule, scheduleQuery } from '../server/schedule.js';

const [group = 'Ф-202', replacementDate = '2026-12-10', regularDate = '2026-12-11', emptyDate = '2026-12-13', week = 'even'] = process.argv.slice(2);
const groups = await fetchUpstream('groups');
if (!normalizeGroups(groups).groups.includes(group)) throw new Error(`Группа ${group} отсутствует в API.`);
const days = [];
for (const date of [replacementDate,regularDate,emptyDate]) {
  const query = scheduleQuery(group,date,week);
  if (!query) throw new Error(`Неверные параметры для ${date}.`);
  days.push({ ...query, response:await fetchUpstream('day',query) });
}
const [replacement,regular,empty] = days.map(({response}) => normalizeSchedule(response));
if (replacement.type !== 'replacements' || !replacement.lessons.length ||
    regular.type === 'replacements' || !regular.lessons.length || empty.lessons.length) {
  throw new Error('Проверьте даты. Ожидаются день с заменами, обычный учебный день и день без занятий.');
}
const snapshot = { source:'snapshot', snapshotAt:new Date().toISOString(), groups, days };
const temp = new URL('./schedule-captured.tmp',liveSnapshot);
await writeFile(temp, JSON.stringify(snapshot,null,2) + '\n');
await rename(temp,liveSnapshot);
console.log('Сохранён server/schedule-captured.json. Перезапустите приложение.');
