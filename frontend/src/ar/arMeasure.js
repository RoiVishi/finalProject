/**
 * Measuring mode for the headset (AR-0, NFR-AR-1, and FS-47).
 *
 * Open the site once with ?measure=1 at the end of the address and use it as
 * usual: after leaving AR, the screen shows the frame rate, the start time and
 * what the page sent during that session (arTraffic.js). Without it nothing is measured or shown, and nothing is
 * ever sent anywhere. Pure functions, tested without a headset.
 */

/** NFR-AR-1 and AR-0. */
export const FPS_TARGET = 30;
export const START_TARGET_S = 5;

/** Times are in milliseconds, all from the same clock (performance.now()). */
export function createMeter(pressedAt) {
  const at = { pressed: pressedAt, shown: null, surface: null, placed: null };
  let count = 0;    // frames drawn after the first one that follows the placing
  let first = null;
  let last = null;
  let longest = 0;
  let bucket = 0;   // frames in the current second
  let bucketStart = null;
  let worst = null; // fewest frames in one full second

  return {
    /** The first time each of 'shown' | 'surface' | 'placed' happens. */
    mark(what, now) { if (at[what] === null) at[what] = now; },
    /** One drawn frame. Counted only once the building is placed: that is the scene being measured. */
    frame(now) {
      if (at.placed === null) return;
      if (first === null) {
        first = now;
        last = now;
        bucketStart = now;
        return;
      }
      count += 1;
      longest = Math.max(longest, now - last);
      last = now;
      // A stall longer than a second leaves whole seconds with no frame in them.
      while (now - bucketStart >= 1000) {
        worst = worst === null ? bucket : Math.min(worst, bucket);
        bucket = 0;
        bucketStart += 1000;
      }
      bucket += 1;
    },
    result() {
      const seconds = first === null ? 0 : (last - first) / 1000;
      const since = (t) => (t === null ? null : (t - at.pressed) / 1000);
      return {
        seconds,
        average: seconds > 0 ? count / seconds : null,
        worst,
        longestMs: longest,
        shownS: since(at.shown),
        surfaceS: since(at.surface),
      };
    },
  };
}

const num = (x, digits = 0, unit = '') => (x === null ? 'לא נמדד' : `${x.toFixed(digits)}${unit}`);

/** The lines of the result card. `ok` is null when there is no target or no number. */
export function resultLines(r, spec) {
  const sent = r.traffic ?? null; // null: not measured
  return [
    { label: 'בניין', value: `${spec.floors} קומות`, ok: null },
    { label: 'משך המדידה', value: num(r.seconds, 0, ' שניות'), ok: null },
    { label: 'תמונות בשנייה, ממוצע', value: num(r.average, 1), ok: null },
    { label: `תמונות בשנייה, השנייה האיטית ביותר (יעד: ${FPS_TARGET})`, value: num(r.worst), ok: r.worst === null ? null : r.worst >= FPS_TARGET },
    { label: 'ההפסקה הארוכה ביותר בין תמונות', value: num(r.average === null ? null : r.longestMs, 0, ' אלפיות שנייה'), ok: null },
    { label: 'מהלחיצה עד שה-AR מוצג', value: num(r.shownS, 1, ' שניות'), ok: null },
    { label: `מהלחיצה עד שנמצא משטח (יעד: ${START_TARGET_S} שניות)`, value: num(r.surfaceS, 1, ' שניות'), ok: r.surfaceS === null ? null : r.surfaceS <= START_TARGET_S },
    { label: 'בקשות שהאתר שלח בזמן ה-AR', value: num(sent && sent.requests), ok: null },
    { label: 'מידע שהאתר שלח בזמן ה-AR', value: num(sent && sent.bytes, 0, ' בתים'), ok: null },
    { label: 'תמונות או קבצים שהאתר שלח (יעד: 0)', value: num(sent && sent.media), ok: sent && sent.media === 0 },
  ];
}
