// Display helpers shared by the panels and the 3D view.

/** Stock fill (0..1) to a colour: green when full, amber around half, red when empty. */
export function fillColor(fill: number): string {
  if (fill >= 0.85) return "#34d399";
  if (fill >= 0.7) return "#a3e635";
  if (fill >= 0.55) return "#fbbf24";
  if (fill >= 0.4) return "#fb923c";
  return "#f87171";
}

export function pct(v: number): string {
  return `${Math.round(v * 100)}%`;
}

export function clockText(t: number | null): string {
  if (t == null) return "--:--:--";
  const s = Math.floor(t);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return [h, m, sec].map((v) => String(v).padStart(2, "0")).join(":");
}

export function timeOfDay(unix: number): string {
  return new Date(unix * 1000).toLocaleTimeString([], { hour12: false });
}

export function ago(unix: number, now = Date.now() / 1000): string {
  const d = Math.max(0, now - unix);
  if (d < 60) return `${Math.floor(d)}s ago`;
  if (d < 3600) return `${Math.floor(d / 60)}m ago`;
  return `${Math.floor(d / 3600)}h ago`;
}

export const STATUS_STYLE: Record<string, { label: string; cls: string; dot: string }> = {
  patrolling: { label: "Patrolling", cls: "bg-sky-400/10 text-sky-300", dot: "bg-sky-400" },
  navigating: { label: "Navigating", cls: "bg-violet-400/10 text-violet-300", dot: "bg-violet-400" },
  docking: { label: "Docking", cls: "bg-amber-400/10 text-amber-300", dot: "bg-amber-400" },
  charging: { label: "Charging", cls: "bg-emerald-400/10 text-emerald-300", dot: "bg-emerald-400" },
  idle: { label: "Idle", cls: "bg-slate-400/10 text-slate-300", dot: "bg-slate-400" },
  online: { label: "Online", cls: "bg-emerald-400/10 text-emerald-300", dot: "bg-emerald-400" },
  offline: { label: "Offline", cls: "bg-rose-400/10 text-rose-300", dot: "bg-rose-500" },
};

/** "breakfast_snacks" -> "Breakfast snacks". Leaves already formatted names alone. */
export function pretty(name: string): string {
  if (!name || /[A-Z ]/.test(name)) return name;
  const t = name.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** Facings on a 1-based shelf level; slots_per_level may be a single count or a list per level. */
export function slotsOnLevel(spl: number | number[], level: number): number {
  if (Array.isArray(spl)) return Math.max(1, spl[Math.min(Math.max(level - 1, 0), spl.length - 1)] ?? 1);
  return Math.max(1, spl);
}
