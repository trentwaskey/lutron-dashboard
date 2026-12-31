import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Board } from "./Board";
import { Dimmer, ShadeControl, Speaker } from "./controls";
import { levelOf, lights, post, useHome, working, type HomeState, type Preview, type Source } from "./home";
import { Keypads } from "./Keypads";
import { Plan } from "./Plan";
import { Weave } from "./Weave";

type Look = "day" | "night" | "auto";
const LOOKS: [Look, string][] = [["day", "Sky"], ["night", "Night"], ["auto", "Auto"]];
const clock = (d: Date) => d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });

/** Sun times arrive as wall-clock strings at the house; compare them with the time there. */
function sun(weather: HomeState["weather"], timezone: string | undefined, now: Date) {
  const there = new Date(now.toLocaleString("en-US", { timeZone: timezone }));
  if (!weather) return { there, up: there.getHours() >= 7 && there.getHours() < 18, line: "" };
  const [rise, set, nextRise] = [weather.sunrise[0], weather.sunset[0], weather.sunrise[1]].map((s) => new Date(s));
  const mins = Math.round((+set - +there) / 60000);
  const line = there < rise ? `Sunrise ${clock(rise)}`
    : mins > 90 ? `Sunset ${clock(set)}`
    : mins > 0 ? `Sunset in ${mins} minutes`
    : `Sunrise ${clock(nextRise)}`;
  return { there, up: there >= rise && there < set, line };
}

const STATUS = { live: "Live", simulated: "Demo", connecting: "Connecting", offline: "Offline", setup: "Not connected" };
const Status = ({ source }: { source: Source }) => <span className="status" data-mode={source.mode}>{STATUS[source.mode]}</span>;

function Panel({ title, source, className = "", aside, children }: { title: string; source: Source; className?: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className={`panel ${className}`} aria-label={title}>
      <header><h2>{title}</h2>{source.mode !== "live" && <Status source={source} />}{aside}</header>
      {working(source) ? children : <p className="empty">{source.detail || "One moment."}</p>}
    </section>
  );
}

const Waiting = ({ children }: { children: ReactNode }) => <main className="waiting"><p className="mark">{import.meta.env.VITE_HOME_NAME}</p><p role="status">{children}</p></main>;

