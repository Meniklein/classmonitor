const cache = new Map();

export function fetchScheduleSubjects(scheduleName) {
  const name = String(scheduleName || '').trim();
  if (!name) return Promise.resolve([]);
  if (!cache.has(name)) {
    const request = fetch('/api/schedule/subjects?group=' + encodeURIComponent(name), {
      credentials: 'same-origin',
    }).then(async response => {
      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(result.error?.message || 'Не удалось загрузить предметы из расписания.');
      }
      return Array.isArray(result.subjects)
        ? result.subjects.filter(subject => typeof subject === 'string' && subject.trim())
        : [];
    });
    cache.set(name, request.catch(error => {
      cache.delete(name);
      throw error;
    }));
  }
  return cache.get(name);
}
