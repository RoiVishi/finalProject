/**
 * The AR session itself: hit test, placement, and pointing.
 *
 * Target hardware (confirmed 7.9.2026): Meta Quest 3S — 6DoF, colour
 * passthrough, WebXR `immersive-ar` with hit-test in the Meta Browser. Two
 * consequences shape this file:
 *
 *   1. Input is a tracked controller, not a finger on glass. Selection uses a
 *      ray from the controller's targetRaySpace, with head-gaze as the fallback
 *      so the same code still works on the department tablet (AR-6).
 *   2. `dom-overlay` does not exist inside an immersive session on Quest, so
 *      every piece of UI is an object in the scene — see ARPanel.jsx.
 *
 * Implemented directly against the WebXR Device API. react-three-fiber v8
 * already switches its loop to setAnimationLoop on `sessionstart` and hands the
 * XRFrame to useFrame, which is the whole of the integration this needs.
 *
 * Covers AR-2 (anchored placement) and the pointing half of AR-5.
 */
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { zonesFor } from '../DigitalTwin.jsx';
import { otherView, switchedStatus } from './arCard.js';
import ARModel, { zoneBoxes } from './ARModel.jsx';
import { isFloorLike, uprightAnchor } from './arPlacement.js';
import { Legend3D, StatusLine3D, ZonePanel3D } from './ARPanel.jsx';
import { AR_SCALE_MAX, AR_SCALE_MIN, STATUS_AFTER_PLACE, STATUS_ANSWER_S, fitScale, nextScaleMul, statusAfterPick, thumbstickY } from './arSizing.js';
import { widthAt } from '../twin/geometry.js';

/* ------------------------------------------------------------------ */
/* Reticle: where the model will land                                  */
/* ------------------------------------------------------------------ */

function Reticle({ visible, matrix }) {
  const ref = useRef();
  useFrame(() => {
    const g = ref.current;
    if (!g) return;
    g.visible = visible && !!matrix;
    if (matrix) g.matrix.copy(matrix);
  });
  return (
    <group ref={ref} matrixAutoUpdate={false}>
      <mesh rotation={[-Math.PI / 2, 0, 0]}>
        <ringGeometry args={[0.09, 0.11, 32]} />
        <meshBasicMaterial color="#4caf50" transparent opacity={0.9} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.001, 0]}>
        <circleGeometry args={[0.02, 16]} />
        <meshBasicMaterial color="#4caf50" />
      </mesh>
    </group>
  );
}

/** The controller ray, so the user can see what they are about to select. */
function PointerRay({ rayRef, visible }) {
  const ref = useRef();
  useFrame(() => {
    const g = ref.current;
    const ray = rayRef.current;
    if (!g) return;
    g.visible = !!(visible && ray && ray.mode === 'tracked-pointer');
    if (!g.visible) return;
    g.position.copy(ray.origin);
    g.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), ray.dir);
  });
  return (
    <group ref={ref}>
      <mesh position={[0, 0.75, 0]}>
        <cylinderGeometry args={[0.002, 0.002, 1.5, 6]} />
        <meshBasicMaterial color="#4caf50" transparent opacity={0.55} />
      </mesh>
    </group>
  );
}

/** World-space ray of one input source in this frame, or null while it is not tracked. */
function rayOf(frame, src, refSpace) {
  const pose = src?.targetRaySpace && refSpace ? frame?.getPose(src.targetRaySpace, refSpace) : null;
  if (!pose) return null;
  const m = new THREE.Matrix4().fromArray(pose.transform.matrix);
  const q = new THREE.Quaternion().setFromRotationMatrix(m);
  return {
    origin: new THREE.Vector3().setFromMatrixPosition(m),
    dir: new THREE.Vector3(0, 0, -1).applyQuaternion(q).normalize(),
    mode: src.targetRayMode,
  };
}

/* ------------------------------------------------------------------ */
/* Session runtime                                                     */
/* ------------------------------------------------------------------ */

