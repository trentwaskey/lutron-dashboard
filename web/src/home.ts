import { useEffect, useRef, useState } from "react";

export type Zone = { id: string; name: string; level: number; dimmable: boolean; fan: boolean };
export type Room = { id: string; name: string; zones: Zone[] };
export type Button = { id: string; name: string; lit: boolean; toggle: boolean; loads: Record<string, number> };
export type Keypad = { id: string; name: string; buttons: Button[] };
export type Source = { mode: "live" | "simulated" | "connecting" | "offline" | "setup"; detail: string };
export type Player = {
  id: string; name: string; playing: boolean; tv: boolean;
  title: string; artist: string; album: string; volume: number; art: string | null;
};
export type Shade = { id: string; name: string; open: number | null; positional?: boolean };
/** Your floor plan as SVG paths (data/plan.json). Shades are lines along the glass: x1, y1, x2, y2. */
export type FloorPlan = {
  viewBox: string; floor: string; terrace: string; walls: string; glass: string; furniture: string; accent?: string;
  rooms: Record<string, { short: string; d: string; label: [number, number]; lamps: [number, number, number][] }>;
  shades: Record<string, [number, number, number, number]>;
};
export type HomeState = {
  name: string; building: string; timezone: string;
  rooms: Room[];
  keypads: Keypad[];
  board: { rows: number; cols: number; grid: number[][] };
  players: Player[];
  shades: Shade[];
  weather: { temp: number; summary: string; rain: number; sunrise: string[]; sunset: string[] } | null;
  sources: Record<"lights" | "board" | "music" | "shades", Source>;
  pairing: { step: "idle" | "connecting" | "press" | "done" | "failed"; message: string };
};
/** Levels a scene would set, by zone id. Null when nothing is being previewed. */
export type Preview = Record<string, number> | null;

export const working = (s: Source) => s.mode === "live" || s.mode === "simulated";
export const lights = (room: Room) => room.zones.filter((z) => !z.fan);
export const levelOf = (z: Zone, preview: Preview) => preview?.[z.id] ?? z.level;
export const roomLevel = (room: Room, preview: Preview = null) => {
  const zones = lights(room);
  return zones.length ? Math.round(zones.reduce((sum, z) => sum + levelOf(z, preview), 0) / zones.length) : 0;
};

export async function post<T = unknown>(path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach the house");
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "That didn't work");
  return data as T;
}

export type Link = "opening" | "open" | "lost" | "away" | "denied";

/** State is pushed, so every screen stays in step. A hidden tab lets go of its connection. */
export function useHome() {
  const [state, setState] = useState<HomeState | null>(null);
  const [link, setLink] = useState<Link>("opening");
  const [plan, setPlan] = useState<FloorPlan | null>(null);
  useEffect(() => {
    if (link !== "open" || plan) return;
    void fetch("/api/plan").then((r) => (r.ok ? r.json() : null), () => null).then(setPlan);
  }, [link, plan]);
  useEffect(() => {
    let ws: WebSocket | undefined, retry: ReturnType<typeof setTimeout>, late: ReturnType<typeof setTimeout>, rest: ReturnType<typeof setTimeout>;
    let stopped = false, wait = 800;
    const drop = () => { clearTimeout(retry); if (ws) { ws.onclose = null; ws.close(); ws = undefined; } };
    const open = () => {
      if (stopped || ws) return;
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live`);
      ws.onmessage = (e) => {
        clearTimeout(late); wait = 800;
        const data = JSON.parse(e.data);
        if (data.away) return setLink("away");
        setState(data); setLink("open");
      };
      ws.onclose = async () => {
        ws = undefined;
        if (stopped) return;
        // The public link reconnects every few minutes by design. Only speak up if it takes a while.
        clearTimeout(late);
        late = setTimeout(() => setLink((l) => (l === "denied" ? l : "lost")), 4000);
        retry = setTimeout(open, wait);
        wait = Math.min(wait * 1.7, 15000);
        const denied = await fetch("/api/state").then((r) => r.status === 401, () => false);
        if (denied && !stopped) { clearTimeout(late); clearTimeout(retry); setLink("denied"); }
      };
    };
    const seen = () => {
      clearTimeout(rest);
      if (document.hidden) rest = setTimeout(drop, 45_000); else open();
    };
    const start = async () => {
      const key = location.pathname.match(/^\/h\/([\w-]+)$/)?.[1];
      if (key) {
        const r = await fetch("/api/enter", { method: "POST", headers: { "X-Home-Key": key } }).catch(() => null);
        if (r?.status === 401) return setLink("denied");
      }
      open();
    };
    void start();
    document.addEventListener("visibilitychange", seen);
    return () => { stopped = true; clearTimeout(late); clearTimeout(rest); drop(); document.removeEventListener("visibilitychange", seen); };
  }, []);
  return { state, link, plan };
}

/** A value the finger owns while dragging, and the house owns otherwise. */
export function useLevel(actual: number, send: (v: number) => Promise<unknown>, onError: (m: string) => void) {
  const [draft, setDraft] = useState<number | null>(null);
  const pending = useRef<number | null>(null);
  const busy = useRef(false);
  const release = useRef<ReturnType<typeof setTimeout>>(undefined);

  const flush = async () => {
    if (busy.current) return;
    busy.current = true;
    while (pending.current !== null) {
      const v = pending.current;
      pending.current = null;
      try { await send(v); } catch (e) { onError((e as Error).message); }
      await new Promise((r) => setTimeout(r, 80));
    }
    busy.current = false;
  };
  const set = (v: number) => {
    const next = Math.max(0, Math.min(100, Math.round(v)));
    clearTimeout(release.current);
    setDraft(next);
    pending.current = next;
    void flush();
  };
  // Hold the finger's value until the device has had time to report back.
  const done = () => { clearTimeout(release.current); release.current = setTimeout(() => setDraft(null), 1200); };
  useEffect(() => () => clearTimeout(release.current), []);
  return { value: draft ?? actual, set, done };
}
