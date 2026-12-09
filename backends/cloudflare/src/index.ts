import initSqlJs from "sql.js";
import wasm from "sql.js/dist/sql-wasm.wasm";          // wrangler imports .wasm as a WebAssembly.Module
import SCHEMA from "../../../schema.sql";              // Text rule in wrangler.toml
import HOST_TOKENS from "../../../host_tokens.json";

interface Env { BUCKET: R2Bucket; DB_KEY?: string }

const DAILY_NUM = ["inputTokens", "outputTokens", "cacheCreationTokens", "cacheReadTokens",
                   "totalTokens", "totalCost"];
const BREAKDOWN_NUM = ["inputTokens", "outputTokens", "cacheCreationTokens", "cacheCreation1hTokens",
                       "cacheReadTokens", "cost", "storedCost"];
const DAILY_COLS = ["host", "period", "agent", ...DAILY_NUM, "modelsUsed", "metadata", "raw", "receivedAt"];
const BREAKDOWN_COLS = ["host", "period", "agent", "modelName", ...BREAKDOWN_NUM];
const insert = (t: string, c: string[]) =>
  `INSERT OR REPLACE INTO ${t} (${c.join(",")}) VALUES (${c.map(() => "?").join(",")})`;
const INSERT_DAILY = insert("daily", DAILY_COLS);
const INSERT_BREAKDOWN = insert("modelBreakdown", BREAKDOWN_COLS);

const sqlPromise = initSqlJs({
  instantiateWasm: (imports, done) => {
    WebAssembly.instantiate(wasm, imports).then((inst) => done(inst));
    return {};
  },
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

async function sha256hex(s: string) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Same limits and rules as core/python/ledger.py (parse_payload); keep the two in step.
const MAX_BODY_BYTES = 2 * 1024 * 1024;
const MAX_DAYS = 1500;
const MAX_BREAKDOWNS = 50;
const MAX_STR = 200;
const MAX_DAY_JSON = 16 * 1024;
const MAX_NUM = 1e15;
const PERIOD_RE = /^\d{4}-\d{2}-\d{2}$/;

const isObj = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const numOk = (v: unknown) =>
  v === undefined || v === null || (typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= MAX_NUM);
const strOk = (v: unknown) => typeof v === "string" && v.length > 0 && v.length <= MAX_STR;

function dayOk(d: unknown): boolean {
  if (!isObj(d) || typeof d.period !== "string" || !PERIOD_RE.test(d.period)) return false;
  if ("agent" in d && !strOk(d.agent)) return false;
  if (!DAILY_NUM.every((c) => numOk(d[c]))) return false;
  const models = d.modelsUsed;
  if (models !== undefined && models !== null &&
      !(Array.isArray(models) && models.length <= MAX_BREAKDOWNS && models.every(strOk))) return false;
  if (d.metadata !== undefined && d.metadata !== null && !isObj(d.metadata)) return false;
  const bds = d.modelBreakdowns;
  if (bds !== undefined && bds !== null) {
    if (!Array.isArray(bds) || bds.length > MAX_BREAKDOWNS) return false;
    for (const m of bds) {
      if (!isObj(m) || ("modelName" in m && !strOk(m.modelName))) return false;
      if (!BREAKDOWN_NUM.every((c) => numOk(m[c]))) return false;
    }
  }
  return JSON.stringify(d).length <= MAX_DAY_JSON;
}

const less = (a: unknown, b: unknown) => ((a as number) ?? 0) < ((b as number) ?? 0);

const j = (v: unknown) => (v === undefined || v === null ? null : JSON.stringify(v));

// A day whose totalTokens or totalCost would go down is skipped (stale or tampered snapshot), as in ledger.py.
function apply(db: any, host: string, days: any[]) {
  const now = new Date().toISOString().slice(0, 19) + "+00:00";   // same format as the Python backends
  db.exec(SCHEMA);
  db.exec("BEGIN");
  let rows = 0, written = 0;
  const stale: string[] = [];
  const sel = db.prepare("SELECT totalTokens, totalCost FROM daily WHERE host=? AND period=? AND agent=?");
  for (const d of days) {
    const key = [host, d.period, d.agent ?? "all"];
    sel.bind(key);
    const old = sel.step() ? sel.get() : null;
    sel.reset();
    if (old && (less(d.totalTokens, old[0]) || less(d.totalCost, old[1]))) {
      stale.push(d.period);
      continue;
    }
    db.run(INSERT_DAILY, [...key, ...DAILY_NUM.map((c) => d[c] ?? null),
                          j(d.modelsUsed), j(d.metadata), JSON.stringify(d), now]);
    db.run("DELETE FROM modelBreakdown WHERE host=? AND period=? AND agent=?", key);
    for (const m of d.modelBreakdowns ?? []) {
      db.run(INSERT_BREAKDOWN, [...key, m.modelName ?? "unknown", ...BREAKDOWN_NUM.map((c) => m[c] ?? null)]);
      rows++;
    }
    written++;
  }
  sel.free();
  db.exec("COMMIT");
  return { days: written, modelRows: rows, stale };
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    if (req.method !== "POST") return json({ error: "POST only" }, 405);
    const auth = req.headers.get("authorization") ?? "";
    const host = auth.startsWith("Bearer ")
      ? (HOST_TOKENS as Record<string, string>)[await sha256hex(auth.slice(7).trim())]
      : undefined;
    if (!host) return json({ error: "unauthorized" }, 401);

    if (Number(req.headers.get("content-length") ?? 0) > MAX_BODY_BYTES)
      return json({ error: "payload too large" }, 413);
    let days: any[];
    try {
      const text = await req.text();
      if (text.length > MAX_BODY_BYTES) return json({ error: "payload too large" }, 413);
      days = (JSON.parse(text) as any).daily;
      if (!Array.isArray(days) || days.length > MAX_DAYS || !days.every(dayOk)) throw 0;
    } catch {
      return json({ error: "expected `ccusage daily --json` output" }, 400);
    }

    const SQL = await sqlPromise;
    const key = env.DB_KEY ?? "usage.db";
    for (let attempt = 0; attempt < 5; attempt++) {
      const obj = await env.BUCKET.get(key);
      if (!obj) return json({ error: "usage.db missing: bootstrap it (see below)" }, 500);
      const db = new SQL.Database(new Uint8Array(await obj.arrayBuffer()));
      const result = { host, ...apply(db, host, days) };
      const bytes = db.export();
      db.close();
      const put = await env.BUCKET.put(key, bytes, {
        onlyIf: { etagMatches: obj.etag },                 // returns null if someone wrote first
        httpMetadata: { contentType: "application/vnd.sqlite3", cacheControl: "max-age=60" },
      });
      if (put) return json(result);
      await new Promise((r) => setTimeout(r, 200 * 2 ** attempt));
    }
    return json({ error: "write contention, retry later" }, 503);
  },
};
