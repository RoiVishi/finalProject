import React from 'react';
import { he } from '../i18n/he.js';
import { riskOf } from './taskView.js';

const r = he.tasks.rule;

/**
 * PRED-23 — the "why" of the rule: how many activities wait directly for this
 * one, and whether the tie-break decided its mark. No SHAP and no request: the
 * row already carries the ranking (`workRank`, backend work-ranking.ts).
 */
export default function RulePanel({ task, viewer }) {
  const risk = riskOf(task, viewer);
  if (risk === 'done') return null;
  const w = task.workRank;
  return (
    <section className="td-section why" aria-labelledby="why-title">
      <div id="why-title" className="eyebrow">{r.whyTitle}</div>
      {risk === 'hidden' && <p className="card-caption">{r.hidden}</p>}
      {risk !== 'hidden' && w && (
        <>
          <div className="rule-count">{r.count(w.successors)}</div>
          {w.tieBrokenBy && <p className="why-note">{r.tie[w.tieBrokenBy]}</p>}
          <p className="card-caption">{r.notice} {r.float}</p>
        </>
      )}
    </section>
  );
}
