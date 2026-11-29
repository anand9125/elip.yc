"use client";

import {
  AlertTriangle,
  ArrowRight,
  BookmarkCheck,
  Check,
  ExternalLink,
  FileText,
  Loader2,
  MapPin,
  RotateCcw,
  Search,
  X,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  List,
} from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { PicksPanel } from "@/components/chat/picks-panel";

import { browserApi } from "@/lib/api/client";
import { myProfile } from "@/lib/api/people";

import { RichText } from "@/components/chat/rich-text";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  companyCards,
  memoryNotes,
  resultCards,
  toolLabel,
  type AssistantItem,
  type ChatItem,
  type JobCard,
  type MatchCard,
  type CompanyCards,
  type ToolPart,
} from "@/lib/chat/model";
import { cn } from "@/lib/utils";
import { label } from "@/lib/vocab";

export function Message({
  item,
  onRetry,
  retryDisabled,
  speaker = "Your recruiter",
}: {
  item: ChatItem;
  onRetry?: () => void;
  retryDisabled?: boolean;
  speaker?: string;
}) {
  if (item.kind === "user") {
    return (
      <div className="flex justify-end" data-testid="user-message">
        <div className="msg-in bg-secondary max-w-[85%] rounded-3xl rounded-br-lg px-5 py-3 text-base whitespace-pre-wrap break-words">
          <span className="sr-only">You said: </span>
          {item.text}
        </div>
      </div>
    );
  }
  return <Reply item={item} onRetry={onRetry} retryDisabled={retryDisabled} speaker={speaker} />;
}

function Reply({
  item,
  onRetry,
  retryDisabled,
  speaker,
}: {
  item: AssistantItem;
  onRetry?: () => void;
  retryDisabled?: boolean;
  speaker: string;
}) {
  const memory = memoryNotes(item);
  const streaming = item.status === "streaming";
  const lastText = [...item.parts].reverse().find((p) => p.type === "text");
  const nothingYet = streaming && item.parts.length === 0;
  // A match card shows once per reply, even when the agent reads that match again.
  const seen = new Set<string>();
  const hideMatches = item.parts.map((part) => {
    if (part.type !== "tool") return new Set<string>();
    const repeat = new Set(resultCards(part).matches.map((m) => m.match_id).filter((id) => seen.has(id)));
    resultCards(part).matches.forEach((m) => seen.add(m.match_id));
    return repeat;
  });
  return (
    <article
      className="flex max-w-full flex-col gap-3 text-base"
      data-testid="assistant-message"
      data-status={item.status}
      aria-busy={streaming}
    >
      <span className="sr-only">{speaker} said:</span>
      {memory.learned.length > 0 && <MemoryNote learned={memory.learned} />}
      {memory.error && (
        <p className="text-muted-foreground text-xs" data-testid="memory-error">
          Nothing from this message was saved to your preferences ({memory.error}).
        </p>
      )}
      {nothingYet && (
        <p className="text-muted-foreground flex items-center gap-2" data-testid="thinking">
          <Loader2 className="size-3.5 animate-spin" /> Thinking…
        </p>
      )}
      {item.parts.map((part, i) =>
        part.type === "text" ? (
          <div key={i} className="leading-relaxed" data-testid="reply-text">
            <RichText text={part.text} caret={streaming && part === lastText && i === item.parts.length - 1} />
          </div>
        ) : part.name === "remember" && memory.learned.length > 0 ? null : (
          <ToolLine key={part.callId || i} part={part} hide={hideMatches[i]!} />
        ),
      )}
      {item.status === "stopped" && (
        <p className="text-muted-foreground text-xs" data-testid="stopped">
          You stopped this reply. Anything it finished is saved and shows when you reload.
        </p>
      )}
      {item.status === "error" && (
        <div role="alert" className="border-destructive/30 bg-destructive/10 flex flex-wrap items-center gap-3 rounded-2xl border p-3" data-testid="reply-error">
          <AlertTriangle className="text-destructive size-4 shrink-0" />
          <span className="flex-1">{item.error ?? "The reply failed."}</span>
          {onRetry && (
            <Button size="sm" variant="outline" onClick={onRetry} disabled={retryDisabled}>
              <RotateCcw /> Try again
            </Button>
          )}
        </div>
      )}
      {item.stopReason === "round_cap" && (
        <p className="text-muted-foreground text-xs">This reply used every step it is allowed in one turn.</p>
      )}
    </article>
  );
}

