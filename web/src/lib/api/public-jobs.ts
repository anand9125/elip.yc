/** The public job page's data, read on the server with no cookies (P3-S8). */
import { cache } from "react";

import { createApiClient, type Schemas } from "./client";

export type PublicJob = Schemas["PublicJob"];
export type PublicJobResult = { state: "open"; job: PublicJob } | { state: "closed" } | { state: "missing" } | { state: "error" };

export const getPublicJob = cache(async (slug: string): Promise<PublicJobResult> => {
  try {
    const api = createApiClient(process.env.API_URL ?? "http://localhost:8100");
    const { data, response } = await api.GET("/api/public/jobs/{slug}", {
      params: { path: { slug } },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (data) return { state: "open", job: data };
    if (response.status === 410) return { state: "closed" };
    if (response.status === 404) return { state: "missing" };
    return { state: "error" };
  } catch {
    return { state: "error" };
  }
});

/** `INR 40,00,000`-style is regional; whole numbers with commas read everywhere. */
export function salaryLine(s: PublicJob["salary"]): string | null {
  if (!s || (s.min == null && s.max == null)) return null;
  const f = (n: number) => n.toLocaleString("en-US");
  const range = s.min != null && s.max != null ? `${f(s.min)}–${f(s.max)}` : f((s.min ?? s.max)!);
  return `${s.currency} ${range} a year`;
}

/** The JSON-LD as a script body, with `<` escaped (Next's JSON-LD guide). */
export function jsonLdScript(value: unknown): string {
  return JSON.stringify(value).replace(/</g, "\\u003c");
}
