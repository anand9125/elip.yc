/**
 * What the chat screen shows, built two ways: live from stream events
 * (`applyEvent`) and from the stored messages after a reload (`fromMessages`).
 */
import type { Schemas } from "@/lib/api/client";

import type { AgentEvent, MemoryUpdateEvent } from "./sse";

export type MessageView = Schemas["MessageView"];
export type ConversationView = Schemas["ConversationView"];

export type ToolPart = {
  type: "tool";
  callId: string;
  name: string;
  args: Record<string, unknown>;
  state: "running" | "done" | "failed";
  result?: unknown;
  error?: string;
};
export type TextPart = { type: "text"; text: string };
export type Part = TextPart | ToolPart;

export type UserItem = { kind: "user"; id: string; text: string };
export type AssistantItem = {
  kind: "assistant";
  id: string;
  parts: Part[];
  /** streaming: still arriving; done; stopped by the person; error: failed, can be retried. */
  status: "streaming" | "done" | "stopped" | "error";
  memory?: MemoryUpdateEvent;
  error?: string;
  stopReason?: string;
  /** The user's text that produced this reply, for "try again". */
  prompt?: string;
};
export type ChatItem = UserItem | AssistantItem;

/** Add text to the last text part, or start one after a tool line. */
function appendText(parts: Part[], text: string): Part[] {
  const last = parts[parts.length - 1];
  if (last?.type === "text") return [...parts.slice(0, -1), { type: "text", text: last.text + text }];
  return [...parts, { type: "text", text }];
}

/** The assistant item after one more event. Pure. */
export function applyEvent(item: AssistantItem, event: AgentEvent): AssistantItem {
  switch (event.type) {
    case "message_start":
      return { ...item, id: event.message_id };
    case "memory_update":
      return { ...item, memory: event };
    case "text_delta":
      return { ...item, parts: appendText(item.parts, event.text) };
    case "tool_call":
      return {
        ...item,
        parts: [
          ...item.parts,
          { type: "tool", callId: event.call_id, name: event.name, args: event.arguments ?? {}, state: "running" },
        ],
      };
    case "tool_result":
      return {
        ...item,
        parts: item.parts.map((p) =>
          p.type === "tool" && p.callId === event.call_id
            ? { ...p, state: event.ok ? "done" : "failed", result: event.result, error: event.error }
            : p,
        ),
      };
    case "error":
      return { ...item, status: "error", error: event.message || "The reply failed." };
    case "message_end":
      return {
        ...item,
        id: event.message_id || item.id,
        status: item.status === "error" || event.stop_reason === "error" ? "error" : "done",
        error: item.error ?? (event.stop_reason === "error" ? "The reply failed." : undefined),
        stopReason: event.stop_reason,
        parts: item.parts.map((p) => (p.type === "tool" && p.state === "running" ? { ...p, state: "failed" } : p)),
      };
  }
}

type StoredCall = { call_id?: string; name?: string; arguments?: Record<string, unknown> };
type StoredResult = { call_id?: string; name?: string; ok?: boolean; result?: unknown; error?: string };

/**
 * Stored rows to items. One turn is: the user row, then for each tool round an
 * assistant row with `tool_calls` and a `tool` row with `tool_results`, then
 * the final assistant reply. All of it after one user row is one reply.
 */
