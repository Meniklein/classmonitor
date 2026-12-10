import { headers } from './csv.js';
import { fmt, groupBy } from './shared.js';
import { levels, summary } from './risk.js';

export function download(name,rows,delimiter=';') {
  const csv=rows.map(row=>row.map(cell=>{
    let value=String(cell ?? '');
    if(typeof cell==='string' && /^[\s]*[=+\-@]/.test(value)) value="'"+value;
    return '"'+value.replaceAll('"','""')+'"';
  }).join(delimiter)).join('\r\n');
  const url=URL.createObjectURL(new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'}));
  const link=document.createElement('a');
  link.href=url;
  link.download=name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}

export function demoCsv(rows) {
  return [[...headers,'lesson_number'],...rows.map(r=>[r.id,r.name,r.group,r.subject,r.date,r.attendance,r.grade,r.debt,r.lesson])];
}

export function reportRows({rows,people},{from,to,group,subject}) {
  const grade=value=>value==null ? '' : fmt(value);
  const totals=summary(rows);
  const range=[from,to];
  const attendanceFields=s=>[grade(s.riskAtt),s.missedHours,s.excusedHours,s.unexcusedHours];
  const report=[['Раздел','С даты','По дату','Группа','Предмет','Студент','Средний балл','Посещаемость, %','Студентов с долгами','Студентов с сигналом','Статус','Задолженности','Причины','Посещаемость для риска, %','Всего часов пропущено','Часов по уважительной причине','Часов без уважительной причины','Риск за выбранный период','Риск за 30 дней','Часов без уважительной причины за 30 дней'],
    ['Сводка',...range,group || 'Все доступные',subject || 'Все', '',grade(totals.grade),grade(totals.att),people.filter(p=>p.debts.length).length,people.filter(p=>p.level).length,'','','',...attendanceFields(totals),'','','']];
  for(const [group,records] of groupBy(rows,r=>r.group)) {
    const ps=people.filter(p=>p.group===group),s=summary(records);
    report.push(['Группа',...range,group,subject,'',grade(s.grade),grade(s.att),ps.filter(p=>p.debts.length).length,ps.filter(p=>p.level).length,'','','',...attendanceFields(s),'','','']);
  }
  for(const [subjectName,records] of groupBy(rows,r=>r.subject)) {
    const s=summary(records);
    report.push(['Предмет',...range,group,subjectName,'',grade(s.grade),grade(s.att),'','','','','',...attendanceFields(s),'','','']);
  }
  for(const p of people.filter(person=>person.level)) {
    report.push(['Студент',...range,p.group,subject,p.name,grade(p.grade),grade(p.att),'','',levels[p.level],p.debts.join(', '),p.reasons.join(' · '),...attendanceFields(p),levels[p.periodLevel],p.recentCount ? levels[p.recentLevel] : '',p.recentCount ? p.recentHours : '']);
  }
  return report;
}
