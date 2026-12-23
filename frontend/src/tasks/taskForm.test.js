import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createBody, deleteBlocked, formErrors, formOf, planDays, updateBody } from './taskForm.js';

const task = {
  id: 'a', name: 'טיח', zone: 'floor-1/zone-1', trade: 'finishing', status: 'planned', description: null,
  plannedStart: '2027-01-10', plannedEnd: '2027-01-12T00:00:00.000Z', assignee: { id: 'u1', fullName: 'אבי' },
};

test('a name, a zone and a trade are required; the end is not before the start', () => {
  assert.deepEqual(Object.keys(formErrors(formOf(null))), ['name', 'zone', 'trade']);
  assert.deepEqual(formErrors(formOf(task)), {});
  assert.deepEqual(Object.keys(formErrors({ ...formOf(task), name: ' א ' })), ['name']);
  assert.deepEqual(Object.keys(formErrors({ ...formOf(task), plannedEnd: '2027-01-09' })), ['plannedEnd']);
  assert.deepEqual(formErrors({ ...formOf(task), plannedEnd: '2027-01-10' }), {});   // one day
  assert.deepEqual(formErrors({ ...formOf(task), plannedStart: '' }), {});
});

test('the duration counts both ends, over a clock change too', () => {
  assert.equal(planDays('2027-01-10', '2027-01-10'), 1);
  assert.equal(planDays('2027-03-20', '2027-04-05'), 17);
  assert.equal(planDays('2027-01-10', ''), null);
});

test('create sends only what was filled in', () => {
  assert.deepEqual(createBody('p', { ...formOf(null), name: ' טיח ', zone: 'floor-1/zone-1', trade: 'other' }),
    { projectId: 'p', name: 'טיח', zone: 'floor-1/zone-1', trade: 'other' });
  assert.deepEqual(createBody('p', { ...formOf(task), description: ' שתי שכבות ' }), {
    projectId: 'p', name: 'טיח', zone: 'floor-1/zone-1', trade: 'finishing', plannedStart: '2027-01-10',
    plannedEnd: '2027-01-12', estimatedDurationDays: 3, assigneeId: 'u1', description: 'שתי שכבות',
  });
});

test('edit sends only what changed; clearing is explicit', () => {
  const f = formOf(task);
  assert.deepEqual(updateBody(task, f), {});
  assert.deepEqual(updateBody(task, { ...f, name: 'טיח פנים' }), { name: 'טיח פנים' });
  assert.deepEqual(updateBody(task, { ...f, plannedEnd: '2027-01-20' }), { plannedEnd: '2027-01-20', estimatedDurationDays: 11 });
  assert.deepEqual(updateBody(task, { ...f, plannedEnd: '', assigneeId: '' }), { plannedEnd: null, assigneeId: null, estimatedDurationDays: null });
  assert.deepEqual(updateBody({ ...task, description: 'x' }, { ...f, description: '' }), { description: '' });
});

test('delete is not offered once started, or while others wait for it', () => {
  assert.equal(deleteBlocked(task, []), null);
  assert.equal(deleteBlocked({ ...task, status: 'ready' }, []), null);
  assert.match(deleteBlocked({ ...task, status: 'in_progress' }, []), /התחיל/);
  assert.match(deleteBlocked({ ...task, status: 'completed' }, []), /התחיל/);
  assert.match(deleteBlocked(task, [{ id: 'b' }]), /ממתינות/);
});
