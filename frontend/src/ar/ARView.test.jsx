/** AR-0: the measuring mode of the AR screen. Without it, leaving AR goes straight back to the Twin. */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const xr = vi.hoisted(() => ({ session: null, refuse: null }));
vi.mock('./arSupport.js', async (original) => ({
  ...(await original()),
  useArSupport: () => ({ status: 'supported', supported: true }),
  requestArSession: async () => { if (xr.refuse) throw xr.refuse; return xr.session; },
  endSessionQuietly: () => {},
}));
vi.mock('./ARScene.jsx', () => ({ default: ({ meter }) => <output data-testid="scene">{meter ? 'measuring' : 'plain'}</output> }));

import ARView from './ARView.jsx';

async function runSession(props) {
  const { during, ...rest } = props;
  xr.session = new EventTarget();
  const onExit = vi.fn();
  render(<ARView spec={{ floors: 20 }} onExit={onExit} {...rest} />);
  fireEvent.click(screen.getByRole('button', { name: 'התחלת AR' }));
  const scene = (await screen.findByTestId('scene')).textContent;
  during?.();
  act(() => { xr.session.dispatchEvent(new Event('end')); });
  return { scene, onExit };
}

afterEach(() => { xr.refuse = null; cleanup(); });

describe('leaving an AR session', () => {
  it('goes back to the Twin and measures nothing by default', async () => {
    const { scene, onExit } = await runSession({});
    expect(scene).toBe('plain');
    expect(onExit).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('group', { name: 'תוצאות המדידה' })).toBeNull();
  });

  it('with measuring on, stays and shows the numbers until the user goes back', async () => {
    const { scene, onExit } = await runSession({ measure: true });
    expect(scene).toBe('measuring');
    expect(onExit).not.toHaveBeenCalled();
    expect(screen.getByRole('group', { name: 'תוצאות המדידה' }).textContent).toContain('20 קומות');
    fireEvent.click(screen.getByRole('button', { name: 'חזרה' }));
    expect(onExit).toHaveBeenCalledTimes(1);
  });
});

describe('what the page sends during a measured session (FS-47)', () => {
  const real = globalThis.fetch;
  afterEach(() => { globalThis.fetch = real; });

  it('counts it on the card and puts fetch back when the session ends', async () => {
    const send = vi.fn(async () => {});
    globalThis.fetch = send;
    await runSession({ measure: true, during: () => { globalThis.fetch('/api/x', { method: 'POST', body: new Blob(['abc']) }); } });
    const card = screen.getByRole('group', { name: 'תוצאות המדידה' }).textContent;
    expect(card).toContain('בקשות שהאתר שלח בזמן ה-AR: 1');
    expect(card).toContain('תמונות או קבצים שהאתר שלח (יעד: 0): 1 ✗');
    expect(send).toHaveBeenCalledTimes(1);
    expect(globalThis.fetch).toBe(send);
  });

  it('does not touch fetch without measuring, or after a refused start', async () => {
    const send = vi.fn(async () => {});
    globalThis.fetch = send;
    let seen;
    await runSession({ during: () => { seen = globalThis.fetch; } });
    expect(seen).toBe(send);
    cleanup();
    xr.refuse = Object.assign(new Error('refused'), { name: 'NotAllowedError' });
    render(<ARView spec={{ floors: 4 }} measure />);
    fireEvent.click(screen.getByRole('button', { name: 'התחלת AR' }));
    await screen.findByText(/ההרשאה לאתר חסומה/);
    expect(globalThis.fetch).toBe(send);
  });
});

describe('a session that does not start (AR-7, FS-46)', () => {
  it('explains the refused permission, shows no error code, and the way back works', async () => {
    xr.refuse = Object.assign(new Error('refused'), { name: 'NotSupportedError' });
    const onExit = vi.fn();
    render(<ARView spec={{ floors: 4 }} onExit={onExit} />);
    fireEvent.click(screen.getByRole('button', { name: 'התחלת AR' }));
    expect(await screen.findByText(/ההרשאה לאתר חסומה/)).toBeTruthy();
    expect(document.body.textContent).not.toContain('NotSupportedError');
    expect(screen.queryByTestId('scene')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'חזרה' }));
    expect(onExit).toHaveBeenCalledTimes(1);
  });
});
