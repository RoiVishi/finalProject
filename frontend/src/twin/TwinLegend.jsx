import React from 'react';
import { legendFor } from './zoneView.js';
import './twin.css';

/** What the colours of the building mean, always visible over it (TWIN-1). */
export default function TwinLegend({ view, zones, className = '' }) {
  const { title, rows } = legendFor(view, zones);
  return (
    <div className={`pt-legend ${className}`} role="group" aria-label={title}>
      <div className="pt-legend-title">{title}</div>
      <ul>
        {rows.map((r) => (
          <li key={r.key}><span className="pt-swatch" style={{ background: r.color }} aria-hidden="true" />{r.label}</li>
        ))}
      </ul>
    </div>
  );
}
