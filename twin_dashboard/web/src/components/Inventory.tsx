// Inventory views: per-aisle stock summary cards and a filterable slot table.

import { useMemo, useState } from "react";
import { fillColor, pct, pretty } from "../lib/format";
import { setState, useStore } from "../lib/store";
import { BoxIcon } from "./Icons";

/** Compact per-aisle stock bars, for the console's bottom strip. */
export function StockStrip() {
  const summary = useStore((s) => s.summary);
  if (!summary) return null;
  const t = summary.totals;
  return (
    <section className="panel flex items-stretch gap-3 px-4 py-3">
      <div className="flex w-44 shrink-0 flex-col justify-center border-r border-white/5 pr-4">
        <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">
          <BoxIcon className="h-3.5 w-3.5 text-accent" /> Stock
        </div>
        <div className="mt-1 text-3xl font-semibold tabular-nums" style={{ color: fillColor(t.fill) }}>{pct(t.fill)}</div>
        <div className="text-[11px] text-slate-400"><span className="mono text-rose-300">{t.empty}</span> empty of <span className="mono">{t.total}</span> slots</div>
      </div>
      <div className="grid flex-1 gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(96px, 1fr))" }}>
        {summary.aisles.map((a) => (
          <button key={a.id} className="rounded-lg border border-white/5 bg-ink-850/60 p-2.5 text-left transition hover:border-white/15"
                  onClick={() => setState({ view: "inventory" })}>
            <div className="flex items-baseline justify-between">
              <span className="text-xs font-semibold text-white">{a.id}</span>
              <span className="mono text-sm font-semibold" style={{ color: fillColor(a.fill) }}>{pct(a.fill)}</span>
            </div>
            <div className="truncate text-[11px] text-slate-400">{pretty(a.category) || "—"}</div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/5">
              <div className="h-full rounded-full transition-all duration-700" style={{ width: pct(a.fill), background: fillColor(a.fill) }} />
            </div>
            <div className="mt-1 text-[10px] text-slate-500"><span className="mono text-rose-300/90">{a.empty}</span> empty slots</div>
          </button>
        ))}
      </div>
    </section>
  );
}

/** Full slot table with aisle and stock filters. Clicking a row highlights its shelf in the twin. */
export function InventoryTable() {
  const inventory = useStore((s) => s.inventory);
  const summary = useStore((s) => s.summary);
  const highlight = useStore((s) => s.highlightShelf);
  const [aisle, setAisle] = useState<string>("all");
  const [onlyEmpty, setOnlyEmpty] = useState(true);
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return inventory.filter((it) =>
      (aisle === "all" || it.aisle_id === aisle) &&
      (!onlyEmpty || it.empty) &&
      (!highlight || it.shelf_id === highlight) &&
      (!needle || `${it.name} ${it.sku} ${it.shelf_id}`.toLowerCase().includes(needle)));
  }, [inventory, aisle, onlyEmpty, q, highlight]);
  return (
    <section className="panel flex min-h-0 flex-col">
      <div className="panel-title">
        <BoxIcon className="h-3.5 w-3.5 text-accent" /> Inventory
        <span className="chip bg-white/5 normal-case tracking-normal text-slate-300">{rows.length} rows</span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 px-4 pb-3">
        <button className={`btn ${aisle === "all" ? "btn-active" : ""}`} onClick={() => setAisle("all")}>All aisles</button>
        {summary?.aisles.map((a) => (
          <button key={a.id} className={`btn ${aisle === a.id ? "btn-active" : ""}`} onClick={() => setAisle(a.id)}>
            {a.id}<span className="mono" style={{ color: fillColor(a.fill) }}>{pct(a.fill)}</span>
          </button>
        ))}
        <span className="mx-1 h-4 w-px bg-white/10" />
        <button className={`btn ${onlyEmpty ? "btn-active" : ""}`} onClick={() => setOnlyEmpty(!onlyEmpty)}>Empty only</button>
        {highlight && <button className="btn btn-active" onClick={() => setState({ highlightShelf: null })}>Shelf {highlight} ✕</button>}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search product, SKU, shelf…"
               className="ml-auto w-56 rounded-md border border-white/10 bg-ink-850 px-2.5 py-1 text-xs text-slate-200 outline-none placeholder:text-slate-500 focus:border-accent/60" />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-ink-900 text-[10px] uppercase tracking-wider text-slate-500">
            <tr>{["SKU", "Product", "Category", "Aisle", "Shelf", "Level", "Slot", "Status"].map((h) => <th key={h} className="px-2 py-2 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {rows.slice(0, 400).map((it) => (
              <tr key={`${it.shelf_id}-${it.level}-${it.slot}`}
                  onClick={() => setState({ highlightShelf: it.shelf_id })}
                  className={`cursor-pointer border-t border-white/[0.04] hover:bg-white/[0.03] ${it.empty ? "bg-rose-500/[0.05]" : ""}`}>
                <td className="mono px-2 py-1.5 text-slate-400">{it.sku}</td>
                <td className="px-2 py-1.5 text-slate-100">{it.name}</td>
                <td className="px-2 py-1.5 text-slate-400">{pretty(it.category)}</td>
                <td className="mono px-2 py-1.5">{it.aisle_id}</td>
                <td className="mono px-2 py-1.5">{it.shelf_id}</td>
                <td className="mono px-2 py-1.5">{it.level}</td>
                <td className="mono px-2 py-1.5">{it.slot}</td>
                <td className="px-2 py-1.5">
                  {it.empty
                    ? <span className="chip bg-rose-500/15 text-rose-300"><span className="h-1.5 w-1.5 rounded-full bg-rose-500" />Empty</span>
                    : <span className="chip bg-emerald-400/10 text-emerald-300"><span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />Stocked</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
