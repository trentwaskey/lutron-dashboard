/**
 * The public side of the dashboard. It holds no house logic: it checks the private key, streams state to open
 * screens, and passes taps to the Mac at home over Redis. If nobody is listening at home, it says so.
 */
import { createHash, randomUUID, timingSafeEqual } from "node:crypto";
import http, { type IncomingMessage, type ServerResponse } from "node:http";
import { createClient } from "redis";
import { WebSocketServer, type WebSocket } from "ws";

const STATE = "home:state", REQUESTS = "home:requests", REPLIES = "home:replies";
const COOKIE = "home_key", MAX_BODY = 20_000, REPLY_MS = 10_000;
const env = (name: string) => process.env[name]?.trim() || "";
const redisUrl = () => env("REDIS_URL") || env("KV_URL");

type Reply = { id: string; status: number; type: string; body: string };
const waiting = new Map<string, (r: Reply) => void>();
const screens = new Set<WebSocket>();

const digest = (s: string) => createHash("sha256").update(s).digest();
const matches = (given: string | undefined, name: string) => !!given && env(name).length >= 24 && timingSafeEqual(digest(given), digest(env(name)));
const cookie = (req: IncomingMessage) => req.headers.cookie?.split(/;\s*/).find((c) => c.startsWith(`${COOKIE}=`))?.slice(COOKIE.length + 1);
const sameOrigin = (req: IncomingMessage) => {
  try { return new URL(req.headers.origin ?? "").host === req.headers.host; } catch { return false; }
};

async function open() {
  const client = createClient({ url: redisUrl(), socket: { connectTimeout: 5000 } });
  const listener = client.duplicate();
  for (const c of [client, listener]) c.on("error", (e: Error) => console.error("redis", e.name));
  await Promise.all([client.connect(), listener.connect()]);
  await listener.subscribe(STATE, (m) => { for (const s of screens) if (s.readyState === s.OPEN) s.send(m); });
  await listener.subscribe(REPLIES, (m) => { const r = JSON.parse(m) as Reply; waiting.get(r.id)?.(r); });
  return client;
}
let link: ReturnType<typeof open> | undefined;
const store = () => (link ??= open().catch((e) => { link = undefined; throw e; }));

function send(res: ServerResponse, status: number, body: unknown, headers: Record<string, string> = {}) {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers });
  res.end(body === undefined ? "" : JSON.stringify(body));
}

async function read(req: IncomingMessage) {
  const parts: Buffer[] = [];
  let size = 0;
  for await (const p of req) { size += p.length; if (size > MAX_BODY) throw new RangeError("Too much"); parts.push(p); }
  return Buffer.concat(parts).toString();
}

async function handle(req: IncomingMessage, res: ServerResponse) {
  const path = new URL(req.url ?? "/", "http://x").pathname;

  // The Mac at home collects the tokens you keep in Vercel. This uses its own key, never the link's.
  if (path === "/api/agent") {
    if (!matches(req.headers.authorization?.replace(/^Bearer /, ""), "HOME_AGENT_KEY")) return send(res, 401, { detail: "No" });
    return send(res, 200, { REDIS_URL: redisUrl(), TAHOMA_TOKEN: env("TAHOMA_TOKEN"), VESTABOARD_TOKEN: env("VESTABOARD_TOKEN") });
  }
  if (req.method === "POST" && !sameOrigin(req)) return send(res, 403, { detail: "Wrong origin" });
  if (path === "/api/enter") {
    const key = req.headers["x-home-key"];
    if (typeof key !== "string" || !matches(key, "HOME_KEY")) return send(res, 401, { detail: "This link isn't right" });
    return send(res, 204, undefined, { "Set-Cookie": `${COOKIE}=${key}; Path=/; Max-Age=31536000; HttpOnly; Secure; SameSite=Strict` });
  }
  if (!matches(cookie(req), "HOME_KEY")) return send(res, 401, { detail: "Open your private link" });

  const body = req.method === "POST" ? await read(req) : "";
  const id = randomUUID();
  const client = await store();
  const reply = new Promise<Reply | null>((done) => {
    const timer = setTimeout(() => done(null), REPLY_MS);
    waiting.set(id, (r) => { clearTimeout(timer); done(r); });
  });
  try {
    const home = await client.publish(REQUESTS, JSON.stringify({ id, method: req.method, path, body }));
    if (!home) return send(res, 503, { detail: "The Mac at home isn't connected" });
    const r = await reply;
    if (!r) return send(res, 504, { detail: "Home didn't answer" });
    const art = r.status === 200 && r.type.startsWith("image/");
    res.writeHead(r.status, { "Content-Type": r.type, "X-Content-Type-Options": "nosniff", "Cache-Control": art ? "private, max-age=86400" : "no-store" });
    res.end(Buffer.from(r.body, "base64"));
  } finally { waiting.delete(id); }
}

const server = http.createServer((req, res) => {
  handle(req, res).catch((e: Error) => {
    console.error("relay", e.name);
    if (!res.headersSent) send(res, e instanceof RangeError ? 413 : 502, { detail: "The link to home is down" });
  });
});

const sockets = new WebSocketServer({ noServer: true, maxPayload: 1024 });
server.on("upgrade", (req, socket, head) => {
  if (!sameOrigin(req) || !matches(cookie(req), "HOME_KEY")) return void socket.end("HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n");
  sockets.handleUpgrade(req, socket, head, async (ws) => {
    ws.on("close", () => screens.delete(ws));
    ws.on("error", () => ws.terminate());
    try {
      const client = await store();
      screens.add(ws);
      // The state key expires when home stops refreshing it, so a missing key means home is offline.
      const check = async (first: boolean) => {
        const state = await client.get(STATE);
        if (ws.readyState === ws.OPEN && (first || !state)) ws.send(state ?? '{"away":true}');
      };
      await check(true);
      const timer = setInterval(() => void check(false).catch(() => ws.terminate()), 45_000);
      ws.on("close", () => clearInterval(timer));
    } catch { ws.close(1011); }
  });
});

export default server;