export function App() {
  const { state, link, plan } = useHome();
  const [now, setNow] = useState(() => new Date());
  const [selected, setSelected] = useState("living");
  const [preview, setPreview] = useState<Preview>(null);
  const [toast, setToast] = useState("");
  const [look, setLook] = useState<Look>(() => { const l = localStorage.getItem("look"); return l === "night" || l === "auto" ? l : "day"; });
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => { const t = setInterval(() => setNow(new Date()), 5000); return () => clearInterval(t); }, []);
  const onError = useCallback((m: string) => {
    setToast(m);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(""), 5000);
  }, []);

  const sky = sun(state?.weather ?? null, state?.timezone, now);
  const shown = look === "auto" ? (sky.up ? "day" : "night") : look;
  useEffect(() => {
    document.documentElement.dataset.look = shown;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", shown === "day" ? "#8cc8f4" : "#0c2b57");
    localStorage.setItem("look", look);
  }, [shown, look]);

  if (link === "denied") return <Waiting>Open the dashboard with your private link.</Waiting>;
  if (!state) return <Waiting>{link === "away" ? "The Mac at home isn't connected." : link === "lost" ? "Can't reach the house. Trying again." : "Opening the house"}</Waiting>;

  const { sources, pairing, weather } = state;
  const lit = working(sources.lights);
  const room = state.rooms.find((r) => r.id === selected) ?? state.rooms[0];
  const all = state.rooms.flatMap(lights);
  const on = all.filter((z) => levelOf(z, preview) > 0).length;
  const extra = state.rooms.filter((r) => !plan?.rooms[r.id]);
  const roomOn = room?.zones.filter((z) => z.level > 0) ?? [];
  const pairingNow = pairing.step === "connecting" || pairing.step === "press";
  const attempt = (path: string, body?: unknown) => post(path, body).catch((e: Error) => onError(e.message));
  const allShades = (level: number) => void Promise.all(state.shades.map((s) => attempt(`shades/${s.id}`, { level })));

  return (
    <main>
      <div className="sky" aria-hidden><i /><i /><i /></div>
      <header className="top">
        <h1><span>{state.name}</span><small>{state.building}</small></h1>
        <div className="now">
          <p className="time">{clock(sky.there)}</p>
          <p>{weather ? `${weather.temp}° ${weather.summary.toLowerCase()}` : ""}{weather && sky.line ? ". " : ""}{sky.line}</p>
        </div>
      </header>
      {(link === "lost" || link === "away") && (
        <p className="banner" role="status">{link === "away" ? "The Mac at home isn't connected, so controls won't work until it's back." : "Lost the connection. Trying again."}</p>
      )}

      {lit ? (
        <>
          <figure className="hero">
            <Weave rooms={state.rooms} preview={preview} />
            <figcaption><b>{on === 0 ? "Every light off" : `${on} of ${all.length} lights on`}</b><span>{preview ? "Preview" : "Each thread is one light"}</span></figcaption>
          </figure>

          <section aria-label="Scenes">
            <Keypads keypads={state.keypads} rooms={state.rooms} onPreview={setPreview} onError={onError} />
          </section>

          <section className="panel lights" aria-label="Lights">
            {plan && Object.keys(plan.rooms).length > 0 && <Plan plan={plan} rooms={state.rooms} shades={working(sources.shades) ? state.shades : []} preview={preview} selected={room.id} onSelect={setSelected} />}
            <div className="room-panel">
              <header>
                <h2>{room.name}</h2>
                <button className="chip" disabled={!roomOn.length} onClick={() => void Promise.all(roomOn.map((z) => attempt(`zones/${z.id}`, { level: 0 })))}>Turn off</button>
              </header>
              <div className="dimmers">{room.zones.map((z) => <Dimmer key={z.id} zone={z} onError={onError} />)}</div>
              {extra.length > 0 && (
                <div className="chips">{extra.map((r) => <button key={r.id} className="chip" aria-pressed={r.id === room.id} onClick={() => setSelected(r.id)}>{r.name}</button>)}</div>
              )}
            </div>
          </section>
        </>
      ) : (
        <Panel title="Lutron" source={sources.lights} className="lights">{null}</Panel>
      )}
      {sources.lights.mode === "setup" && (
        <p className="pairing"><button className="primary" aria-busy={pairingNow} onClick={() => { if (!pairingNow) void attempt("lights/pair"); }}>Pair Lutron</button><span role="status">{pairing.message}</span></p>
      )}

      <div className="rest">
        <Panel title="Shades" source={sources.shades} className="shades"
          aside={working(sources.shades) && <span className="pair"><button onClick={() => allShades(100)}>Open all</button><button onClick={() => allShades(0)}>Close all</button></span>}>
          {state.shades.map((s) => <ShadeControl key={s.id} shade={s} onError={onError} />)}
        </Panel>
        <Panel title="Music" source={sources.music} className="music">
          {state.players.map((p) => <Speaker key={p.id} player={p} onError={onError} />)}
        </Panel>
        <Panel title="Vestaboard" source={sources.board} className="vesta">
          <Board board={state.board} live={sources.board.mode === "live"} onError={onError} />
        </Panel>
      </div>

      <footer>
        <ul>{([["Lutron", sources.lights], ["Somfy", sources.shades], ["Sonos", sources.music], ["Vestaboard", sources.board]] as const).map(([name, s]) => (
          <li key={name}>{name} <Status source={s} /></li>
        ))}</ul>
        <div className="looks" role="group" aria-label="Appearance">
          {LOOKS.map(([id, name]) => <button key={id} aria-pressed={look === id} onClick={() => setLook(id)}>{name}</button>)}
        </div>
      </footer>
      <div className="toast" role="alert" data-show={!!toast}>{toast}</div>
    </main>
  );
}
