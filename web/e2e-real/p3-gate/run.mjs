// P3-S8 gate walk-through: real browser, real OpenAI, the session database.
// One persistent Chrome profile per actor, kept between steps, so each step runs
// on its own and is checked before the next (real money).
// Usage (from web/): node e2e-real/p3-gate/run.mjs e2e-real/p3-gate/<step>.mjs
// Env: WEB_URL, API_LOG (the API's JSON log, for emails), GATE_DIR (profiles and state).
// Start the worker with WORKER_PERIODIC=false so the morning digest and job refresh do
// not run (and spend) during the walk: the spend per step must be the walk's own.
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "../..");
const SHOTS = path.join(ROOT, "test-results/p3-gate");
const GATE = process.env.GATE_DIR ?? "/tmp/p3-gate";
const BASE = process.env.WEB_URL ?? "http://localhost:3138";
const LOG = process.env.API_LOG;
mkdirSync(SHOTS, { recursive: true });
mkdirSync(GATE, { recursive: true });
const STATE = path.join(GATE, "state.json");
const state = existsSync(STATE) ? JSON.parse(readFileSync(STATE, "utf8")) : {};
const save = () => writeFileSync(STATE, JSON.stringify(state, null, 2));

const contexts = [];
async function open(actor) {
  const ctx = await chromium.launchPersistentContext(path.join(GATE, `profile-${actor}`), {
    channel: "chrome",
    headless: true,
    baseURL: BASE,
    viewport: { width: 1280, height: 800 },
    acceptDownloads: true,
  });
  contexts.push(ctx);
  const page = ctx.pages()[0] ?? (await ctx.newPage());
  page.on("console", (m) => {
    if (["error", "warning"].includes(m.type()))
      appendFileSync(path.join(SHOTS, "console.log"), `[${new Date().toISOString()}] ${actor} ${m.type()}: ${m.text()}\n`);
  });
  return page;
}

/** Full-page screenshots at 1280 and 360, with a sideways-scroll check on the phone. */
async function shot(page, name) {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.waitForTimeout(200);
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
  await page.setViewportSize({ width: 360, height: 740 });
  await page.waitForTimeout(200);
  const w = await page.evaluate(() => document.documentElement.scrollWidth);
  if (w > 360) console.log(`WARNING: ${name} scrolls sideways at 360 px (${w})`);
  await page.screenshot({ path: path.join(SHOTS, `${name}-360.png`), fullPage: true });
  await page.setViewportSize({ width: 1280, height: 800 });
}

/** Emails to `to` in the API log (console sender), oldest first. */
function emails(to) {
  return readFileSync(LOG, "utf8")
    .split("\n")
    .map((l) => l.replace(/^\[api\] /, ""))
    .filter((l) => l.startsWith("{") && l.includes('"email (console)"') && l.includes(`"${to}"`))
    .map((l) => JSON.parse(l))
    .filter((e) => e.to === to);
}

async function waitEmail(to, after, match = () => true) {
  for (let i = 0; i < 150; i++) {
    const found = emails(to).slice(after).find(match);
    if (found) return found;
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`no email to ${to}`);
}

async function signIn(page, email, next = "/") {
  await page.goto(next === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(next)}`);
  await page.waitForLoadState("networkidle");
  if (!new URL(page.url()).pathname.startsWith("/sign-in")) return;
  await page.getByLabel("Email").fill(email);
  const before = emails(email).length;
  await page.getByRole("button", { name: "Email me a code" }).click();
  const mail = await waitEmail(email, before);
  await page.getByLabel("Digit 1 of 6").click();
  await page.keyboard.type(mail.text.match(/\b(\d{6})\b/)[1]);
  await page.waitForURL((u) => !u.pathname.startsWith("/sign-in"), { timeout: 20000 });
}

/** Python with the backend's settings (the session database), printing one JSON line. */
function py(code, ...args) {
  const out = execFileSync("uv", ["run", "python", "-c", code, ...args], {
    cwd: path.resolve(ROOT, "../backend"),
    env: { ...process.env, LOG_LEVEL: "WARNING" },
    encoding: "utf8",
  });
  const line = out.trim().split("\n").pop();
  return line ? JSON.parse(line) : null;
}

/** SQL on the session database; returns rows as lists. */
function sql(query, ...params) {
  return py(
    [
      "import json, sys, psycopg",
      "from app.core.config import get_settings",
      "with psycopg.connect(get_settings().psycopg_dsn) as c:",
      "    cur = c.execute(sys.argv[1], sys.argv[2:] or None)",
      "    rows = cur.fetchall() if cur.description else []",
      "print(json.dumps(rows, default=str))",
    ].join("\n"),
    query,
    ...params,
  );
}

function spent() {
  return py(
    [
      "import asyncio, json",
      "from app.llm import budget",
      "s = asyncio.run(budget.summary())",
      "print(json.dumps(round(sum(r['cost_usd'] for r in s['rows'] if r['session'] == 'P3-S8'), 6)))",
    ].join("\n"),
  );
}

const step = await import(path.resolve(process.argv[2]));
const t0 = Date.now();
const c0 = spent();
try {
  await step.default({ open, shot, state, save, emails, waitEmail, signIn, py, sql, SHOTS, BASE });
  const secs = ((Date.now() - t0) / 1000).toFixed(1);
  const cost = (spent() - c0).toFixed(6);
  console.log(`STEP ${path.basename(process.argv[2])} done in ${secs} s, cost $${cost}`);
  appendFileSync(path.join(SHOTS, "steps.log"), `${new Date().toISOString()} ${path.basename(process.argv[2])}${process.env.SAY ? ` "${process.env.SAY}"` : ""} ${secs}s $${cost}\n`);
} finally {
  save();
  for (const c of contexts) await c.close();
}
