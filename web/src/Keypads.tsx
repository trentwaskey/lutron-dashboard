import { useState } from "react";
import { post, type Button, type Keypad, type Preview, type Room, type Zone } from "./home";

type Pick = { pad: Keypad; button: Button };

/** The brightest answer to "what's on right now": the lit button that controls the most. */
function current(keypads: Keypad[]): Pick | undefined {
  const all = keypads.flatMap((pad) => pad.buttons.map((button) => ({ pad, button })));
  const size = (p: Pick) => (p.button.lit ? 1000 : 0) + Object.keys(p.button.loads).length;
  return all.sort((a, b) => size(b) - size(a))[0];
}

/** Four window linears at the same level read as one line, not four. */
function lines(zones: Zone[], loads: Button["loads"]) {
  const out: { name: string; level: number; dimmable: boolean }[] = [];
  for (const z of zones) {
    const level = loads[z.id], same = zones.filter((o) => /^Linear\b/.test(o.name) && loads[o.id] === level);
    const name = /^Linear\b/.test(z.name) && same.length > 1 ? `${same.length} linears` : z.name;
    if (!out.some((l) => l.name === name && l.level === level)) out.push({ name, level, dimmable: z.dimmable });
  }
  return out;
}

function Does({ pick: { pad, button }, rooms }: { pick: Pick; rooms: Room[] }) {
  const known = Object.keys(button.loads).length > 0;
  const groups = rooms.map((r) => ({ name: r.name, zones: r.zones.filter((z) => button.loads[z.id] > 0) })).filter((g) => g.zones.length);
  const off = rooms.filter((r) => r.zones.some((z) => button.loads[z.id] === 0));
  return (
    <div className="does">
      <h3>{button.name}<span>{pad.name} keypad{button.lit ? ", on now" : ""}</span></h3>
      {!known && <p>Reading this button from Lutron.</p>}
      {groups.map((g) => (
        <div key={g.name} className="does-room">
          <h4>{g.name}</h4>
          <ul>{lines(g.zones, button.loads).map((l) => (
            <li key={l.name + l.level}><span>{l.name}</span><i><b style={{ transform: `scaleX(${l.level / 100})` }} /></i>
              <em>{l.dimmable ? `${l.level}%` : "On"}</em></li>
          ))}</ul>
        </div>
      ))}
      {off.length > 0 && <p>{groups.length ? "Everything else off in the " : "Turns off the "}{new Intl.ListFormat("en").format(off.map((r) => r.name.toLowerCase()))}.</p>}
      {button.toggle && known && <p>Press again to turn off.</p>}
    </div>
  );
}

/** The keypads on your walls. Same buttons, same lights, and a tap here is a press there. */
export function Keypads({ keypads, rooms, onPreview, onError }: {
  keypads: Keypad[]; rooms: Room[]; onPreview: (p: Preview) => void; onError: (m: string) => void;
}) {
  const [over, setOver] = useState<string | null>(null);
  const [tapped, setTapped] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const find = (id: string | null) => {
    for (const pad of keypads) { const button = pad.buttons.find((b) => b.id === id); if (button) return { pad, button }; }
  };
  const shown = find(over) ?? find(tapped) ?? current(keypads);

  const look = (b: Button | null) => { setOver(b?.id ?? null); onPreview(b && Object.keys(b.loads).length ? b.loads : null); };
  const press = async (b: Button) => {
    if (busy) return;
    setBusy(b.id); setTapped(b.id); look(null);
    try { await post(`buttons/${b.id}/press`); } catch (e) { onError((e as Error).message); }
    setBusy(null);
  };
  return (
    <div className="keypads">
      <div className="plates">
        {keypads.map((pad) => (
          <div key={pad.id} className="plate-wrap" role="group" aria-label={`${pad.name} keypad`}>
            <div className="plate">
              {pad.buttons.map((b) => (
                <button key={b.id} aria-pressed={b.lit} aria-busy={busy === b.id} onClick={() => void press(b)}
                  onPointerEnter={(e) => { if (e.pointerType === "mouse") look(b); }} onPointerLeave={(e) => { if (e.pointerType === "mouse") look(null); }}>
                  <span>{b.name}</span><i aria-hidden />
                </button>
              ))}
            </div>
            <p aria-hidden>{pad.name}</p>
          </div>
        ))}
      </div>
      {shown && <Does pick={shown} rooms={rooms} />}
    </div>
  );
}
