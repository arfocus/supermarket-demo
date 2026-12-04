// Operator console shell: header, view switcher and the three layouts (console, CCTV wall, inventory).
// The active view is mirrored in the URL hash (#console, #cctv, #inventory) so it survives a reload.

import { useEffect, useState } from "react";
import { AlertsPanel } from "./components/Alerts";
import { CameraModal, CameraSpotlight, CctvGrid, CctvWall } from "./components/Cctv";
import { FleetPanel } from "./components/Fleet";
import { CameraIcon, CubeIcon } from "./components/Icons";
import { InventoryTable, StockStrip } from "./components/Inventory";
import { Twin } from "./components/Twin";
import { connectState, loadScene } from "./lib/api";
import { clockText } from "./lib/format";
import { setState, useStore, type View } from "./lib/store";

const VIEWS: { id: View; label: string }[] = [
  { id: "console", label: "Operations" },
  { id: "cctv", label: "CCTV Wall" },
  { id: "inventory", label: "Inventory" },
];

export default function App() {
  const view = useStore((s) => s.view);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const fromHash = () => {
      const h = location.hash.replace("#", "") as View;
      if (VIEWS.some((v) => v.id === h)) setState({ view: h });
    };
    fromHash();
    window.addEventListener("hashchange", fromHash);
    loadScene().then(connectState).catch((e) => setError(String(e)));
    return () => window.removeEventListener("hashchange", fromHash);
  }, []);
  useEffect(() => {
    if (location.hash !== `#${view}`) history.replaceState(null, "", `#${view}`);
  }, [view]);

  return (
    <div className="flex h-full flex-col">
      <Header />
      {error && <div className="mx-4 mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-2 text-sm text-rose-200">Cannot load scene: {error}</div>}
      <main className="min-h-0 flex-1 p-3 pt-2">
        {view === "console" && <ConsoleView />}
        {view === "cctv" && <CctvView />}
        {view === "inventory" && <InventoryView />}
      </main>
      <CameraModal />
      <Toast />
    </div>
  );
}

