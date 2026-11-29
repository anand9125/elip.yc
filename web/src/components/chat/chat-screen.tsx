"use client";

import { AlertTriangle, ArrowUp, Loader2, Paperclip, RotateCcw, SlidersHorizontal, Square, Zap } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Message } from "@/components/chat/message";
import { Button, buttonVariants } from "@/components/ui/button";
import { candidateBackend, companyBackend, type ChatBackend } from "@/lib/chat/backend";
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
import { AllPicks } from "@/components/chat/picks-panel";
import { SearchBar } from "@/components/chat/search-bar";
import { myProfile } from "@/lib/api/people";

/** What the setup sends for a new job seeker as their first message. */
export const FIRST_MESSAGE = "Find the best jobs for me";

export const STARTERS = [
  "Find me new matches",
  "What are my kept matches?",
  "I won't work in crypto or gambling",
  "Tailor my resume for my best match",
];

/** The hiring manager's starters (P3-S8). */
export const COMPANY_STARTERS = [
  "I need to hire a senior backend engineer",
  "Show me the shortlist for my newest role",
  "Which introductions are still waiting?",
];

type ListState = { kind: "loading" } | { kind: "ready"; items: ConversationView[] } | { kind: "error"; message: string };
type ThreadState = { kind: "loading" } | { kind: "ready" } | { kind: "error"; message: string };

const RECOVER_TRIES = 30;
const RECOVER_MS = 2000;

/**
 * The Chat route. `conversationId` null is a new conversation. On a phone the
 * list and the conversation are separate views: `phoneView` says which one this URL is.
 */
