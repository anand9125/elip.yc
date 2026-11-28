/**
 * The API from server components: straight to API_URL, carrying the
 * browser's cookies so the API sees the same session.
 */
import { cookies } from "next/headers";

import type { CompanyMe } from "./companies";
import { createApiClient, type SessionInfo } from "./client";

export async function serverApi() {
  const store = await cookies();
  const client = createApiClient(process.env.API_URL ?? "http://localhost:8100");
  const cookieHeader = store.toString();
  client.use({
    onRequest({ request }) {
      if (cookieHeader) request.headers.set("cookie", cookieHeader);
      return request;
    },
  });
  return client;
}

export type SessionResult =
  | { state: "signed-in"; session: SessionInfo }
  | { state: "signed-out" }
  | { state: "unavailable"; message: string };

/** Who is signed in. Never throws: an API that is down is a result. */
export async function getSession(): Promise<SessionResult> {
  try {
    const api = await serverApi();
    const { data, response } = await api.GET("/api/auth/session", {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (data) return { state: "signed-in", session: data };
    if (response.status === 401) return { state: "signed-out" };
    return { state: "unavailable", message: `The API answered ${response.status}.` };
  } catch (cause) {
    return {
      state: "unavailable",
      message: cause instanceof Error ? cause.message : "The API could not be reached.",
    };
  }
}

export async function getProviders(): Promise<{ email: boolean; google: boolean }> {
  try {
    const api = await serverApi();
    const { data } = await api.GET("/api/auth/providers", {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return data ?? { email: true, google: false };
  } catch {
    return { email: true, google: false };
  }
}

/** The person's company membership (P3-S7). Null when the API cannot say: the shell then shows no company links. */
export async function getCompanyMe(): Promise<CompanyMe | null> {
  try {
    const api = await serverApi();
    const { data } = await api.GET("/api/companies/me", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    return data ?? null;
  } catch {
    return null;
  }
}
