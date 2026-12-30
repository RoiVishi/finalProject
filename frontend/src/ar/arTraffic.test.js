import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { requestArSession } from './arSupport.js';
import { bodyOf, watchTraffic } from './arTraffic.js';

function fakeWindow() {
  const calls = [];
  class XMLHttpRequest { send(b) { calls.push(['xhr', b]); } }
  class WebSocket { send(b) { calls.push(['ws', b]); } }
  class Navigator { sendBeacon(u, b) { calls.push(['beacon', b]); return true; } }
  return {
    calls, XMLHttpRequest, WebSocket, Blob, FormData, URLSearchParams,
    navigator: new Navigator(),
    fetch: async (...a) => { calls.push(['fetch', ...a]); return 'answer'; },
  };
}

test('counts reads and text, and lets every call through unchanged', async () => {
  const win = fakeWindow();
  const w = watchTraffic(win);
  assert.equal(await win.fetch('/api/x', { method: 'GET' }), 'answer');
  await win.fetch('/api/x', { method: 'PATCH', body: '{"a":"שלום"}' });
  assert.deepEqual(w.stop(), { requests: 2, bytes: 16, media: 0 });
  assert.equal(win.calls.length, 2);
  assert.equal(win.calls[1][2].body, '{"a":"שלום"}');
});

test('an image is caught on each of the four ways out', () => {
  const image = new Blob([new Uint8Array(500)], { type: 'image/jpeg' });
  const ways = {
    fetch: (win) => win.fetch('/u', { method: 'POST', body: image }),
    xhr: (win) => new win.XMLHttpRequest().send(image),
    beacon: (win) => win.navigator.sendBeacon('/u', image),
    socket: (win) => new win.WebSocket().send(image),
  };
  for (const [name, send] of Object.entries(ways)) {
    const win = fakeWindow();
    const w = watchTraffic(win);
    send(win);
    assert.deepEqual(w.stop(), { requests: 1, bytes: 500, media: 1 }, name);
    assert.equal(win.calls.length, 1, name);
  }
});

test('an image is caught in every form a page can send it', () => {
  const form = new FormData();
  form.append('note', 'abc');
  form.append('photo', new Blob([new Uint8Array(10)]));
  assert.deepEqual(bodyOf(form), { bytes: 13, media: true });
  assert.equal(bodyOf(new Uint8Array(4)).media, true);
  assert.equal(bodyOf(JSON.stringify({ p: 'data:image/png;base64,AAAA' })).media, true);
  assert.equal(bodyOf(new ReadableStream()).media, true, 'unknown is never "no image"');
  assert.equal(bodyOf(new URLSearchParams({ a: '1' })).media, false);
});

test('afterwards the originals are back, and a second stop changes nothing', () => {
  const win = fakeWindow();
  const { fetch } = win;
  const send = win.XMLHttpRequest.prototype.send;
  const w = watchTraffic(win);
  assert.notEqual(win.fetch, fetch);
  const first = w.stop();
  assert.equal(win.fetch, fetch);
  assert.equal(win.XMLHttpRequest.prototype.send, send);
  assert.ok(!Object.hasOwn(win.navigator, 'sendBeacon'));
  win.fetch('/later');
  assert.deepEqual(w.stop(), first);
});

test('if something replaced the watcher, the answer is "not measured" and not zero', () => {
  const win = fakeWindow();
  const w = watchTraffic(win);
  win.fetch = async () => {};
  assert.equal(w.stop(), null);
});

/* The page cannot send what it never receives: without `camera-access` the
   browser does not hand camera pictures to the page during AR. */
test('the AR session does not ask for the camera', async () => {
  let asked;
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { xr: { requestSession: async (mode, init) => { asked = { mode, ...init }; } } },
  });
  await requestArSession();
  assert.equal(asked.mode, 'immersive-ar');
  assert.deepEqual(
    [...asked.requiredFeatures, ...asked.optionalFeatures].sort(),
    ['anchors', 'hand-tracking', 'hit-test', 'local-floor'],
    'a new feature here must be checked for camera access (FS-47)',
  );
});

test('no source file uses a camera or a video connection', () => {
  const src = fileURLToPath(new URL('..', import.meta.url));
  const files = readdirSync(src, { recursive: true }).filter((f) => /\.(js|jsx)$/.test(f) && !/\.test\./.test(f));
  assert.ok(files.length > 20, 'the search found the sources');
  const camera = /getUserMedia|getDisplayMedia|camera-access|getCameraImage|ImageCapture|captureStream|MediaRecorder|RTCPeerConnection/;
  assert.deepEqual(files.filter((f) => camera.test(readFileSync(`${src}/${f}`, 'utf8'))), []);
});
