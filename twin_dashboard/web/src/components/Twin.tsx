// three.js digital twin of the scene manifest, with live robots and camera frustums.
// Everything is drawn in the manifest's map frame (metres, z up); the three.js cameras use up = +z.

import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { Edges, Html, Line, OrbitControls, OrthographicCamera, PerspectiveCamera } from "@react-three/drei";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { URDFRobot } from "urdf-loader";
import { sendCommand } from "../lib/api";
import { fillColor, pretty, slotsOnLevel } from "../lib/format";
import { buildD1Arm, buildScoutKit, buildTote } from "../lib/payloads";
import { cloneRobot, KNOWN_MODELS, loadRobotModel } from "../lib/robotModels";
import { setState, useStore } from "../lib/store";
import type { CameraSpec, InventoryItem, Manifest, Robot, Shelf } from "../lib/types";
import { TargetIcon } from "./Icons";

type ViewMode = "orbit" | "top";

interface TwinProps {
  /** Hide the command bar and layer toggles, for embedding as a small map. */
  compact?: boolean;
  initialView?: ViewMode;
}

export function Twin({ compact = false, initialView = "orbit" }: TwinProps) {
  const manifest = useStore((s) => s.manifest);
  const [view, setView] = useState<ViewMode>(initialView);
  const [labels, setLabels] = useState(!compact);
  const [frustums, setFrustums] = useState(true);
  const [stockColors, setStockColors] = useState(true);
  if (!manifest) return <div className="grid h-full place-items-center text-slate-500">Loading scene…</div>;
  return (
    <div className="relative h-full w-full overflow-hidden rounded-xl">
      <Canvas dpr={[1, 2]} gl={{ antialias: true }} shadows={false}>
        <color attach="background" args={["#060a13"]} />
        <fog attach="fog" args={["#060a13", 45, 90]} />
        <SceneContent manifest={manifest} view={view} labels={labels} frustums={frustums} stockColors={stockColors} />
      </Canvas>
      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between p-3">
        <div className="pointer-events-auto flex gap-1 rounded-lg bg-ink-950/70 p-1 backdrop-blur">
          {(["orbit", "top"] as const).map((v) => (
            <button key={v} className={`btn ${view === v ? "btn-active" : ""}`} onClick={() => setView(v)}>
              {v === "orbit" ? "3D Orbit" : "Top-down"}
            </button>
          ))}
        </div>
        {!compact && (
          <div className="pointer-events-auto flex gap-1 rounded-lg bg-ink-950/70 p-1 backdrop-blur">
            <Toggle on={labels} set={setLabels}>Labels</Toggle>
            <Toggle on={frustums} set={setFrustums}>Camera FOV</Toggle>
            <Toggle on={stockColors} set={setStockColors}>Stock heatmap</Toggle>
          </div>
        )}
      </div>
      {!compact && <CommandBar />}
      {stockColors && <Legend compact={compact} />}
    </div>
  );
}

function Toggle({ on, set, children }: { on: boolean; set: (v: boolean) => void; children: React.ReactNode }) {
  return <button className={`btn ${on ? "btn-active" : ""}`} onClick={() => set(!on)}>{children}</button>;
}

function Legend({ compact }: { compact: boolean }) {
  const stops = [1, 0.75, 0.6, 0.45, 0.2];
  return (
    <div className={`pointer-events-none absolute right-3 ${compact ? "bottom-3" : "bottom-16"} flex items-center gap-2 rounded-lg bg-ink-950/70 px-2.5 py-1.5 text-[10px] text-slate-400 backdrop-blur`}>
      <span className="uppercase tracking-wider">Shelf stock</span>
      {stops.map((f) => <span key={f} className="h-2 w-5 rounded-sm" style={{ background: fillColor(f) }} />)}
      <span className="ml-1 flex items-center gap-1"><span className="h-2 w-2 rounded-sm bg-rose-500 shadow-[0_0_6px_#f43f5e]" />empty slot</span>
    </div>
  );
}

