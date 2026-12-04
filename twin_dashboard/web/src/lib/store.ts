// App-wide state: scene data from REST, live state from /ws/state, and UI selection.
// A minimal external store; components read slices with useStore(selector).

import { useSyncExternalStore } from "react";
import type { InventoryItem, Manifest, Robot, ServerConfig, Summary, TwinEvent } from "./types";

export type View = "console" | "cctv" | "inventory";

export interface State {
  config: ServerConfig | null;
  manifest: Manifest | null;
  inventory: InventoryItem[];
  summary: Summary | null;
  robots: Record<string, Robot>;
  events: TwinEvent[];
  connected: boolean; // browser <-> server WebSocket
  sourceConnected: boolean; // server <-> data source (mock or simulator)
  source: string;
  clock: number | null; // source clock, seconds (sim time when live)
  view: View;
  selectedRobot: string | null;
  // Robot the orbit camera follows from close by, or null for the free view.
  followRobot: string | null;
  selectedCamera: string | null;
  highlightShelf: string | null;
  enlargedCamera: string | null;
  // Last go-to target clicked in the twin, shown as a marker until the robot picks it up.
  pendingGoal: { robot: string; x: number; y: number; t: number } | null;
  toast: { text: string; ok: boolean; t: number } | null;
}

let state: State = {
  config: null,
  manifest: null,
  inventory: [],
  summary: null,
  robots: {},
  events: [],
  connected: false,
  sourceConnected: false,
  source: "",
  clock: null,
  view: "console",
  selectedRobot: null,
  followRobot: null,
  selectedCamera: null,
  highlightShelf: null,
  enlargedCamera: null,
  pendingGoal: null,
  toast: null,
};

const listeners = new Set<() => void>();

export function getState(): State {
  return state;
}

export function setState(patch: Partial<State> | ((s: State) => Partial<State>)): void {
  const p = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...p };
  listeners.forEach((l) => l());
}

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useStore<T>(selector: (s: State) => T): T {
  return useSyncExternalStore(subscribe, () => selector(state));
}