export function ChatScreen({
  conversationId,
  phoneView,
  organizationId,
  autoStart,
  picks = false,
}: {
  /** The Picks tab: the same conversation, with every current pick listed beside it. */
  picks?: boolean;
  /** Sent once, by itself, into a new empty conversation. */
  autoStart?: string;
  conversationId: string | null;
  phoneView: "list" | "conversation";
  /** Set on the company side: the hiring-manager agent for this organization. */
  organizationId?: string;
}) {
  const backend: ChatBackend = React.useMemo(
    () => (organizationId ? companyBackend(organizationId) : candidateBackend()),
    [organizationId],
  );
  const company = backend.side === "company";
  const [activeId, setActiveId] = React.useState<string | null>(conversationId);
  const [list, setList] = React.useState<ListState>({ kind: "loading" });
  const [thread, setThread] = React.useState<ThreadState>(conversationId ? { kind: "loading" } : { kind: "ready" });
  const [items, setItems] = React.useState<ChatItem[]>([]);
  const [draft, setDraft] = React.useState("");
  const [streaming, setStreaming] = React.useState(false);
  const [notice, setNotice] = React.useState<string | null>(null);
  const [announce, setAnnounce] = React.useState("");
  const [hasProfile, setHasProfile] = React.useState<boolean | null>(null);
  const [side, setSide] = React.useState<HTMLElement | null>(null);
  const abortRef = React.useRef<AbortController | null>(null);
  const inputRef = React.useRef<HTMLTextAreaElement>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const stickRef = React.useRef(true);

  const loadList = React.useCallback(async () => {
    const got = await backend.list();
    if ("items" in got) setList({ kind: "ready", items: got.items });
    else setList({ kind: "error", message: got.error });
  }, [backend]);

  const loadThread = React.useCallback(
    async (id: string): Promise<ChatItem[] | null> => {
      const got = await backend.messages(id);
      if (!("items" in got)) {
        setThread({
          kind: "error",
          message: got.status === 404 ? "This conversation does not exist, or it is not yours." : got.error,
        });
        return null;
      }
      const next = fromMessages(got.items);
      setItems(next);
      setThread({ kind: "ready" });
      return next;
    },
    [backend],
  );

  React.useEffect(() => {
    void loadList();
    if (company) {
      setHasProfile(true);
      return;
    }
    void myProfile().then(({ profile, failed }) => setHasProfile(failed || profile !== null));
  }, [loadList, company]);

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
      const got = await backend.messages(id);
      if (recoverRef.current !== token) return; // the person sent a new message meanwhile
      if ("items" in got) {
        const next = fromMessages(got.items);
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
  }, [backend]);

  // Sent once when the page opens empty with a profile; the address loses ?first=1 so a reload does not send it again.
  const autoSent = React.useRef(false);
  React.useEffect(() => {
    if (!autoStart || autoSent.current || hasProfile !== true || thread.kind !== "ready" || items.length > 0 || streaming) return;
    autoSent.current = true;
    window.history.replaceState(null, "", window.location.pathname);
    void send(autoStart);
  });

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
      const made = await backend.create();
      if (!("conversation" in made)) {
        setStreaming(false);
        setDraft(content);
        setNotice(made.error);
        return;
      }
      const data = made.conversation;
      id = data.id;
      setActiveId(id);
      // Same page, new address: reload and the back button keep this conversation.
      window.history.replaceState(null, "", `${backend.route}/${id}`);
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
      const body = await postMessage(id, content, controller.signal, backend.messagesUrl(id));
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
  // One running conversation, no list: "/chat" opens the latest one (or a new one if there is none).
  React.useEffect(() => {
    if (!showList || conversationId || list.kind !== "ready" || !list.items[0] || autoStart) return;
    // On the Picks tab the address stays put, so the tab stays lit.
    if (!picks) window.history.replaceState(null, "", `${backend.route}/${list.items[0].id}`);
    void loadThread(list.items[0].id).then(() => setActiveId(list.items[0]!.id));
  }, [showList, conversationId, list, autoStart, backend.route, loadThread, picks]);

  return (
    <div className="flex h-[calc(100dvh-3.5rem-5rem)] min-h-0 md:h-dvh">
      <section
        aria-label="Conversation"
        className={cn("flex min-h-0 min-w-0 flex-1 flex-col", empty && "md:justify-center")}
      >
        <h1 className="sr-only">{company ? "Hiring chat" : "Chat"}</h1>
        {!company && <SearchBar />}
        <h2 className="sr-only">
          {listItems.find((c) => c.id === activeId)?.title ?? "New conversation"}
        </h2>

        <div ref={scrollRef} onScroll={onScroll} className={cn("min-h-0 overflow-y-auto", empty ? "flex-1 md:flex-none" : "flex-1")} data-testid="thread">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-7 px-4 py-8 sm:px-6">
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
                  <Link href={`${backend.route}/new`} className={buttonVariants({ size: "sm", variant: "ghost" })}>
                    Start a new conversation
                  </Link>
                </div>
              </div>
            )}
            {empty && (company ? (
              <CompanyFirstTime onPick={(s) => void send(s)} disabled={streaming} />
            ) : (
              <FirstTime onPick={(s) => void send(s)} disabled={streaming} hasProfile={hasProfile} />
            ))}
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
                  speaker={company ? "Your hiring assistant" : "Your recruiter"}
                />
              ))}
            {notice && (
              <p role="status" className="bg-secondary/60 rounded-2xl border p-3 text-sm" data-testid="chat-notice">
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
          placeholder={company ? "Message your hiring assistant" : "Message your recruiter"}
          actions={company ? COMPANY_STARTERS : STARTERS}
          onAction={(t) => void send(t)}
          candidate={!company}
        />
        <div aria-live="polite" aria-atomic="true" className="sr-only" data-testid="chat-announcer">
          {announce}
        </div>
      </section>
      {/* Where "Your picks" docks beside the conversation (picks-panel.tsx renders into it). */}
      <div id="chat-side" ref={setSide} className="min-h-0 empty:hidden lg:w-[46%] lg:max-w-[46rem] lg:shrink-0 lg:border-l [&>*:not(:last-child)]:hidden" />
      {picks && side && <AllPicks />}
    </div>
  );
}

function StarterList({ starters, onPick, disabled }: { starters: string[]; onPick: (text: string) => void; disabled: boolean }) {
  return (
    <ul className="stagger flex max-w-2xl flex-wrap justify-center gap-2" aria-label="Ways to start">
      {starters.map((s) => (
        <li key={s}>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(s)}
            className="bg-card hover:bg-foreground hover:text-background focus-visible:outline-ring min-h-11 rounded-full border border-foreground/15 px-4 text-sm font-medium transition-[background-color,color,scale] duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 active:scale-[0.97] disabled:opacity-50"
          >
            {s}
          </button>
        </li>
      ))}
    </ul>
  );
}

function CompanyFirstTime({ onPick, disabled }: { onPick: (text: string) => void; disabled: boolean }) {
  return (
    <div className="flex flex-col items-center gap-6 py-6 text-center" data-testid="chat-first-time">
      <h3 className="note-rise font-display text-4xl leading-[1.02] tracking-[-0.03em] text-balance sm:text-6xl">Who are you hiring?</h3>
      <p className="text-muted-foreground max-w-lg text-base leading-relaxed">
        Describe the role in your own words. Your assistant asks what it needs, repeats the role back, and publishes it
        only when you say so. It can also read your shortlists and ask people for an introduction.
      </p>
      <StarterList starters={COMPANY_STARTERS} onPick={onPick} disabled={disabled} />
    </div>
  );
}

