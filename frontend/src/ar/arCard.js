/**
 * What the zone card says inside AR (AR-5), as lines of text, so it can be
 * tested without a headset: ARPanel.jsx only draws what this module returns.
 *
 * A line is { text, style, color? }; styles are named in ARPanel.jsx.
 *
 *   'risk'             the model's band, with a bar (as before PRED-23)
 *   'rule' / 'status'  PRED-23: the mark and its reason, never a word of risk.
 *                      The card is the same in both: only the colours change.
 *
 * The demo zones carry a made-up risk and no ranking, so in the status view
 * their card has the status and the tasks only (PRED-23, decision 8).
 */
import { he } from '../i18n/he.js';
import {
  RISK_COLORS, RISK_LABELS_HE, RISK_TITLE_HE, WORK_COLORS, WORK_LABELS_HE, WORK_MARKS, hasBand, riskLabelFor,
} from './riskBands.js';

const rule = he.tasks.rule;

/** How many activities the card lists before "and N more". */
export const CARD_ACTIVITIES = 3;

/** The open activity that gives the zone its mark: the first of them by rank. */
export function markedActivity(zone) {
  if (!WORK_MARKS.includes(zone?.risk)) return null;
  return (zone.activities ?? [])
    .filter((a) => a.risk === zone.risk && a.workRank)
    .sort((a, b) => a.workRank.rank - b.workRank.rank)[0] ?? null;
}

const blockedLine = (a) => (a.blocked && a.status !== 'completed' && a.blockedBy?.length
  ? [{ text: `חסומה על ידי: ${a.blockedBy.join(', ')}`, style: 'blocked' }]
  : []);

function ruleLines(zone) {
  if (zone.risk === 'hidden') return [{ text: rule.hidden, style: 'muted' }];
  const why = markedActivity(zone);
  if (!why) return [];
  return [
    { text: WORK_LABELS_HE[zone.risk], style: 'mark', color: WORK_COLORS[zone.risk] },
    { text: why.name, style: 'strong' },
    { text: rule.count(why.workRank.successors), style: 'body' },
    ...(why.workRank.tieBrokenBy ? [{ text: rule.tie[why.workRank.tieBrokenBy], style: 'muted' }] : []),
    ...blockedLine(why),
  ];
}

function riskLines(zone) {
  if (!hasBand(zone.risk)) return [{ text: riskLabelFor(zone.risk) || RISK_LABELS_HE.unknown, style: 'muted' }];
  return [
    { text: RISK_TITLE_HE, style: 'muted' },
    // v6: a step per band, never a percentage (upper bands over-state the observed rate)
    { text: RISK_LABELS_HE[zone.risk], style: 'bar', color: RISK_COLORS[zone.risk], level: { low: 1, medium: 2, high: 3 }[zone.risk] },
  ];
}

/** Marked activities first, then the other open ones, completed last; otherwise the order given. */
const place = (a) => (a.status === 'completed' ? 3 : WORK_MARKS.includes(a.risk) ? WORK_MARKS.indexOf(a.risk) : 2);

function activityLines(zone) {
  if (!zone.activities) return (zone.tasks ?? []).slice(0, CARD_ACTIVITIES).map((x) => ({ text: `· ${x}`, style: 'item' }));
  // The activity that gave the mark already stands above, with its reason.
  const why = markedActivity(zone);
  const rows = zone.activities.filter((a) => a !== why).sort((a, b) => place(a) - place(b));
  const lines = rows.slice(0, CARD_ACTIVITIES).flatMap((a) => [
    { text: `· ${a.name}`, style: 'item' },
    ...blockedLine(a),
  ]);
  const more = rows.length - CARD_ACTIVITIES;
  if (more > 0) lines.push({ text: more === 1 ? 'ועוד פעילות אחת' : `ועוד ${more} פעילויות`, style: 'muted' });
  return lines;
}

export function zoneCard(zone, view = 'risk') {
  const activities = activityLines(zone);
  return [
    { text: zone.label, style: 'title' },
    { text: zone.status, style: 'muted' },
    ...(view === 'risk' ? riskLines(zone) : ruleLines(zone)),
    ...(activities.length ? [{ style: 'rule' }, ...activities] : []),
  ];
}

/**
 * Break a text into lines no wider than `width`; `measure(text)` gives a width.
 * At most `max` lines: what does not fit ends with an ellipsis.
 */
export function wrap(text, width, measure, max = 2) {
  const lines = [];
  let line = '';
  for (const word of text.split(' ')) {
    const next = line ? `${line} ${word}` : word;
    if (line && measure(next) > width) {
      lines.push(line);
      line = word;
    } else line = next;
  }
  lines.push(line);
  const cut = lines.length > max;
  return lines.slice(0, max).map((l, i) => {
    let s = l;
    if (!(cut && i === max - 1) && measure(s) <= width) return s;
    while (s && measure(`${s}…`) > width) s = s.slice(0, -1);
    return `${s.trimEnd()}…`;
  });
}

/** The two views the headset can switch between, and what the button says: where it leads. */
export const otherView = (view) => (view === 'status' ? 'rule' : 'status');
export const switchLabel = (view) => (view === 'status' ? 'מעבר לעבודה תלויה' : 'מעבר לסטטוס');
/** The button above the legend that ends the session. */
export const EXIT_LABEL = 'יציאה מ-AR';
export const switchedStatus = (view) => (view === 'status' ? 'הצבעים לפי סטטוס' : 'הצבעים לפי עבודה תלויה');

/** The sentence on the screen before the session about what the colours mean. */
export function introFor(view, canSwitch) {
  if (view === 'risk') return 'קומות שהושלמו יופיעו אטומות והקומות המתוכננות בשקיפות, צבועות לפי סיכון החריגה במשך.';
  const by = view === 'status' ? 'לפי סטטוס' : 'לפי כמות העבודה שתלויה בפעילויות';
  return `אזורים שהושלמו יופיעו אטומים והשאר בשקיפות, צבועים ${by}.${canSwitch ? ' הכפתור מתחת למקרא מחליף בין הצבעים.' : ''}`;
}