export function fromMessages(messages: MessageView[]): ChatItem[] {
  const items: ChatItem[] = [];
  let current: AssistantItem | null = null;
  let lastPrompt: string | undefined;
  let lastMemory: MemoryUpdateEvent | undefined;
  const flush = () => {
    if (current) items.push(current);
    current = null;
  };
  for (const m of messages) {
    if (m.role === "user") {
      flush();
      lastPrompt = m.content;
      lastMemory = m.memory_update
        ? {
            type: "memory_update",
            ok: true,
            learned: m.memory_update.learned,
            clarify: null,
            created: m.memory_update.created,
            closed: m.memory_update.closed,
          }
        : undefined;
      items.push({ kind: "user", id: m.id, text: m.content });
      continue;
    }
    if (!current) current = { kind: "assistant", id: m.id, parts: [], status: "done", prompt: lastPrompt, memory: lastMemory };
    const turn: AssistantItem = current;
    if (m.role === "assistant") {
      if (m.content) turn.parts = appendText(turn.parts, m.content);
      for (const call of (m.tool_calls ?? []) as StoredCall[]) {
        turn.parts = [
          ...turn.parts,
          { type: "tool", callId: call.call_id ?? "", name: call.name ?? "", args: call.arguments ?? {}, state: "running" },
        ];
      }
      if (!m.tool_calls?.length) turn.id = m.id;
    } else if (m.role === "tool") {
      for (const r of (m.tool_results ?? []) as StoredResult[]) {
        turn.parts = turn.parts.map((p) =>
          p.type === "tool" && p.callId === r.call_id
            ? { ...p, state: r.ok ? "done" : "failed", result: r.result, error: r.error }
            : p,
        );
      }
    }
  }
  flush();
  // A tool whose result was never stored did not finish.
  return items.map((it) =>
    it.kind === "assistant"
      ? { ...it, parts: it.parts.map((p) => (p.type === "tool" && p.state === "running" ? { ...p, state: "failed" as const } : p)) }
      : it,
  );
}