function CommandBar() {
  const robots = useStore((s) => s.robots);
  const selected = useStore((s) => s.selectedRobot);
  const r = selected ? robots[selected] : null;
  return (
    <div className="absolute inset-x-3 bottom-3 flex items-center gap-3 rounded-lg border border-slate-500/10 bg-ink-950/75 px-3 py-2 backdrop-blur">
      <TargetIcon className="h-4 w-4 text-accent" />
      {r ? (
        <>
          <span className="text-xs text-slate-300">
            Click the floor to send <b className="text-white">{r.name}</b> to a goal
          </span>
          <div className="ml-auto flex gap-1.5">
            <button className="btn" onClick={() => sendCommand(r.id, { type: "patrol" })}>Patrol aisles</button>
            <button className="btn" onClick={() => sendCommand(r.id, { type: "dock" })}>Dock</button>
            <button className="btn hover:!border-rose-400/60 hover:!text-rose-300" onClick={() => sendCommand(r.id, { type: "stop" })}>Stop</button>
          </div>
        </>
      ) : (
        <span className="text-xs text-slate-400">Select a robot in the fleet panel or the twin to command it</span>
      )}
    </div>
  );
}

// ---- scene -----------------------------------------------------------------------

function sceneBounds(m: Manifest) {
  const [x0, y0] = m.bounds.min, [x1, y1] = m.bounds.max;
  return { x0, y0, x1, y1, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, w: x1 - x0, h: y1 - y0 };
}

function SceneContent(p: { manifest: Manifest; view: ViewMode; labels: boolean; frustums: boolean; stockColors: boolean }) {
  const b = sceneBounds(p.manifest);
  return (
    <>
      <CameraRig manifest={p.manifest} view={p.view} />
      <ambientLight intensity={0.55} />
      <hemisphereLight args={["#bfdbfe", "#0b1220", 0.6]} />
      <directionalLight position={[b.cx - 10, b.cy - 14, 30]} intensity={1.2} />
      <Floor manifest={p.manifest} />
      <Walls manifest={p.manifest} />
      <Aisles manifest={p.manifest} labels={p.labels} />
      <Shelves manifest={p.manifest} stockColors={p.stockColors} solid={p.view === "top"} />
      <Slots manifest={p.manifest} />
      {p.manifest.cameras.map((c) => <CameraMarker key={c.id} cam={c} frustum={p.frustums} label={p.labels} />)}
      <Robots labels />
      <PendingGoal />
    </>
  );
}

function CameraRig({ manifest, view }: { manifest: Manifest; view: ViewMode }) {
  const b = sceneBounds(manifest);
  const target = useMemo(() => new THREE.Vector3(b.cx, b.cy, 0), [b.cx, b.cy]);
  if (view === "top") {
    return (
      <>
        <OrthographicCamera makeDefault position={[b.cx, b.cy, 60]} up={[0, 1, 0]} zoom={26} near={0.1} far={200} />
        <OrbitControls key="top" target={target} enableRotate={false} screenSpacePanning makeDefault />
        <FitTop w={b.w} h={b.h} />
      </>
    );
  }
  const d = Math.max(b.w, b.h);
  return (
    <>
      <PerspectiveCamera makeDefault position={[b.cx - d * 0.1, b.cy - d * 0.72, d * 0.58]} up={[0, 0, 1]} fov={42} near={0.1} far={300} />
      <OrbitControls key="orbit" target={target} maxPolarAngle={Math.PI * 0.47} minDistance={1.2} maxDistance={d * 3}
                     enableDamping dampingFactor={0.08} makeDefault />
      <FollowCam />
    </>
  );
}

/** Scene objects of the robot markers, by robot id, so the follow camera can track them. */
const robotObjects = new Map<string, THREE.Object3D>();

/**
 * While a robot is followed, the orbit target rides on that robot and the camera moves with it,
 * so the operator can still orbit around it. Starting to follow jumps to a view from just behind
 * the robot and slightly to one side, which keeps the camera inside a narrow aisle.
 */