function MemoryNote({ learned }: { learned: string[] }) {
  return (
    <aside
      aria-label="What I noted"
      className="bg-accent/40 flex flex-col gap-1 rounded-2xl border border-dashed px-3 py-2 text-xs"
      data-testid="memory-note"
    >
      {learned.map((l, i) => (
        <p key={i} className="flex items-start gap-1.5">
          <BookmarkCheck className="text-primary mt-0.5 size-3.5 shrink-0" aria-hidden /> <span>{l}</span>
        </p>
      ))}
      <Link href="/settings#preferences" className="text-primary w-fit font-medium underline underline-offset-4">
        Change this in Settings
      </Link>
    </aside>
  );
}

function ToolLine({ part, hide }: { part: ToolPart; hide: Set<string> }) {
  const all = resultCards(part);
  const cards = { ...all, matches: all.matches.filter((m) => !hide.has(m.match_id)) };
  return (
    <div className="flex flex-col gap-2" data-testid="tool-line" data-tool={part.name} data-state={part.state}>
      <p className={cn("flex items-center gap-2 text-xs", part.state === "failed" ? "text-destructive" : "text-muted-foreground")}>
        {part.state === "running" ? (
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
        ) : part.state === "done" ? (
          <Check className="text-success size-3.5" aria-hidden />
        ) : (
          <X className="size-3.5" aria-hidden />
        )}
        <span>{toolLabel(part)}</span>
        {part.state === "failed" && part.error && <span className="text-muted-foreground">: {part.error}</span>}
      </p>
      {cards.matches.length > 0 && (
<Picks matches={cards.matches.slice(0, 8)} />
      )}
      {cards.jobs.length > 0 && (
        <ul className="grid gap-3 sm:grid-cols-2" aria-label="Jobs">
          {cards.jobs.slice(0, 6).map((j) => (
            <JobResult key={j.job_id} job={j} />
          ))}
        </ul>
      )}
      {cards.draft && (
        <Link
          href={`/resume/tailored/${cards.draft.tailored_resume_id}`}
          className="bg-card hover:bg-secondary focus-visible:outline-ring flex items-center gap-3 rounded-2xl border p-3 focus-visible:outline-2"
          data-testid="draft-card"
        >
          <FileText className="text-primary size-5 shrink-0" aria-hidden />
          <span className="flex-1">
            <span className="block font-medium">Tailored resume draft</span>
            <span className="text-muted-foreground block text-xs">Review each change before you use it.</span>
          </span>
          <ArrowRight className="size-4" aria-hidden />
        </Link>
      )}
      <CompanyResult cards={companyCards(part)} />
      {cards.runStarted && part.state === "done" && <LivePicks runId={runIdOf(part.result)} />}
    </div>
  );
}

const ROLE_STATUS: Record<string, string> = { draft: "Draft", open: "Open", paused: "Paused", closed: "Closed" };

