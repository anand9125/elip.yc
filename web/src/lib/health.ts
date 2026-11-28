import { apiBaseUrl, createApiClient, type HealthResponse } from "@/lib/api/client";

export type HealthResult =
  | { state: "reachable"; health: HealthResponse; apiUrl: string; checkedAt: string }
  | { state: "unreachable"; message: string; apiUrl: string; checkedAt: string };

/** Ask the API how it is. Never throws: an API that is down is a result, not an error. */
export async function fetchHealth(apiUrl: string = apiBaseUrl()): Promise<HealthResult> {
  const checkedAt = new Date().toISOString();
  try {
    const { data, error } = await createApiClient(apiUrl).GET("/health", {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    // A 503 from /health still carries a HealthResponse body ("degraded").
    const health = data ?? error;
    if (health && "status" in health) {
      return { state: "reachable", health, apiUrl, checkedAt };
    }
    return { state: "unreachable", message: "The API answered with something unexpected.", apiUrl, checkedAt };
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : "The request failed.";
    return { state: "unreachable", message, apiUrl, checkedAt };
  }
}
