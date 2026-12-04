// Alerts and event feed. Clicking an event selects the camera, robot or shelf it refers to.

import { useEffect, useState } from "react";
import { ago, timeOfDay } from "../lib/format";
import { setState, useStore } from "../lib/store";
import type { TwinEvent } from "../lib/types";
import { AlertIcon } from "./Icons";

const LEVEL = {
  critical: { bar: "bg-rose-500", text: "text-rose-300", label: "CRIT" },
  warning: { bar: "bg-amber-400", text: "text-amber-300", label: "WARN" },
  info: { bar: "bg-sky-400/70", text: "text-sky-300", label: "INFO" },
} as const;

export function AlertsPanel() {
  const events = useStore((s) => s.events);
  const [filter, setFilter] = useState<"all" | "alerts">("all");
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 5000);
    return () => clearInterval(t);
  }, []);
  const shown = filter === "all" ? events : events.filter((e) => e.level !== "info");
  const open = events.filter((e) => e.level !== "info" && Date.now() / 1000 - e.t < 120).length;
  return (
    <section className="panel flex min-h-0 flex-col">
      <div className="panel-title">
        <AlertIcon className="h-3.5 w-3.5 text-amber-400" /> Alerts
        {open > 0 && <span className="chip whitespace-nowrap bg-amber-400/15 normal-case tracking-normal text-amber-300">{open} active</span>}
        <div className="ml-auto flex gap-1 normal-case tracking-normal">
          {(["all", "alerts"] as const).map((f) => (
            <button key={f} className={`btn !px-2 !py-0.5 !text-[10px] ${filter === f ? "btn-active" : ""}`} onClick={() => setFilter(f)}>
              {f === "all" ? "All" : "Alerts"}
            </button>
          ))}
        </div>
      </div>
      <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 pb-3">
        {shown.slice(0, 80).map((e) => <EventRow key={e.id} ev={e} />)}
        {!shown.length && <li className="py-6 text-center text-xs text-slate-500">No events yet</li>}
      </ul>
    </section>
  );
}

function EventRow({ ev }: { ev: TwinEvent }) {
  const lv = LEVEL[ev.level] ?? LEVEL.info;
  const onClick = () =>
    setState({
      ...(ev.camera_id ? { selectedCamera: ev.camera_id } : {}),
      ...(ev.robot_id ? { selectedRobot: ev.robot_id } : {}),
      ...(ev.shelf_id ? { highlightShelf: ev.shelf_id } : {}),
    });
  const fresh = Date.now() / 1000 - ev.t < 4;
  return (
    <li onClick={onClick}
        className={`group flex cursor-pointer gap-2 rounded-md border border-transparent bg-ink-850/50 px-2 py-1.5 hover:border-white/10 ${fresh ? "slide-in" : ""}`}>
      <span className={`w-0.5 shrink-0 rounded-full ${lv.bar}`} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-[10px]">
          <span className={`mono font-bold ${lv.text}`}>{lv.label}</span>
          <span className="mono text-slate-500">{timeOfDay(ev.t)}</span>
          <span className="truncate text-slate-500">{ev.source}</span>
          <span className="ml-auto text-slate-600">{ago(ev.t)}</span>
        </div>
        <div className="truncate text-xs text-slate-200">{ev.message}</div>
      </div>
    </li>
  );
}
