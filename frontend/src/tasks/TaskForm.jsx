import React, { useState } from 'react';
import { he } from '../i18n/he.js';
import { Alert, Field } from '../pages/AuthLayout.jsx';
import { createBody, formErrors, formOf, updateBody } from './taskForm.js';
import { TRADE_LABELS_HE, assigneeOptions, zoneLabeler } from './taskView.js';

const t = he.tasks;

function Choice({ id, label, error, value, onChange, children }) {
  return (
    <div className="auth-field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={onChange} aria-invalid={Boolean(error)} aria-describedby={error ? `${id}-err` : undefined}>
        {children}
      </select>
      {error && <div id={`${id}-err`} className="auth-field-error">{error}</div>}
    </div>
  );
}

/**
 * TASK-2 (KAN-140): add an activity (`projectId`) or edit one (`task`). Stands in
 * the place of the detail panel. `onSaved(activity)` runs after the server accepted.
 */
export default function TaskForm({ task, projectId, zones, members, api, onSaved, onCancel }) {
  const [form, setForm] = useState(() => formOf(task));
  const [errors, setErrors] = useState({});
  const [refused, setRefused] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (key) => (ev) => setForm({ ...form, [key]: ev.target.value });

  const zoneName = zoneLabeler(zones);
  const people = assigneeOptions(members);
  // The current values stay in the lists even if the zone list failed to load or
  // the person left the project: opening the form must not change the activity.
  const zoneIds = (zones ?? []).map((z) => z.id);
  if (task?.zone && !zoneIds.includes(task.zone)) zoneIds.push(task.zone);
  if (task?.assignee && !people.some((p) => p.value === task.assignee.id)) {
    people.push({ value: task.assignee.id, label: task.assignee.fullName ?? task.assignee.id });
  }

  async function submit(ev) {
    ev.preventDefault();
    const found = formErrors(form);
    setErrors(found);
    setRefused(null);
    if (Object.keys(found).length > 0) return;
    const body = task ? updateBody(task, form) : createBody(projectId, form);
    if (Object.keys(body).length === 0) { onCancel(); return; }
    setBusy(true);
    try {
      onSaved(await (task ? api.update(task.id, body) : api.create(body)));
    } catch (e) {
      setRefused(e?.messages ?? [he.errors.generic]);
      setBusy(false);
    }
  }

  return (
    <aside className="card td" aria-labelledby="tf-title">
      <div className="td-head">
        <h2 id="tf-title" className="td-title">{task ? t.form.editTitle : t.form.addTitle}</h2>
        <button type="button" className="td-close" onClick={onCancel} aria-label={t.close}>✕</button>
      </div>
      <form className="tf" onSubmit={submit} noValidate>
        <Field id="tf-name" label={t.form.name} value={form.name} onChange={set('name')} maxLength={160} error={errors.name} autoFocus />
        <Choice id="tf-zone" label={t.zone} value={form.zone} onChange={set('zone')} error={errors.zone}>
          <option value="">{t.form.choose}</option>
          {zoneIds.map((z) => <option key={z} value={z}>{zoneName(z)}</option>)}
        </Choice>
        <Choice id="tf-trade" label={t.trade} value={form.trade} onChange={set('trade')} error={errors.trade}>
          <option value="">{t.form.choose}</option>
          {Object.entries(TRADE_LABELS_HE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Choice>
        <div className="tf-dates">
          <Field id="tf-start" type="date" label={t.form.start} value={form.plannedStart} onChange={set('plannedStart')} />
          <Field id="tf-end" type="date" label={t.form.end} value={form.plannedEnd} onChange={set('plannedEnd')} error={errors.plannedEnd} />
        </div>
        <Choice id="tf-assignee" label={t.assignee} value={form.assigneeId} onChange={set('assigneeId')}>
          <option value="">{t.noAssignee}</option>
          {people.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
        </Choice>
        <div className="auth-field">
          <label htmlFor="tf-desc">{t.form.description}</label>
          <textarea id="tf-desc" rows={3} maxLength={2000} value={form.description} onChange={set('description')} />
        </div>
        {!task && <p className="card-caption">{t.form.dependenciesLater}</p>}
        <Alert messages={refused} />
        <div className="td-actions">
          <button type="submit" className="cta" disabled={busy}>{busy ? t.saving : task ? t.form.save : t.form.create}</button>
          <button type="button" className="back-btn" onClick={onCancel} disabled={busy}>{t.form.cancel}</button>
        </div>
      </form>
    </aside>
  );
}
