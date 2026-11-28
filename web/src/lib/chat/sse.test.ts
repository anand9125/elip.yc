import { describe, expect, it } from "vitest";

import { applyEvent, fromMessages, memoryNotes, type AssistantItem, type MessageView } from "./model";
import { isAbort, parseBlock, readEvents, type AgentEvent } from "./sse";

const enc = new TextEncoder();

/** A stream that sends `chunks` one by one (as bytes), then ends, or hangs when `hang`. */
function streamOf(chunks: Array<string | Uint8Array>, { hang = false } = {}): ReadableStream<Uint8Array> {
  let i = 0;
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (i < chunks.length) {
        const c = chunks[i++]!;
        controller.enqueue(typeof c === "string" ? enc.encode(c) : c);
      } else if (!hang) controller.close();
      else return new Promise(() => undefined);
    },
  });
}

const sse = (e: Record<string, unknown>) => `event: ${String(e.type)}\ndata: ${JSON.stringify(e)}\n\n`;

async function collect(stream: ReadableStream<Uint8Array>, signal?: AbortSignal): Promise<AgentEvent[]> {
  const out: AgentEvent[] = [];
  for await (const e of readEvents(stream, signal)) out.push(e);
  return out;
}

const TURN = [
  sse({ type: "message_start", conversation_id: "c", user_message_id: "u", message_id: "m" }),
  sse({ type: "memory_update", ok: true, learned: ["Noted a dealbreaker: no fintech"], clarify: null, created: ["p"], closed: [] }),
  sse({ type: "text_delta", text: "Let me " }),
  sse({ type: "text_delta", text: "look." }),
  sse({ type: "tool_call", call_id: "call_1", name: "get_matches", arguments: { status: "kept" } }),
  sse({ type: "tool_result", call_id: "call_1", name: "get_matches", ok: true, result: { matches: [] } }),
  sse({ type: "text_delta", text: "You have none — café ✓." }),
  sse({ type: "message_end", message_id: "m", stop_reason: "done", input_tokens: 10, output_tokens: 5 }),
].join("");

describe("readEvents", () => {
  it("reads every event when the stream arrives whole", async () => {
    const events = await collect(streamOf([TURN]));
    expect(events.map((e) => e.type)).toEqual([
      "message_start",
      "memory_update",
      "text_delta",
      "text_delta",
      "tool_call",
      "tool_result",
      "text_delta",
      "message_end",
    ]);
  });

  it("gives the same events when chunks split lines, events and UTF-8 characters", async () => {
    const bytes = enc.encode(TURN);
    for (const size of [1, 2, 3, 7, 13, 64]) {
      const chunks: Uint8Array[] = [];
      for (let i = 0; i < bytes.length; i += size) chunks.push(bytes.slice(i, i + size));
      const events = await collect(streamOf(chunks));
      expect(events).toHaveLength(8);
      const text = events.filter((e) => e.type === "text_delta").map((e) => (e as { text: string }).text).join("");
      expect(text).toBe("Let me look.You have none — café ✓.");
    }
  });

  it("accepts CRLF line ends and a last event with no blank line after it", async () => {
    const crlf = sse({ type: "text_delta", text: "a" }).replace(/\n/g, "\r\n");
    const last = `event: message_end\ndata: ${JSON.stringify({ type: "message_end", message_id: "m", stop_reason: "done", input_tokens: 1, output_tokens: 1 })}`;
    const events = await collect(streamOf([crlf, last]));
    expect(events.map((e) => e.type)).toEqual(["text_delta", "message_end"]);
  });

  it("skips comments, unknown events and broken JSON", async () => {
    const events = await collect(
      streamOf([": keep-alive\n\n", "event: ping\ndata: {\"type\":\"ping\"}\n\n", "data: {not json\n\n", sse({ type: "text_delta", text: "ok" })]),
    );
    expect(events).toEqual([{ type: "text_delta", text: "ok" }]);
  });

  it("passes an error event on, then the end", async () => {
    const events = await collect(
      streamOf([
        sse({ type: "message_start", conversation_id: "c", user_message_id: "u", message_id: "m" }),
        sse({ type: "error", code: "llm_error", message: "The model did not answer. Please try again." }),
        sse({ type: "message_end", message_id: "m", stop_reason: "error", input_tokens: 0, output_tokens: 0 }),
      ]),
    );
    let item: AssistantItem = { kind: "assistant", id: "tmp", parts: [], status: "streaming" };
    for (const e of events) item = applyEvent(item, e);
    expect(item.status).toBe("error");
    expect(item.error).toBe("The model did not answer. Please try again.");
    expect(item.id).toBe("m");
  });

  it("stops with an AbortError when the person presses stop mid-stream", async () => {
    const controller = new AbortController();
    const seen: AgentEvent[] = [];
    let caught: unknown;
    try {
      for await (const e of readEvents(streamOf([sse({ type: "text_delta", text: "Hel" })], { hang: true }), controller.signal)) {
        seen.push(e);
        controller.abort();
      }
    } catch (error) {
      caught = error;
    }
    expect(seen).toHaveLength(1);
    expect(isAbort(caught)).toBe(true);
  });

  it("ends without message_end when the connection drops, so the caller can recover", async () => {
    const events = await collect(streamOf([sse({ type: "text_delta", text: "Hel" })]));
    expect(events.some((e) => e.type === "message_end")).toBe(false);
  });

  it("parses a block with several data lines", () => {
    expect(parseBlock('event: text_delta\ndata: {"type": "text_delta",\ndata: "text": "x"}')).toEqual({ type: "text_delta", text: "x" });
  });
});