function Header() {
  const view = useStore((s) => s.view);
  const sceneId = useStore((s) => s.manifest?.scene_id);
  const source = useStore((s) => s.source);
  const connected = useStore((s) => s.connected);
  const sourceConnected = useStore((s) => s.sourceConnected);
  const clock = useStore((s) => s.clock);
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  const live = connected && sourceConnected;
  return (
    <header className="flex h-14 shrink-0 items-center gap-5 border-b border-white/5 bg-ink-950/60 px-4 backdrop-blur">
      <div className="flex items-center gap-2.5">
        <div className="grid h-8 w-8 place-items-center rounded-lg bg-gradient-to-br from-sky-400 to-violet-500 shadow-glow">
          <CubeIcon className="h-[18px] w-[18px] text-white" />
        </div>
        <div className="leading-tight">
          <div className="text-sm font-semibold tracking-wide text-white">Twin Console</div>
          <div className="mono text-[10px] text-slate-400">{sceneId ?? "—"}</div>
        </div>
      </div>
      <nav className="flex gap-1 rounded-lg bg-ink-900/80 p-1">
        {VIEWS.map((v) => (
          <button key={v.id} onClick={() => setState({ view: v.id })}
                  className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${view === v.id ? "bg-white/10 text-white shadow-inner" : "text-slate-400 hover:text-slate-200"}`}>
            {v.label}
          </button>
        ))}
      </nav>
      <div className="ml-auto flex items-center gap-4 text-xs">
        <span className={`chip mono ${source === "mock" ? "bg-violet-400/15 text-violet-300" : "bg-emerald-400/15 text-emerald-300"}`}>
          {source === "mock" ? "MOCK DATA" : source === "ros2" ? "ROS 2 · LIVE" : source === "bridge" ? "SIM · LIVE" : source.toUpperCase()}
        </span>
        <span className="flex items-center gap-1.5 text-slate-400">
          <span className={`relative h-2 w-2 rounded-full ${live ? "bg-emerald-400" : connected ? "bg-amber-400" : "bg-rose-500"}`}>
            {live && <span className="ping-soft absolute inset-0 rounded-full bg-emerald-400" />}
          </span>
          {live ? "Connected" : connected ? "Waiting for source" : "Server offline"}
        </span>
        <span className="text-slate-500">SIM <span className="mono text-slate-300">{clockText(clock)}</span></span>
        <span className="mono text-sm text-slate-200">{now.toLocaleTimeString([], { hour12: false })}</span>
      </div>
    </header>
  );
}

function ConsoleView() {
  const source = useStore((s) => s.source);
  const camCount = useStore((s) => s.manifest?.cameras.length ?? 0);
  return (
    <div className="grid h-full min-h-0 gap-3" style={{ gridTemplateColumns: "330px minmax(0,1fr) 480px" }}>
      <div className="grid min-h-0 min-w-0 gap-3" style={{ gridTemplateRows: "minmax(0,1.6fr) minmax(0,1fr)" }}>
        <FleetPanel />
        <AlertsPanel />
      </div>
      <div className="grid min-h-0 min-w-0 gap-3" style={{ gridTemplateRows: "minmax(0,1fr) auto" }}>
        <section className="panel relative min-h-0 overflow-hidden p-0"><Twin /></section>
        <StockStrip />
      </div>
      <section className="panel flex min-h-0 flex-col">
        <div className="panel-title">
          <CameraIcon className="h-3.5 w-3.5 text-accent" /> CCTV
          <span className="chip bg-rose-500/10 normal-case tracking-normal text-rose-300">
            <span className="rec-dot h-1.5 w-1.5 rounded-full bg-rose-500" />{camCount} {source === "mock" ? "mock" : "live"}
          </span>
          <button className="btn ml-auto !py-0.5 normal-case tracking-normal" onClick={() => setState({ view: "cctv" })}>Open wall</button>
        </div>
        <div className="min-h-0 flex-1 space-y-2 overflow-y-auto px-3 pb-3">
          <CameraSpotlight />
          <CctvGrid cols={2} fps={3} dense />
        </div>
      </section>
    </div>
  );
}

function CctvView() {
  return (
    <div className="grid h-full min-h-0 gap-3" style={{ gridTemplateColumns: "minmax(0,1fr) 380px" }}>
      <section className="panel min-h-0 p-3">
        <CctvWall fps={6} />
      </section>
      <div className="grid min-h-0 min-w-0 gap-3" style={{ gridTemplateRows: "340px minmax(0,1fr)" }}>
        <section className="panel relative min-h-0 overflow-hidden p-0"><Twin compact initialView="top" /></section>
        <AlertsPanel />
      </div>
    </div>
  );
}

function InventoryView() {
  return (
    <div className="grid h-full min-h-0 gap-3" style={{ gridTemplateColumns: "minmax(0,1fr) minmax(0,1.1fr)" }}>
      <div className="grid min-h-0 min-w-0 gap-3" style={{ gridTemplateRows: "auto minmax(0,1fr)" }}>
        <StockStrip />
        <InventoryTable />
      </div>
      <section className="panel relative min-h-0 overflow-hidden p-0"><Twin initialView="top" /></section>
    </div>
  );
}

function Toast() {
  const toast = useStore((s) => s.toast);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!toast) return;
    setVisible(true);
    const t = setTimeout(() => setVisible(false), 3500);
    return () => clearTimeout(t);
  }, [toast]);
  if (!toast || !visible) return null;
  return (
    <div className={`fixed left-1/2 top-16 z-40 -translate-x-1/2 rounded-lg border px-4 py-2 text-sm shadow-2xl backdrop-blur slide-in ${toast.ok ? "border-emerald-400/30 bg-emerald-500/15 text-emerald-100" : "border-rose-400/30 bg-rose-500/15 text-rose-100"}`}>
      {toast.text}
    </div>
  );
}