function FollowCam() {
  const follow = useStore((s) => s.followRobot);
  const { camera, controls } = useThree() as unknown as { camera: THREE.Camera; controls: { target: THREE.Vector3; update(): void } | null };
  const last = useRef<THREE.Vector3 | null>(null);
  useEffect(() => {
    last.current = null;
  }, [follow]);
  useFrame(() => {
    const obj = follow ? robotObjects.get(follow) : null;
    if (!obj || !controls) return;
    const p = obj.position.clone().setZ(0.45);
    if (!last.current) {
      const yaw = obj.rotation.z;
      const a = yaw + Math.PI - 0.25;
      const off = new THREE.Vector3(Math.cos(a) * 2.2, Math.sin(a) * 2.2, 1.45);
      camera.position.copy(p).add(off);
      controls.target.copy(p);
    } else {
      const delta = p.clone().sub(last.current);
      camera.position.add(delta);
      controls.target.add(delta);
    }
    last.current = p;
    controls.update();
  });
  return null;
}

/** Set the orthographic zoom so the whole scene bounds fit the canvas, with a small margin. */
function FitTop({ w, h }: { w: number; h: number }) {
  const { camera, size } = useThree();
  useEffect(() => {
    camera.zoom = Math.min(size.width / (w + 3), size.height / (h + 3));
    camera.updateProjectionMatrix();
  }, [camera, size.width, size.height, w, h]);
  return null;
}

function Floor({ manifest }: { manifest: Manifest }) {
  const b = sceneBounds(manifest);
  const cursor = useRef<THREE.Group>(null);
  const selectedRobot = useStore((s) => s.selectedRobot);
  const grid = useMemo(() => {
    const pts: number[] = [];
    for (let x = Math.ceil(b.x0); x <= b.x1; x++) pts.push(x, b.y0, 0.004, x, b.y1, 0.004);
    for (let y = Math.ceil(b.y0); y <= b.y1; y++) pts.push(b.x0, y, 0.004, b.x1, y, 0.004);
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    return g;
  }, [b.x0, b.x1, b.y0, b.y1]);

  const onClick = (e: ThreeEvent<MouseEvent>) => {
    if (e.delta > 5 || !selectedRobot) return; // a drag that orbits the view is not a click
    e.stopPropagation();
    const { x, y } = e.point;
    setState({ pendingGoal: { robot: selectedRobot, x, y, t: Date.now() } });
    sendCommand(selectedRobot, { type: "go_to", x: +x.toFixed(2), y: +y.toFixed(2) });
  };
  const onMove = (e: ThreeEvent<PointerEvent>) => {
    if (cursor.current) {
      cursor.current.visible = !!selectedRobot;
      cursor.current.position.set(e.point.x, e.point.y, 0.02);
    }
  };
  return (
    <group>
      <mesh position={[b.cx, b.cy, 0]} onClick={onClick} onPointerMove={onMove}
            onPointerOut={() => cursor.current && (cursor.current.visible = false)}>
        <planeGeometry args={[b.w, b.h]} />
        <meshStandardMaterial color="#0e1626" roughness={0.95} />
      </mesh>
      <lineSegments geometry={grid}>
        <lineBasicMaterial color="#1e2b45" transparent opacity={0.7} />
      </lineSegments>
      <mesh position={[b.cx, b.cy, -0.02]}>
        <planeGeometry args={[b.w + 60, b.h + 60]} />
        <meshBasicMaterial color="#070b14" />
      </mesh>
      <group ref={cursor} visible={false}>
        <mesh><ringGeometry args={[0.28, 0.36, 40]} /><meshBasicMaterial color="#38bdf8" transparent opacity={0.9} /></mesh>
        <mesh><circleGeometry args={[0.08, 20]} /><meshBasicMaterial color="#38bdf8" /></mesh>
      </group>
    </group>
  );
}

