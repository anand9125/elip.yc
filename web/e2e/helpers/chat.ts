/**
 * Chat e2e helpers. The fake provider's agent answers "fake reply" and calls
 * no tool, so turns that need a tool call or a memory note are scripted in
 * the browser: `scriptChat` wraps `fetch` so the next message POST gets a
 * timed event stream (the exact JSON of reports/P2-S6.md) instead of the API.
 * Everything else, and every unscripted turn, goes to the real API.
 */
import { type Page } from "@playwright/test";

export type ScriptedEvent = { delay?: number; event?: Record<string, unknown>; hang?: boolean };

/** Install once per page, before the first navigation. */
export async function installChatScript(page: Page) {
  await page.addInitScript(() => {
    const realFetch = window.fetch.bind(window);
    const w = window as unknown as { __chatScript?: Array<{ delay?: number; event?: Record<string, unknown>; hang?: boolean }> | null };
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const script = w.__chatScript;
      if (!script || !/\/api\/agent\/conversations\/[^/]+\/messages$/.test(url) || init?.method !== "POST") {
        return realFetch(input, init);
      }
      w.__chatScript = null;
      const signal = init?.signal;
      const encoder = new TextEncoder();
      const body = new ReadableStream<Uint8Array>({
        async start(controller) {
          const abort = () => {
            try {
              controller.error(new DOMException("aborted", "AbortError"));
            } catch {
              /* closed */
            }
          };
          signal?.addEventListener("abort", abort);
          for (const step of script) {
            if (signal?.aborted) return;
            await new Promise((r) => setTimeout(r, step.delay ?? 40));
            if (signal?.aborted) return;
            if (step.hang) return; // never ends: only stop ends it
            if (step.event) controller.enqueue(encoder.encode(`event: ${String(step.event.type)}\ndata: ${JSON.stringify(step.event)}\n\n`));
          }
          controller.close();
        },
      });
      return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
    };
  });
}

export async function scriptNextTurn(page: Page, steps: ScriptedEvent[]) {
  await page.evaluate((s) => {
    (window as unknown as { __chatScript: unknown }).__chatScript = s;
  }, steps);
}

/** Words of `text` as text_delta events, `delay` ms apart. */
export function words(text: string, delay = 60): ScriptedEvent[] {
  return text.split(/(?<= )/).map((w) => ({ delay, event: { type: "text_delta", text: w } }));
}
