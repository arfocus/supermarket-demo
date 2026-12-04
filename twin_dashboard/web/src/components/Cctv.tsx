// CCTV wall: live tiles styled like a security monitor, plus an enlarged single-camera view.

import { useEffect, useRef, useState } from "react";
import { cameraStream } from "../lib/api";
import { setState, useStore } from "../lib/store";
import type { CameraSpec } from "../lib/types";
import { CameraIcon, CloseIcon } from "./Icons";

/** A tile shows NO SIGNAL after this long without a frame. Wi-Fi links deliver frames in bursts. */
const NO_SIGNAL_MS = 5000;

/**
 * One live feed. Frames are written straight into the <img> element, so a
 * new frame does not re-render React. Shows NO SIGNAL when frames stop for NO_SIGNAL_MS.
 */
export function CameraFeed({ camId, fps, className = "", contain = false }:
  { camId: string; fps: number; className?: string; contain?: boolean }) {
  const img = useRef<HTMLImageElement>(null);
  const [live, setLive] = useState(false);
  const lastFrame = useRef(0);
  useEffect(() => {
    const stop = cameraStream.watch(camId, fps, (url) => {
      if (img.current) img.current.src = url;
      lastFrame.current = Date.now();
      setLive(true);
    });
    const timer = setInterval(() => setLive(Date.now() - lastFrame.current < NO_SIGNAL_MS), 1000);
    return () => { stop(); clearInterval(timer); };
  }, [camId, fps]);
  return (
    <div className={`relative h-full w-full bg-black ${className}`}>
      <img ref={img} alt="" className={`h-full w-full ${contain ? "object-contain" : "object-cover"} transition-opacity ${live ? "opacity-100" : "opacity-0"}`} />
      {!live && (
        <div className="absolute inset-0 grid place-items-center bg-[repeating-linear-gradient(45deg,#0b0f19_0_10px,#0d1322_10px_20px)]">
          <span className="mono text-[11px] tracking-[0.3em] text-slate-500">NO SIGNAL</span>
        </div>
      )}
    </div>
  );
}

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/** LIVE (red, blinking) for simulator feeds, MOCK (violet) for the built-in renderer. */
function FeedBadge() {
  const mock = useStore((s) => s.source === "mock");
  return mock ? (
    <span className="rounded bg-violet-500/80 px-1 font-bold tracking-wide text-white">MOCK</span>
  ) : (
    <span className="flex items-center gap-1 font-bold text-rose-400">
      <span className="rec-dot h-1.5 w-1.5 rounded-full bg-rose-500 shadow-[0_0_6px_#f43f5e]" />LIVE
    </span>
  );
}

/** A feed with the monitor overlay: index, name, REC dot and clock. Click selects, double-click enlarges. */
export function CameraTile({ cam, index, fps = 4, dense = false, fill = false }:
  { cam: CameraSpec; index: number; fps?: number; dense?: boolean; fill?: boolean }) {
  const selected = useStore((s) => s.selectedCamera === cam.id);
  const alert = useStore((s) => s.events.find((e) => e.camera_id === cam.id && Date.now() / 1000 - e.t < 8));
  const now = useNow();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selected]);
  return (
    <div ref={ref}
         onClick={() => setState((s) => ({ selectedCamera: s.selectedCamera === cam.id ? null : cam.id }))}
         onDoubleClick={() => setState({ enlargedCamera: cam.id, selectedCamera: cam.id })}
         data-camera-tile={cam.id}
         className={`group scanlines relative ${fill ? "h-full min-h-0" : "aspect-video"} cursor-pointer overflow-hidden rounded-lg border transition ${selected ? "border-accent shadow-glow" : alert ? "border-amber-400/80" : "border-white/5 hover:border-white/20"}`}>
      <CameraFeed camId={cam.id} fps={fps} contain={fill} />
      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-center justify-between gap-2 bg-gradient-to-b from-black/75 to-transparent px-2 py-1.5">
        <span className={`mono truncate font-semibold text-white/90 ${dense ? "text-[10px]" : "text-[11px]"}`}>
          <span className="text-white/50">CAM {String(index + 1).padStart(2, "0")}</span> · {cam.name.toUpperCase()}
        </span>
        <span className="flex shrink-0 items-center gap-2 mono text-[10px]">
          {!dense && <span className="text-white/75">{now.toLocaleTimeString([], { hour12: false })}</span>}
          <FeedBadge />
        </span>
      </div>
      {alert && (
        <div className="pointer-events-none absolute left-2 top-8 rounded bg-amber-400/90 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-ink-950 slide-in">
          Motion
        </div>
      )}
      <button onClick={(e) => { e.stopPropagation(); setState({ enlargedCamera: cam.id, selectedCamera: cam.id }); }}
              className="absolute bottom-2 right-2 rounded bg-black/60 px-1.5 py-0.5 text-[10px] text-white/80 opacity-0 transition group-hover:opacity-100">
        Enlarge
      </button>
    </div>
  );
}

