import { defineConfig, devices } from "@playwright/test";

/**
 * The real run (P1-S7 D.2): a real browser against an API, worker and web app
 * that are already running on the real job index with real OpenAI calls.
 * Not part of `make e2e`. Run: REAL_API_LOG=<api json log> pnpm exec playwright
 * test -c e2e-real/playwright.real.config.ts
 */
export default defineConfig({
  testDir: ".",
  outputDir: "../test-results/real-run/artifacts",
  workers: 1,
  timeout: 600_000,
  expect: { timeout: 30_000 },
  reporter: [["list"]],
  use: { baseURL: process.env.WEB_URL ?? "http://localhost:3107", ...devices["Desktop Chrome"], channel: "chrome", trace: "retain-on-failure" },
});
