/**
 * How a zone of the Twin is coloured and named, in each view:
 *
 *   'risk'    the model's bands (while the server ranks by the model)
 *   'rule'    PRED-23: the strongest mark among the zone's open activities
 *   'status'  done / active / not started / no activity
 *
 * One place for the 2D Twin and the AR view, so both always agree (AR-4).
 * Pure functions; the colours themselves live in ar/riskBands.js.
 */
import {
  LEGEND, RISK_COLORS, RISK_LABELS_HE, RISK_TITLE_HE, STATUS_COLORS, WORK_LABELS_HE, WORK_MARKS, WORK_STATE_COLORS, WORK_TITLE_HE,
  colorFor, hasBand,
} from '../ar/riskBands.js';
import { ZONE_STATUS_HE } from './liveZones.js';

const STATUS_KEY = Object.fromEntries(Object.entries(ZONE_STATUS_HE).map(([key, he]) => [he, key]));

const STATE_LABELS_HE = { done: RISK_LABELS_HE.done, empty: ZONE_STATUS_HE.empty, hidden: 'משימות של אחרים' };

/** Colour of a zone in a view. */
export function zoneColor(zone, view = 'risk') {
  if (view === 'status') return STATUS_COLORS[STATUS_KEY[zone.status]] ?? STATUS_COLORS.empty;
  if (view === 'rule') return WORK_STATE_COLORS[zone.risk] ?? colorFor(zone.risk);
  return colorFor(zone.risk);
}

/** What the hover label says after the zone's name; '' when there is nothing to add. */
export function zoneCaption(zone, view = 'risk') {
  if (view === 'status') return zone.status;
  if (view === 'rule') return WORK_MARKS.includes(zone.risk) ? `יש פעילות ${WORK_LABELS_HE[zone.risk]}` : '';
  return hasBand(zone.risk) ? `${RISK_TITLE_HE}: ${RISK_LABELS_HE[zone.risk]}` : '';
}

/**
 * The legend of a view: { title, rows: [{ key, label, color }] }. The main rows
 * are fixed (TWIN-1); a state such as "no activity" has a row only while some
 * zone is in it, so the legend explains every colour on screen and no other.
 */
export function legendFor(view, zones = []) {
  if (view === 'status') {
    const keys = ['done', 'active', 'notStarted'];
    if (zones.some((z) => z.status === ZONE_STATUS_HE.empty)) keys.push('empty');
    return { title: 'סטטוס', rows: keys.map((key) => ({ key, label: ZONE_STATUS_HE[key], color: STATUS_COLORS[key] })) };
  }
  if (view === 'rule') {
    const states = ['empty', 'hidden'].filter((s) => zones.some((z) => z.risk === s));
    return {
      title: WORK_TITLE_HE,
      rows: [...WORK_MARKS, 'unmarked', 'done', ...states].map((key) => ({
        key, label: WORK_LABELS_HE[key] ?? STATE_LABELS_HE[key], color: zoneColor({ risk: key }, 'rule'),
      })),
    };
  }
  return { title: RISK_TITLE_HE, rows: LEGEND.map((r) => ({ ...r, color: RISK_COLORS[r.key] })) };
}
