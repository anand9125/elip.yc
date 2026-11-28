/**
 * Where a chat screen talks to (P3-S8): the candidate agent at
 * `/api/agent/conversations`, or the hiring-manager agent at
 * `/api/agent/company/conversations` for one organization. Both stream the
 * same events (the company side has no `memory_update`).
 */
import { browserApi, errorMessage } from "@/lib/api/client";

import type { ConversationView, MessageView } from "./model";

export type ChatSideName = "candidate" | "company";

export type ChatBackend = {
  side: ChatSideName;
  /** The page route: `/chat` or `/company/chat`. */
  route: string;
  /** Where messages are posted (the stream). */
  messagesUrl: (id: string) => string;
  list: () => Promise<{ items: ConversationView[] } | { error: string }>;
  messages: (id: string) => Promise<{ items: MessageView[] } | { error: string; status: number }>;
  create: () => Promise<{ conversation: ConversationView } | { error: string }>;
};

export function candidateBackend(): ChatBackend {
  return {
    side: "candidate",
    route: "/chat",
    messagesUrl: (id) => `/api/agent/conversations/${encodeURIComponent(id)}/messages`,
    async list() {
      const { data, error } = await browserApi().GET("/api/agent/conversations");
      return data ? { items: data.items } : { error: errorMessage(error, "Your conversations could not be loaded.") };
    },
    async messages(id) {
      const { data, error, response } = await browserApi().GET("/api/agent/conversations/{conversation_id}/messages", {
        params: { path: { conversation_id: id } },
      });
      return data
        ? { items: data.items }
        : { error: errorMessage(error, "This conversation could not be loaded."), status: response.status };
    },
    async create() {
      const { data, error } = await browserApi().POST("/api/agent/conversations");
      return data ? { conversation: data } : { error: errorMessage(error, "The conversation could not be started. Try again.") };
    },
  };
}

type CompanyConversation = { id: string; title?: string | null; created_at: string; updated_at: string };

function asView(c: CompanyConversation): ConversationView {
  return { id: c.id, title: c.title ?? null, profile_id: null, created_at: c.created_at, updated_at: c.updated_at };
}

export function companyBackend(organizationId: string): ChatBackend {
  return {
    side: "company",
    route: "/company/chat",
    messagesUrl: (id) => `/api/agent/company/conversations/${encodeURIComponent(id)}/messages`,
    async list() {
      const { data, error } = await browserApi().GET("/api/agent/company/conversations", {
        params: { query: { organization_id: organizationId } },
      });
      return data
        ? { items: data.items.map(asView) }
        : { error: errorMessage(error, "Your conversations could not be loaded.") };
    },
    async messages(id) {
      const { data, error, response } = await browserApi().GET(
        "/api/agent/company/conversations/{conversation_id}/messages",
        { params: { path: { conversation_id: id } } },
      );
      return data
        ? { items: data.items }
        : { error: errorMessage(error, "This conversation could not be loaded."), status: response.status };
    },
    async create() {
      const { data, error } = await browserApi().POST("/api/agent/company/conversations", {
        body: { organization_id: organizationId },
      });
      return data
        ? { conversation: asView(data) }
        : { error: errorMessage(error, "The conversation could not be started. Try again.") };
    },
  };
}