function Walls({ manifest }: { manifest: Manifest }) {
  return (
    <group>
      {manifest.walls.map((w) => {
        const [x0, y0] = w.start, [x1, y1] = w.end;
        const len = Math.hypot(x1 - x0, y1 - y0);
        const h = Math.min(w.height, 2.2); // walls are cut down so the interior stays visible from orbit
        return (
          <mesh key={w.id} position={[(x0 + x1) / 2, (y0 + y1) / 2, h / 2]} rotation={[0, 0, Math.atan2(y1 - y0, x1 - x0)]}>
            <boxGeometry args={[len, 0.14, h]} />
            <meshStandardMaterial color="#334155" transparent opacity={0.55} />
            <Edges color="#64748b" />
          </mesh>
        );
      })}
    </group>
  );
}

function Aisles({ manifest, labels }: { manifest: Manifest; labels: boolean }) {
  const summary = useStore((s) => s.summary);
  return (
    <group>
      {[...manifest.aisles, ...(manifest.endcaps ?? [])].map((a) => {
        const shape = new THREE.Shape(a.polygon.map(([x, y]) => new THREE.Vector2(x, y)));
        const cx = a.polygon.reduce((s, p) => s + p[0], 0) / a.polygon.length;
        const cy = a.polygon.reduce((s, p) => s + p[1], 0) / a.polygon.length;
        const st = summary?.aisles.find((x) => x.id === a.id);
        return (
          <group key={a.id}>
            <mesh position={[0, 0, 0.006]} raycast={() => null}>
              <shapeGeometry args={[shape]} />
              <meshBasicMaterial color="#38bdf8" transparent opacity={0.05} />
            </mesh>
            {labels && (
              <Html position={[cx, cy, 0.05]} center zIndexRange={[10, 0]} style={{ pointerEvents: "none" }}>
                <div className="whitespace-nowrap rounded-md border border-sky-400/20 bg-ink-950/80 px-2 py-0.5 text-[11px] font-semibold text-sky-200 shadow-lg">
                  {a.id} <span className="font-normal text-slate-400">· {pretty(a.category)}</span>
                  {st && <span className="ml-1.5 mono" style={{ color: fillColor(st.fill) }}>{Math.round(st.fill * 100)}%</span>}
                </div>
              </Html>
            )}
          </group>
        );
      })}
    </group>
  );
}

/** Shelf boxes coloured by stock fill. solid makes them more opaque, which reads better from straight above. */
function Shelves({ manifest, stockColors, solid }: { manifest: Manifest; stockColors: boolean; solid: boolean }) {
  const summary = useStore((s) => s.summary);
  const highlight = useStore((s) => s.highlightShelf);
  return (
    <group>
      {manifest.shelves.map((sh) => (
        <ShelfMesh key={sh.id} shelf={sh} fill={summary?.shelves[sh.id]?.fill ?? 1}
                   stockColors={stockColors} highlighted={highlight === sh.id} opacity={solid ? 0.6 : 0.28} />
      ))}
    </group>
  );
}

function ShelfMesh({ shelf, fill, stockColors, highlighted, opacity }:
  { shelf: Shelf; fill: number; stockColors: boolean; highlighted: boolean; opacity: number }) {
  const [hover, setHover] = useState(false);
  const [x, y, z] = shelf.pose.position;
  const [l, w, h] = shelf.size;
  const color = stockColors ? fillColor(fill) : "#94a3b8";
  return (
    <group position={[x, y, z]} rotation={[0, 0, shelf.pose.yaw - Math.PI / 2]}>
      <mesh position={[0, 0, h / 2]}
            onPointerOver={(e) => { e.stopPropagation(); setHover(true); }}
            onPointerOut={() => setHover(false)}
            onClick={(e) => { if (e.delta > 5) return; e.stopPropagation(); setState({ highlightShelf: highlighted ? null : shelf.id }); }}>
        <boxGeometry args={[l, w, h]} />
        <meshStandardMaterial color={color} transparent opacity={opacity} emissive={color}
                              emissiveIntensity={highlighted || hover ? 0.55 : 0.12} depthWrite={false} />
        <Edges color={highlighted ? "#ffffff" : color} />
      </mesh>
      {(hover || highlighted) && (
        <Html position={[0, 0, h + 0.4]} center zIndexRange={[15, 0]} style={{ pointerEvents: "none" }}>
          <div className="whitespace-nowrap rounded-md border border-white/10 bg-ink-950/90 px-2 py-1 text-[11px] text-slate-200 shadow-xl">
            <b>{shelf.id}</b> · stock <span className="mono" style={{ color }}>{Math.round(fill * 100)}%</span>
          </div>
        </Html>
      )}
    </group>
  );
}

