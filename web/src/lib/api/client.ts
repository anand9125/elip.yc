/**
 * The typed API client. `schema.d.ts` beside this file is generated from the
 * API's OpenAPI document by `make api-client`; do not edit it by hand.
 *
 * In the browser the API is reached on the web app's own origin: `next.config.ts`
 * rewrites `/api/*` to the API, so the session cookie is first-party.
 * Server code reaches the API directly at API_URL (see `server.ts`).
 *
 * `browserApi` is the one place that handles a 401: it sends the person to
 * sign-in and back to where they were.
 */
import createClient, { type Middleware } from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type HealthResponse = Schemas["HealthResponse"];
export type ApiError = Schemas["ErrorResponse"];
export type CurrentUser = Schemas["CurrentUser"];
export type SessionInfo = Schemas["SessionResponse"];

export const CSRF_COOKIE = "elip_csrf";
export const CSRF_HEADER = "X-CSRF-Token";
export const SESSION_COOKIE = "elip_session";

export function apiBaseUrl(): string {
  if (typeof window === "undefined") {
    return process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8100";
  }
  return process.env.NEXT_PUBLIC_API_URL ?? window.location.origin;
}

export function createApiClient(baseUrl: string = apiBaseUrl()) {
  return createClient<paths>({ baseUrl });
}

export function readCookie(name: string, cookieString: string): string | undefined {
  for (const part of cookieString.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return undefined;
}

/** `/sign-in?next=<path>` for the given location. */
export function signInUrl(path: string): string {
  const next = path.startsWith("/sign-in") ? "/" : path;
  return next === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(next)}`;
}

// Requests where a 401 is an answer for the form, not "you were signed out".
const NO_REDIRECT_ON_401 = ["/api/auth/email/", "/api/auth/sign-out"];

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

// Set while signing out or deleting the account: the 401s of requests still in
// flight are expected then, and must not send the person to sign-in with `next`.
let leaving = false;
export function markLeaving(): void {
  leaving = true;
}

export const sessionMiddleware: Middleware = {
  onRequest({ request }) {
    if (!SAFE_METHODS.has(request.method) && typeof document !== "undefined") {
      const token = readCookie(CSRF_COOKIE, document.cookie);
      if (token) request.headers.set(CSRF_HEADER, token);
    }
    return request;
  },
  onResponse({ request, response }) {
    if (response.status !== 401 || typeof window === "undefined" || leaving) return response;
    const path = new URL(request.url).pathname;
    if (NO_REDIRECT_ON_401.some((prefix) => path.startsWith(prefix))) return response;
    window.location.assign(signInUrl(window.location.pathname + window.location.search));
    return response;
  },
};

let browserClient: ReturnType<typeof createApiClient> | undefined;

/** The client for client components: same-origin, cookies, CSRF, 401 handling. */
export function browserApi() {
  if (!browserClient) {
    browserClient = createClient<paths>({ baseUrl: apiBaseUrl(), credentials: "same-origin" });
    browserClient.use(sessionMiddleware);
  }
  return browserClient;
}

/**
 * Daily limits (L3) answer 429 with the code `quota_<action>`. Each gets one
 * plain sentence: what the limit stopped, and when it can be done again.
 */
const QUOTA_MESSAGES: Record<string, string> = {
  match_run: "You have searched for matches as often as we allow in one day. You can search again tomorrow; your matches so far stay here.",
  chat_turn: "You have reached today's limit for chat messages. You can carry on tomorrow; nothing you said is lost.",
  company_chat_turn: "Your team has reached today's limit for messages to the hiring assistant. You can carry on tomorrow.",
  tailoring_draft: "You have started as many tailored resumes as we allow in one day. You can start another tomorrow.",
  resume_upload: "You have uploaded as many resumes as we allow in one day. You can upload again tomorrow; your current profile stays.",
  role_create: "Your team has created as many roles as we allow in one day. You can add another tomorrow.",
  role_publish: "Your team has published as many roles as we allow in one day. You can publish this one tomorrow.",
  shortlist_refresh: "This shortlist has been refreshed as often as we allow in one day. It will refresh again tomorrow.",
};

/** The plain message for a `quota_<action>` code, or null for any other code. */
export function quotaMessage(code: string | null | undefined): string | null {
  if (!code?.startsWith("quota_")) return null;
  return QUOTA_MESSAGES[code.slice("quota_".length)] ?? "You have reached today's limit for this. You can try again tomorrow.";
}

/** The message to show for a failed call. */
export function errorMessage(error: unknown, fallback = "Something went wrong. Try again."): string {
  if (error && typeof error === "object" && "error" in error) {
    const body = (error as ApiError).error;
    const quota = quotaMessage(body?.code);
    if (quota) return quota;
    if (body?.message) return body.message;
  }
  return fallback;
}