function CompanyResult({ cards }: { cards: CompanyCards }) {
  const link = "bg-card hover:bg-secondary focus-visible:outline-ring flex items-center gap-3 rounded-2xl border p-3 focus-visible:outline-2";
  return (
    <>
      {cards.role && (
        <Link href={`/company/roles/${cards.role.role_id}`} className={link} data-testid="role-card">
          <FileText className="text-primary size-5 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-2 font-medium">
              {cards.role.title ?? "Untitled role"}
              <Badge variant="outline">{ROLE_STATUS[cards.role.status] ?? cards.role.status}</Badge>
            </span>
            <span className="text-muted-foreground block text-xs">
              {cards.role.status === "draft" ? "Check every field before you publish." : "Open the role page."}
            </span>
          </span>
          <ArrowRight className="size-4" aria-hidden />
        </Link>
      )}
      {cards.shortlist && (
        <div className="flex flex-col gap-2" data-testid="shortlist-card">
          <ul className="grid gap-2 sm:grid-cols-2" aria-label="Shortlist">
            {cards.shortlist.people.slice(0, 4).map((p) => (
              <li key={p.profile_id} className="bg-card rounded-2xl border p-3">
                <span className="block font-medium">{p.headline ?? "A candidate"}</span>
                <span className="text-muted-foreground block text-xs">
                  {[p.seniority ? label(p.seniority) : null, p.location].filter(Boolean).join(" · ")}
                </span>
                {p.label && (
                  <Badge variant="outline" className="mt-1">
                    {label(p.label)}
                  </Badge>
                )}
              </li>
            ))}
          </ul>
          {cards.shortlist.role_id && (
            <Link href={`/company/roles/${cards.shortlist.role_id}`} className="text-primary flex w-fit items-center gap-1 text-xs font-medium underline underline-offset-4">
              <Search className="size-3.5" aria-hidden /> See all {cards.shortlist.count} on the role page
            </Link>
          )}
        </div>
      )}
      {cards.intro && (
        <Link href="/company/introductions" className={link} data-testid="intro-card">
          <BookmarkCheck className="text-primary size-5 shrink-0" aria-hidden />
          <span className="flex-1">
            <span className="block font-medium">Introduction requested</span>
            <span className="text-muted-foreground block text-xs">
              They decide. You see their name and contact details only if they accept.
            </span>
          </span>
          <ArrowRight className="size-4" aria-hidden />
        </Link>
      )}
    </>
  );
}

/** A company's initial on a tile, standing in for a logo. */
function Monogram({ name }: { name?: string | null }) {
  return (
    <span aria-hidden className="font-display bg-secondary grid size-8 shrink-0 place-items-center rounded-2xl border text-base">
      {(name ?? "?").trim()[0]?.toUpperCase() ?? "?"}
    </span>
  );
}

const runIdOf = (r: unknown): string | null => { const v = (r as { run_id?: unknown } | null)?.run_id; return typeof v === "string" ? v : null; };

/**
 * A search started in this reply: wait for it to finish, then show the kept
 * matches as picks. While it runs, say so; if it ends with none, say that.
 */