const _m = new THREE.Matrix4();
const _q = new THREE.Quaternion();
const _s = new THREE.Vector3();
const _p = new THREE.Vector3();
const _c = new THREE.Color();
const _z = new THREE.Vector3(0, 0, 1);

/** Clear height of a 1-based shelf level: up to the next board, or to the shelf top. */
function levelHeight(sh: Shelf, level: number): number {
  const hs = sh.level_heights;
  if (!hs?.length) return (sh.size[2] - 0.1) / Math.max(1, sh.levels);
  const bottom = hs[Math.min(level - 1, hs.length - 1)];
  const top = level < hs.length ? hs[level] : sh.size[2];
  return Math.max(0.05, top - bottom);
}

/** One small box per inventory slot; empty slots glow red. Drawn as a single instanced mesh. */
function Slots({ manifest }: { manifest: Manifest }) {
  const inventory = useStore((s) => s.inventory);
  const ref = useRef<THREE.InstancedMesh>(null);
  const shelves = useMemo(() => new Map(manifest.shelves.map((s) => [s.id, s])), [manifest]);
  useEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    inventory.forEach((it: InventoryItem, i: number) => {
      const sh = shelves.get(it.shelf_id);
      const len = sh ? sh.size[0] / slotsOnLevel(sh.slots_per_level, it.level) : 0.3;
      const lvl = sh ? levelHeight(sh, it.level) : 0.35;
      // Box local x runs along the shelf, so the box turns by yaw - 90 degrees.
      _q.setFromAxisAngle(_z, (sh?.pose.yaw ?? Math.PI / 2) - Math.PI / 2);
      _p.set(it.position[0], it.position[1], it.position[2] + lvl * 0.3);
      _s.set(len * 0.8, 0.1, lvl * 0.6);
      _m.compose(_p, _q, _s);
      mesh.setMatrixAt(i, _m);
      mesh.setColorAt(i, it.empty ? _c.set("#f43f5e") : _c.set("#64748b").lerp(new THREE.Color(productColor(it.sku)), 0.55));
    });
    mesh.count = inventory.length;
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, [inventory, shelves]);
  if (!inventory.length) return null;
  return (
    <instancedMesh key={inventory.length} ref={ref} args={[undefined, undefined, inventory.length]} raycast={() => null}>
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial toneMapped={false} emissive="#200008" />
    </instancedMesh>
  );
}

function productColor(sku: string): string {
  let h = 0;
  for (let i = 0; i < sku.length; i++) h = (h * 31 + sku.charCodeAt(i)) >>> 0;
  return `hsl(${h % 360}, 55%, 55%)`;
}

// ---- cameras -----------------------------------------------------------------------

function CameraMarker({ cam, frustum, label }: { cam: CameraSpec; frustum: boolean; label: boolean }) {
  const selected = useStore((s) => s.selectedCamera === cam.id);
  const alerting = useStore((s) => s.events[0]?.camera_id === cam.id && Date.now() / 1000 - s.events[0].t < 8);
  const quat = useMemo(() => new THREE.Quaternion(...cam.pose.quat_xyzw), [cam]);
  const { lines, tris } = useMemo(() => frustumGeometry(cam, 3.2), [cam]);
  const color = selected ? "#38bdf8" : alerting ? "#fbbf24" : "#94a3b8";
  const select = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    setState((s) => ({ selectedCamera: s.selectedCamera === cam.id ? null : cam.id }));
  };
  return (
    <group position={cam.pose.position} quaternion={quat}>
      <mesh onClick={select}>
        <boxGeometry args={[0.34, 0.18, 0.18]} />
        <meshStandardMaterial color={selected ? "#38bdf8" : "#e2e8f0"} emissive={color} emissiveIntensity={selected ? 0.8 : 0.15} />
      </mesh>
      {(frustum || selected) && (
        <lineSegments geometry={lines}>
          <lineBasicMaterial color={color} transparent opacity={selected ? 1 : 0.4} />
        </lineSegments>
      )}
      {selected && (
        <mesh geometry={tris} raycast={() => null}>
          <meshBasicMaterial color="#38bdf8" transparent opacity={0.12} side={THREE.DoubleSide} depthWrite={false} />
        </mesh>
      )}
      {label && (
        <Html position={[0, 0, 0.35]} center zIndexRange={[12, 0]}>
          <button onClick={() => setState((s) => ({ selectedCamera: s.selectedCamera === cam.id ? null : cam.id }))}
                  className={`flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] font-semibold transition ${selected ? "bg-sky-400 text-ink-950" : alerting ? "bg-amber-400 text-ink-950" : "bg-ink-950/80 text-slate-300 hover:text-white"}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${selected ? "bg-ink-950" : "bg-rose-500 rec-dot"}`} />
            {cam.name}
          </button>
        </Html>
      )}
    </group>
  );
}

