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
  xr.session = new EventTarget();
  const onExit = vi.fn();
  render(<ARView spec={{ floors: 20 }} onExit={onExit} {...props} />);
  fireEvent.click(screen.getByRole('button', { name: 'התחלת AR' }));
  const scene = (await screen.findByTestId('scene')).textContent;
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
