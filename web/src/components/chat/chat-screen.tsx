"use client";

import { AlertTriangle, ArrowLeft, ArrowUp, Loader2, MessageSquarePlus, RotateCcw, Square } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { ConversationList } from "@/components/chat/conversation-list";
import { Message } from "@/components/chat/message";
import { Button, buttonVariants } from "@/components/ui/button";
import { browserApi, errorMessage } from "@/lib/api/client";
import {
  applyEvent,
  fromMessages,
  replyText,
  type AssistantItem,
  type ChatItem,
  type ConversationView,
} from "@/lib/chat/model";
import { postMessage, SendError } from "@/lib/chat/send";
import { isAbort, readEvents } from "@/lib/chat/sse";
import { cn } from "@/lib/utils";

export const STARTERS = [
  "Find me new matches",
  "What are my kept matches?",
  "I won't work in crypto or gambling",
  "Tailor my resume for my best match",
];

type ListState = { kind: "loading" } | { kind: "ready"; items: ConversationView[] } | { kind: "error"; message: string };
type ThreadState = { kind: "loading" } | { kind: "ready" } | { kind: "error"; message: string };

const RECOVER_TRIES = 30;
const RECOVER_MS = 2000;

/**
 * The Chat route. `conversationId` null is a new conversation. On a phone the
 * list and the conversation are separate views: `phoneView` says which one this URL is.
 */
