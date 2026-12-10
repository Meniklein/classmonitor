const dayMs = 86400000;
const date = value => new Date(value + 'T00:00:00Z');
const iso = value => new Date(value).toISOString().slice(0,10);
const shiftDate = (value,days) => iso(+date(value)+days*dayMs);
const byLesson = (a,b) => a.date.localeCompare(b.date) || (a.lesson ?? 0)-(b.lesson ?? 0);
const short = value => value.slice(8,10) + '.' + value.slice(5,7);
const numberFormat = new Intl.NumberFormat('ru', {maximumFractionDigits:1});
const fmt = value => value == null ? '—' : numberFormat.format(value);
const pct = value => value == null ? '—' : fmt(value) + '%';
const esc = value => String(value ?? '').replace(/[&<>"']/g,c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const uniq = list => [...new Set(list)].sort((a,b) => a.localeCompare(b,'ru'));
const groupBy = (list,key) => {
  const groups = new Map();
  for (const item of list) {
    const label = key(item);
    if (!groups.has(label)) groups.set(label,[]);
    groups.get(label).push(item);
  }
  return groups;
};
function week(value) {
  const d = date(value);
  return iso(+d - ((d.getUTCDay()+6)%7)*dayMs);
}
function htmlTable(labels,rows,empty='Нет записей в выбранном срезе.') {
  if(!rows.length) return `<p class="empty">${empty}</p>`;
  return `<table><thead><tr>${labels.map(item=>'<th scope="col">'+item+'</th>').join('')}</tr></thead><tbody>${rows.map(row=>'<tr>'+row.map(item=>'<td>'+item+'</td>').join('')+'</tr>').join('')}</tbody></table>`;
}

export { dayMs, date, iso, shiftDate, byLesson, short, fmt, pct, esc, uniq, groupBy, week, htmlTable };
