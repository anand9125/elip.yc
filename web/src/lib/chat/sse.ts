/**
 * Reading the agent's server-sent event stream from a `fetch` body.
 *
 * The browser's `EventSource` cannot POST or send the CSRF header, so the
 * chat posts with `fetch` and reads `response.body` here. Each event is
 * `event: <type>\ndata: <json>\n\n` (reports/P2-S6.md, "Stream events"); a
 * chunk from the network can end anywhere, even inside a UTF-8 character.
 */

export type MemoryUpdateEvent = {
  type: "memory_update";
  ok: boolean;
  learned: string[];
  clarify: string | null;
  created: string[];
  closed: string[];
  error?: string;
};

export type ToolResultEvent = {
  type: "tool_result";
  call_id: string;
  name: string;
  ok: boolean;
  result?: unknown;
  error?: string;
};

export type AgentEvent =
  | { type: "message_start"; conversation_id: string; user_message_id: string; message_id: string }
  | MemoryUpdateEvent
  | { type: "text_delta"; text: string }
  | { type: "tool_call"; call_id: string; name: string; arguments: Record<string, unknown> }
  | ToolResultEvent
  | { type: "error"; code: string; message: string }
  | {
      type: "message_end";
      message_id: string;
      stop_reason: "done" | "round_cap" | "token_cap" | "error" | string;
      input_tokens: number;
      output_tokens: number;
    };

const KNOWN = new Set([
  "message_start",
  "memory_update",
  "text_delta",
  "tool_call",
  "tool_result",
  "error",
  "message_end",
]);

/** One raw SSE block (the text between blank lines) to an event, or null. */
export function parseBlock(block: string): AgentEvent | null {
  let eventName = "";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") eventName = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(data.join("\n"));
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== "object") return null;
  const obj = parsed as { type?: unknown };
  const type = typeof obj.type === "string" ? obj.type : eventName;
  if (!KNOWN.has(type)) return null;
  return { ...(parsed as object), type } as AgentEvent;
}

/**
 * Yields every event in the stream, in order. Ends when the stream ends.
 * Throws an `AbortError` when `signal` aborts, and rethrows a network error.
 */
export async function* readEvents(
  body: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): AsyncGenerator<AgentEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const onAbort = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener("abort", onAbort);
  try {
    while (true) {
      if (signal?.aborted) throw abortError();
      const { value, done } = await reader.read();
      if (signal?.aborted) throw abortError();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, "\n");
      let end = buffer.indexOf("\n\n");
      while (end !== -1) {
        const event = parseBlock(buffer.slice(0, end));
        buffer = buffer.slice(end + 2);
        if (event) yield event;
        end = buffer.indexOf("\n\n");
      }
    }
    buffer += decoder.decode().replace(/\r\n?/g, "\n");
    const last = parseBlock(buffer);
    if (last) yield last;
  } finally {
    signal?.removeEventListener("abort", onAbort);
    reader.releaseLock?.();
  }
}

export function abortError(): Error {
  const error = new Error("The reply was stopped.");
  error.name = "AbortError";
  return error;
}

export function isAbort(error: unknown): boolean {
  return error instanceof Error && error.name === "AbortError";
}
