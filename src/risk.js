import { byLesson, uniq, groupBy, week, shiftDate, pct, fmt } from './shared.js';

export const levels = ['Норма','Средний риск','Высокий риск'];

function summary(rows) {
  let grades=0,gradeCount=0,present=0,excused=0;
  for(const row of rows) {
    if(row.grade!=null) { grades+=row.grade; gradeCount++; }
    if(row.attendance==='present') present++;
    if(row.attendance==='excused') excused++;
  }
  const riskDenominator=rows.length-excused;
  return {
    grade:gradeCount ? grades/gradeCount : null,
    att:rows.length ? 100*present/rows.length : null,
    riskAtt:riskDenominator ? 100*present/riskDenominator : null,
    missedHours:2*(rows.length-present),
    excusedHours:2*excused,
    unexcusedHours:2*(rows.length-present-excused)
  };
}
function assess(rows,asOf,rules) {
  const totals=summary(rows);
  const recent=new Map();
  for(const row of rows) {
    const old=recent.get(row.subject);
    if(row.debt!=='none' && (!old || byLesson(row,old)>0)) recent.set(row.subject,row);
  }
  const debts=uniq([...recent.values()].filter(r=>r.debt==='open').map(r=>r.subject));
  const periodReasons=[];
  if(totals.riskAtt!=null && totals.riskAtt<rules.att) periodReasons.push(`Посещаемость без учёта уважительных пропусков ${pct(totals.riskAtt)} ниже порога ${rules.att}%`);
  if(totals.grade!=null && totals.grade<rules.grade) periodReasons.push(`Средний балл ${fmt(totals.grade)} ниже порога ${fmt(rules.grade)}`);
  if(debts.length>=rules.debt) periodReasons.push(`Задолженности (${debts.length}): ${debts.join(', ')}`);
  const from=asOf ? shiftDate(asOf,-29) : '';
  const windowRows=asOf ? rows.filter(r=>r.date>=from && r.date<=asOf) : [];
  const recentHours=summary(windowRows).unexcusedHours;
  const recentLevel=recentHours>=rules.urgent ? 2 : Number(recentHours>=rules.watch);
  const recentReason=recentLevel ? `За последние 30 дней пропущено без уважительной причины ${recentHours} ч · порог ${recentLevel===2 ? rules.urgent : rules.watch} ч` : '';
  const periodLevel=Math.min(2,periodReasons.length);
  return {...totals,debts,periodLevel,recentLevel,recentHours,recentReason,
    recentCount:windowRows.length,recentFrom:from,asOf,
    reasons:recentReason ? [...periodReasons,recentReason] : periodReasons,
    level:Math.max(periodLevel,recentLevel)};
}
function getStudents(rows,asOf,rules) {
  return [...groupBy(rows,r=>JSON.stringify([r.id,r.group])).entries()].map(([key,records]) => ({
    key,name:records[0].name,group:records[0].group,records,...assess(records,asOf,rules)
  })).sort((a,b)=>b.level-a.level || b.reasons.length-a.reasons.length || a.att-b.att || a.name.localeCompare(b.name,'ru'));
}

function timeline(person,rules) {
  const weeks=[...groupBy(person.records,r=>week(r.date)).entries()].sort(([a],[b])=>a.localeCompare(b));
  const past=[];
  let first=null,debtDate=null;
  for(const [day,records] of weeks) {
    past.push(...records);
    const sunday=shiftDate(day,6);
    const asOf=person.asOf && person.asOf<sunday ? person.asOf : sunday;
    const snapshot=assess(past,asOf,rules);
    if(!first && snapshot.level) first={day,end:asOf,reason:snapshot.reasons[0],hasBaseline:past.length>records.length};
    if(!debtDate && snapshot.debts.length) debtDate=day;
    if(first && debtDate) break;
  }
  return {first,debtDate};
}

export { summary, assess, getStudents, timeline };