function FirstTime({ onPick, disabled, hasProfile }: { onPick: (text: string) => void; disabled: boolean; hasProfile: boolean | null }) {
  return (
    <div className="flex flex-col items-center gap-6 py-6 text-center" data-testid="chat-first-time">
      <h3 className="note-rise font-display text-4xl leading-[1.02] tracking-[-0.03em] text-balance sm:text-6xl">What do you want next?</h3>
      <p className="text-muted-foreground max-w-lg text-base leading-relaxed">
        Tell your recruiter the job you want, what you will not take, or ask about your matches. It remembers what
        you say, and you can change it any time in Settings.
      </p>
      {hasProfile === false ? (
        <div className="bg-secondary/60 flex max-w-md flex-col items-center gap-4 rounded-2xl border p-5 text-base" data-testid="chat-needs-resume">
          <p>
            <span className="font-medium">Start with your resume.</span> Your recruiter needs it to find matches,
            tailor your resume and remember what you want.
          </p>
          <Link href="/resume" className={cn(buttonVariants(), "h-11 rounded-full px-6")}>
            Add your resume
          </Link>
        </div>
      ) : (
        <StarterList starters={STARTERS} onPick={onPick} disabled={disabled} />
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
  placeholder,
  actions,
  onAction,
  candidate,
}: {
  actions: string[];
  onAction: (text: string) => void;
  candidate: boolean;
  placeholder: string;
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
  const [open, setOpen] = React.useState(false);
  return (
    <form
      className="px-3 pt-1 pb-4 sm:px-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (!blocked) onSend();
      }}
    >
      <div className="bg-card focus-within:border-foreground/40 mx-auto w-full max-w-3xl rounded-[1.75rem] border shadow-[0_20px_44px_-30px_rgb(0_0_0/0.4)] transition-colors duration-200">
      <div className="flex items-end gap-2 py-2.5 pr-2.5 pl-4">
        <label htmlFor="chat-input" className="sr-only">
          {placeholder}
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
          placeholder={streaming ? "Writing a reply…" : placeholder}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (!blocked && value.trim()) onSend();
            }
          }}
          className="placeholder:text-muted-foreground max-h-[200px] min-h-11 flex-1 resize-none bg-transparent px-1 py-2.5 text-base outline-none aria-disabled:opacity-60"
        />
        {streaming ? (
          <Button type="button" size="icon" variant="outline" className="size-11 rounded-full" onClick={onStop} aria-label="Stop the reply" data-testid="stop">
            <Square className="fill-current" />
          </Button>
        ) : (
          <Button type="submit" size="icon" className="size-11 rounded-full transition-[background-color,scale,opacity] duration-200 active:scale-[0.94]" aria-label="Send" disabled={disabled || !value.trim()}>
            <ArrowUp />
          </Button>
        )}
      </div>
      <div className="relative flex flex-wrap items-center gap-2 border-t px-3 py-2">
        <div className="relative">
          <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="hover:bg-secondary inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3.5 text-sm font-medium transition-colors duration-200">
            <Zap className="size-3.5" aria-hidden /> Actions
          </button>
          {open && (
            <ul className="msg-in bg-card absolute bottom-full left-0 z-20 mb-2 flex w-72 flex-col rounded-2xl border p-1.5 shadow-[0_20px_44px_-24px_rgb(0_0_0/0.35)]">
              {actions.map((t) => (
                <li key={t}>
                  <button type="button" disabled={streaming || disabled} onClick={() => { setOpen(false); onAction(t); }} className="hover:bg-secondary w-full rounded-xl px-3 py-2.5 text-left text-sm transition-colors disabled:opacity-50">
                    {t}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {candidate && (
          <>
            <Link href="/resume" className="hover:bg-secondary inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3.5 text-sm font-medium transition-colors duration-200">
              <Paperclip className="size-3.5" aria-hidden /> Resume
            </Link>
            <Link href="/settings#preferences" className="text-muted-foreground hover:text-foreground ml-auto hidden min-h-9 items-center gap-1.5 px-2 text-sm transition-colors sm:inline-flex">
              <SlidersHorizontal className="size-3.5" aria-hidden /> Your search
            </Link>
          </>
        )}
      </div>
      </div>
      <p id="chat-input-help" className="text-muted-foreground mx-auto mt-2.5 hidden max-w-3xl text-center text-xs sm:block">
        Enter sends. Shift+Enter starts a new line.
      </p>
    </form>
  );
}
