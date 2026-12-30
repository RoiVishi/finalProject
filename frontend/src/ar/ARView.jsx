/**
 * AR mode entry point.
 *
 * Requirements: AR-1 (entry point and capability detection) and AR-7
 * (isolation — the error boundary below is what guarantees that a broken AR
 * session cannot take the 2D Twin down with it).
 *
 * Note on where the UI lives. Everything the user sees *during* a session is an
 * object in the 3D scene (ARPanel.jsx), not HTML. On the Meta Quest 3S the page
 * DOM is not composited into an immersive session at all, and `dom-overlay` —
 * which would solve this on a phone — is not available there. Using in-scene
 * panels on both devices keeps one code path for the headset (AR-9) and the
 * department tablet (AR-6).
 *
 * Leaving is a button above the legend (ARPanel.jsx) or the browser's own exit
 * control; both end the session, and the `end` event below brings us back to
 * the Twin.
 */
import React, { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { introFor } from './arCard.js';
import { createMeter, resultLines } from './arMeasure.js';
import { watchTraffic } from './arTraffic.js';
import { he } from '../i18n/he.js';
import { AR_REASONS_HE, endSessionQuietly, requestArSession, startFailureHe, useArSupport } from './arSupport.js';

const ARScene = React.lazy(() => import('./ARScene.jsx'));

/* ------------------------------------------------------------------ */
/* AR-7: nothing that happens in here escapes                          */
/* ------------------------------------------------------------------ */

class ARErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error) {
    // Console only: the Twin behind us keeps working and the user gets one
    // quiet line, not a stack trace.
    console.warn('[AR] contained failure:', error);
  }

  render() {
    if (this.state.error) return this.props.fallback;
    return this.props.children;
  }
}

/* ------------------------------------------------------------------ */

const cardStyle = {
  pointerEvents: 'auto',
  background: 'rgba(17,24,32,0.86)',
  color: '#fff',
  borderRadius: 14,
  padding: '14px 16px',
  fontSize: 13,
  lineHeight: 1.55,
  backdropFilter: 'blur(8px)',
  maxWidth: 360,
  direction: 'rtl',
};

/**
 * Distance of the pre-session cards from the bottom of the viewport. The
 * signed-in session chip (pages/auth.css, .session-chip) is fixed to the same
 * bottom corner and sits above us in z-order, so a card placed lower than this
 * has its buttons hidden behind the chip.
 */
const CARD_BOTTOM = 96;

const buttonStyle = {
  background: '#2e7d32',
  color: '#fff',
  border: 'none',
  borderRadius: 10,
  padding: '9px 16px',
  fontSize: 13,
  fontWeight: 600,
  cursor: 'pointer',
  fontFamily: 'inherit',
};

/**
 * `view`: what the zones are coloured by, as in the 2D Twin (twin/zoneView.js).
 * `onView(view)`: given only when the viewer may switch between rule and status.
 * `measure`: after the session, stay here and show its numbers (arMeasure.js).
 */
