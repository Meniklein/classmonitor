import { date, iso } from './shared.js';

export const headers = ['student_id','name','group','subject','date','attendance','grade','debt'];
export const attendanceNames = {present:'Присутствовал',absent:'Пропуск',excused:'Уважительный пропуск'};

export function parseCsv(input) {
  const content = input.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
  const firstLine = content.split('\n',1)[0];
  const delimiter = firstLine.includes(';') ? ';' : ',';
  const lines = [];
  let row=[], part='', quoted=false, closed=false, line=1, start=1;
  for (let i=0;i<content.length;i++) {
    const ch = content[i];
    if (quoted) {
      if (ch === '"' && content[i+1] === '"') { part+='"'; i++; }
      else if (ch === '"') { quoted=false; closed=true; }
      else { part+=ch; if(ch==='\n') line++; }
    } else if (ch === delimiter || ch === '\n') {
      row.push(part.trim()); part=''; closed=false;
      if (ch === '\n') {
        if (row.some(Boolean)) lines.push({row,number:start});
        row=[]; start=++line;
      }
    } else if (ch === '"' && !part && !closed) {
      quoted=true;
    } else if (closed || ch === '"') {
      return {errors:[`Строка ${line}: неверный формат кавычек.`]};
    } else {
      part+=ch;
    }
  }
  if(quoted) return {errors:[`Строка ${start}: кавычка осталась незакрытой.`]};
  row.push(part.trim());
  if(row.some(Boolean)) lines.push({row,number:start});
  if(!lines.length) return {errors:['CSV пуст.']};
  const columns = lines.shift().row.map(x=>x.toLowerCase());
  const missing = headers.filter(key=>!columns.includes(key));
  if(missing.length) return {errors:['Отсутствуют столбцы: '+missing.join(', ')+'.']};
  if(new Set(columns).size !== columns.length) return {errors:['Повторяющиеся названия столбцов.']};
  if(!lines.length) return {errors:['После заголовка нет записей.']};
  const errors=[], rows=[], studentNames=new Map(), subjectDays=new Map(), slots=new Set();
  for(const entry of lines) {
    const get = key => entry.row[columns.indexOf(key)] ?? '';
    const [id,name,group,subject,day,attendance,rawGrade,debt] = headers.map(get);
    const rawLesson=get('lesson_number');
    const lesson=rawLesson ? Number(rawLesson) : null;
    const gradeText = rawGrade.replace(',','.');
    const grade = rawGrade ? Number(gradeText) : null;
    const issues = [];
    if(entry.row.length !== columns.length) issues.push('число полей отличается от заголовка');
    if(!id || !name || !group || !subject) issues.push('заполните student_id, name, group и subject');
    if(!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(+date(day)) || iso(date(day)) !== day) issues.push('ожидается календарная дата ГГГГ-ММ-ДД');
    if(!Object.hasOwn(attendanceNames,attendance)) issues.push('attendance: present, absent или excused');
    if(grade !== null && (!/^[1-5]$/.test(gradeText) || grade<1 || grade>5)) issues.push('grade: целое число от 1 до 5 или пусто');
    if(!['none','open','closed'].includes(debt)) issues.push('debt: none, open или closed');
    if(studentNames.has(id) && studentNames.get(id)!==name) issues.push('у student_id указаны разные имена');
    if(lesson!==null && (!/^\d+$/.test(rawLesson) || !Number.isSafeInteger(lesson) || lesson<1)) issues.push('lesson_number: целый положительный номер пары');
    const subjectDay=JSON.stringify([id,group,subject,day]);
    const slot=JSON.stringify([id,group,day,lesson]);
    if(subjectDays.has(subjectDay) && (subjectDays.get(subjectDay)===null || lesson===null)) {
      issues.push('у нескольких занятий по предмету за день заполните lesson_number в каждой строке');
    } else if(lesson!==null && slots.has(slot)) {
      issues.push('номер пары уже занят в этот день у студента в этой группе');
    }
    if(issues.length) { errors.push(`Строка ${entry.number}: ${issues.join('; ')}.`); continue; }
    studentNames.set(id,name); subjectDays.set(subjectDay,lesson);
    if(lesson!==null) slots.add(slot);
    rows.push({id,name,group,subject,date:day,lesson,attendance,grade,debt});
  }
  return {rows,errors};
}

export async function importCsv(file) {
  const bytes=await file.arrayBuffer();
  let source;
  try {
    source=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
  } catch {
    source=new TextDecoder('windows-1251').decode(bytes);
  }
  return parseCsv(source);
}
