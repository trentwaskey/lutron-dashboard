import { useRef, type CSSProperties, type PointerEvent } from "react";
import { post, useLevel, type Player, type Shade, type Zone } from "./home";

type Err = { onError: (m: string) => void };

/** Drawn after the RadioRA 3 dimmer: a paddle with one lit line. Drag anywhere, tap to toggle. */
export function Dimmer({ zone, onError }: { zone: Zone } & Err) {
  const { value, set, done } = useLevel(zone.level, (level) => post(`zones/${zone.id}`, { level }), onError);
  const drag = useRef<{ y: number; from: number; moved: boolean } | null>(null);
  const last = useRef(value || 60);
  if (value > 0) last.current = value;

  const move = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const dy = d.y - e.clientY;
    if (!d.moved && Math.abs(dy) < 5) return;
    d.moved = true;
    if (zone.dimmable) set(d.from + (dy / e.currentTarget.clientHeight) * 100);
  };
  const end = (cancelled: boolean) => {
    if (drag.current && !drag.current.moved && !cancelled) set(value ? 0 : zone.dimmable ? last.current : 100);
    drag.current = null;
    done();
  };
  const step = zone.dimmable ? 5 : 100;
  const keys: Record<string, number> = { ArrowUp: value + step, ArrowRight: value + step, ArrowDown: value - step, ArrowLeft: value - step, Home: 0, End: 100, " ": value ? 0 : last.current };
  return (
    <div className="dimmer" data-fan={zone.fan}>
      <div className="paddle" data-switch={!zone.dimmable} role="slider" tabIndex={0} aria-label={zone.name} aria-orientation="vertical"
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={value} aria-valuetext={value ? `${value}%` : "Off"}
        style={{ "--v": value / 100 } as CSSProperties}
        onPointerDown={(e) => { if (drag.current || e.button) return; e.currentTarget.setPointerCapture(e.pointerId); drag.current = { y: e.clientY, from: value, moved: false }; }}
        onPointerMove={move} onPointerUp={() => end(false)} onPointerCancel={() => end(true)}
        onKeyDown={(e) => { if (e.key in keys) { e.preventDefault(); set(keys[e.key]); done(); } }}>
        <span className="led"><i /></span>
      </div>
      <b>{value ? (zone.dimmable ? `${value}%` : "On") : "Off"}</b>
      <span>{zone.name}</span>
    </div>
  );
}

export function Range({ label, value, onChange, onDone, className = "" }: {
  label: string; value: number; onChange: (v: number) => void; onDone: () => void; className?: string;
}) {
  return <input type="range" className={`range ${className}`} min={0} max={100} value={value} aria-label={label}
    style={{ "--v": value / 100 } as CSSProperties} onChange={(e) => onChange(+e.target.value)} onPointerUp={onDone} onKeyUp={onDone} onBlur={onDone} />;
}

/** A window. The shade comes down over the glass as it closes. */
export function ShadeControl({ shade, onError }: { shade: Shade } & Err) {
  const { value, set, done } = useLevel(shade.open ?? 0, (level) => post(`shades/${shade.id}`, { level }), onError);
  const known = shade.open !== null;
  const slide = shade.positional !== false;
  return (
    <div className="shade">
      <div className="window" aria-hidden><i style={{ transform: `scaleY(${known ? 1 - value / 100 : 0.5})` }} /></div>
      <div className="shade-body">
        <p><span>{shade.name}</span><b>{!known ? "Position unknown" : !slide ? (value ? "Sent open" : "Sent closed") : value === 100 ? "Open" : value === 0 ? "Closed" : `${value}% open`}</b></p>
        {slide ? <Range label={`${shade.name} shade, percent open`} value={value} onChange={set} onDone={done} /> : (
          <div className="pair"><button onClick={() => { set(100); done(); }} aria-label={`Open ${shade.name}`}>Open</button><button onClick={() => { set(0); done(); }} aria-label={`Close ${shade.name}`}>Close</button></div>
        )}
      </div>
    </div>
  );
}

const ICON = {
  play: "M7 4.5v15l12-7.5z", pause: "M7 5h3.5v14H7zM13.5 5H17v14h-3.5z",
  next: "M5 5v14l10-7zM16.5 5H19v14h-2.5z", previous: "M19 5v14L9 12zM5 5h2.5v14H5z",
};
const Icon = ({ name }: { name: keyof typeof ICON }) => <svg viewBox="0 0 24 24" aria-hidden><path d={ICON[name]} /></svg>;

export function Speaker({ player: p, onError }: { player: Player } & Err) {
  const { value, set, done } = useLevel(p.volume, (volume) => post(`music/${p.id}`, { action: "volume", volume }), onError);
  const act = (action: string) => post(`music/${p.id}`, { action }).catch((e: Error) => onError(e.message));
  const idle = !p.title;
  return (
    <div className="speaker">
      {p.art && <img src={p.art} alt="" width={72} height={72} />}
      <div className="track">
        <p className="speaker-room">{p.name}</p>
        <p className="title">{p.title || "Nothing playing"}</p>
        {p.artist && <p className="artist">{p.artist}</p>}
      </div>
      {!p.tv && (
        <div className="transport">
          <button aria-label={`Previous track, ${p.name}`} disabled={idle} onClick={() => act("previous")}><Icon name="previous" /></button>
          <button aria-label={`${p.playing ? "Pause" : "Play"}, ${p.name}`} disabled={idle} onClick={() => act(p.playing ? "pause" : "play")}><Icon name={p.playing ? "pause" : "play"} /></button>
          <button aria-label={`Next track, ${p.name}`} disabled={idle} onClick={() => act("next")}><Icon name="next" /></button>
        </div>
      )}
      <label className="volume"><span>Volume</span>
        <Range label={`${p.name} volume`} value={value} onChange={set} onDone={done} /><b>{value}</b></label>
    </div>
  );
}