function LivePicks({ runId }: { runId: string | null }) {
  const [state, setState] = React.useState<{ kind: "running" } | { kind: "done"; picks: MatchCard[]; why: string } | { kind: "failed" }>({ kind: "running" });
  React.useEffect(() => {
    let stop = false;
    let timer = 0;
    const api = browserApi();
    let tries = 0;
    // A slow or failed read is tried again (for about a minute) before giving up: the wait stays on screen meanwhile.
    const again = () => {
      tries += 1;
      if (tries > 30) return setState({ kind: "failed" });
      timer = window.setTimeout(() => void load(), 2000);
    };
    async function load() {
      const mine = await myProfile();
      if (stop) return;
      if (!mine.profile) return again();
      const id = mine.profile.id;
      const run = runId ? await api.GET("/api/matching/runs/{run_id}", { params: { path: { run_id: runId } } }) : await api.GET("/api/matching/profiles/{profile_id}/runs/latest", { params: { path: { profile_id: id } } });
      if (stop) return;
      if (!run.data) return again();
      if (run.data.state === "running") {
        timer = window.setTimeout(() => void load(), 2000);
        return;
      }
      const got = await api.GET("/api/matching/profiles/{profile_id}/matches", { params: { path: { profile_id: id }, query: { status: "kept", limit: 8 } } });
      if (stop) return;
      if (!got.data) return again();
      const picks: MatchCard[] = got.data.items.map((m) => ({
        match_id: m.id,
        job_id: m.job_id,
        title: m.job?.title ?? null,
        company: m.job?.company_name ?? null,
        status: "kept",
        label: m.label ?? null,
        headline_reason: m.headline_reason,
      }));
      // With nothing to show, say what happened to the search rather than a stock line.
      const c = run.data.counts;
      const why =
        run.data.state === "failed"
          ? "The search stopped with an error before it finished."
          : c.eligible === 0
            ? "There were no open jobs to read yet, so there is nothing to pick from."
            : c.judged === 0 && c.removed_by_dealbreaker > 0
              ? `I read ${c.eligible.toLocaleString()} jobs, and your dealbreakers set all of them aside.`
              : `I read ${c.eligible.toLocaleString()} jobs and looked closely at ${c.judged.toLocaleString()}; none was a good enough fit.`;
      setState({ kind: "done", picks, why });
    }
    void load();
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [runId]);

  if (state.kind === "running")
    return (
      <p role="status" className="msg-in text-muted-foreground flex items-center gap-2 text-sm" data-testid="picks-running">
        <Loader2 className="size-4 animate-spin" aria-hidden /> Reading today&apos;s roles for you…
      </p>
    );
  if (state.kind === "failed" || state.picks.length === 0)
    return (
      <p className="text-muted-foreground text-sm" data-testid="picks-none">
        {state.kind === "failed" ? "The search could not be read here." : state.why}{" "}
        <Link href="/matches" className="text-foreground font-medium underline underline-offset-4">See Matches</Link>
      </p>
    );
  return <Picks matches={state.picks} />;
}

/** Matches in a reply, as a row of cards to page through, with a list view. */
function Picks({ matches }: { matches: MatchCard[] }) {
  const row = React.useRef<HTMLUListElement>(null);
  // The panel beside the chat: open on the list (id null) or on one job.
  const [panel, setPanel] = React.useState<{ id: string | null; n: number } | null>(null);
  const [gone, setGone] = React.useState<string[]>([]);
  const shown = matches.filter((m) => !gone.includes(m.match_id));
  const asList = panel !== null;
  // While the panel is open the address is /picks, so the Picks tab is the lit one; closing puts it back.
  React.useEffect(() => {
    if (!asList) return;
    const before = window.location.pathname;
    if (before === "/picks") return;
    window.history.pushState(null, "", "/picks");
    return () => {
      if (window.location.pathname === "/picks") window.history.replaceState(null, "", before);
    };
  }, [asList]);
  const [edge, setEdge] = React.useState({ start: true, end: matches.length <= 2 });
  const onScroll = () => {
    const el = row.current;
    if (el) setEdge({ start: el.scrollLeft < 8, end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 8 });
  };
  const page = (dir: 1 | -1) => row.current?.scrollBy({ left: dir * row.current.clientWidth * 0.8, behavior: "smooth" });
  const btn = "hover:bg-card grid size-9 place-items-center rounded-full border bg-background transition-colors disabled:opacity-40";
  return (
    <section aria-label="Your picks" className="msg-in bg-secondary/60 overflow-hidden rounded-3xl border">
      <div className="flex items-center justify-between gap-3 px-5 py-3.5">
        <h3 className="font-display text-xl tracking-[-0.01em]">Your picks <span className="text-muted-foreground font-sans text-sm">{shown.length}</span></h3>
        <div className="flex gap-1.5">
          <button type="button" className={btn} aria-expanded={asList} aria-label="Show all picks as a list" onClick={() => setPanel((p) => (p ? null : { id: null, n: 1 }))}><List className="size-4" aria-hidden /></button>
          <button type="button" className={btn} aria-label="Previous picks" disabled={edge.start} onClick={() => page(-1)}><ChevronLeft className="size-4" aria-hidden /></button>
          <button type="button" className={btn} aria-label="Next picks" disabled={edge.end} onClick={() => page(1)}><ChevronRight className="size-4" aria-hidden /></button>
        </div>
      </div>
      <ul ref={row} onScroll={onScroll} className="flex snap-x snap-mandatory gap-2 overflow-x-auto px-2 pb-2 [scrollbar-width:none] [&>li]:w-[min(20rem,82%)] [&>li]:shrink-0 [&>li]:snap-start" aria-label="Matches">
        {shown.map((m) => <MatchResult key={m.match_id} match={m} onOpen={() => setPanel((p) => ({ id: m.match_id, n: (p?.n ?? 0) + 1 }))} onDismiss={() => setGone((g) => [...g, m.match_id])} />)}
      </ul>
      {panel && <PicksPanel key={panel.n} cards={shown} initial={panel.id} onClose={() => setPanel(null)} />}
    </section>
  );
}

/** One pick in the row. It opens the job beside the chat; on hover (or focus) it can be saved or passed on. */
function MatchResult({ match, onOpen, onDismiss }: { match: MatchCard; onOpen: () => void; onDismiss: () => void }) {
  const [saved, setSaved] = React.useState(false);
  const act = async (action: "saved" | "not_for_me") => {
    const { data } = await browserApi().POST("/api/matching/matches/{match_id}/feedback", { params: { path: { match_id: match.match_id } }, body: { action } });
    if (!data) return;
    if (action === "saved") setSaved(true);
    else onDismiss();
  };
  const icon = "hover:bg-secondary grid size-8 place-items-center rounded-full transition-colors";
  return (
    <li className="group/pick relative">
      <button
        type="button"
        onClick={onOpen}
        className="msg-in bg-card hover:border-foreground/40 focus-visible:outline-ring flex h-full w-full flex-col gap-1.5 rounded-2xl border p-4 text-left text-sm transition-[border-color,translate,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-[0_14px_30px_-20px_rgb(0_0_0/0.4)] focus-visible:outline-2"
        data-testid="match-result"
      >
        <span className="flex flex-wrap items-center gap-2 pr-16">
          <Monogram name={match.company} />
          <span className="text-muted-foreground text-sm">{match.company}</span>
          {match.status === "set_aside" ? (
            <Badge variant="outline">Set aside</Badge>
          ) : (
            match.label && <Badge variant="outline">{label(match.label)}</Badge>
          )}
        </span>
        <span className="text-base font-semibold">{match.title ?? "A job"}</span>
        <span className="text-muted-foreground line-clamp-2 text-sm leading-relaxed">{stripCite(match.headline_reason)}</span>
      </button>
      {match.status !== "set_aside" && (
        <span className={cn("bg-card absolute top-3 right-3 flex gap-0.5 rounded-full transition-opacity duration-200 group-focus-within/pick:opacity-100 group-hover/pick:opacity-100", saved ? "opacity-100" : "opacity-0")}>
          <button type="button" className={icon} aria-label={`Not for me: ${match.title ?? "this job"}`} onClick={() => void act("not_for_me")}>
            <X className="size-4" aria-hidden />
          </button>
          <button type="button" className={icon} aria-label={saved ? "Saved" : `Save ${match.title ?? "this job"}`} disabled={saved} onClick={() => void act("saved")}>
            <Bookmark className={cn("size-4", saved && "fill-current")} aria-hidden />
          </button>
        </span>
      )}
    </li>
  );
}

function JobResult({ job }: { job: JobCard }) {
  const place = [job.locations?.slice(0, 2).join(" · "), job.work_mode ? label(job.work_mode) : null].filter(Boolean).join(" — ");
  const body = (
    <>
      <span className="flex items-center gap-2">
        <Monogram name={job.company} />
        <span className="text-muted-foreground text-sm">{job.company}</span>
      </span>
      <span className="text-base font-semibold">{job.title}</span>
      {place && (
        <span className="text-muted-foreground flex items-center gap-1 text-xs">
          <MapPin className="size-3" aria-hidden /> {place}
        </span>
      )}
    </>
  );
  const cls = "msg-in bg-card flex h-full flex-col gap-1.5 rounded-2xl border p-4 text-sm transition-[border-color,translate] duration-200";
  return (
    <li>
      {job.url && /^https?:\/\//.test(job.url) ? (
        <a href={job.url} target="_blank" rel="noreferrer noopener" className={cn(cls, "hover:border-foreground/40 focus-visible:outline-ring hover:-translate-y-0.5 focus-visible:outline-2")} data-testid="job-result">
          {body}
          <span className="text-primary mt-1 flex items-center gap-1 text-xs">
            <ExternalLink className="size-3" aria-hidden /> View posting
          </span>
        </a>
      ) : (
        <div className={cls} data-testid="job-result">
          {body}
        </div>
      )}
    </li>
  );
}

/** 'Claim [profile: "quote"]' -> 'Claim'. */
function stripCite(text: string): string {
  return text.replace(/\s*\[(profile|preference|job): ".*"\]\s*$/s, "");
}
