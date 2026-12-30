/**
 * What the page sends out while AR is running (Qase FS-47: no camera image
 * leaves the headset). Used only in measuring mode (?measure=1).
 *
 * It wraps the four calls through which the page sends data — fetch,
 * XMLHttpRequest, sendBeacon and WebSocket — from the press to the end of the
 * session, and puts the originals back afterwards. It keeps sizes and kinds
 * only, never the content, and sends nothing itself.
 *
 * It sees this page only, not what the headset's own system sends. That the
 * page never asks for the camera is checked in arTraffic.test.js.
 */
const encoder = new TextEncoder();
const textSize = (s) => encoder.encode(s).length;
const isA = (win, name, x) => typeof win[name] === 'function' && x instanceof win[name];

/** @returns {{bytes: number, media: boolean}} media: a file, raw bytes, an image as text, or a body that cannot be read here. */
export function bodyOf(body, win = globalThis) {
  if (body === undefined || body === null) return { bytes: 0, media: false };
  if (typeof body === 'string') return { bytes: textSize(body), media: /data:(image|video)\//i.test(body) };
  if (isA(win, 'URLSearchParams', body)) return bodyOf(String(body), win);
  if (isA(win, 'Blob', body)) return { bytes: body.size, media: true };
  if (typeof body.byteLength === 'number') return { bytes: body.byteLength, media: true };
  if (isA(win, 'FormData', body)) {
    const parts = [...body.values()].map((v) => bodyOf(v, win));
    return { bytes: parts.reduce((n, p) => n + p.bytes, 0), media: parts.some((p) => p.media) };
  }
  // A stream or something new: the size is unknown, so it must not pass as "no image".
  return { bytes: 0, media: true };
}

/** Starts watching. `stop()` puts everything back and returns the totals. */
export function watchTraffic(win = window) {
  const total = { requests: 0, bytes: 0, media: 0 };
  const note = (body) => {
    const b = bodyOf(body, win);
    total.requests += 1;
    total.bytes += b.bytes;
    if (b.media) total.media += 1;
  };

  const wrapped = [];
  const wrap = (owner, name, read) => {
    const original = owner?.[name];
    if (typeof original !== 'function') return;
    const own = Object.prototype.hasOwnProperty.call(owner, name);
    const replacement = function (...args) {
      note(read(args));
      return original.apply(this, args);
    };
    owner[name] = replacement;
    wrapped.push({ owner, name, original, own, replacement });
  };

  wrap(win, 'fetch', ([input, init]) => init?.body ?? (typeof input === 'object' ? input?.body : undefined));
  wrap(win.XMLHttpRequest?.prototype, 'send', ([body]) => body);
  wrap(win.navigator, 'sendBeacon', ([, body]) => body);
  wrap(win.WebSocket?.prototype, 'send', ([body]) => body);

  let result = null;
  return {
    /** null when the watching was broken on the way: "not measured", never a false zero. */
    stop() {
      if (result) return result.value;
      const intact = wrapped.some((w) => w.name === 'fetch')
        && wrapped.every((w) => w.owner[w.name] === w.replacement);
      for (const w of wrapped) {
        if (w.owner[w.name] !== w.replacement) continue;
        if (w.own) w.owner[w.name] = w.original;
        else delete w.owner[w.name];
      }
      result = { value: intact ? { ...total } : null };
      return result.value;
    },
  };
}