export function ChatScreen({ conversationId, phoneView }: { conversationId: string | null; phoneView: "list" | "conversation" }) {
  const [activeId, setActiveId] = React.useState<string | null>(conversationId);
  const [list, setList] = React.useState<ListState>({ kind: "loading" });
  const [thread, setThread] = React.useState<ThreadState>(conversationId ? { kind: "loading" } : { kind: "ready" });
  const [items, setItems] = React.useState<ChatItem[]>([]);
  const [draft, setDraft] = React.useState("");
  const [streaming, setStreaming] = React.useState(false);
  const [notice, setNotice] = React.useState<string | null>(null);
  const [announce, setAnnounce] = React.useState("");
  const [hasProfile, setHasProfile] = React.useState<boolean | null>(null);
  const abortRef = React.useRef<AbortController | null>(null);
  const inputRef = React.useRef<HTMLTextAreaElement>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const stickRef = React.useRef(true);

  const loadList = React.useCallback(async () => {
    const { data, error } = await browserApi().GET("/api/agent/conversations");
    if (data) setList({ kind: "ready", items: data.items });
    else setList({ kind: "error", message: errorMessage(error, "Your conversations could not be loaded.") });
  }, []);

  const loadThread = React.useCallback(async (id: string): Promise<ChatItem[] | null> => {
    const { data, error, response } = await browserApi().GET("/api/agent/conversations/{conversation_id}/messages", {
      params: { path: { conversation_id: id } },
    });
    if (!data) {
      setThread({
        kind: "error",
        message: response.status === 404 ? "This conversation does not exist, or it is not yours." : errorMessage(error, "This conversation could not be loaded."),
      });
      return null;
    }
    const next = fromMessages(data.items);
    setItems(next);
    setThread({ kind: "ready" });
    return next;
  }, []);

  React.useEffect(() => {
    void loadList();
    void browserApi()
      .GET("/api/people/profile")
      .then(({ response }) => setHasProfile(response.status !== 404));
  }, [loadList]);

  // A different conversation was opened from the list: stop any reply and load it.
  const shownRef = React.useRef<string | null | undefined>(undefined);
  React.useEffect(() => {
    if (shownRef.current === conversationId) return;
    const first = shownRef.current === undefined;
    shownRef.current = conversationId;
    if (!first) abortRef.current?.abort();
    void (async () => {
      setActiveId(conversationId);
      setNotice(null);
      if (conversationId) await loadThread(conversationId);
      else {
        setItems([]);
        setThread({ kind: "ready" });
      }
    })();
  }, [conversationId, loadThread]);

  // Stop a reply that is still streaming when the person leaves the page.
  React.useEffect(() => () => abortRef.current?.abort(), []);

  // Follow the reply as it grows, unless the person scrolled up to read.
  React.useLayoutEffect(() => {
    const el = scrollRef.current;
    if (el && stickRef.current) el.scrollTop = el.scrollHeight;
  }, [items]);

  function onScroll() {
    const el = scrollRef.current;
    if (el) stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }

  /** After a dropped connection: read the stored messages until the reply is there. */
  const recoverRef = React.useRef(0);
  const recover = React.useCallback(async (id: string, messageId: string | null) => {
    const token = ++recoverRef.current;
    setNotice("The connection dropped. Loading the conversation again…");
    for (let i = 0; i < RECOVER_TRIES; i++) {
      const { data } = await browserApi().GET("/api/agent/conversations/{conversation_id}/messages", {
        params: { path: { conversation_id: id } },
      });
      if (recoverRef.current !== token) return; // the person sent a new message meanwhile
      if (data) {
        const next = fromMessages(data.items);
        setItems(next);
        if (!messageId || next.some((it) => it.kind === "assistant" && it.id === messageId)) {
          setNotice(null);
          return;
        }
      }
      await new Promise((r) => setTimeout(r, RECOVER_MS));
      if (recoverRef.current !== token) return;
    }
    setNotice("The reply has not arrived yet. Reload the page in a minute to see it.");
  }, []);

  async function send(text: string) {
    const content = text.trim();
    if (!content || streaming) return;
    recoverRef.current++;
    setNotice(null);
    setStreaming(true);
    stickRef.current = true;
    setDraft("");
    inputRef.current?.focus();

    let id = activeId;
    if (!id) {
      const { data, error } = await browserApi().POST("/api/agent/conversations");
      if (!data) {
        setStreaming(false);
        setDraft(content);
        setNotice(errorMessage(error, "The conversation could not be started. Try again."));
        return;
      }
      id = data.id;
      setActiveId(id);
      // Same page, new address: reload and the back button keep this conversation.
      window.history.replaceState(null, "", `/chat/${id}`);
      setList((l) => (l.kind === "ready" ? { kind: "ready", items: [data, ...l.items] } : l));
    }

    const tempId = `pending-${Date.now()}`;
    let local: AssistantItem = { kind: "assistant", id: tempId, parts: [], status: "streaming", prompt: content };
    setItems((prev) => [...prev, { kind: "user", id: `${tempId}-user`, text: content }, local]);
    setAnnounce("Writing a reply…");

    const controller = new AbortController();
    abortRef.current = controller;
    let messageId: string | null = null;
    let ended = false;
    const apply = (fn: (item: AssistantItem) => AssistantItem) => {
      const prevId = local.id;
      const next = fn(local);
      local = next;
      setItems((prev) => prev.map((it) => (it.kind === "assistant" && it.id === prevId ? next : it)));
    };
    try {
      const body = await postMessage(id, content, controller.signal);
      for await (const event of readEvents(body, controller.signal)) {
        if (event.type === "message_start") {
          messageId = event.message_id;
          const userId = event.user_message_id;
          setItems((prev) => prev.map((it) => (it.kind === "user" && it.id === `${tempId}-user` ? { ...it, id: userId } : it)));
        }
        apply((it) => applyEvent(it, event));
        if (event.type === "message_end") ended = true;
      }
      if (!ended) {
        apply((it) => ({ ...it, status: "error", error: "The connection dropped before the reply finished." }));
        void recover(id, messageId);
      } else {
        const done: AssistantItem = local;
        setAnnounce(done.status === "error" ? `The reply failed. ${done.error ?? ""}` : replyText(done) || "Reply finished.");
      }
    } catch (error) {
      if (isAbort(error)) {
        apply((it) => ({
          ...it,
          status: "stopped",
          parts: it.parts.map((p) => (p.type === "tool" && p.state === "running" ? { ...p, state: "failed" } : p)),
        }));
        setAnnounce("Reply stopped.");
      } else if (error instanceof SendError) {
        apply((it) => ({ ...it, status: "error", error: error.message }));
        setAnnounce(`The message was not sent. ${error.message}`);
      } else {
        apply((it) => ({ ...it, status: "error", error: "The connection dropped before the reply finished." }));
        void recover(id, messageId);
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
      inputRef.current?.focus();
      void loadList();
    }
  }

  function stop() {
    abortRef.current?.abort();
  }

  const showList = phoneView === "list";
  const empty = thread.kind === "ready" && items.length === 0;
  const listItems = list.kind === "ready" ? list.items : [];
  const noConversations = list.kind === "ready" && list.items.length === 0;

  return (
    <div className="flex h-[calc(100dvh-3.5rem-5rem)] min-h-0 md:h-dvh">
      <aside
        aria-label="Conversations"
        className={cn(
          "bg-card/40 min-h-0 w-full flex-col border-r md:flex md:w-72 md:shrink-0",
          showList && !noConversations ? "flex" : "hidden",
        )}
      >
        <div className="flex items-center justify-between gap-2 border-b px-4 py-3">
          <h1 className="text-base font-semibold">Chat</h1>
          <Link href="/chat/new" className={buttonVariants({ size: "sm", variant: "outline" })} data-testid="new-conversation">
            <MessageSquarePlus /> New
          </Link>
        </div>
        <ConversationList state={list} activeId={activeId} onRetry={() => void loadList()} />
      </aside>

      <section
        aria-label="Conversation"
        className={cn("min-h-0 min-w-0 flex-1 flex-col", showList && !noConversations ? "hidden md:flex" : "flex")}
      >
        <div className="flex items-center gap-2 border-b px-2 py-2 md:hidden">
          <Link href="/chat" className={buttonVariants({ size: "sm", variant: "ghost" })} aria-label="All conversations">
            <ArrowLeft /> Conversations
          </Link>
        </div>
        <h2 className="sr-only">
          {listItems.find((c) => c.id === activeId)?.title ?? "New conversation"}
        </h2>

        <div ref={scrollRef} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto" data-testid="thread">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-4 py-6 sm:px-6">
            {thread.kind === "loading" && (
              <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
                <Loader2 className="size-4 animate-spin" /> Loading the conversation…
              </p>
            )}
            {thread.kind === "error" && (
              <div role="alert" className="flex flex-col items-start gap-3 text-sm">
                <p className="text-destructive flex items-center gap-2">
                  <AlertTriangle className="size-4" /> {thread.message}
                </p>
                <div className="flex gap-2">
                  {activeId && (
                    <Button size="sm" variant="outline" onClick={() => void loadThread(activeId)}>
                      <RotateCcw /> Try again
                    </Button>
                  )}
                  <Link href="/chat/new" className={buttonVariants({ size: "sm", variant: "ghost" })}>
                    Start a new conversation
                  </Link>
                </div>
              </div>
            )}
            {empty && <FirstTime onPick={(s) => void send(s)} disabled={streaming} hasProfile={hasProfile} />}
            {thread.kind === "ready" &&
              items.map((item, i) => (
                <Message
                  key={item.id}
                  item={item}
                  onRetry={
                    item.kind === "assistant" && item.status === "error" && item.prompt && i === items.length - 1
                      ? () => void send(item.prompt!)
                      : undefined
                  }
                  retryDisabled={streaming}
                />
              ))}
            {notice && (
              <p role="status" className="bg-secondary/60 rounded-lg border p-3 text-sm" data-testid="chat-notice">
                {notice}
              </p>
            )}
          </div>
        </div>

        <Composer
          inputRef={inputRef}
          value={draft}
          onChange={setDraft}
          onSend={() => void send(draft)}
          onStop={stop}
          streaming={streaming}
          disabled={thread.kind !== "ready"}
        />
        <div aria-live="polite" aria-atomic="true" className="sr-only" data-testid="chat-announcer">
          {announce}
        </div>
      </section>
    </div>
  );
}

function FirstTime({ onPick, disabled, hasProfile }: { onPick: (text: string) => void; disabled: boolean; hasProfile: boolean | null }) {
  return (
    <div className="flex flex-col items-center gap-4 py-8 text-center" data-testid="chat-first-time">
      <h3 className="text-lg font-semibold">What do you want next?</h3>
      <p className="text-muted-foreground max-w-md text-sm">
        Tell your recruiter the job you want, what you will not take, or ask about your matches. It remembers what
        you say, and you can change it any time in Settings.
      </p>
      {hasProfile === false ? (
        <div className="bg-secondary/60 flex max-w-md flex-col items-center gap-3 rounded-lg border p-4 text-sm" data-testid="chat-needs-resume">
          <p>
            <span className="font-medium">Start with your resume.</span> Your recruiter needs it to find matches,
            tailor your resume and remember what you want.
          </p>
          <Link href="/resume" className={buttonVariants()}>
            Add your resume
          </Link>
        </div>
      ) : (
        <ul className="flex max-w-xl flex-wrap justify-center gap-2" aria-label="Ways to start">
          {STARTERS.map((s) => (
            <li key={s}>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onPick(s)}
                className="bg-card hover:bg-secondary focus-visible:outline-ring rounded-full border px-3 py-1.5 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50"
              >
                {s}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Composer({
  inputRef,
  value,
  onChange,
  onSend,
  onStop,
  streaming,
  disabled,
}: {
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop: () => void;
  streaming: boolean;
  disabled: boolean;
}) {
  // Grow with the text, up to about eight lines.
  React.useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value, inputRef]);

  const blocked = streaming || disabled;
  return (
    <form
      className="bg-background border-t px-3 py-3 sm:px-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (!blocked) onSend();
      }}
    >
      <div className="bg-card focus-within:ring-ring/40 mx-auto flex w-full max-w-3xl items-end gap-2 rounded-xl border p-2 focus-within:ring-2">
        <label htmlFor="chat-input" className="sr-only">
          Message your recruiter
        </label>
        <textarea
          id="chat-input"
          ref={inputRef}
          // Writing and grammar extensions add a style (caret-color) to text fields
          // before React hydrates; that is not our markup, so do not warn about it.
          suppressHydrationWarning
          rows={1}
          value={value}
          // Not `disabled`: a disabled field drops focus. Read-only keeps it.
          readOnly={blocked}
          aria-disabled={blocked}
          aria-describedby="chat-input-help"
          placeholder={streaming ? "Writing a reply…" : "Message your recruiter"}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (!blocked && value.trim()) onSend();
            }
          }}
          className="placeholder:text-muted-foreground max-h-[200px] min-h-10 flex-1 resize-none bg-transparent px-2 py-2 text-base outline-none aria-disabled:opacity-60 sm:text-sm"
        />
        {streaming ? (
          <Button type="button" size="icon" variant="outline" onClick={onStop} aria-label="Stop the reply" data-testid="stop">
            <Square className="fill-current" />
          </Button>
        ) : (
          <Button type="submit" size="icon" aria-label="Send" disabled={disabled || !value.trim()}>
            <ArrowUp />
          </Button>
        )}
      </div>
      <p id="chat-input-help" className="text-muted-foreground mx-auto mt-1.5 hidden max-w-3xl px-1 text-xs sm:block">
        Enter sends. Shift+Enter starts a new line.
      </p>
    </form>
  );
}
