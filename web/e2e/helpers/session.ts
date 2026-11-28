import { type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

export const API_LOG = path.resolve(__dirname, "../.logs/api.log");
export const SHOTS = path.resolve(__dirname, "../../test-results/screenshots");

/** The newest sign-in code emailed to `email`, read from the API's JSON log. */
export async function codeFromLog(email: string): Promise<string> {
  for (let i = 0; i < 50; i++) {
    if (existsSync(API_LOG)) {
      const lines = readFileSync(API_LOG, "utf8").split("\n").reverse();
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
  await page.getByRole("button", { name: "Email me a code" }).click();
  const code = await codeFromLog(email);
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
