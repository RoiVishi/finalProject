/**
 * Single source of truth for the risk bands and the colour scale.
 *
 * Requirement AR-4 (Requirements Document v1.3, section 4.10) states that the AR
 * view must be coloured by *the same* band configuration and the same scale as
 * TWIN-1, and that changing one boundary here must change both views
 * identically. PRED-11 states that the bands are configuration, never constants
 * scattered through application code. This module is where that promise lives:
 * both DigitalTwin.jsx and the AR renderer import from here, and nowhere else
 * defines a risk colour.
 *
 * Since registry v6 the bands ship WITH the served model (meta.json → risk_bands, chosen by a
 * documented protocol on train-side data; the AI service echoes them in /health). Until the
 * backend forwards them to the client, the values below are a synced copy: riskBands.test.js
 * fails the build whenever they differ from the newest registry's meta.json.
 *
 * What the probability means since v6: the risk that the activity takes LONGER THAN PLANNED
 * (duration overrun, target `grew`) — not a late finish date. The UI shows the band, never the
 * percentage: the bands are ordered correctly, but the upper ones over-state the observed rate.
 */

/** Lower bound of each band on the served probability, [0..1] — synced from registry v6 meta.json. */
export const RISK_BANDS = {
  medium: 0.29,   // risk_bands.t1 = decision threshold (F1-optimal on the calibration slice)
  high: 0.8558,   // risk_bands.t2 = top 10% of the calibration slice
};

/** What the risk is about (shown as the title wherever a band is shown). */
export const RISK_TITLE_HE = 'סיכון חריגה במשך';

/** The one colour scale used by the 2D Twin and by AR. */
export const RISK_COLORS = {
  low: '#4caf50',
  medium: '#ff9800',
  high: '#f44336',
  done: '#90a4ae',
  unknown: '#9e9e9e',
};

/** Hebrew labels, rendered through the same dictionary discipline as PRED-13. */
export const RISK_LABELS_HE = {
  low: 'נמוך',
  medium: 'בינוני',
  high: 'גבוה',
  done: 'הושלם',
  unknown: 'אין מספיק נתונים',
};

/**
 * Map a served probability (field `late_probability` / `lateProbability`; since v6 = duration overrun) to a band.
 * `null`/`undefined` means the service abstained (PRED-10) — never guess.
 */
export function bandFor(prob) {
  if (prob == null || Number.isNaN(prob)) return 'unknown';
  if (prob >= RISK_BANDS.high) return 'high';
  if (prob >= RISK_BANDS.medium) return 'medium';
  return 'low';
}

/** The three bands a prediction can fall in. */
export const BANDS = ['low', 'medium', 'high'];

/** True when a zone or activity carries a current band (not done, unknown, stale, ...). */
export const hasBand = (risk) => BANDS.includes(risk);

/**
 * TWIN-3: live zones can be in states the demo zones never were (no activity,
 * no prediction yet, a prediction being recalculated, hidden from this viewer).
 * They are drawn in the neutral colour and named here, next to the bands.
 */
export const RISK_STATE_LABELS_HE = {
  empty: 'אין משימות',
  none: 'אין עדיין חיזוי',
  stale: 'חיזוי לא עדכני',
  hidden: 'הסיכון גלוי רק לאחראי על המשימה',
};

/**
 * PRED-23: while no model passes the quality gate the server ranks by the number
 * of activities that directly depend on each one (backend work-ranking.ts), and
 * a row carries `rankingSource: 'rule'`. It is not a risk level, so it has its
 * own names and its own colours: blues and greys, never green / orange / red.
 */
export const WORK_TITLE_HE = 'פעילויות שהכי הרבה עבודה תלויה בהן';
export const WORK_COLORS = {
  top: '#174ea6',
  next: '#7baaf0',
  unmarked: '#dde3ea',   // lighter than `done`: "no mark" is not "completed"
};
export const WORK_LABELS_HE = {
  top: 'ב-10% הראשונות',
  next: 'ב-10% הבאות',
  unmarked: 'בלי סימון',
};
/** Zone states while the rule is shown: neither may look like "completed" or "no mark". */
export const WORK_STATE_COLORS = { empty: '#efe3cf', hidden: '#c9b48f' };
/**
 * Zones coloured by status (TWIN-1). "Completed" and "not started" keep the two
 * greys they have in the rule view; no green / orange / red here either.
 */
export const STATUS_COLORS = { done: RISK_COLORS.done, active: '#00897b', notStarted: WORK_COLORS.unmarked, empty: WORK_STATE_COLORS.empty };
/** The two marks the rule gives, strongest first. */
export const WORK_MARKS = ['top', 'next'];

/** Colour of any risk value or rule mark; everything else is neutral. */
export const colorFor = (risk) => RISK_COLORS[risk] ?? WORK_COLORS[risk] ?? RISK_COLORS.unknown;

/** Hebrew label of any risk value or rule mark. */
export const riskLabelFor = (risk) =>
  RISK_LABELS_HE[risk] ?? WORK_LABELS_HE[risk] ?? RISK_STATE_LABELS_HE[risk] ?? '';

/** Legend rows, in display order — shared by the 2D legend and the AR overlay. */
export const LEGEND = [
  { key: 'done', label: RISK_LABELS_HE.done },
  { key: 'low', label: RISK_LABELS_HE.low },
  { key: 'medium', label: RISK_LABELS_HE.medium },
  { key: 'high', label: RISK_LABELS_HE.high },
];
