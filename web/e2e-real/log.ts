import { readFileSync } from "node:fs";

export async function codeFromLog(email: string): Promise<string> {
  const file = process.env.E2E_API_LOG!;
  for (let i = 0; i < 50; i++) {
    for (const line of readFileSync(file, "utf8").split("\n").reverse()) {
      if (!line.startsWith("{")) continue;
      const entry = JSON.parse(line) as { message?: string; to?: string; text?: string };
      const match = entry.message === "email (console)" && entry.to === email && entry.text?.match(/\b(\d{6})\b/);
      if (match && match[1]) return match[1];
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`no code for ${email}`);
}
