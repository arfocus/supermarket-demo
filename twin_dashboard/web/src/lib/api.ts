// Server access: REST calls, the /ws/state live feed and the /ws/cameras frame stream.

import { getState, setState } from "./store";
import type { InventoryItem, Manifest, Robot, RobotCommand, ServerConfig, Summary, TwinEvent } from "./types";

const wsUrl = (path: string) => `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${path}`;

async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

export async function loadScene(): Promise<void> {
  const [config, manifest, inventory, summary] = await Promise.all([
    getJson<ServerConfig>("/api/config"),
    getJson<Manifest>("/api/scene"),
    getJson<InventoryItem[]>("/api/inventory"),
    getJson<Summary>("/api/inventory/summary"),
  ]);
  setState({ config, manifest, inventory, summary, source: config.source });
}

export async function sendCommand(robotId: string, cmd: RobotCommand): Promise<void> {
  const r = await fetch(`/api/robots/${robotId}/commands`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(cmd),
  });
  const body = await r.json().catch(() => ({}));
  const ok = r.ok && body.accepted;
  setState({ toast: { text: body.message ?? body.detail ?? `HTTP ${r.status}`, ok, t: Date.now() } });
}

// ---- live state ---------------------------------------------------------------

type StateMsg =
  | { type: "hello"; robots: Robot[]; events: TwinEvent[]; summary: Summary; clock: number | null; source: string; connected: boolean }
  | { type: "tick"; robots?: Robot[]; clock: number | null; source: string; connected: boolean }
  | { type: "event"; event: TwinEvent }
  | { type: "inventory"; items: InventoryItem[]; summary: Summary };

function mergeRobots(list: Robot[]): Record<string, Robot> {
  const next = { ...getState().robots };
  for (const r of list) next[r.id] = { ...next[r.id], ...r };
  return next;
}

/** Keep a /ws/state connection open, reconnecting every 2 s after a drop. */
export function connectState(): void {
  const ws = new WebSocket(wsUrl("/ws/state"));
  ws.onopen = () => setState({ connected: true });
  ws.onclose = () => {
    setState({ connected: false, sourceConnected: false });
    setTimeout(connectState, 2000);
  };
  ws.onmessage = (e) => {
    const m: StateMsg = JSON.parse(e.data);
    if (m.type === "hello") {
      setState({ robots: mergeRobots(m.robots), events: m.events, summary: m.summary, clock: m.clock,
                 source: m.source, sourceConnected: m.connected });
    } else if (m.type === "tick") {
      setState({ clock: m.clock, sourceConnected: m.connected, ...(m.robots ? { robots: mergeRobots(m.robots) } : {}) });
    } else if (m.type === "event") {
      setState((s) => ({ events: [m.event, ...s.events].slice(0, 200) }));
    } else if (m.type === "inventory") {
      setState((s) => {
        const inv = s.inventory.slice();
        for (const it of m.items) {
          const i = inv.findIndex((x) => x.shelf_id === it.shelf_id && x.level === it.level && x.slot === it.slot);
          if (i >= 0) inv[i] = it;
        }
        return { inventory: inv, summary: m.summary };
      });
    }
  };
}

// ---- camera frames ------------------------------------------------------------

type FrameListener = (url: string, stamp: number) => void;

/**
 * One multiplexed WebSocket for every camera feed on the page.
 * Each <CameraFeed> registers the rate it wants; the server is asked for the
 * highest requested rate per camera. Frames arrive as object URLs that stay
 * valid until the next frame of the same camera replaces them.
 */
class CameraStream {
  private ws: WebSocket | null = null;
  private wants = new Map<number, { cam: string; fps: number; fn: FrameListener }>();
  private nextId = 1;
  private urls = new Map<string, string>();
  private arrivals = new Map<string, number[]>(); // receive times (ms) of recent frames, per camera
  private stamps = new Map<string, number>();

  watch(cam: string, fps: number, fn: FrameListener): () => void {
    const id = this.nextId++;
    this.wants.set(id, { cam, fps, fn });
    const url = this.urls.get(cam);
    if (url) fn(url, this.stamps.get(cam) ?? 0);
    this.ensure();
    this.sendSubscription();
    return () => {
      this.wants.delete(id);
      this.sendSubscription();
    };
  }

  private ensure(): void {
    if (this.ws) return;
    const ws = new WebSocket(wsUrl("/ws/cameras"));
    ws.binaryType = "arraybuffer";
    ws.onopen = () => this.sendSubscription();
    ws.onclose = () => {
      this.ws = null;
      setTimeout(() => this.wants.size && this.ensure(), 2000);
    };
    ws.onmessage = (e) => this.onFrame(e.data as ArrayBuffer);
    this.ws = ws;
  }

  private sendSubscription(): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    const sub: Record<string, number> = {};
    for (const w of this.wants.values()) sub[w.cam] = Math.max(sub[w.cam] ?? 0, w.fps);
    this.ws.send(JSON.stringify({ subscribe: sub }));
  }

  private onFrame(buf: ArrayBuffer): void {
    const hlen = new DataView(buf).getUint32(0, true);
    const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hlen)));
    const url = URL.createObjectURL(new Blob([new Uint8Array(buf, 4 + hlen)], { type: "image/jpeg" }));
    const now = performance.now();
    const times = (this.arrivals.get(header.id) ?? []).filter((t) => now - t < 5000);
    times.push(now);
    this.arrivals.set(header.id, times);
    const old = this.urls.get(header.id);
    this.urls.set(header.id, url);
    this.stamps.set(header.id, header.stamp);
    for (const w of this.wants.values()) if (w.cam === header.id) w.fn(url, header.stamp);
    // Revoke the previous frame after the <img> elements have had time to swap to the new one.
    if (old) setTimeout(() => URL.revokeObjectURL(old), 1000);
  }

  /** Frames per second received per camera over the last 5 s. */
  rates(): Record<string, number> {
    const now = performance.now();
    const out: Record<string, number> = {};
    for (const [cam, times] of this.arrivals) out[cam] = times.filter((t) => now - t < 5000).length / 5;
    return out;
  }
}

export const cameraStream = new CameraStream();
// Exposed for automated checks (scripts/screenshot*.cjs read it to report per-tile frame rates).
(window as unknown as { __twinCameraRates: () => Record<string, number> }).__twinCameraRates = () => cameraStream.rates();
