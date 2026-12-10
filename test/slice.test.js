import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { parseCsv } from '../src/csv.js';
import { getStudents, timeline } from '../src/risk.js';
import { reportRows } from '../src/export.js';
import { joinSchedule } from '../src/schedule-marks.js';
import { normalizeSchedule } from '../server/schedule.js';
import { formatScheduleMoment, moscowDateString, weekParityForDate } from '../src/date-utils.js';

const fixture = readFileSync(new URL('../fixtures/radar-hackathon.csv',import.meta.url),'utf8');
const snapshot = JSON.parse(readFileSync(new URL('../server/schedule-captured.json',import.meta.url),'utf8'));
const rules = {att:75,grade:3,debt:2,watch:8,urgent:16};

test('legacy CSV contributes to risk and export without creating schedule marks', () => {
  const legacy = fixture.trim().split('\n').filter(line=>!line.includes('excused')).map(line=>line.slice(0,line.lastIndexOf(','))).join('\n');
  const {rows,errors} = parseCsv(legacy);
  assert.deepEqual(errors,[]);
  const people = getStudents(rows,'2026-12-10',rules);
  const michael = people.find(person=>person.name==='Михаил Лапин');
  assert.equal(timeline(michael,rules).first.end,'2026-12-06');
  assert.deepEqual(michael.debts,['Прикладная математика']);
  assert.ok(reportRows({rows,people},{group:'Ф-202'}).some(row=>row.includes(michael.name)));
  const {lessons} = normalizeSchedule(snapshot.days[0].response);
  assert.ok(joinSchedule(lessons,rows,'Ф-202','2026-12-10').every(lesson=>lesson.marks.every(mark=>mark.row===null)));
});

test('CSV match uses group, full date and slot, while surfacing a subject mismatch', () => {
  const {rows,errors} = parseCsv(fixture);
  assert.deepEqual(errors,[]);
  const {lessons} = normalizeSchedule(snapshot.days[0].response);
  rows.push({...rows[3],id:'other-year',date:'2025-12-10'},{...rows[3],id:'other-group',group:'Ф-203'});
  const [first,replaced,missing] = joinSchedule(lessons,rows,'Ф-202','2026-12-10');
  assert.equal(first.marks.filter(mark=>mark.row).length,2);
  assert.deepEqual(replaced.differences,['Прикладная математика']);
  assert.equal(replaced.marks.find(mark=>mark.row?.id==='F1').row.debt,'open');
  assert.ok(missing.marks.every(mark=>mark.row===null));
});

test('week parity and schedule moment use Moscow time', () => {
  assert.equal(weekParityForDate('2026-12-10'), 'even');
  assert.equal(weekParityForDate('2026-12-17'), 'odd');
  assert.equal(moscowDateString(new Date('2026-12-10T21:30:00Z')), '2026-12-11');
  assert.equal(
    formatScheduleMoment('2026-12-10', '2026-12-10T17:17:00Z'),
    'четверг, 10 декабря 2026 г. · 20:17 МСК',
  );
});
