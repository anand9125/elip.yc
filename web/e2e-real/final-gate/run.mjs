// L6 final gate: both walk-throughs in a real browser on real OpenAI, on the session
// database. Every email is read from the local mail inbox (Mailpit), the way a person
// would. One persistent Chrome profile per actor, kept between steps, so each paid step
// runs on its own and is checked before the next.
// Usage (from web/): node e2e-real/final-gate/run.mjs e2e-real/final-gate/<step>.mjs
// Env: WEB_URL, GATE_DIR (profiles and state), MAIL_URL (default http://localhost:8025),
//      SESSION_STEP (ledger session, default L6).
// Start the stack with WORKER_PERIODIC=false so the digest tick and job refresh do not
// spend during the walk.
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "../..");
const SHOTS = path.join(ROOT, "test-results/final-gate");
const GATE = process.env.GATE_DIR ?? "/tmp/l6-gate";
const BASE = process.env.WEB_URL ?? "http://localhost:3146";
const MAIL = process.env.MAIL_URL ?? "http://localhost:8025";
const SESSION = process.env.SESSION_STEP ?? "L6";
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

/** Messages to `to` in the mail inbox, oldest first, each with its text body. */
async function emails(to) {
  const res = await fetch(`${MAIL}/api/v1/search?query=${encodeURIComponent(`to:"${to}"`)}&limit=200`);
  const list = (await res.json()).messages ?? [];
  const out = [];
  for (const m of list.reverse()) {
    const full = await (await fetch(`${MAIL}/api/v1/message/${m.ID}`)).json();
    out.push({ id: m.ID, subject: m.Subject, text: full.Text ?? "", html: full.HTML ?? "", created: m.Created });
  }
  return out;
}

async function waitEmail(to, after, match = () => true, tries = 150) {
  for (let i = 0; i < tries; i++) {
    const found = (await emails(to)).slice(after).find(match);
    if (found) return found;
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error(`no email to ${to}`);
}

/** Open one message in the inbox's own web page (a separate browser) and screenshot it. */
async function shotMail(mail, name) {
  const b = await chromium.launch({ channel: "chrome", headless: true });
  const p = await b.newPage({ viewport: { width: 1280, height: 800 } });
  await p.goto(`${MAIL}/view/${mail.id}`);
  await p.waitForLoadState("networkidle");
  await p.waitForTimeout(500);
  await p.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
  await b.close();
}

async function signIn(page, email, next = "/", name = null) {
  await page.goto(next === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(next)}`);
  await page.waitForLoadState("networkidle");
  if (!new URL(page.url()).pathname.startsWith("/sign-in")) return;
  await page.getByLabel("Email").fill(email);
  const before = (await emails(email)).length;
  await page.getByRole("button", { name: "Email me a code" }).click();
  const mail = await waitEmail(email, before);
  if (name) {
    console.log("EMAIL SUBJECT:", mail.subject, "\nEMAIL TEXT:\n" + mail.text);
    await shot(page, `${name}-code-sent`);
    await shotMail(mail, `${name}-inbox-code`);
  }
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
      "import asyncio, json, sys",
      "from app.llm import budget",
      "s = asyncio.run(budget.summary())",
      "print(json.dumps(round(sum(r['cost_usd'] for r in s['rows'] if r['session'] == sys.argv[1]), 6)))",
    ].join("\n"),
    SESSION,
  );
}

/** Send one chat message (candidate or company side) and print the reply, its tools and cards. */
async function say(page, text, { company = false } = {}) {
  const before = await page.getByTestId("assistant-message").count();
  await page.getByLabel(company ? "Message your hiring assistant" : "Message your recruiter").fill(text);
  const t = Date.now();
  await page.getByRole("button", { name: "Send" }).click();
  const reply = page.getByTestId("assistant-message").nth(before);
  await reply.waitFor({ timeout: 60000 });
  await page.waitForFunction(
    (i) => document.querySelectorAll('[data-testid="assistant-message"]')[i]?.getAttribute("data-status") !== "streaming",
    before,
    { timeout: 180000 },
  );
  const secs = ((Date.now() - t) / 1000).toFixed(1);
  console.log(`\n> ${text}\nreply in ${secs} s, status ${await reply.getAttribute("data-status")}`);
  for (const tool of await reply.getByTestId("tool-line").all())
    console.log("TOOL:", await tool.getAttribute("data-tool"), (await tool.innerText()).replace(/\n/g, " | ").slice(0, 400));
  const note = reply.getByTestId("memory-note");
  if (await note.count()) console.log("MEMORY NOTE:", (await note.allInnerTexts()).join(" / ").replace(/\n/g, " | "));
  console.log("REPLY:\n" + (await reply.innerText()));
  return reply;
}

const step = await import(path.resolve(process.argv[2]));
const t0 = Date.now();
const c0 = spent();
try {
  await step.default({ open, shot, shotMail, state, save, emails, waitEmail, signIn, say, py, sql, SHOTS, BASE, GATE });
  const secs = ((Date.now() - t0) / 1000).toFixed(1);
  const cost = (spent() - c0).toFixed(6);
  console.log(`STEP ${path.basename(process.argv[2])} done in ${secs} s, cost $${cost}`);
  appendFileSync(path.join(SHOTS, "steps.log"), `${new Date().toISOString()} ${path.basename(process.argv[2])} ${secs}s $${cost}\n`);
} finally {
  save();
  for (const c of contexts) await c.close();
}
