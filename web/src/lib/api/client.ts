/**
 * The typed API client. `schema.d.ts` beside this file is generated from the
 * API's OpenAPI document by `make api-client`; do not edit it by hand.
 *
 * Server code reaches the API at API_URL. Browser code uses
 * NEXT_PUBLIC_API_URL, which must be a URL the browser can reach.
 */
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type HealthResponse = Schemas["HealthResponse"];
export type ApiError = Schemas["ErrorResponse"];

export function apiBaseUrl(): string {
  if (typeof window === "undefined") {
    return process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8100";
  }
  return process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8100";
}

export function createApiClient(baseUrl: string = apiBaseUrl()) {
  return createClient<paths>({ baseUrl });
}
