import type { CSSProperties } from "react";
import { roomLevel, type FloorPlan, type Preview, type Room, type Shade } from "./home";

export function Plan({ plan, rooms, shades, preview, selected, onSelect }: {
  plan: FloorPlan;
  rooms: Room[]; preview: Preview; shades: Shade[]; selected: string; onSelect: (id: string) => void;
}) {
  const drawn = rooms.filter((r) => plan.rooms[r.id]);
  return (
    <svg className="plan" viewBox={plan.viewBox} role="group" aria-label="Floor plan. Choose a room to adjust its lights.">
      <defs>
        <radialGradient id="lamp">
          <stop offset="0" stopColor="var(--lamp-core)" />
          <stop offset=".45" stopColor="var(--lamp)" stopOpacity=".62" />
          <stop offset="1" stopColor="var(--lamp)" stopOpacity="0" />
        </radialGradient>
        {drawn.map((r) => <clipPath key={r.id} id={`clip-${r.id}`}><path d={plan.rooms[r.id].d} /></clipPath>)}
      </defs>
      <path className="floor" d={plan.floor} />
      <path className="terrace" d={plan.terrace} />
      {drawn.map((r) => {
        const level = roomLevel(r, preview) / 100;
        return (
          <g key={r.id} clipPath={`url(#clip-${r.id})`} className="glow" style={{ "--on": level ? 0.4 + level * 0.6 : 0 } as CSSProperties}>
            <path d={plan.rooms[r.id].d} className="wash" />
            {plan.rooms[r.id].lamps.map(([x, y, rad], i) => <circle key={i} cx={x} cy={y} r={rad} fill="url(#lamp)" />)}
          </g>
        );
      })}
      <path className="furniture" d={plan.furniture} />
      {plan.accent && <path className="blade" d={plan.accent} />}
      <path className="glass" d={plan.glass} />
      <path className="walls" d={plan.walls} />
      {shades.map((s) => {
        const at = plan.shades[s.id];
        return at && s.open !== null && (
          <line key={s.id} className="shade-line" pathLength={100} style={{ strokeDashoffset: s.open }}
            x1={at[0]} y1={at[1]} x2={at[2]} y2={at[3]} />
        );
      })}
      {drawn.map((r) => {
        const { d, short, label: [x, y] } = plan.rooms[r.id];
        const level = roomLevel(r, preview);
        return (
          <g key={r.id} className="room" role="button" tabIndex={0} aria-pressed={selected === r.id}
            aria-label={`${r.name}, ${level ? `lights at ${level}%` : "lights off"}`}
            onClick={() => onSelect(r.id)}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(r.id); } }}>
            <path d={d} />
            <text x={x} y={y}>{short}</text>
            <text x={x} y={y + 27} className="room-level">{level ? `${level}%` : "Off"}</text>
          </g>
        );
      })}
    </svg>
  );
}
