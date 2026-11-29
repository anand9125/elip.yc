/** Posting a chat message. Raw `fetch`, because the reply is a stream. */
import { CSRF_COOKIE, CSRF_HEADER, quotaMessage, readCookie, signInUrl } from "@/lib/api/client";

export class SendError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** Starts the turn and returns the event stream. Throws `SendError` for an HTTP error. */
export async function postMessage(
  conversationId: string,
  content: string,
  signal: AbortSignal,
  url: string = `/api/agent/conversations/${encodeURIComponent(conversationId)}/messages`,
): Promise<ReadableStream<Uint8Array>> {
  const headers: Record<string, string> = { "Content-Type": "application/json", Accept: "text/event-stream" };
  const token = readCookie(CSRF_COOKIE, document.cookie);
  if (token) headers[CSRF_HEADER] = token;
  const response = await fetch(url, {
    method: "POST",
    headers,
    body: JSON.stringify({ content }),
    credentials: "same-origin",
    signal,
  });
  if (response.status === 401) {
    window.location.assign(signInUrl(window.location.pathname));
    throw new SendError("You were signed out.", 401);
  }
  if (!response.ok || !response.body) {
    let message = "The message could not be sent. Try again.";
    if (response.status === 409) message = "Your previous reply is still being written. Wait a moment, then try again.";
    else {
      try {
        const body = (await response.json()) as { error?: { code?: string; message?: string } };
        message = quotaMessage(body.error?.code) ?? body.error?.message ?? message;
      } catch {
        /* not JSON */
      }
    }
    throw new SendError(message, response.status);
  }
  return response.body;
}
