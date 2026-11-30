import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { e2eDb, signIn } from "./helpers/session";

/**
 * L4: every screen, as every kind of person, at 360, 768 and 1440 px, in light
 * and dark. Each visit fails on sideways scroll, on text that runs past the
 * viewport, and on any console error; an axe scan runs on every screen in both
 * themes and fails on a serious or critical finding.
 *
 * Screenshots (360 and 1440 px, both themes) go to test-results/l4-e2e/, or
 * to test-results/l4/<L4_SHOTS>/ for the before and after evidence. `L4_SOFT=1` records the problems in
 * findings-<persona>.json without failing (used for the "before" walk).
 */
// `make e2e` writes to test-results/l4-e2e (not tracked); the L4 evidence runs set L4_SHOTS=before|after.
const DIR = process.env.L4_SHOTS
  ? path.resolve(__dirname, "../test-results/l4", process.env.L4_SHOTS)
  : path.resolve(__dirname, "../test-results/l4-e2e");
const SOFT = process.env.L4_SOFT === "1";
const WIDTHS = [360, 768, 1440] as const;
const SHOT_WIDTHS = new Set<number>([360, 1440]);
const THEMES = ["light", "dark"] as const;

type Finding = { screen: string; width: number; theme: string; kind: string; detail: string };

function backend(args: string[]): string {
  return execFileSync("uv", ["run", "python", ...args], {
    cwd: path.resolve(__dirname, "../../backend"),
    env: { ...process.env, DB_NAME: e2eDb(), LLM_PROVIDER: "fake", EMBEDDING_PROVIDER: "fake", LOG_LEVEL: "WARNING" },
    encoding: "utf8",
  });
}

type Screen = { name: string; path: string | ((p: Page) => Promise<string>); ready?: (p: Page) => Promise<void> };

/** The href of the first link on `from` whose href matches `pattern`. */
function firstLink(from: string, pattern: RegExp): (p: Page) => Promise<string> {
  return async (page) => {
    await page.goto(from);
    await page.waitForLoadState("networkidle");
    const hrefs = await page.locator("a[href]").evaluateAll((as) => as.map((a) => a.getAttribute("href") ?? ""));
    const href = hrefs.find((h) => pattern.test(h));
    if (!href) throw new Error(`no link matching ${pattern} on ${from}`);
    return href;
  };
}

const UUID = "[0-9a-f-]{36}";