/** Frustum outline (apex at the camera, far rectangle at depth d along body +x) and its side faces. */
function frustumGeometry(cam: CameraSpec, d: number) {
  const th = Math.tan((cam.hfov_deg * Math.PI) / 360);
  const tv = th * (cam.height / cam.width);
  const c = [[d, d * th, d * tv], [d, -d * th, d * tv], [d, -d * th, -d * tv], [d, d * th, -d * tv]];
  const seg: number[] = [];
  for (let i = 0; i < 4; i++) seg.push(0, 0, 0, ...c[i], ...c[i], ...c[(i + 1) % 4]);
  const lines = new THREE.BufferGeometry();
  lines.setAttribute("position", new THREE.Float32BufferAttribute(seg, 3));
  const tri: number[] = [];
  for (let i = 0; i < 4; i++) tri.push(0, 0, 0, ...c[i], ...c[(i + 1) % 4]);
  const tris = new THREE.BufferGeometry();
  tris.setAttribute("position", new THREE.Float32BufferAttribute(tri, 3));
  return { lines, tris };
}

// ---- robots ------------------------------------------------------------------------

function Robots({ labels }: { labels: boolean }) {
  const robots = useStore((s) => s.robots);
  return <group>{Object.values(robots).filter((r) => r.pose).map((r) => <RobotMarker key={r.id} robot={r} label={labels} />)}</group>;
}