describe("chat model", () => {
  it("builds a reply from live events: text, tool line, memory", () => {
    let item: AssistantItem = { kind: "assistant", id: "tmp", parts: [], status: "streaming" };
    const events: AgentEvent[] = [
      { type: "message_start", conversation_id: "c", user_message_id: "u", message_id: "m" },
      { type: "memory_update", ok: true, learned: ["Noted a dealbreaker: no fintech"], clarify: null, created: [], closed: [] },
      { type: "text_delta", text: "Let me look." },
      { type: "tool_call", call_id: "a", name: "search_jobs", arguments: {} },
    ];
    for (const e of events) item = applyEvent(item, e);
    expect(item.parts[1]).toMatchObject({ type: "tool", state: "running" });
    item = applyEvent(item, { type: "tool_result", call_id: "a", name: "search_jobs", ok: false, error: "No index" });
    item = applyEvent(item, { type: "text_delta", text: "Sorry." });
    item = applyEvent(item, { type: "message_end", message_id: "m", stop_reason: "done", input_tokens: 1, output_tokens: 1 });
    expect(item.status).toBe("done");
    expect(item.parts.map((p) => p.type)).toEqual(["text", "tool", "text"]);
    expect(item.parts[1]).toMatchObject({ state: "failed", error: "No index" });
    expect(memoryNotes(item).learned).toEqual(["Noted a dealbreaker: no fintech"]);
  });

  it("rebuilds the same turn from stored messages after a reload", () => {
    const base = { conversation_id: "c", created_at: "2026-11-28T00:00:00Z" };
    const messages: MessageView[] = [
      { ...base, id: "u1", role: "user", content: "No fintech. Any matches?" },
      { ...base, id: "a1", role: "assistant", content: "Let me look.", tool_calls: [{ call_id: "x", name: "remember", arguments: {} }, { call_id: "y", name: "get_matches", arguments: {} }] },
      { ...base, id: "t1", role: "tool", content: "", tool_results: [{ call_id: "x", name: "remember", ok: true, result: { learned: ["Noted a dealbreaker: no fintech"] } }, { call_id: "y", name: "get_matches", ok: true, result: { matches: [] } }] },
      { ...base, id: "a2", role: "assistant", content: "None yet." },
      { ...base, id: "u2", role: "user", content: "Thanks" },
    ];
    const items = fromMessages(messages);
    expect(items.map((i) => i.kind)).toEqual(["user", "assistant", "user"]);
    const reply = items[1] as AssistantItem;
    expect(reply.id).toBe("a2");
    expect(reply.prompt).toBe("No fintech. Any matches?");
    expect(reply.parts.map((p) => p.type)).toEqual(["text", "tool", "tool", "text"]);
    expect(memoryNotes(reply).learned).toEqual(["Noted a dealbreaker: no fintech"]);
  });
});