const PERSONAS: { who: string; email: string | null; screens: Screen[] }[] = [
  {
    who: "visitor",
    email: null,
    screens: [
      { name: "home", path: "/" },
      { name: "companies", path: "/companies" },
      { name: "pricing", path: "/pricing" },
      { name: "questions", path: "/questions" },
      { name: "terms", path: "/terms" },
      { name: "privacy", path: "/privacy" },
      { name: "sign-in", path: "/sign-in" },
      { name: "job-public", path: "/jobs/demo-missing-posting" },
      { name: "intro-respond-bad-link", path: "/introductions/respond?token=bad&action=accept" },
      { name: "not-found", path: "/no-such-page" },
    ],
  },
  {
    who: "new-candidate",
    email: `l4-new-${Date.now()}@example.com`,
    screens: [
      { name: "home", path: "/" },
      { name: "resume", path: "/resume" },
      { name: "chat", path: "/chat" },
      { name: "matches", path: "/matches" },
      { name: "introductions", path: "/introductions" },
      { name: "applications", path: "/applications" },
      { name: "notifications", path: "/notifications" },
      { name: "settings", path: "/settings" },
      { name: "company-access", path: "/company" },
    ],
  },
  {
    who: "candidate",
    email: "asha@demo.example.com",
    screens: [
      // One conversation and no list of them: /chat opens it.
      { name: "chat", path: "/chat" },
      { name: "matches", path: "/matches" },
      { name: "matches-set-aside", path: "/matches", ready: async (p) => { await p.getByRole("tab", { name: /set aside/i }).click(); } },
      { name: "resume", path: "/resume" },
      { name: "tailored", path: firstLink("/resume", new RegExp(`^/resume/tailored/${UUID}`)) },
      { name: "introductions", path: "/introductions" },
      { name: "applications", path: "/applications" },
      { name: "notifications", path: "/notifications" },
      { name: "settings", path: "/settings" },
    ],
  },
  {
    who: "applicant",
    email: "ben@demo.example.com",
    screens: [
      { name: "applications", path: "/applications" },
      { name: "matches", path: "/matches" },
    ],
  },
  {
    who: "owner",
    email: "nw.owner@demo.example.com",
    screens: [
      { name: "company-chat", path: "/company/chat" },
      { name: "roles", path: "/company/roles" },
      { name: "role-shortlist", path: firstLink("/company/roles", new RegExp(`^/company/roles/${UUID}$`)) },
      {
        name: "role-applications",
        path: async (p) => `${await firstLink("/company/roles", new RegExp(`^/company/roles/${UUID}$`))(p)}?tab=applications`,
      },
      { name: "role-new", path: "/company/roles/new" },
      { name: "company-introductions", path: "/company/introductions" },
      { name: "hires", path: "/company/hires" },
      { name: "team", path: "/company/team" },
      { name: "company-profile", path: "/company/profile" },
      {
        name: "job-public-open",
        path: async (p) => {
          await p.goto(await firstLink("/company/roles", new RegExp(`^/company/roles/${UUID}$`))(p));
          const link = p.getByTestId("public-page-link").locator("a");
          await link.waitFor();
          return (await link.getAttribute("href")) as string;
        },
      },
    ],
  },
  {
    who: "member",
    email: "nw.member@demo.example.com",
    screens: [
      { name: "roles", path: "/company/roles" },
      { name: "team", path: "/company/team" },
    ],
  },
  { who: "pending-company", email: "bb.owner@demo.example.com", screens: [{ name: "company-pending", path: "/company" }] },
  { who: "admin", email: "admin@demo.example.com", screens: [{ name: "admin", path: "/admin" }] },
];

async function personaContext(browser: Browser, email: string | null): Promise<BrowserContext> {
  const context = await browser.newContext();
  if (email) {
    const page = await context.newPage();
    await signIn(page, email);
    await page.waitForURL((u) => !u.pathname.startsWith("/sign-in"), { timeout: 30_000 });
    await page.close();
  }
  return context;
}

async function layoutProblems(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const doc = document.documentElement;
    if (doc.scrollWidth > doc.clientWidth + 1) out.push(`sideways scroll: ${doc.scrollWidth} > ${doc.clientWidth}`);
    const clips = (el: Element | null): boolean => {
      for (let e = el; e && e !== document.body; e = e.parentElement) {
        const s = getComputedStyle(e);
        if (s.overflowX !== "visible" || s.position === "fixed") return true;
      }
      return false;
    };
    const seen = new Set<string>();
    for (const el of Array.from(document.body.querySelectorAll("h1,h2,h3,h4,p,li,a,button,label,td,th,dd,dt,span"))) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right > doc.clientWidth + 1 && !clips(el.parentElement)) {
        const text = (el.textContent ?? "").trim().slice(0, 40);
        const key = `${el.tagName}:${text}`;
        if (!seen.has(key)) out.push(`runs off the screen: <${el.tagName.toLowerCase()}> "${text}"`);
        seen.add(key);
      }
    }
    return out.slice(0, 5);
  });
}

test.beforeAll(() => {
  mkdirSync(DIR, { recursive: true });
  // Idempotent: a worker restarted after a failure rebuilds the same world.
  backend(["-m", "scripts.demo", "build"]);
});

test.afterAll(() => {
  backend(["-m", "scripts.demo", "reset"]);
});