function RobotMarker({ robot, label }: { robot: Robot; label: boolean }) {
  const group = useRef<THREE.Group>(null);
  const ring = useRef<THREE.Mesh>(null);
  const selected = useStore((s) => s.selectedRobot === robot.id);
  const pose = robot.pose!;
  const offline = robot.status === "offline";
  useEffect(() => {
    const g = group.current;
    if (g) robotObjects.set(robot.id, g);
    return () => { robotObjects.delete(robot.id); };
  }, [robot.id]);

  // Ease the marker toward the latest pose so 20 Hz updates look smooth on screen.
  useFrame((_, dt) => {
    const g = group.current;
    if (!g) return;
    const k = 1 - Math.exp(-dt * 12);
    g.position.x += (pose.x - g.position.x) * k;
    g.position.y += (pose.y - g.position.y) * k;
    let dy = pose.yaw - g.rotation.z;
    dy = Math.atan2(Math.sin(dy), Math.cos(dy));
    g.rotation.z += dy * k;
    if (ring.current) {
      const t = (performance.now() / 1400) % 1;
      ring.current.scale.setScalar(1 + t * 1.6);
      (ring.current.material as THREE.MeshBasicMaterial).opacity = 0.6 * (1 - t);
    }
  });
  const select = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    setState((s) => ({ selectedRobot: s.selectedRobot === robot.id ? null : robot.id }));
  };
  const path = robot.path && robot.path.length ? [[pose.x, pose.y, 0.05], ...robot.path.map(([x, y]) => [x, y, 0.05])] as [number, number, number][] : null;
  return (
    <>
      {path && <Line points={path} color={robot.color} lineWidth={2} dashed dashSize={0.25} gapSize={0.15} transparent opacity={0.85} />}
      {robot.goal && (
        <mesh position={[robot.goal[0], robot.goal[1], 0.03]}>
          <ringGeometry args={[0.22, 0.32, 32]} />
          <meshBasicMaterial color={robot.color} transparent opacity={0.9} />
        </mesh>
      )}
      <group ref={group} position={[pose.x, pose.y, 0]} rotation={[0, 0, pose.yaw]} onClick={select}>
        <mesh ref={ring} position={[0, 0, 0.02]}>
          <ringGeometry args={[0.45, 0.52, 48]} />
          <meshBasicMaterial color={robot.color} transparent opacity={0.5} />
        </mesh>
        <mesh position={[0, 0, 0.015]}>
          <circleGeometry args={[selected ? 0.62 : 0.5, 48]} />
          <meshBasicMaterial color={robot.color} transparent opacity={selected ? 0.3 : 0.14} />
        </mesh>
        <RobotBody robot={robot} />
        {/* Invisible hit box: clicks select the robot without ray-casting the detailed mesh. */}
        <mesh position={[0, 0, robot.kind === "humanoid" ? 0.65 : 0.3]} visible={false}>
          <boxGeometry args={robot.kind === "humanoid" ? [0.45, 0.6, 1.3] : [0.75, 0.45, 0.6]} />
        </mesh>
        {label && (
          <Html position={[0, 0, robot.kind === "humanoid" ? 1.7 : 1.1]} center zIndexRange={[14, 0]}>
            <button onClick={() => setState((s) => ({ selectedRobot: s.selectedRobot === robot.id ? null : robot.id }))}
                    className={`whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold shadow-lg transition ${selected ? "border-white/70 text-ink-950" : "border-white/10 text-white"}`}
                    style={{ background: selected ? robot.color : "rgba(5,8,15,.82)" }}>
              <span className="mr-1 inline-block h-1.5 w-1.5 rounded-full align-middle" style={{ background: offline ? "#f43f5e" : robot.color }} />
              {robot.name}
            </button>
          </Html>
        )}
      </group>
    </>
  );
}

/**
 * The robot's URDF model when its model is known and loads, with its payload on the base link;
 * a simple stand-in shape otherwise. Joint states drive both the robot and an articulated payload.
 */
function RobotBody({ robot }: { robot: Robot }) {
  const [model, setModel] = useState<{ obj: URDFRobot; base: number } | null>(null);
  const [arm, setArm] = useState<URDFRobot | null>(null);
  const spin = useRef<THREE.Object3D | null>(null);
  const joints = useRef<Record<string, number>>({});
  joints.current = robot.joints ?? {};
  useEffect(() => {
    if (!KNOWN_MODELS.has(robot.model)) return;
    let live = true;
    loadRobotModel(robot.model)
      .then((m) => live && setModel({ obj: cloneRobot(m), base: m.baseHeight }))
      .catch((e) => console.warn(`robot model ${robot.model}:`, e));
    return () => { live = false; };
  }, [robot.model]);
  // Mount the payload on the base link: the root link of the URDF (base on the Go2).
  useEffect(() => {
    const base = model ? Object.values(model.obj.links).find((l) => l.parent === model.obj) ?? model.obj : null;
    if (!base) return;
    let live = true;
    let mounted: THREE.Object3D | null = null;
    const mount = (o: THREE.Object3D) => { mounted = o; base.add(o); spin.current = o.getObjectByName("lidar_spin") ?? null; };
    if (robot.payload === "scout_360") mount(buildScoutKit());
    else if (robot.payload === "tote") mount(buildTote());
    else if (robot.payload === "d1_arm") {
      buildD1Arm().then((a) => { if (live) { mount(a); setArm(a); } }).catch((e) => console.warn("D1 arm:", e));
    }
    return () => {
      live = false;
      if (mounted) base.remove(mounted);
      spin.current = null;
      setArm(null);
    };
  }, [model, robot.payload]);
  // Joint angles ease toward the latest joint state each frame, so 20 Hz samples animate smoothly.
  useFrame((_, dt) => {
    if (!model) return;
    const k = 1 - Math.exp(-dt * 18);
    for (const [name, target] of Object.entries(joints.current)) {
      const j = model.obj.joints[name] ?? arm?.joints[name];
      if (!j) continue;
      const cur = Number(j.jointValue[0] ?? 0);
      j.setJointValue(cur + (target - cur) * k);
    }
    if (spin.current) spin.current.rotation.z += dt * 2 * Math.PI * 1.5; // the lidar head turns at 1.5 rev/s
  });
  if (model) return <primitive object={model.obj} position={[0, 0, model.base]} />;
  if (robot.kind === "mobile_manipulator") return <ManipulatorBody color={robot.color} />;
  if (robot.kind === "humanoid") return <HumanoidBody color={robot.color} />;
  return <QuadrupedBody color={robot.color} />;
}

