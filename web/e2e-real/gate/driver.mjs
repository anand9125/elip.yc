// P2-S9 gate walk-through driver: one real Chrome profile kept between steps,
// so each step runs on its own and is checked before the next (real money).
// Usage (from web/): node e2e-real/gate/driver.mjs <step-module.mjs>
import { chromium } from "@playwright/test";
import { appendFileSync, mkdirSync } from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "../..");
export const SHOTS = path.join(ROOT, "test-results/p2-gate");
const PROFILE = process.env.GATE_PROFILE ?? "/tmp/p2-gate-chrome";
const BASE = process.env.WEB_URL ?? "http://localhost:3119";
mkdirSync(SHOTS, { recursive: true });

const ctx = await chromium.launchPersistentContext(PROFILE, {
  channel: "chrome",
  headless: true,
  baseURL: BASE,
  viewport: { width: 1280, height: 800 },
  acceptDownloads: true,
});
const page = ctx.pages()[0] ?? (await ctx.newPage());
page.on("console", (m) => {
  if (["error", "warning"].includes(m.type())) appendFileSync(path.join(SHOTS, "console.log"), `[${new Date().toISOString()}] ${m.type()}: ${m.text()}\n`);
});
export const shot = async (name, opts = {}) => page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true, ...opts });
const step = await import(path.resolve(process.argv[2]));
const t0 = Date.now();
try {
  await step.default({ page, ctx, shot, SHOTS, BASE });
  console.log(`step done in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
} finally {
  await ctx.close();
}