for (const persona of PERSONAS) {
  test(`${persona.who}: every screen, 3 widths, 2 themes, axe`, async ({ browser }) => {
    test.setTimeout(600_000);
    const context = await personaContext(browser, persona.email);
    const page = await context.newPage();
    const errors: string[] = [];
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("pageerror", (e) => errors.push(e.message));
    // A failed load names its address, so a console 404 can be traced to its call.
    page.on("response", (r) => {
      if (r.status() >= 400) errors.push(`${r.status()} ${new URL(r.url()).pathname}`);
    });
    const local: Finding[] = [];
    for (const screen of persona.screens) {
      const name = `${persona.who}-${screen.name}`;
      await page.setViewportSize({ width: 1440, height: 900 });
      const target = typeof screen.path === "string" ? screen.path : await screen.path(page);
      for (const theme of THEMES) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        for (const width of WIDTHS) {
          await page.setViewportSize({ width, height: 900 });
          errors.length = 0;
          await page.goto(target);
          await page.waitForLoadState("networkidle");
          await screen.ready?.(page);
          // A missing page answers 404 on purpose; the browser logs that load.
          // A missing page answers 404, and a bad email link 400, on purpose; the browser logs that load.
          const expected404 = screen.name.includes("not-found") || screen.name === "job-public";
          const expected400 = screen.name === "intro-respond-bad-link";
          const real = errors.filter(
            (e) => !(expected404 && /status of 404|^404 /.test(e)) && !(expected400 && /status of 400|^400 /.test(e)),
          );
          for (const e of real) local.push({ screen: name, width, theme, kind: "console", detail: e.slice(0, 200) });
          for (const p of await layoutProblems(page)) local.push({ screen: name, width, theme, kind: "layout", detail: p });
          if (SHOT_WIDTHS.has(width)) {
            await page.screenshot({ path: path.join(DIR, `${name}-${theme}-${width}.png`), fullPage: true });
          }
          if (width === 1440 || width === 360) {
            // The struck-out roles on the home page wall are decoration (the list is aria-hidden)
            // and are faint on purpose, so the contrast rule does not apply to them.
            const axe = await new AxeBuilder({ page })
              .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
              .exclude(".wall-out")
              .analyze();
            for (const v of axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical")) {
              local.push({
                screen: name,
                width,
                theme,
                kind: `axe:${v.id}`,
                detail: `${v.help} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`,
              });
            }
          }
        }
      }
    }
    writeFileSync(path.join(DIR, `findings-${persona.who}.json`), JSON.stringify(local, null, 2));
    await context.close();
    if (!SOFT) expect(local, JSON.stringify(local, null, 2)).toEqual([]);
  });
}

test("public job page: a posting title with </script> stays inside the JSON-LD", async ({ browser }) => {
  const context = await personaContext(browser, "nw.owner@demo.example.com");
  const page = await context.newPage();
  await page.goto(await firstLink("/company/roles", new RegExp(`^/company/roles/${UUID}$`))(page));
  const link = page.getByTestId("public-page-link").locator("a");
  await link.waitFor();
  const href = (await link.getAttribute("href")) as string;
  const evil = "Engineer </script><script>window.__pwned = 1</script> & <b>";
  backend([
    "-c",
    [
      "import sys, psycopg",
      "from app.core.config import get_settings",
      "from app.jobs.public import token_of",
      "with psycopg.connect(get_settings().psycopg_dsn) as c:",
      "    c.execute('update jobs set title = %s where id = (select job_id from job_public_pages where token = %s)', (sys.argv[2], token_of(sys.argv[1])))",
    ].join("\n"),
    href.split("/").pop() as string,
    evil,
  ]);
  const visitor = await browser.newPage();
  const errors: string[] = [];
  visitor.on("pageerror", (e) => errors.push(e.message));
  await visitor.goto(href);
  await expect(visitor.getByRole("heading", { level: 1 })).toHaveText(evil);
  const ld = JSON.parse((await visitor.locator('script[type="application/ld+json"]').textContent()) as string) as { title: string };
  expect(ld.title).toBe(evil);
  expect(await visitor.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
  // No script element of its own: the only place the text may appear is inside a JSON string.
  expect(await visitor.locator("script").evaluateAll((s) => s.filter((x) => x.textContent?.trim() === "window.__pwned = 1").length)).toBe(0);
  expect(errors).toEqual([]);
  await visitor.close();
  await context.close();
});
