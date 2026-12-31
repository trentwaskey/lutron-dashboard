import { memo, useEffect, useRef, useState } from "react";
import { post, type HomeState } from "./home";

const FLAPS = [..." ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890!@#$()", "", "-", "", "+", "&", "=", ";", ":", "", "'", '"', "%", ",", ".", "", "", "/", "?", "", "°"];
const COLOR: Record<number, string> = {
  63: "#d5372c", 64: "#ea7e2c", 65: "#f0b93a", 66: "#3f8f53", 67: "#2f6fb3", 68: "#7b4f9d", 69: "#f1f0ea", 70: "#0b0c0e", 71: "#f1f0ea",
};
const STEP = 55;

/** One flap. It turns through a few characters on its way to the new one, like the real thing. */
const Flap = memo(function Flap({ code, delay, heart }: { code: number; delay: number; heart: boolean }) {
  const [shown, setShown] = useState(code);
  const from = useRef(code);
  useEffect(() => {
    if (from.current === code) return;
    from.current = code;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) { setShown(code); return; }
    let left = 4 + Math.floor(Math.random() * 4), timer: ReturnType<typeof setTimeout>;
    const turn = () => {
      setShown(left-- > 0 ? 1 + Math.floor(Math.random() * 36) : code);
      if (left >= 0) timer = setTimeout(turn, STEP);
    };
    timer = setTimeout(turn, delay);
    return () => clearTimeout(timer);
  }, [code, delay]);
  return <span className="flap" style={{ background: COLOR[shown] }}><i>{shown === 62 && heart ? "♥" : FLAPS[shown]}</i></span>;
});

const read = (grid: number[][]) =>
  grid.map((r) => r.map((c) => (c >= 63 ? " " : FLAPS[c] || " ")).join("").trim().replace(/\s+/g, " ")).filter(Boolean).join(", ") || "Color artwork";

const PRESETS = [["golden", "Golden hour"], ["weather", "Weather"], ["playing", "Now playing"], ["art", "Artwork"]] as const;

export function Board({ board, live, onError }: { board: HomeState["board"]; live: boolean; onError: (m: string) => void }) {
  const [draft, setDraft] = useState<number[][] | null>(null);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const [sending, setSending] = useState(false);
  const latest = useRef(0);

  const preview = async (kind: string, value = "") => {
    const id = ++latest.current;
    try {
      const { grid } = await post<{ grid: number[][] }>("board/preview", { kind, text: value });
      if (id === latest.current) { setDraft(grid); setProblem(""); }
    } catch (e) {
      if (id === latest.current) { setProblem((e as Error).message); if (kind === "text") setDraft(null); }
    }
  };
  const clear = () => { latest.current++; setDraft(null); setText(""); setProblem(""); };
  const type = (value: string) => {
    setText(value);
    if (value.trim()) void preview("text", value);
    else { latest.current++; setDraft(null); setProblem(""); }
  };
  const send = async () => {
    if (!draft || sending) return;
    setSending(true);
    try { await post("board", { grid: draft }); clear(); } catch (e) { onError((e as Error).message); }
    setSending(false);
  };

  const grid = draft ?? board.grid;
  const { rows, cols } = board;
  return (
    <>
      <div className="board" role="img" aria-label={`${draft ? "Preview" : "On the board"}: ${read(grid)}`}
        style={{ gridTemplateColumns: `repeat(${cols}, 1fr)` }}>
        {grid.flatMap((row, r) => row.map((code, c) => (
          <Flap key={`${rows}-${r}-${c}`} code={code} delay={c * 16 + r * 24} heart={rows < 6} />
        )))}
      </div>
      <p className="board-status" data-draft={!!draft}>
        {draft ? "Preview. Not on the board yet." : live ? "On the board now" : "On the simulated board"}
      </p>
      <div className="chips">
        {PRESETS.map(([kind, name]) => (
          <button key={kind} className="chip" onClick={() => { setText(""); void preview(kind); }}>{name}</button>
        ))}
      </div>
      <form className="compose" onSubmit={(e) => { e.preventDefault(); void send(); }}>
        <textarea rows={2} value={text} onChange={(e) => type(e.target.value)} placeholder="Write a message"
          aria-label="Message for the board" aria-invalid={!!problem && !!text} aria-describedby="board-problem" />
        <div className="compose-actions">
          <p id="board-problem" role="alert">{problem}</p>
          {(draft || text) && <button type="button" className="quiet" onClick={clear}>Discard</button>}
          <button className="primary" disabled={!draft} aria-busy={sending}>Send to board</button>
        </div>
      </form>
    </>
  );
}
