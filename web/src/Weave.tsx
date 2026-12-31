import type { CSSProperties } from "react";
import { levelOf, lights, type Preview, type Room } from "./home";

const WIDTH = 1920, PERIOD = 160, DROP = 52, STEP = 7.4;
const ZIGZAG = Array.from({ length: (WIDTH / PERIOD) * 2 + 1 }, (_, i) => `${i ? "L" : "M"}${(i * PERIOD) / 2} ${i % 2 ? DROP : 0}`).join("");

/** The signature. One thread per light, woven room by room; a thread warms as its light comes up. */
export function Weave({ rooms, preview }: { rooms: Room[]; preview: Preview }) {
  const threads = rooms.flatMap((r) => lights(r));
  const end = (threads.length - 1) * STEP + 8;
  const ground = `${ZIGZAG}L${WIDTH} ${end}${[...ZIGZAG.matchAll(/[ML]([\d.]+) ([\d.]+)/g)].reverse().map(([, x, y]) => `L${x} ${+y + end}`).join("")}Z`;
  const height = DROP + threads.length * STEP + 6;
  return (
    <svg className="weave" viewBox={`0 0 ${WIDTH} ${height}`} preserveAspectRatio="xMidYMid slice" aria-hidden>
      <path d={ground} className="ground" />
      {threads.map((z, i) => {
        const level = levelOf(z, preview) / 100;
        return (
          <g key={z.id} transform={`translate(0 ${i * STEP + 4})`}>
            <path d={ZIGZAG} className="thread" style={{ stroke: `var(--t${[0, 3, 1, 4, 2, 5, 1, 0, 4, 3, 2][i % 11]})` }} />
            <path d={ZIGZAG} className="thread lit" style={{ "--on": level ? 1 : 0, "--warm": `${Math.round((0.12 + level * 0.88 - (i % 3) * 0.05) * 100)}%`, transitionDelay: `${i * 14}ms` } as CSSProperties} />
          </g>
        );
      })}
    </svg>
  );
}