function XRRuntime({ session, spec, zones, view = 'risk', onView, meter, scale: fixedScale, selected, onSelect, onPlaced, onStatus, status }) {
  const { gl, camera } = useThree();
  // Size: the building is fitted to a fixed real-world height (arSizing.js),
  // and the thumbstick grows or shrinks it once it is placed. A `scale` prop,
  // if given, still wins (tests, or a fixed demo size).
  const baseScale = useMemo(() => fixedScale ?? fitScale(spec), [fixedScale, spec]);
  const [scaleMul, setScaleMul] = useState(1);
  const scaleMulRef = useRef(1); // follows the stick every frame
  const shownMulRef = useRef(1); // last value handed to React
  const scale = baseScale * scaleMul;
  const hitSourceRef = useRef(null);
  const modelRef = useRef();
  const legendRef = useRef(); // holds the view switch, the one control in the scene
  const rayRef = useRef(null);
  const [presses, setPresses] = useState(0); // on the placed building: the status line then answers a press, and fades
  const handRef = useRef(null); // the hand that pressed last: with two controllers, its ray is the one shown and used
  const raycaster = useRef(new THREE.Raycaster());
  const [reticleMatrix, setReticleMatrix] = useState(null);
  const [anchorMatrix, setAnchorMatrix] = useState(null);

  const anchorRef = useRef(null);
  anchorRef.current = anchorMatrix;
  const reticleRef = useRef(null);
  reticleRef.current = reticleMatrix;

  /* --- hand the session to three.js and request a hit-test source --- */
  useEffect(() => {
    if (!session) return undefined;
    let cancelled = false;
    let localSource = null;

    gl.xr.enabled = true;
    gl.xr
      .setSession(session)
      .then(async () => {
        if (cancelled) return;
        onStatus('כוונו אל משטח ולחצו על ההדק כדי למקם את הבניין');
        const viewerSpace = await session.requestReferenceSpace('viewer');
        if (cancelled) return;
        localSource = await session.requestHitTestSource({ space: viewerSpace });
        if (cancelled) {
          localSource?.cancel?.();
          return;
        }
        hitSourceRef.current = localSource;
      })
      .catch((err) => {
        // AR-7: contained. The caller shows one line; the 2D Twin is untouched.
        onStatus(`לא ניתן להתחיל מפגש AR (${err?.name ?? 'שגיאה'})`);
      });

    return () => {
      cancelled = true;
      try {
        hitSourceRef.current?.cancel?.();
      } catch {
        /* the source dies with the session anyway */
      }
      hitSourceRef.current = null;
      localSource = null;
    };
  }, [session, gl, onStatus]);

  /* --- pick along the pointer ray, falling back to head gaze (AR-5) ---
     Returns { zone } (null when nothing was hit) or { view } for the switch. */
  const pick = useCallback(() => {
    const targets = [modelRef.current, legendRef.current].filter(Boolean);

    let origin;
    let dir;
    const ray = rayRef.current;
    if (ray) {
      origin = ray.origin.clone();
      dir = ray.dir.clone();
    } else {
      const xrCam = gl.xr.isPresenting && gl.xr.getCamera ? gl.xr.getCamera() : camera;
      origin = new THREE.Vector3();
      const quat = new THREE.Quaternion();
      xrCam.getWorldPosition(origin);
      xrCam.getWorldQuaternion(quat);
      dir = new THREE.Vector3(0, 0, -1).applyQuaternion(quat).normalize();
    }

    raycaster.current.set(origin, dir);
    const hits = raycaster.current.intersectObjects(targets, true);
    for (const hit of hits) {
      let obj = hit.object;
      while (obj && !obj.userData?.zoneId && !obj.userData?.viewSwitch) obj = obj.parent;
      if (obj?.userData?.viewSwitch) return { view: otherView(view) };
      if (obj?.userData?.zone) return { zone: obj.userData.zone };
    }
    return { zone: null };
  }, [gl, camera, view]);

  /* --- trigger: place first, then select (AR-2 then AR-5) --- */
  useEffect(() => {
    if (!session) return undefined;
    const onSelectEvent = (e) => {
      handRef.current = e?.inputSource?.handedness ?? null;
      rayRef.current = rayOf(e?.frame, e?.inputSource, gl.xr.getReferenceSpace?.()) ?? rayRef.current;
      if (!anchorRef.current) {
        if (reticleRef.current) {
          setAnchorMatrix(reticleRef.current.clone());
          meter?.mark('placed', performance.now());
          onPlaced(true);
          onStatus(STATUS_AFTER_PLACE);
        } else {
          onStatus('לא נמצא משטח. הביטו לאט על הרצפה או על השולחן');
        }
        return;
      }
      setPresses((n) => n + 1);
      const picked = pick();
      if (picked.view) {
        onView?.(picked.view);
        onStatus(switchedStatus(picked.view));
        return;
      }
      if (picked.zone) onSelect(picked.zone);
      onStatus(statusAfterPick(picked.zone, selected));
    };
    session.addEventListener('select', onSelectEvent);
    return () => session.removeEventListener('select', onSelectEvent);
  }, [session, gl, pick, meter, selected, onSelect, onView, onPlaced, onStatus]);

  /* --- per-frame: hit test while unplaced, pointer pose always --- */
  useFrame((_state, delta, frame) => {
    if (!frame) return;
    if (meter) {
      const now = performance.now();
      meter.mark('shown', now);
      meter.frame(now);
    }
    const refSpace = gl.xr.getReferenceSpace?.();
    if (!refSpace) return;

    // thumbstick resize, only once the building is placed. React state is
    // touched only on a visible change (>1%), not on every frame.
    if (anchorRef.current) {
      const next = nextScaleMul(scaleMulRef.current, thumbstickY(session.inputSources), delta);
      if (next !== scaleMulRef.current) {
        scaleMulRef.current = next;
        const atLimit = next === AR_SCALE_MIN || next === AR_SCALE_MAX;
        if (atLimit || Math.abs(next / shownMulRef.current - 1) > 0.01) {
          shownMulRef.current = next;
          setScaleMul(next);
        }
      }
    }

    // pointer pose (controller preferred, then anything else the device offers)
    let best = null;
    for (const src of session.inputSources ?? []) {
      const ray = rayOf(frame, src, refSpace);
      if (!ray) continue;
      const pointer = ray.mode === 'tracked-pointer';
      if (pointer && src.handedness === handRef.current) {
        best = ray;
        break;
      }
      if (!best || (pointer && best.mode !== 'tracked-pointer')) best = ray;
    }
    rayRef.current = best;

    if (anchorRef.current || !hitSourceRef.current) return;
    let results;
    try {
      results = frame.getHitTestResults(hitSourceRef.current);
    } catch {
      return;
    }
    if (!results?.length) return;
    const pose = results[0].getPose(refSpace);
    if (!pose) return;
    const hit = new THREE.Matrix4().fromArray(pose.transform.matrix);
    // Walls and ceilings cannot take the building (arPlacement.js).
    if (!isFloorLike(hit)) {
      setReticleMatrix(null);
      return;
    }
    const eye = new THREE.Vector3();
    (gl.xr.isPresenting && gl.xr.getCamera ? gl.xr.getCamera() : camera).getWorldPosition(eye);
    meter?.mark('surface', performance.now());
    setReticleMatrix(uprightAnchor(hit, eye));
  });

  /* --- where the in-scene panels hang, in world space --- */
  const anchorFrame = useMemo(() => {
    if (!anchorMatrix) return null;
    const xAxis = new THREE.Vector3().setFromMatrixColumn(anchorMatrix, 0).normalize();
    const yAxis = new THREE.Vector3().setFromMatrixColumn(anchorMatrix, 1).normalize();
    const zAxis = new THREE.Vector3().setFromMatrixColumn(anchorMatrix, 2).normalize();
    const toWorld = (local) =>
      new THREE.Vector3(local[0], local[1], local[2]).multiplyScalar(scale).applyMatrix4(anchorMatrix);
    return { xAxis, yAxis, zAxis, toWorld };
  }, [anchorMatrix, scale]);

  // What the zone card needs to find its side, wherever the user walks (arCardPlace.js).
  const cardPlace = useMemo(() => {
    if (!anchorFrame || !selected) return null;
    const box = zoneBoxes(spec, zones ?? undefined).find((b) => b.zone.id === selected.id);
    if (!box) return null;
    const widest = Math.max(...Array.from({ length: spec.floors }, (_, f) => widthAt(spec, f)));
    return {
      center: anchorFrame.toWorld([0, box.position[1], 0]),
      xAxis: anchorFrame.xAxis,
      zAxis: anchorFrame.zAxis,
      halfW: (widest * scale) / 2,
      halfD: (spec.depth * scale) / 2,
      offset: box.position[0] * scale,
    };
  }, [anchorFrame, selected, spec, zones, scale]);

  const shownZones = useMemo(() => zones ?? zonesFor(spec), [zones, spec]);

  const legendPos = useMemo(() => {
    if (!anchorFrame) return null;
    const H = spec.floors * spec.floorHeight;
    return anchorFrame.toWorld([0, H, 0]).addScaledVector(anchorFrame.yAxis, 0.14);
  }, [anchorFrame, spec]);

  return (
    <>
      <ambientLight intensity={0.9} />
      <directionalLight position={[3, 6, 2]} intensity={1.1} />

      <Reticle visible={!anchorMatrix} matrix={reticleMatrix} />
      <PointerRay rayRef={rayRef} visible={!!anchorMatrix} />

      <group ref={modelRef}>
        <ARModel
          spec={spec}
          zones={zones}
          view={view}
          anchorMatrix={anchorMatrix}
          scale={scale}
          selectedId={selected?.id ?? null}
          onSelect={onSelect}
        />
      </group>

      <Legend3D ref={legendRef} position={legendPos} view={view} zones={shownZones} canSwitch={!!onView} />
      <ZonePanel3D zone={selected} view={view} place={cardPlace} />
      <StatusLine3D text={status} stamp={presses} fadeAfter={presses > 0 ? STATUS_ANSWER_S : null} />
    </>
  );
}

export default function ARScene(props) {
  return (
    <Canvas
      gl={{ alpha: true, antialias: true, powerPreference: 'high-performance' }}
      camera={{ fov: 55, near: 0.01, far: 40 }}
      style={{ position: 'absolute', inset: 0, background: 'transparent' }}
    >
      <XRRuntime {...props} />
    </Canvas>
  );
}
