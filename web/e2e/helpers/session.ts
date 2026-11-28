import { type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

export const API_LOG = path.resolve(__dirname, "../.logs/api.log");
export const SHOTS = path.resolve(__dirname, "../../test-results/screenshots");

/** The newest sign-in code emailed to `email`, read from the API's JSON log. */
function codeLines(email: string): string[] {
  if (!existsSync(API_LOG)) return [];
  return readFileSync(API_LOG, "utf8")
    .split("\n")
    .filter((l) => l.startsWith("{") && l.includes('"email (console)"') && l.includes(`"${email}"`));
}

/** `skip`: how many code emails to `email` were already in the log (a second sign-in). */
export async function codeFromLog(email: string, skip = 0): Promise<string> {
  for (let i = 0; i < 50; i++) {
    if (existsSync(API_LOG)) {
      const lines = codeLines(email).slice(skip).reverse();
      for (const line of lines) {
        if (!line.startsWith("{")) continue;
        const entry = JSON.parse(line) as { message?: string; to?: string; text?: string };
        if (entry.message === "email (console)" && entry.to === email) {
          const match = entry.text?.match(/\b(\d{6})\b/);
          if (match?.[1]) return match[1];
        }
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error(`no sign-in code for ${email} in ${API_LOG}`);
}

export async function signIn(page: Page, email: string, next = "/") {
  await page.goto(next === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(next)}`);
  await page.getByLabel("Email").fill(email);
  const before = codeLines(email).length;
  await page.getByRole("button", { name: "Email me a code" }).click();
  const code = await codeFromLog(email, before);
  await page.getByLabel("Digit 1 of 6").click();
  await page.keyboard.type(code);
}

export async function shot(page: Page, name: string, dir = SHOTS) {
  await page.screenshot({ path: path.join(dir, `${name}.png`), fullPage: true });
}

/** A one-page PDF with no text at all: what a scanned image looks like to us. */
export function blankPdf(): Buffer {
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
  ];
  let body = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((obj, i) => {
    offsets.push(body.length);
    body += `${i + 1} 0 obj\n${obj}\nendobj\n`;
  });
  const xref = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const off of offsets) body += `${String(off).padStart(10, "0")} 00000 n \n`;
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(body, "latin1");
}

function sessionFile(): Record<string, string> {
  try {
    const text = readFileSync(path.resolve(__dirname, "../../../.env.session"), "utf8");
    return Object.fromEntries(
      text
        .split("\n")
        .map((l) => l.trim())
        .filter((l) => l && !l.startsWith("#") && l.includes("="))
        .map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)]),
    );
  } catch {
    return {};
  }
}

/** The e2e database, as playwright.config.ts names it. */
export function e2eDb(): string {
  return `${process.env.DB_NAME ?? sessionFile().DB_NAME ?? "elip_dev"}_e2e`;
}

/**
 * Run one person's morning digest now, on the e2e database, without a
 * matching run (it picks from the matches they already have). Returns the
 * CLI's JSON line.
 */
export function runDigest(email: string, date: string): { digest_id: string | null; status: string; matches: string[] } {
  const out = execFileSync(
    "uv",
    ["run", "python", "-m", "app.delivery.digest", "run", email, "--no-matching", "--date", date],
    {
      cwd: path.resolve(__dirname, "../../../backend"),
      env: {
        ...process.env,
        DB_NAME: e2eDb(),
        LLM_PROVIDER: "fake",
        EMBEDDING_PROVIDER: "fake",
        FAKE_REPLIES: "true",
        LOG_LEVEL: "WARNING",
      },
      encoding: "utf8",
    },
  );
  const line = out.trim().split("\n").reverse().find((l) => l.startsWith("{"));
  if (!line) throw new Error(`digest run printed no JSON: ${out}`);
  return JSON.parse(line) as { digest_id: string | null; status: string; matches: string[] };
}

/** A minimal profile for the signed-in page's user, through the API (with the CSRF header). */
export async function makeProfile(page: Page, fullName: string): Promise<string> {
  const cookies = await page.context().cookies();
  const csrf = cookies.find((c) => c.name === "elip_csrf")?.value ?? "";
  const res = await page.request.put("/api/people/profile", {
    headers: { "X-CSRF-Token": csrf },
    data: { contact: { full_name: fullName }, headline: "Backend engineer", country: "IN" },
  });
  if (!res.ok()) throw new Error(`profile: ${res.status()} ${await res.text()}`);
  return ((await res.json()) as { id: string }).id;
}

/** Run matching for a profile through the API and wait until the run ends. */
export async function runMatches(page: Page, profileId: string): Promise<void> {
  const csrf = (await page.context().cookies()).find((c) => c.name === "elip_csrf")?.value ?? "";
  const run = await page.request.post(`/api/matching/profiles/${profileId}/runs`, { headers: { "X-CSRF-Token": csrf }, data: { trigger: "on_demand" } });
  if (!run.ok()) throw new Error(`run: ${run.status()} ${await run.text()}`);
  const runId = ((await run.json()) as { run_id: string }).run_id;
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    const state = ((await (await page.request.get(`/api/matching/runs/${runId}`)).json()) as { state: string }).state;
    if (state !== "running") return;
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error("the match run did not finish in 120 s");
}

/** The API's own address (Playwright starts it on API_PORT), for admin calls that bypass the web app. */
export function apiUrl(): string {
  return `http://localhost:${process.env.API_PORT ?? sessionFile().API_PORT ?? "8100"}`;
}

/** Act as an admin through the dev header (development only): approve or reject an organization. */
export async function adminDecide(page: Page, organizationId: string, decision: "approve" | "reject", reason?: string) {
  const res = await page.request.post(`${apiUrl()}/api/companies/admin/organizations/${organizationId}/${decision}`, {
    headers: { "X-Dev-User": "e2e-admin@example.com", "X-Dev-Role": "admin" },
    data: reason ? { reason } : {},
  });
  if (!res.ok()) throw new Error(`${decision}: ${res.status()} ${await res.text()}`);
}

/** The signed-in page's organization, through the web app. */
export async function myOrganizationId(page: Page): Promise<string> {
  const me = (await (await page.request.get("/api/companies/me")).json()) as { organization: { id: string } | null };
  if (!me.organization) throw new Error("no organization");
  return me.organization.id;
}

/** The newest link in an email to `email` in the API log matching `pattern` (group 1 is returned). */
export async function linkFromLog(email: string, pattern: RegExp): Promise<string> {
  for (let i = 0; i < 50; i++) {
    if (existsSync(API_LOG)) {
      const lines = readFileSync(API_LOG, "utf8")
        .split("\n")
        .filter((l) => l.startsWith("{") && l.includes('"email (console)"') && l.includes(`"${email}"`))
        .reverse();
      for (const line of lines) {
        const entry = JSON.parse(line) as { to?: string; text?: string };
        const match = entry.to === email ? entry.text?.match(pattern) : null;
        if (match?.[1]) return match[1];
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error(`no link matching ${pattern} for ${email} in ${API_LOG}`);
}

/** Who a profile belongs to, read from the e2e database (to sign in as that candidate and to look for leaks). */
export function whoIs(profileId: string): { email: string; name: string; contact_email: string | null; phone: string | null } {
  const code = [
    "import json, sys, psycopg",
    "from app.core.config import get_settings",
    "with psycopg.connect(get_settings().psycopg_dsn) as c:",
    "    r = c.execute('select u.email, p.full_name, p.contact_email, p.phone from profiles p join users u on u.id = p.user_id where p.id = %s', (sys.argv[1],)).fetchone()",
    "print(json.dumps({'email': r[0], 'name': r[1], 'contact_email': r[2], 'phone': r[3]}))",
  ].join("\n");
  const out = execFileSync("uv", ["run", "python", "-c", code, profileId], {
    cwd: path.resolve(__dirname, "../../../backend"),
    env: { ...process.env, DB_NAME: e2eDb(), LOG_LEVEL: "WARNING" },
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").pop() as string);
}

/**
 * Close every hosted role on the e2e database. A published role is a hosted
 * job that every later candidate flow could match first (and it has no public
 * posting link yet), so the company spec leaves none open behind it.
 */
export function closeHostedRoles(): void {
  const code = [
    "import psycopg",
    "from app.core.config import get_settings",
    "with psycopg.connect(get_settings().psycopg_dsn) as c:",
    "    c.execute(\"update jobs set closed_at = now() where origin = 'hosted' and closed_at is null\")",
    "    c.execute(\"update roles set status = 'closed' where status in ('open', 'paused')\")",
  ].join("\n");
  execFileSync("uv", ["run", "python", "-c", code], {
    cwd: path.resolve(__dirname, "../../../backend"),
    env: { ...process.env, DB_NAME: e2eDb(), LOG_LEVEL: "WARNING" },
    encoding: "utf8",
  });
}

/** Give a signed-up user a role (e.g. admin) on the e2e database. */
export function setRole(email: string, role: "admin" | "candidate"): void {
  const code = [
    "import sys, psycopg",
    "from app.core.config import get_settings",
    "with psycopg.connect(get_settings().psycopg_dsn) as c:",
    "    c.execute('update users set role = %s where email = %s', (sys.argv[2], sys.argv[1]))",
  ].join("\n");
  execFileSync("uv", ["run", "python", "-c", code, email, role], {
    cwd: path.resolve(__dirname, "../../../backend"),
    env: { ...process.env, DB_NAME: e2eDb(), LOG_LEVEL: "WARNING" },
    encoding: "utf8",
  });
}