/** The reply's plain text, for the screen reader announcement. */
export function replyText(item: AssistantItem): string {
  return item.parts
    .filter((p): p is TextPart => p.type === "text")
    .map((p) => p.text)
    .join("")
    .replace(/\*\*|__|`/g, "")
    .replace(/(^|\s)\*(\S[^*]*)\*/g, "$1$2")
    .trim();
}

/** The person's words for a tool, while it runs and when it ends. */
export function toolLabel(part: ToolPart): string {
  const running: Record<string, string> = {
    search_jobs: "Searching jobs",
    get_matches: "Looking at your matches",
    explain_match: "Reading why this job was picked",
    find_matches: "Starting a new match search",
    tailor_resume: "Starting a tailored resume",
    get_profile: "Reading your profile",
    remember: "Noting what you said",
    hide_from_employer: "Hiding your profile from an employer",
    set_visibility: "Changing who can find your profile",
    give_feedback: "Recording your feedback on a match",
    // The hiring-manager agent (P3-S8).
    draft_role: "Writing a draft role",
    update_role: "Changing the role",
    publish_role: "Publishing the role",
    get_role: "Reading the role",
    list_roles: "Reading your roles",
    get_shortlist: "Reading the shortlist",
    explain_candidate: "Reading why this person was picked",
    refresh_shortlist: "Building the shortlist again",
    give_shortlist_feedback: "Recording your verdict",
    request_introduction: "Asking for an introduction",
    list_introductions: "Reading your introductions",
  };
  const done: Record<string, string> = {
    search_jobs: "Searched jobs",
    get_matches: "Looked at your matches",
    explain_match: "Read why this job was picked",
    find_matches: "Started a new match search",
    tailor_resume: "Started a tailored resume",
    get_profile: "Read your profile",
    remember: "Noted what you said",
    hide_from_employer: "Hid your profile from an employer",
    set_visibility: "Changed who can find your profile",
    give_feedback: "Recorded your feedback",
    draft_role: "Wrote a draft role",
    update_role: "Changed the role",
    publish_role: "Published the role",
    get_role: "Read the role",
    list_roles: "Read your roles",
    get_shortlist: "Read the shortlist",
    explain_candidate: "Read why this person was picked",
    refresh_shortlist: "Started building the shortlist again",
    give_shortlist_feedback: "Recorded your verdict",
    request_introduction: "Asked for an introduction",
    list_introductions: "Read your introductions",
  };
  const base = (part.state === "running" ? running : done)[part.name] ?? (part.state === "running" ? "Working" : "Done");
  if (part.state === "failed") return `${running[part.name] ?? "A step"} failed`;
  if (part.state === "done" && part.name === "search_jobs") {
    const count = (part.result as { count?: number } | undefined)?.count;
    if (typeof count === "number") return `${base}: ${count} found`;
  }
  return base;
}

// --- result shapes (backend/app/agent/toolbox.py) -----------------------------------

export type JobCard = {
  job_id: string;
  title: string;
  company: string;
  locations?: string[];
  work_mode?: string | null;
  url?: string | null;
};
export type MatchCard = {
  match_id: string;
  job_id: string;
  title: string | null;
  company: string | null;
  status: "kept" | "set_aside";
  label: string | null;
  headline_reason: string;
};
export type DraftCard = { tailored_resume_id: string; status: string; draft_status: string; job_id?: string };

/** Company side (backend/app/agent/company/toolbox.py). Never carries contact details. */
export type RoleCard = { role_id: string; title: string | null; status: string; seniority?: string | null; locations?: string[] };
export type PersonCard = { profile_id: string; headline: string | null; seniority?: string | null; location?: string | null; label?: string | null };
export type ShortlistCard = { role_id: string | null; status: string; count: number; people: PersonCard[] };
export type IntroCard = { introduction_id: string; role_id: string | null; status: string; headline: string | null };

export type CompanyCards = { role: RoleCard | null; shortlist: ShortlistCard | null; intro: IntroCard | null };

/** The company-side cards a finished tool result should show, each linking to its real screen. */
export function companyCards(part: ToolPart): CompanyCards {
  const none: CompanyCards = { role: null, shortlist: null, intro: null };
  if (part.state !== "done" || !part.result || typeof part.result !== "object") return none;
  const r = part.result as Record<string, unknown>;
  switch (part.name) {
    case "draft_role":
    case "update_role":
    case "publish_role":
    case "get_role":
      return typeof r.role_id === "string" ? { ...none, role: r as unknown as RoleCard } : none;
    case "get_shortlist":
      return Array.isArray(r.people) ? { ...none, shortlist: r as unknown as ShortlistCard } : none;
    case "request_introduction":
      return typeof r.introduction_id === "string" ? { ...none, intro: r as unknown as IntroCard } : none;
    default:
      return none;
  }
}

/** The cards a finished tool result should show. */
export function resultCards(
  part: ToolPart,
): { jobs: JobCard[]; matches: MatchCard[]; draft: DraftCard | null; runStarted: boolean } {
  const empty = { jobs: [], matches: [], draft: null, runStarted: false };
  if (part.state !== "done" || !part.result || typeof part.result !== "object") return empty;
  const r = part.result as Record<string, unknown>;
  switch (part.name) {
    case "search_jobs":
      return { ...empty, jobs: Array.isArray(r.jobs) ? (r.jobs as JobCard[]) : [] };
    case "get_matches":
      return { ...empty, matches: Array.isArray(r.matches) ? (r.matches as MatchCard[]) : [] };
    case "explain_match":
      return typeof r.match_id === "string" ? { ...empty, matches: [r as unknown as MatchCard] } : empty;
    case "tailor_resume":
      return typeof r.tailored_resume_id === "string"
        ? { ...empty, draft: { ...(r as unknown as DraftCard), job_id: part.args.job_id as string | undefined } }
        : empty;
    case "find_matches":
      return { ...empty, runStarted: true };
    default:
      return empty;
  }
}

/** What the person said that memory recorded, from the live event or a stored `remember` result. */
export function memoryNotes(item: AssistantItem): { learned: string[]; error?: string } {
  if (item.memory) {
    return item.memory.ok ? { learned: item.memory.learned ?? [] } : { learned: [], error: item.memory.error };
  }
  for (const p of item.parts) {
    if (p.type === "tool" && p.name === "remember" && p.state === "done") {
      const learned = (p.result as { learned?: string[] } | undefined)?.learned;
      if (learned?.length) return { learned };
    }
  }
  return { learned: [] };
}
