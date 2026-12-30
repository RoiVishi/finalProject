/**
 * In-scene panels for AR — the zone detail card (AR-5) and the legend (AR-4).
 *
 * Why not HTML: the first version used a WebXR `dom-overlay`, which is the
 * right affordance on a handheld device. The lab hardware is a Meta Quest 3S,
 * and `dom-overlay` does not exist inside an immersive session there — an HTML
 * layer simply never appears. So the panels have to be objects in the scene.
 *
 * Why not drei's <Text>: it renders through troika, whose bidi handling for
 * Hebrew is not something we want to discover is wrong on demo day. Drawing to
 * a 2D canvas and using it as a texture costs nothing and gets RTL right,
 * because the browser's own text engine does the shaping (`ctx.direction`).
 *
 * The panels sit OUTSIDE the scaled model group and keep a fixed real-world
 * size (~34 cm wide), so they stay readable whatever scale the building is
 * placed at.
 */
import { useFrame, useThree } from '@react-three/fiber';
import React, { forwardRef, useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { legendFor } from '../twin/zoneView.js';
import { EXIT_LABEL, switchLabel, wrap, zoneCard } from './arCard.js';
import { placeCard } from './arCardPlace.js';
import { panelScale } from './arSizing.js';

const PX = 2.5; // canvas pixels per layout unit — texture crispness

function makeSurface(w, h) {
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(w * PX);
  canvas.height = Math.round(h * PX);
  const ctx = canvas.getContext('2d');
  ctx.scale(PX, PX);
  ctx.direction = 'rtl';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'top';
  const texture = new THREE.CanvasTexture(canvas);
  texture.anisotropy = 4;
  texture.colorSpace = THREE.SRGBColorSpace;
  return { canvas, ctx, texture, w, h };
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function card(ctx, w, h) {
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = 'rgba(14,20,27,0.92)';
  roundRect(ctx, 0, 0, w, h, 14);
  ctx.fill();
  ctx.strokeStyle = 'rgba(255,255,255,0.16)';
  ctx.lineWidth = 1.5;
  ctx.stroke();
}

/**
 * Billboard toward the viewer, and keep the apparent size: a panel further
 * than arm's length grows with distance (arSizing.panelScale).
 */
function faceViewer(g, eye) {
  const here = new THREE.Vector3();
  g.getWorldPosition(here);
  g.scale.setScalar(panelScale(eye.distanceTo(here)));
  g.lookAt(eye);
}

function useBillboard(ref) {
  const { camera } = useThree();
  useFrame(() => {
    if (ref.current) faceViewer(ref.current, camera.getWorldPosition(new THREE.Vector3()));
  });
}

/* ------------------------------------------------------------------ */
/* Zone detail (AR-5)                                                  */
/* ------------------------------------------------------------------ */

const ZONE_W = 280;
const ZONE_H = 380; // the most a card can need; only the part in use is drawn
const PAD = 16;

const STYLES = {
  title: { font: '700 19px system-ui, Arial', color: '#ffffff', line: 26 },
  strong: { font: '700 15px system-ui, Arial', color: '#ffffff', line: 20 },
  mark: { font: '700 16px system-ui, Arial', color: '#ffffff', line: 26 },
  body: { font: '14px system-ui, Arial', color: 'rgba(255,255,255,0.92)', line: 19 },
  item: { font: '14px system-ui, Arial', color: 'rgba(255,255,255,0.92)', line: 19 },
  blocked: { font: '13px system-ui, Arial', color: '#ffd28a', line: 18, indent: 10 },
  muted: { font: '13px system-ui, Arial', color: 'rgba(255,255,255,0.74)', line: 18 },
};

/** Colour patch with a light border: the dark blue would sink into the dark card without it. */
function swatch(ctx, right, y, size, color) {
  ctx.fillStyle = color;
  roundRect(ctx, right - size, y, size, size, 3);
  ctx.fill();
  ctx.strokeStyle = 'rgba(255,255,255,0.75)';
  ctx.lineWidth = 1;
  ctx.stroke();
}

/** Draws the lines of arCard.js from the top; returns the height used. `paint` false only measures. */
function drawLines(ctx, lines, w, paint) {
  const R = w - PAD;
  let y = 14;
  for (const l of lines) {
    if (l.style === 'rule') {
      y += 5;
      if (paint) {
        ctx.fillStyle = 'rgba(255,255,255,0.18)';
        ctx.fillRect(PAD, y, w - 2 * PAD, 1);
      }
      y += 8;
      continue;
    }
    if (l.style === 'bar') {
      if (paint) {
        const barW = ((w - 2 * PAD) * l.level) / 3;
        ctx.fillStyle = 'rgba(255,255,255,0.14)';
        roundRect(ctx, PAD, y + 3, w - 2 * PAD, 10, 5);
        ctx.fill();
        ctx.fillStyle = l.color;
        roundRect(ctx, R - barW, y + 3, barW, 10, 5);
        ctx.fill();
        ctx.font = STYLES.mark.font;
        ctx.fillText(l.text, R, y + 20);
      }
      y += 46;
      continue;
    }
    const s = STYLES[l.style];
    ctx.font = s.font;
    const right = R - (l.style === 'mark' ? 22 : s.indent ?? 0);
    if (paint && l.style === 'mark') swatch(ctx, R, y + 2, 14, l.color);
    for (const text of wrap(l.text, right - PAD, (t) => ctx.measureText(t).width)) {
      if (paint) {
        ctx.fillStyle = s.color;
        ctx.fillText(text, right, y);
      }
      y += s.line;
    }
  }
  return Math.min(ZONE_H, y + 10);
}

/** `place`: the building around the zone, from which arCardPlace.js finds the side to hang on. */
export function ZonePanel3D({ zone, view = 'risk', place }) {
  const ref = useRef();
  const mesh = useRef();
  const surface = useMemo(() => makeSurface(ZONE_W, ZONE_H), []);
  const scale = 0.34 / 260; // text size fixed in the first headset test: 260 units = 34 cm
  const { camera } = useThree();
  const sideRef = useRef(null);
  const zoneId = zone?.id ?? null;
  useEffect(() => { sideRef.current = null; }, [zoneId]); // a new zone takes its own side

  useFrame(() => {
    const g = ref.current;
    if (!g || !mesh.current || !place) return;
    const eye = camera.getWorldPosition(new THREE.Vector3());
    const { position, side } = placeCard(place, eye, sideRef.current);
    sideRef.current = side;
    g.position.copy(position);
    // Hung by its inner edge, so growing with distance pushes it outward.
    mesh.current.position.x = (side * ZONE_W * scale) / 2;
    faceViewer(g, eye);
  });

  useEffect(() => {
    if (!zone) return;
    const { ctx, texture } = surface;
    const lines = zoneCard(zone, view);
    const h = drawLines(ctx, lines, ZONE_W, false);
    ctx.clearRect(0, 0, ZONE_W, ZONE_H);
    card(ctx, ZONE_W, h);
    drawLines(ctx, lines, ZONE_W, true);
    texture.needsUpdate = true;
    // The part in use is centred on the zone, whatever its height.
    if (mesh.current) mesh.current.position.y = (-(ZONE_H - h) * scale) / 2;
  }, [zone, view, surface, scale, place]);

  if (!zone || !place) return null;
  return (
    <group ref={ref}>
      <mesh ref={mesh} scale={[ZONE_W * scale, ZONE_H * scale, 1]}>
        <planeGeometry args={[1, 1]} />
        <meshBasicMaterial map={surface.texture} transparent depthWrite={false} toneMapped={false} />
      </mesh>
    </group>
  );
}

/* ------------------------------------------------------------------ */
/* Legend (AR-4) and, under it, the rule / status switch (PRED-23)      */
/* ------------------------------------------------------------------ */

const LEG_W = 270;
const LEG_H = 230;
const SW_H = 40;
const LEG_SCALE = 0.26 / 230;

function drawLegend(ctx, { title, rows }, note) {
  const R = LEG_W - 14;
  const measure = (t) => ctx.measureText(t).width;
  const head = '700 15px system-ui, Arial';
  ctx.font = head;
  const titleLines = wrap(title, LEG_W - 28, measure);
  const h = 12 + titleLines.length * 20 + 4 + rows.length * 21 + 18 + (note ? 17 : 0) + 8;
  ctx.clearRect(0, 0, LEG_W, LEG_H);
  // The card is drawn at the bottom of the canvas: the legend hangs by its bottom edge.
  ctx.save();
  ctx.translate(0, LEG_H - h);
  card(ctx, LEG_W, h);
  let y = 12;
  ctx.fillStyle = '#ffffff';
  ctx.font = head;
  titleLines.forEach((t) => { ctx.fillText(t, R, y); y += 20; });
  y += 4;
  ctx.font = '14px system-ui, Arial';
  rows.forEach((row) => {
    swatch(ctx, R, y + 1, 13, row.color);
    ctx.fillStyle = 'rgba(255,255,255,0.92)';
    ctx.fillText(row.label, R - 20, y);
    y += 21;
  });
  ctx.fillStyle = 'rgba(255,255,255,0.7)';
  ctx.font = '12px system-ui, Arial';
  ctx.fillText('שקוף = טרם הושלם', R, y);
  if (note) ctx.fillText(note, R, y + 17);
  ctx.restore();
  return h;
}

/** A wide button with one centred line. */
function drawButton({ ctx, texture }, label, { fill, ink, edge }) {
  ctx.clearRect(0, 0, LEG_W, SW_H);
  ctx.fillStyle = fill;
  roundRect(ctx, 1, 1, LEG_W - 2, SW_H - 2, 12);
  ctx.fill();
  if (edge) {
    ctx.strokeStyle = edge;
    ctx.lineWidth = 2;
    ctx.stroke();
  }
  ctx.fillStyle = ink;
  ctx.font = '700 17px system-ui, Arial';
  ctx.textAlign = 'center';
  ctx.fillText(label, LEG_W / 2, 11);
  texture.needsUpdate = true;
}

/**
 * `ref` holds the two buttons, so the scene can find them with the pointer ray.
 * The exit is above the legend and the switch under it: far apart, so that
 * aiming at the switch does not end the session.
 */
export const Legend3D = forwardRef(function Legend3D({ position, view = 'risk', zones, canSwitch = false }, outer) {
  const ref = useRef();
  const surface = useMemo(() => makeSurface(LEG_W, LEG_H), []);
  const button = useMemo(() => makeSurface(LEG_W, SW_H), []);
  const exit = useMemo(() => makeSurface(LEG_W, SW_H), []);
  const exitMesh = useRef();
  const base = canSwitch ? (SW_H + 8) * LEG_SCALE : 0;
  useBillboard(ref);

  useEffect(() => {
    const h = drawLegend(surface.ctx, legendFor(view, zones), canSwitch ? 'מודל החיזוי בשלב מוקדם' : '');
    surface.texture.needsUpdate = true;
    // The legend is as tall as its rows; the exit sits right above it.
    if (exitMesh.current) exitMesh.current.position.y = base + (h + 8 + SW_H / 2) * LEG_SCALE;
  }, [surface, view, zones, canSwitch, base, position]);

  useEffect(() => {
    drawButton(exit, EXIT_LABEL, { fill: 'rgba(14,20,27,0.92)', ink: '#ffffff', edge: 'rgba(255,255,255,0.75)' });
  }, [exit]);

  useEffect(() => {
    if (!canSwitch) return;
    drawButton(button, switchLabel(view), { fill: '#ffffff', ink: '#174ea6' });
  }, [button, view, canSwitch]);

  if (!position) return null;
  // Hung by its bottom edge above the roof, so it grows upward, never into the building.
  return (
    <group ref={outer}>
      <group ref={ref} position={position}>
        <mesh position={[0, base + (LEG_H * LEG_SCALE) / 2, 0]} scale={[LEG_W * LEG_SCALE, LEG_H * LEG_SCALE, 1]}>
          <planeGeometry args={[1, 1]} />
          <meshBasicMaterial map={surface.texture} transparent depthWrite={false} toneMapped={false} />
        </mesh>
        <mesh ref={exitMesh} userData={{ exitAr: true }} scale={[LEG_W * LEG_SCALE, SW_H * LEG_SCALE, 1]}>
          <planeGeometry args={[1, 1]} />
          <meshBasicMaterial map={exit.texture} transparent depthWrite={false} toneMapped={false} />
        </mesh>
        {canSwitch && (
          <mesh userData={{ viewSwitch: true }} position={[0, (SW_H * LEG_SCALE) / 2, 0]} scale={[LEG_W * LEG_SCALE, SW_H * LEG_SCALE, 1]}>
            <planeGeometry args={[1, 1]} />
            <meshBasicMaterial map={button.texture} transparent depthWrite={false} toneMapped={false} />
          </mesh>
        )}
      </group>
    </group>
  );
});

/* ------------------------------------------------------------------ */
/* Status line — one sentence, follows the view                        */
/* ------------------------------------------------------------------ */

// Sized for reading at arm's length: 22 px on a 600-unit panel 0.62 m wide,
// 1.1 m from the eye, is ~2.3 cm tall text (about 1.2 degrees). The first
// version used 15 px on 0.40 m (~1.6 cm) and was hard to read.
const ST_W = 600;
const ST_H = 64;
const ST_FONT = 22;
const ST_MAX = 60; // characters before the line is cut with an ellipsis

/** `fadeAfter`: seconds, or null to stay. `stamp` changes with every press, so the same words show again. */
export function StatusLine3D({ text, fadeAfter = null, stamp = 0 }) {
  const ref = useRef();
  const shownAt = useRef(0);
  useEffect(() => { shownAt.current = performance.now(); }, [text, stamp]);
  const { camera } = useThree();
  const surface = useMemo(() => makeSurface(ST_W, ST_H), []);

  useEffect(() => {
    const { ctx, texture } = surface;
    ctx.clearRect(0, 0, ST_W, ST_H);
    if (text) {
      ctx.fillStyle = 'rgba(14,20,27,0.88)';
      roundRect(ctx, 0, 0, ST_W, ST_H, 14);
      ctx.fill();
      ctx.fillStyle = '#ffffff';
      ctx.font = `${ST_FONT}px system-ui, Arial`;
      ctx.fillText(text.length > ST_MAX ? `${text.slice(0, ST_MAX - 1)}…` : text, ST_W - 20, (ST_H - ST_FONT) / 2);
    }
    texture.needsUpdate = true;
  }, [text, surface]);

  // Parented to the camera so it stays where the eye can find it.
  useFrame(() => {
    const g = ref.current;
    if (!g) return;
    g.visible = fadeAfter === null || performance.now() - shownAt.current < fadeAfter * 1000;
    const p = new THREE.Vector3(0, -0.26, -1.1).applyMatrix4(camera.matrixWorld);
    g.position.copy(p);
    g.quaternion.copy(camera.quaternion);
  });

  if (!text) return null;
  const scale = 0.62 / ST_W;
  return (
    <group ref={ref}>
      <mesh scale={[ST_W * scale, ST_H * scale, 1]}>
        <planeGeometry args={[1, 1]} />
        <meshBasicMaterial map={surface.texture} transparent depthWrite={false} toneMapped={false} />
      </mesh>
    </group>
  );
}
