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

const j = (v: unknown) => (v === undefined || v === null ? null : JSON.stringify(v));

function apply(db: any, host: string, days: any[]): number {
  const now = new Date().toISOString().slice(0, 19) + "+00:00";   // same format as the Python backends
  db.exec(SCHEMA);
  db.exec("BEGIN");
  let rows = 0;
  for (const d of days) {
    const key = [host, d.period, d.agent ?? "all"];
    db.run(INSERT_DAILY, [...key, ...DAILY_NUM.map((c) => d[c] ?? null),
                          j(d.modelsUsed), j(d.metadata), JSON.stringify(d), now]);
    db.run("DELETE FROM modelBreakdown WHERE host=? AND period=? AND agent=?", key);
    for (const m of d.modelBreakdowns ?? []) {
      db.run(INSERT_BREAKDOWN, [...key, m.modelName ?? "unknown", ...BREAKDOWN_NUM.map((c) => m[c] ?? null)]);
      rows++;
    }
  }
  db.exec("COMMIT");
  return rows;
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    if (req.method !== "POST") return json({ error: "POST only" }, 405);
    const auth = req.headers.get("authorization") ?? "";
    const host = auth.startsWith("Bearer ")
      ? (HOST_TOKENS as Record<string, string>)[await sha256hex(auth.slice(7).trim())]
      : undefined;
    if (!host) return json({ error: "unauthorized" }, 401);

    let days: any[];
    try {
      days = ((await req.json()) as any).daily;
      if (!Array.isArray(days) || !days.every((d) => d && typeof d.period === "string")) throw 0;
    } catch {
      return json({ error: "expected `ccusage daily --json` output" }, 400);
    }

    const SQL = await sqlPromise;
    const key = env.DB_KEY ?? "usage.db";
    for (let attempt = 0; attempt < 5; attempt++) {
      const obj = await env.BUCKET.get(key);
      if (!obj) return json({ error: "usage.db missing: bootstrap it (see below)" }, 500);
      const db = new SQL.Database(new Uint8Array(await obj.arrayBuffer()));
      const rows = apply(db, host, days);
      const bytes = db.export();
      db.close();
      const put = await env.BUCKET.put(key, bytes, {
        onlyIf: { etagMatches: obj.etag },                 // returns null if someone wrote first
        httpMetadata: { contentType: "application/vnd.sqlite3", cacheControl: "max-age=60" },
      });
      if (put) return json({ host, days: days.length, modelRows: rows });
      await new Promise((r) => setTimeout(r, 200 * 2 ** attempt));
    }
    return json({ error: "write contention, retry later" }, 503);
  },
};
