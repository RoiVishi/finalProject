import React, { Suspense, useMemo, useState } from 'react';
import DigitalTwin, { DEMO_ZONES, zonesFor } from './DigitalTwin.jsx';
import RealisticTwin from './RealisticTwin.jsx';
import RoomView from './RoomView.jsx';
import { PROJECTS } from './projects.js';
import TwinLegend from './twin/TwinLegend.jsx';
import './theme.css';

/**
 * AR-1 / AR-7 / NFR-AR-3: the AR module is a separate chunk, imported only when
 * the user asks for it. If this import fails or the module throws, everything
 * below keeps rendering — nothing in the 2D Twin depends on it.
 */
const ARView = React.lazy(() => import('./ar/ARView.jsx'));
import { arEntryFor, useArSupport } from './ar/arSupport.js';

// PRED-23 (decision 8): the demo's risk came from a formula in the code, not from data, so it shows status only.
const statusChipClass = (s) => (s === 'הושלם' ? 'ok' : s === 'בתהליך' ? 'warn' : 'muted');

export default function App() {
  const [project, setProject] = useState(PROJECTS[0]);
  const [selected, setSelected] = useState(null);
  const [realistic, setRealistic] = useState(false);
  const [inRoom, setInRoom] = useState(false);
  const [inAr, setInAr] = useState(false);
  const arEntry = arEntryFor(useArSupport());
  const [fade, setFade] = useState(false);
  const zones = useMemo(() => zonesFor(project), [project]);

  /** fade-to-black transition when entering/exiting a room */
  const withFade = (fn) => {
    setFade(true);
    setTimeout(() => {
      fn();
      setFade(false);
    }, 380);
  };

  const pick = (p) => {
    setProject(p);
    setSelected(null);
    setInRoom(false);
  };

  return (
    <div className="app-shell" dir="rtl">
      <div className="viewport">
        {inRoom && selected ? (
          <RoomView
            zone={selected}
            zones={zones}
            onNavigate={setSelected}
            onExit={() => withFade(() => setInRoom(false))}
          />
        ) : realistic && project.model ? (
          <RealisticTwin spec={project} selected={selected} onSelect={setSelected} />
        ) : (
          <DigitalTwin spec={project} view="status" selected={selected} onSelect={setSelected} />
        )}

        {inAr && (
          <Suspense fallback={null}>
            <ARView
              spec={project}
              view="status"
              selected={selected}
              onSelect={setSelected}
              onExit={() => setInAr(false)}
            />
          </Suspense>
        )}

        {/* transition overlay */}
        <div
          style={{
            position: 'absolute', inset: 0, background: '#000', pointerEvents: 'none',
            opacity: fade ? 1 : 0, transition: 'opacity 380ms ease', zIndex: 5,
          }}
        />

        {!inRoom && !inAr && <TwinLegend view="status" zones={zones} className="above-session" />}
        {!inRoom && !inAr && (
          <div className="glass-chips">
            {arEntry.kind === 'button' && (
              <button
                className="glass-chip"
                onClick={() => setInAr(true)}
                title="הצגת הבניין במציאות רבודה"
              >
                👓 צפייה ב-AR
              </button>
            )}
            {arEntry.kind === 'note' && (
              <span className="glass-chip" role="note" title={arEntry.detail} style={{ cursor: 'default', opacity: 0.75 }}>
                👓 {arEntry.label}
              </span>
            )}
            {PROJECTS.some((p) => p.model) && (
              <button
                className={`glass-chip ${realistic ? 'active' : ''}`}
                onClick={() => setRealistic(!realistic)}
                disabled={!project.model}
                title={project.model ? '' : 'אין עדיין מודל תלת־ממדי לבניין זה'}
              >
                {realistic ? 'מבט סכמטי' : 'מבט ריאליסטי (AI)'}
              </button>
            )}
            {PROJECTS.map((p) => (
              <button
                key={p.id}
                className={`glass-chip ${p.id === project.id ? 'active' : ''}`}
                onClick={() => pick(p)}
              >
                {p.name}
              </button>
            ))}
          </div>
        )}
      </div>

      <aside className="sidebar">
        <div className="app-header">
          <div className="logo-mark">🏗️</div>
          <div>
            <div className="app-title">תאום דיגיטלי</div>
            <div className="app-subtitle">ניהול פרויקטי בנייה · הדגמה</div>
          </div>
        </div>

        <div className="card">
          <div className="card-title">{project.name}</div>
          <div className="card-caption">{project.architect}</div>
          <div className="thumbs">
            <figure>
              <img src={project.photo} alt="תמונת הפרויקט האמיתי" />
              <figcaption>הפרויקט האמיתי</figcaption>
            </figure>
            <figure>
              <img src={project.plan} alt="תוכנית / הדמיה" />
              <figcaption>תוכנית / הדמיית מקור</figcaption>
            </figure>
          </div>
          <a href={project.source} target="_blank" rel="noreferrer" style={{ fontSize: 12 }}>
            מקור: ArchDaily ↗
          </a>
        </div>

        {selected ? (
          <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <div>
                <div className="eyebrow">אזור נבחר</div>
                <div className="card-title" style={{ marginTop: 4 }}>{selected.label}</div>
              </div>
              <span className={`chip ${statusChipClass(selected.status)}`}>
                <span className="chip-dot" />
                {selected.status}
              </span>
            </div>

            {!inRoom && (
              <button className="cta" onClick={() => withFade(() => setInRoom(true))}>
                <span>🚪</span>
                <span>כניסה לחדר (360°)</span>
              </button>
            )}
            {inRoom && (
              <button className="back-btn" onClick={() => withFade(() => setInRoom(false))}>
                ← חזרה למבט הבניין
              </button>
            )}

            <div>
              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>משימות באזור</div>
              <ul className="task-list">
                {selected.tasks.map((t) => {
                  const blocked = t.includes('חסום');
                  return (
                    <li key={t} className={blocked ? 'blocked' : ''}>
                      <span className="task-dot" />
                      <span>{t}</span>
                      {blocked && <span className="badge-blocked">חסום</span>}
                    </li>
                  );
                })}
              </ul>
            </div>
          </div>
        ) : (
          <div className="card">
            <p className="hint" style={{ margin: 0 }}>
              בחר אזור בבניין כדי לראות סטטוס ומשימות — ולהיכנס אל החדר ב-360°.
            </p>
          </div>
        )}

        <div className="footer-note">
          ההדמיה נבנית אוטומטית ממפרט הפרויקט. הסטטוסים והמשימות הם נתוני הדגמה. © 2026
        </div>
      </aside>
    </div>
  );
}

export { DEMO_ZONES };