export default function ARView({ spec, zones, view = 'risk', onView, selected, onSelect, onExit, scale, measure = false }) {
  const support = useArSupport();
  const [session, setSession] = useState(null);
  const [status, setStatus] = useState('');
  const [, setPlaced] = useState(false); // AR-2 placement flag, kept for the status copy
  const [failed, setFailed] = useState(null);
  const [meter, setMeter] = useState(null);
  const [result, setResult] = useState(null);
  const traffic = useRef(null); // what the page sends during a measured session (FS-47)

  const start = useCallback(async () => {
    setFailed(null);
    setResult(null);
    setMeter(measure ? createMeter(performance.now()) : null);
    traffic.current?.stop();
    traffic.current = measure ? watchTraffic() : null;
    try {
      const s = await requestArSession();
      setSession(s);
      setPlaced(false);
      setStatus('מאתר משטח…');
    } catch (err) {
      traffic.current?.stop();
      setFailed(startFailureHe(err));
    }
  }, [measure]);

  useEffect(() => {
    if (!session) return undefined;
    const handleEnd = () => {
      setSession(null);
      setPlaced(false);
      setStatus('');
      if (meter) setResult({ ...meter.result(), traffic: traffic.current?.stop() ?? null });
      else onExit?.();
    };
    session.addEventListener('end', handleEnd);
    return () => session.removeEventListener('end', handleEnd);
  }, [session, meter, onExit]);

  // Never leave a session running behind us.
  useEffect(() => () => endSessionQuietly(session), [session]);

  // Nor the page's own calls wrapped.
  useEffect(() => () => { traffic.current?.stop(); }, []);

  if (support.status === 'checking') return null;

  if (support.status === 'unsupported') {
    return (
      <div style={{ ...cardStyle, position: 'absolute', bottom: CARD_BOTTOM, insetInlineStart: 16, zIndex: 6 }}>
        {AR_REASONS_HE[support.reason] ?? AR_REASONS_HE.error}
        <div style={{ marginTop: 10 }}>
          <button onClick={onExit} style={buttonStyle}>
            חזרה לתאום הדו-ממדי
          </button>
        </div>
      </div>
    );
  }

  return (
    <div style={{ position: 'absolute', inset: 0, zIndex: 6 }}>
      {session && (
        <ARErrorBoundary
          fallback={
            <div style={{ ...cardStyle, position: 'absolute', top: 16, insetInlineStart: 16 }}>
              תצוגת ה-AR נעצרה. התאום הדו-ממדי ממשיך לעבוד כרגיל.
            </div>
          }
        >
          <Suspense fallback={null}>
            <ARScene
              session={session}
              spec={spec}
              zones={zones}
              view={view}
              onView={onView}
              meter={meter}
              scale={scale}
              selected={selected}
              onSelect={onSelect}
              onPlaced={setPlaced}
              onStatus={setStatus}
              status={status}
            />
          </Suspense>
        </ARErrorBoundary>
      )}

      {/* Pre-session screen. Once the session starts the page DOM is no longer
          visible, and everything moves into the scene. */}
      {!session && (
        <div style={{ position: 'absolute', bottom: CARD_BOTTOM, insetInlineStart: 18, display: 'flex', flexDirection: 'column', gap: 10 }}>
          {failed && <div style={{ ...cardStyle, borderInlineStart: '3px solid #f44336' }}>{failed}</div>}
          {result && (
            <div style={cardStyle} role="group" aria-label="תוצאות המדידה">
              <div style={{ fontWeight: 700, marginBottom: 6 }}>תוצאות המדידה</div>
              {resultLines(result, spec).map((l) => (
                <div key={l.label}>
                  {l.label}: <strong>{l.value}</strong>{l.ok === null ? '' : l.ok ? ' ✓' : ' ✗ לא עומד ביעד'}
                </div>
              ))}
              <div dir="ltr" style={{ marginTop: 6, fontSize: 11, opacity: 0.75, overflowWrap: 'anywhere' }}>{navigator.userAgent}</div>
            </div>
          )}
          <div style={cardStyle}>
            <div style={{ fontWeight: 700, marginBottom: 6 }}>תצוגת מציאות רבודה</div>
            {/* After a measured session the numbers need the room, and the instructions were read. */}
            {!result && (
              <div style={{ opacity: 0.85, marginBottom: 10 }}>
                הרכיבו את המשקפיים, כוונו אל הרצפה או אל שולחן ולחצו על ההדק כדי להניח את הבניין.
                {' '}{introFor(view, !!onView)}
                {onView && <div style={{ marginTop: 6 }}>{he.tasks.rule.notice}</div>}
              </div>
            )}
            <div style={{ display: 'flex', gap: 8 }}>
              <button onClick={start} style={buttonStyle}>
                התחלת AR
              </button>
              <button
                onClick={onExit}
                style={{ ...buttonStyle, background: 'transparent', border: '1px solid rgba(255,255,255,0.35)' }}
              >
                חזרה
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
