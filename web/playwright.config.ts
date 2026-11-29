import { defineConfig, devices } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

/**
 * End-to-end: starts this session's API and web app, signs in with a code
 * read from the API's log (the console email sender), and walks the shell.
 * Ports come from the environment, then ../.env.session, as `make` does.
 *
 * Run: `make e2e` (Postgres up first: `make infra`). The API and the worker
 * run on `<DB_NAME>_e2e` with the fake LLM (scripts/e2e-backend.sh), which is
 * created, migrated and seeded with the fixtures on each start.
 */
function sessionEnv(): Record<string, string> {
  try {
    const text = readFileSync(path.resolve(__dirname, "../.env.session"), "utf8");
    return Object.fromEntries(
      text
        .split("\n")
        .map((line) => line.trim())
        .filter((line) => line && !line.startsWith("#") && line.includes("="))
        .map((line) => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]),
    );
  } catch {
    return {};
  }
}

const fileEnv = sessionEnv();
const env = (key: string, fallback: string) => process.env[key] ?? fileEnv[key] ?? fallback;
const apiPort = env("API_PORT", "8100");
const webPort = env("WEB_PORT", "3100");
const apiUrl = `http://localhost:${apiPort}`;
const webUrl = `http://localhost:${webPort}`;
const e2eDb = `${env("DB_NAME", "elip_dev")}_e2e`;
export const API_LOG = path.resolve(__dirname, "e2e/.logs/api.log");

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results/artifacts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    baseURL: webUrl,
    trace: "retain-on-failure",
    // The machine's Chrome: no browser download needed.
    ...devices["Desktop Chrome"],
    channel: "chrome",
    // Dates are shown in the reader's locale; fix it so assertions are stable.
    locale: "en-US",
    // The product is light by default; the tests run on "Match device" so that
    // emulating a dark device still exercises the dark theme.
    storageState: { cookies: [], origins: [{ origin: webUrl, localStorage: [{ name: "theme", value: "system" }] }] },
  },
  webServer: [
    {
      command: `mkdir -p e2e/.logs && exec ../scripts/e2e-backend.sh ${apiPort} ${API_LOG}`,
      url: `${apiUrl}/health`,
      reuseExistingServer: false,
      timeout: 180_000,
      env: {
        DB_NAME: e2eDb,
        LOG_FORMAT: "json",
        LOG_LEVEL: "INFO",
        // Every run signs in from 127.0.0.1; keep the per-IP limit out of the way.
        OTP_MAX_PER_IP_PER_HOUR: "10000",
        WEB_URL: webUrl,
      },
    },
    {
      command: `pnpm exec next dev --port ${webPort}`,
      url: `${webUrl}/sign-in`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: { API_URL: apiUrl },
    },
  ],
});
