import { groupBy } from './shared.js';

export function joinSchedule(lessons, rows, group, date) {
  const groupRows = rows.filter(row => row.group === group);
  const roster = new Map(groupRows.map(row => [row.id, row.name]));
  const slots = groupBy(groupRows.filter(row => row.date === date && row.lesson != null), row => row.lesson);
  return lessons.map(lesson => {
    const entries = slots.get(lesson.lessonNumber) ?? [];
    const marks = [...roster].map(([id,name]) => ({ name,row:entries.find(entry => entry.id === id) ?? null }));
    return {
      ...lesson,
      differences: [...new Set(entries.map(row => row.subject).filter(subject =>
        subject.trim().toLocaleLowerCase('ru') !== lesson.subject.trim().toLocaleLowerCase('ru')
      ))],
      marks
    };
  });
}