export function CctvGrid({ cols = 2, fps = 4, dense = false }: { cols?: number; fps?: number; dense?: boolean }) {
  const cams = useStore((s) => s.manifest?.cameras ?? null);
  if (!cams) return null;
  return (
    <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
      {cams.map((c, i) => <CameraTile key={c.id} cam={c} index={i} fps={fps} dense={dense} />)}
    </div>
  );
}

/**
 * Monitor-wall layout that fills its container: a cols x rows grid where tiles stretch to the cell.
 * Cells left over after the last camera show as unassigned channels, like a real DVR wall.
 */
export function CctvWall({ fps = 6 }: { fps?: number }) {
  const cams = useStore((s) => s.manifest?.cameras ?? null);
  if (!cams) return null;
  const cols = cams.length <= 4 ? 2 : cams.length <= 9 ? 3 : 4;
  const rows = Math.ceil(cams.length / cols);
  const spare = rows * cols - cams.length;
  return (
    <div className="grid h-full gap-2" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))` }}>
      {cams.map((c, i) => <CameraTile key={c.id} cam={c} index={i} fps={fps} fill />)}
      {Array.from({ length: spare }, (_, k) => (
        <div key={k} className="relative grid place-items-center overflow-hidden rounded-lg border border-white/5 bg-[repeating-linear-gradient(45deg,#0b0f19_0_10px,#0d1322_10px_20px)]">
          <span className="mono absolute left-2 top-1.5 text-[11px] font-semibold text-white/40">CAM {String(cams.length + k + 1).padStart(2, "0")} · UNASSIGNED</span>
          <span className="mono text-[11px] tracking-[0.3em] text-slate-500">NO SIGNAL</span>
        </div>
      ))}
    </div>
  );
}

/** Large feed of the selected camera (or the first one), for the top of the console's CCTV column. */
export function CameraSpotlight() {
  const cams = useStore((s) => s.manifest?.cameras ?? null);
  const selected = useStore((s) => s.selectedCamera);
  if (!cams?.length) return null;
  const idx = Math.max(0, cams.findIndex((c) => c.id === selected));
  return <CameraTile key={cams[idx].id} cam={cams[idx]} index={idx} fps={10} />;
}

/** Full-size view of one camera with its metadata. Esc or the close button dismisses it. */
export function CameraModal() {
  const camId = useStore((s) => s.enlargedCamera);
  const cams = useStore((s) => s.manifest?.cameras ?? null);
  const now = useNow();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setState({ enlargedCamera: null });
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const idx = cams?.findIndex((c) => c.id === camId) ?? -1;
  if (!cams || idx < 0) return null;
  const cam = cams[idx];
  const [x, y, z] = cam.pose.position;
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/75 p-10 backdrop-blur-sm" onClick={() => setState({ enlargedCamera: null })}>
      <div className="panel w-full max-w-6xl overflow-hidden p-0 slide-in" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-white/5 px-4 py-2.5">
          <CameraIcon className="h-4 w-4 text-accent" />
          <span className="font-semibold text-white">CAM {String(idx + 1).padStart(2, "0")} · {cam.name}</span>
          <FeedBadge />
          <span className="ml-auto mono text-xs text-slate-400">{now.toLocaleString([], { hour12: false })}</span>
          <button className="btn" onClick={() => setState({ enlargedCamera: null })}><CloseIcon className="h-3.5 w-3.5" /></button>
        </div>
        <div className="scanlines relative aspect-video bg-black">
          <CameraFeed camId={cam.id} fps={12} />
        </div>
        <div className="grid grid-cols-4 gap-4 px-4 py-3 text-xs">
          <Meta k="Topic" v={cam.image_topic ?? "—"} />
          <Meta k="Resolution" v={`${cam.width}×${cam.height} · HFOV ${cam.hfov_deg}°`} />
          <Meta k="Position (map)" v={`${x.toFixed(2)}, ${y.toFixed(2)}, ${z.toFixed(2)} m`} />
          <Meta k="Camera id" v={cam.id} />
        </div>
      </div>
    </div>
  );
}

function Meta({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-wider text-slate-500">{k}</div>
      <div className="mono truncate text-slate-200">{v}</div>
    </div>
  );
}