function HumanoidBody({ color }: { color: string }) {
  return (
    <group>
      {[0.1, -0.1].map((y) => (
        <mesh key={y} position={[0, y, 0.33]}><boxGeometry args={[0.12, 0.12, 0.66]} /><meshStandardMaterial color="#cbd5e1" /></mesh>
      ))}
      <mesh position={[0, 0, 0.95]}><boxGeometry args={[0.2, 0.36, 0.42]} /><meshStandardMaterial color={color} /></mesh>
      <mesh position={[0, 0, 1.28]}><boxGeometry args={[0.16, 0.16, 0.18]} /><meshStandardMaterial color="#111827" /></mesh>
    </group>
  );
}

function QuadrupedBody({ color }: { color: string }) {
  const legs: [number, number][] = [[0.24, 0.14], [0.24, -0.14], [-0.24, 0.14], [-0.24, -0.14]];
  return (
    <group>
      <mesh position={[0, 0, 0.36]}><boxGeometry args={[0.7, 0.3, 0.16]} /><meshStandardMaterial color={color} metalness={0.3} roughness={0.4} /></mesh>
      <mesh position={[0.38, 0, 0.38]}><boxGeometry args={[0.12, 0.2, 0.12]} /><meshStandardMaterial color="#111827" /></mesh>
      {legs.map(([x, y], i) => (
        <mesh key={i} position={[x, y, 0.15]} rotation={[Math.PI / 2, 0, 0]}><cylinderGeometry args={[0.035, 0.03, 0.3, 8]} /><meshStandardMaterial color="#1f2937" /></mesh>
      ))}
    </group>
  );
}

function ManipulatorBody({ color }: { color: string }) {
  return (
    <group>
      <mesh position={[0, 0, 0.2]}><boxGeometry args={[0.75, 0.55, 0.3]} /><meshStandardMaterial color={color} metalness={0.3} roughness={0.4} /></mesh>
      <mesh position={[0, 0, 0.75]} rotation={[Math.PI / 2, 0, 0]}><cylinderGeometry args={[0.06, 0.06, 0.8, 12]} /><meshStandardMaterial color="#e2e8f0" /></mesh>
      <mesh position={[0.22, 0, 1.1]} rotation={[0, 0, 0]}><boxGeometry args={[0.5, 0.08, 0.08]} /><meshStandardMaterial color="#cbd5e1" /></mesh>
    </group>
  );
}

function PendingGoal() {
  const goal = useStore((s) => s.pendingGoal);
  const ref = useRef<THREE.Mesh>(null);
  useFrame(() => {
    if (!ref.current || !goal) return;
    const age = (Date.now() - goal.t) / 1000;
    ref.current.visible = age < 1.2;
    ref.current.scale.setScalar(0.4 + age * 1.5);
    (ref.current.material as THREE.MeshBasicMaterial).opacity = Math.max(0, 1 - age / 1.2);
  });
  if (!goal) return null;
  return (
    <mesh ref={ref} position={[goal.x, goal.y, 0.04]}>
      <ringGeometry args={[0.3, 0.38, 48]} />
      <meshBasicMaterial color="#38bdf8" transparent />
    </mesh>
  );
}
