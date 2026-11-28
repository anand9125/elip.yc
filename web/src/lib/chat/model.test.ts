import { describe, expect, it } from "vitest";

import { fromMessages, memoryNotes, type AssistantItem, type MessageView } from "./model";

const base = { conversation_id: "c", created_at: "2026-11-29T00:00:00Z" };

describe("fromMessages", () => {
  it("keeps the memory note of each user message after a reload", () => {
    const messages: MessageView[] = [
      { ...base, id: "u1", role: "user", content: "I will never work in crypto", memory_update: { learned: ['Noted a dealbreaker: "I will never work in crypto".'], created: ["p1"], closed: [] } },
      { ...base, id: "a1", role: "assistant", content: "Got it." },
      { ...base, id: "u2", role: "user", content: "hi", memory_update: { learned: [], created: [], closed: [] } },
      { ...base, id: "a2", role: "assistant", content: "Hello." },
    ];
    const items = fromMessages(messages);
    const replies = items.filter((i): i is AssistantItem => i.kind === "assistant");
    expect(memoryNotes(replies[0]!).learned).toEqual(['Noted a dealbreaker: "I will never work in crypto".']);
    expect(memoryNotes(replies[1]!).learned).toEqual([]);
  });
});
