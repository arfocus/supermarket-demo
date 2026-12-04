// Fleet panel: one card per robot with status, battery, mission and software version.
// The OTA column is a placeholder until a CI/CD backend reports real versions.

import { sendCommand } from "../lib/api";
import { STATUS_STYLE } from "../lib/format";
import { setState, useStore } from "../lib/store";
import type { Robot } from "../lib/types";
import { FleetIcon, PayloadIcon, RobotIcon } from "./Icons";

export function FleetPanel() {
  const robots = useStore((s) => s.robots);
  const list = Object.values(robots);
  const active = list.filter((r) => r.status !== "offline").length;
  return (
    <section className="panel flex min-h-0 flex-col">
      <div className="panel-title">
        <FleetIcon className="h-3.5 w-3.5 text-accent" /> Fleet
        <span className="ml-auto chip bg-emerald-400/10 normal-case tracking-normal text-emerald-300">{active}/{list.length} online</span>
      </div>
      <div className="flex min-h-0 flex-col gap-2 overflow-y-auto px-3 pb-3">
        {list.map((r) => <RobotCard key={r.id} robot={r} />)}
      </div>
    </section>
  );
}

function RobotCard({ robot: r }: { robot: Robot }) {
  const selected = useStore((s) => s.selectedRobot === r.id);
  const following = useStore((s) => s.followRobot === r.id);
  const st = STATUS_STYLE[r.status] ?? STATUS_STYLE.idle;
  const batt = r.battery ?? 0;
  const battColor = batt > 50 ? "#34d399" : batt > 20 ? "#fbbf24" : "#f87171";
  const preRelease = /rc|beta|alpha/.test(r.software_version);
  return (
    <div onClick={() => setState({ selectedRobot: selected ? null : r.id })}
         className={`cursor-pointer rounded-lg border p-2.5 transition ${selected ? "border-accent/70 bg-accent/[0.07] shadow-glow" : "border-white/5 bg-ink-850/60 hover:border-white/15"}`}>
      <div className="flex items-center gap-2.5">
        <div className="grid h-9 w-11 place-items-center rounded-md" style={{ background: `${r.color}1f`, color: r.color }}>
          <RobotIcon kind={r.kind} className="h-7 w-9" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm font-semibold text-white">{r.name}</span>
            <span className={`chip ${st.cls}`}>
              <span className={`relative h-1.5 w-1.5 rounded-full ${st.dot}`}>
                {r.status !== "idle" && r.status !== "offline" && <span className={`ping-soft absolute inset-0 rounded-full ${st.dot}`} />}
              </span>
              {st.label}
            </span>
          </div>
          <div className="flex items-center gap-1.5 truncate text-[11px] text-slate-400">
            {r.role && (
              <span className="chip !px-1.5 !py-0 bg-white/5 capitalize" style={{ color: r.color }}>
                <PayloadIcon payload={r.payload && r.payload !== "none" ? r.payload : r.role} className="h-3.5 w-3.5" />
                {r.role}
              </span>
            )}
            <span className="truncate" title={r.model_label ?? r.model}>
              {r.payload && r.payload !== "none" ? r.payload_label : r.model_label ?? r.model}
              {" · "}<span className="mono">{r.namespace || r.id}</span>
              {!!r.sensors?.length && ` · ${r.sensors.length} sensors`}
            </span>
          </div>
        </div>
      </div>
      <div className="mt-2 flex items-center gap-2">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/5">
          <div className="h-full rounded-full transition-all" style={{ width: `${batt}%`, background: battColor }} />
        </div>
        <span className="mono w-10 text-right text-[11px] text-slate-300">{r.battery == null ? "—" : `${Math.round(batt)}%`}</span>
      </div>
      <div className="mt-1.5 flex items-center justify-between text-[11px]">
        <span className="truncate text-slate-300">{r.mission}</span>
        <span className={`chip mono ${preRelease ? "bg-violet-400/10 text-violet-300" : "bg-white/5 text-slate-400"}`} title="Software version (OTA status placeholder)">
          v{r.software_version}
        </span>
      </div>
      {selected && (
        <div className="mt-2 flex gap-1.5" onClick={(e) => e.stopPropagation()}>
          <button className="btn flex-1 justify-center" onClick={() => sendCommand(r.id, { type: "patrol" })}>Patrol</button>
          <button className="btn flex-1 justify-center" onClick={() => sendCommand(r.id, { type: "dock" })}>Dock</button>
          <button className="btn flex-1 justify-center hover:!text-rose-300" onClick={() => sendCommand(r.id, { type: "stop" })}>Stop</button>
          <button className={`btn flex-1 justify-center ${following ? "btn-active" : ""}`}
                  onClick={() => setState({ followRobot: following ? null : r.id })}>Follow</button>
        </div>
      )}
    </div>
  );
}
