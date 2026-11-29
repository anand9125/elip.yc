"use client";

import { Handshake, Loader2, RotateCw, ThumbsDown, ThumbsUp, Users } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { browserApi } from "@/lib/api/client";
import {
  anonymousHeader,
  canRequestIntro,
  citedForCompany,
  companyError,
  FIT_LABEL,
  INTRO_STATE_LABEL,
  groupSimilar,
  isBuilding,
  latestIntroByProfile,
  type CompanyIntroduction,
  type RoleView,
  type ShortlistEntry,
  type ShortlistView,
} from "@/lib/api/companies";
import { cn } from "@/lib/utils";

const POLL_MS = 2000;

const textareaClass =
  "border-input bg-card placeholder:text-muted-foreground w-full min-w-0 rounded-md border px-3 py-2 text-base focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1";

type Explanation = NonNullable<ShortlistEntry["explanation"]>;

/** Lines with the words they rest on (B43: the company's own explanation). */
function EvidenceList({
  title,
  items,
  testid,
  from,
}: {
  title: string;
  items: Array<{ text: string; evidence?: string | null }>;
  testid: string;
  from: string;
}) {
  if (items.length === 0) return null;
  return (
    <div className="flex flex-col gap-1" data-testid={testid}>
      <h4 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">{title}</h4>
      <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
        {items.map((item, i) => (
          <li key={i}>
            {item.text}
            {item.evidence && (
              <span className="text-muted-foreground mt-0.5 block text-xs break-words">
                {from}: “{item.evidence}”
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The company explanation for one card, or null when none was written. */
export function explanationLines(entry: ShortlistEntry): {
  headline: string | null;
  reasons: Array<{ text: string; evidence?: string | null }>;
  checks: Array<{ text: string; evidence?: string | null }>;
  appeal: string[];
} | null {
  const e: Explanation | null | undefined = entry.explanation;
  if (!e) return null;
  return {
    headline: e.headline ?? null,
    reasons: e.reasons ?? [],
    checks: e.to_check ?? [],
    appeal: (e.appeal ?? []).map((a) => a.text),
  };
}

function List({ title, items, testid }: { title: string; items: string[]; testid: string }) {
  if (items.length === 0) return null;
  return (
    <div className="flex flex-col gap-1" data-testid={testid}>
      <h4 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">{title}</h4>
      <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
        {items.map((item, i) => {
          const c = citedForCompany(item);
          return (
            <li key={i}>
              {c.claim}
              {c.from && <span className="text-muted-foreground mt-0.5 block text-xs">{c.from}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function IntroBadge({ intro }: { intro: CompanyIntroduction | undefined }) {
  if (!intro) return <span className="text-muted-foreground text-xs" data-testid="intro-state">No introduction requested</span>;
  const variant = intro.status === "accepted" ? "success" : intro.status === "declined" ? "destructive" : "secondary";
  return (
    <Badge variant={variant} data-testid="intro-state">
      {INTRO_STATE_LABEL[intro.status]}
    </Badge>
  );
}

function RequestIntro({
  roleId,
  entry,
  disabled,
  onDone,
}: {
  roleId: string;
  entry: ShortlistEntry;
  /** While the shortlist rebuilds: the form stays, sending waits. */
  disabled: boolean;
  onDone: (intro: CompanyIntroduction) => void;
}) {
  const [open, setOpen] = React.useState(false);
  const [note, setNote] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function send() {
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/companies/introductions", {
      body: { role_id: roleId, profile_id: entry.profile.id, note: note.trim() || null },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setOpen(false);
    onDone(data);
  }

  if (!open)
    return (
      <Button size="sm" onClick={() => setOpen(true)} disabled={disabled}>
        <Handshake /> Ask for an introduction
      </Button>
    );
  return (
    <div className="bg-secondary/60 flex flex-col gap-3 rounded-2xl border p-3" data-testid="intro-form">
      <p className="text-sm">
        We will tell this person your company&apos;s name, the role, why they were picked and your note, and ask if they
        want to be introduced. They decide. You get their name and contact details only if they say yes. The request
        ends after 14 days without an answer.
      </p>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        A note for them <span className="text-muted-foreground font-normal">(optional)</span>
        <textarea
          className={textareaClass}
          rows={3}
          maxLength={2000}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="What caught your eye, and what the first conversation would be about."
        />
      </label>
      {error && <ErrorNote message={error} />}
      {disabled && <p className="text-muted-foreground text-xs">The shortlist is refreshing; you can send when it is done.</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => void send()} disabled={busy || disabled}>
          {busy && <Loader2 className="animate-spin" />} Send the request
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

export function ShortlistCard({
  roleId,
  entry,
  intro,
  canRequest,
  building = false,
  onIntro,
}: {
  roleId: string;
  entry: ShortlistEntry;
  intro: CompanyIntroduction | undefined;
  canRequest: boolean;
  building?: boolean;
  onIntro: (intro: CompanyIntroduction) => void;
}) {
  const [feedback, setFeedback] = React.useState(entry.feedback ?? null);
  const [error, setError] = React.useState<string | null>(null);
  const { title, meta } = anonymousHeader(entry.profile);
  const explained = explanationLines(entry);

  async function give(verdict: "interested" | "not_a_fit") {
    const before = feedback;
    setFeedback(verdict);
    setError(null);
    const { error: e } = await browserApi().POST("/api/companies/roles/{role_id}/shortlist/{profile_id}/feedback", {
      params: { path: { role_id: roleId, profile_id: entry.profile.id } },
      body: { verdict },
    });
    if (e) {
      setFeedback(before);
      setError(companyError(e));
    }
  }

  return (
    <article className="bg-card flex flex-col gap-4 rounded-xl border p-4 sm:p-5" data-testid="shortlist-card" data-profile={entry.profile.id}>
      <header className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h3 className="font-semibold break-words" data-testid="card-headline">
            {title}
          </h3>
          {meta && <p className="text-muted-foreground text-sm">{meta}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {entry.label && (
            <Badge variant={entry.label === "strong_fit" ? "success" : "secondary"} data-testid="fit-label">
              {FIT_LABEL[entry.label]}
            </Badge>
          )}
          <IntroBadge intro={intro} />
        </div>
      </header>
      {explained ? (
        <>
          {explained.headline && (
            <p className="text-sm font-medium" data-testid="card-reason">
              {explained.headline}
            </p>
          )}
          <EvidenceList title="Why they fit" items={explained.reasons} testid="why-fit" from="From their profile" />
          <EvidenceList title="What to check" items={explained.checks} testid="to-check" from="From your role" />
          {explained.appeal.length > 0 && (
            <div className="flex flex-col gap-1" data-testid="appeal">
              <h4 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
                Why the role might appeal to them
              </h4>
              <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
                {explained.appeal.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
              <p className="text-muted-foreground text-xs">From what they have said they want. Not confirmed interest.</p>
            </div>
          )}
        </>
      ) : (
        <>
          {entry.headline_reason && (
            <p className="text-sm font-medium" data-testid="card-reason">
              {citedForCompany(entry.headline_reason).claim}
            </p>
          )}
          <List title="Why they fit" items={entry.reasons} testid="why-fit" />
          <List title="What to check" items={[...entry.gaps, ...entry.to_check]} testid="to-check" />
          {entry.appeal && (
            <div className="flex flex-col gap-1" data-testid="appeal">
              <h4 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">Why the role might appeal to them</h4>
              <p className="text-sm">{entry.appeal}</p>
            </div>
          )}
        </>
      )}
      <footer className="flex flex-col gap-3 border-t pt-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-muted-foreground w-full text-xs sm:w-auto">Your feedback:</span>
          <Button
            size="sm"
            variant={feedback === "interested" ? "default" : "outline"}
            aria-pressed={feedback === "interested"}
            onClick={() => void give("interested")}
          >
            <ThumbsUp /> Interested
          </Button>
          <Button
            size="sm"
            variant={feedback === "not_a_fit" ? "default" : "outline"}
            aria-pressed={feedback === "not_a_fit"}
            onClick={() => void give("not_a_fit")}
          >
            <ThumbsDown /> Not a fit
          </Button>
        </div>
        {error && <ErrorNote message={error} />}
        {intro?.status === "accepted" ? (
          <p className="text-sm">
            They said yes.{" "}
            <Link href="/company/introductions" className="text-primary underline underline-offset-4">
              See their contact details in Introductions
            </Link>
            .
          </p>
        ) : intro?.status === "requested" ? (
          <p className="text-muted-foreground text-sm">Asked on {when(intro.requested_at)}. Waiting for their answer.</p>
        ) : intro ? (
          <p className="text-muted-foreground text-sm">
            {intro.status === "declined" ? "They said no to this one." : "They did not answer in time."}
          </p>
        ) : canRequest ? (
          <RequestIntro roleId={roleId} entry={entry} disabled={building} onDone={onIntro} />
        ) : (
          <p className="text-muted-foreground text-sm">Introductions open once the role is live.</p>
        )}
      </footer>
    </article>
  );
}

/** The first of a group of near-identical people, with the rest one click away. */
function SimilarGroup({
  group,
  children,
}: {
  group: ShortlistEntry[];
  children: (entry: ShortlistEntry) => React.ReactNode;
}) {
  const [open, setOpen] = React.useState(false);
  const first = group[0] as ShortlistEntry;
  const rest = group.slice(1);
  if (rest.length === 0) return <>{children(first)}</>;
  return (
    <div className="flex flex-col gap-2" data-testid="similar-group">
      {children(first)}
      {open ? (
        rest.map((e) => children(e))
      ) : (
        <Button variant="outline" size="sm" className="self-start" onClick={() => setOpen(true)} data-testid="show-similar">
          <Users /> Show {rest.length} more {rest.length === 1 ? "person" : "people"} with the same profile
        </Button>
      )}
    </div>
  );
}

export function Shortlist({ role }: { role: RoleView }) {
  const [view, setView] = React.useState<ShortlistView | null>(null);
  const [intros, setIntros] = React.useState<CompanyIntroduction[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const [refreshing, setRefreshing] = React.useState(false);

  const load = React.useCallback(async () => {
    const api = browserApi();
    const [list, ints] = await Promise.all([
      api.GET("/api/companies/roles/{role_id}/shortlist", { params: { path: { role_id: role.id } } }),
      api.GET("/api/companies/introductions", { params: { query: { role_id: role.id } } }),
    ]);
    if (!list.data) {
      setError(companyError(list.error, "We could not load the shortlist."));
      return;
    }
    setError(null);
    setView(list.data);
    if (ints.data) setIntros(ints.data);
  }, [role.id]);

  useLoad(load);

  // Building: ask again every two seconds until it is done or failed.
  const building = view ? isBuilding(view.status) : false;
  React.useEffect(() => {
    if (!building) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [building, load]);

  async function refresh() {
    setRefreshing(true);
    const { error: e } = await browserApi().POST("/api/companies/roles/{role_id}/shortlist/refresh", {
      params: { path: { role_id: role.id } },
    });
    setRefreshing(false);
    if (e) setError(companyError(e));
    else await load();
  }

  if (error && !view) return <ErrorNote message={error} onRetry={() => void load()} />;
  if (!view) return <Loading label="Loading the shortlist…" />;

  const latest = latestIntroByProfile(intros);
  const entries = view.entries ?? [];
  const live = role.status === "open";

  if (role.status === "draft")
    return (
      <p className="text-muted-foreground text-sm" data-testid="shortlist-draft">
        Publish the role and we will build its shortlist.
      </p>
    );

  return (
    <section className="flex flex-col gap-4" aria-label="Shortlist" data-testid="shortlist">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-muted-foreground text-sm" role="status" data-testid="shortlist-status">
          {building
            ? "Building the shortlist… this usually takes under a minute."
            : view.status === "failed"
              ? "The last build failed. Try a refresh."
              : view.finished_at
                ? `${entries.length} ${entries.length === 1 ? "person" : "people"} · updated ${when(view.finished_at, true)}`
                : "No shortlist yet."}
        </p>
        {live && (
          <Button size="sm" variant="outline" onClick={() => void refresh()} disabled={refreshing || building}>
            <RotateCw className={cn(refreshing && "animate-spin")} /> Refresh
          </Button>
        )}
      </div>
      {error && <ErrorNote message={error} />}
      {building && entries.length === 0 && <Loading label="Looking for people who fit…" />}
      {!building && entries.length === 0 && (
        <div className="mx-auto flex max-w-lg flex-col items-center gap-3 py-8 text-center" data-testid="shortlist-empty">
          <span aria-hidden className="bg-accent text-accent-foreground grid size-12 place-items-center rounded-full">
            <Users className="size-6" />
          </span>
          <h3 className="text-lg font-semibold">Nobody yet</h3>
          <p className="text-muted-foreground text-sm">
            We have not found anyone who fits this role well enough to show you. New people join every day; refresh
            later. Remember that a shortlist is not confirmed interest: people say yes only when you ask for an
            introduction.
          </p>
        </div>
      )}
      {entries.length > 0 && (
        <>
          <p className="text-muted-foreground text-xs">
            People are shown without their names or contact details. A shortlist is not confirmed interest: nobody on it
            knows about the role until you ask for an introduction.
          </p>
          <div className="grid items-start gap-4 xl:grid-cols-2">
            {groupSimilar(entries).map((group) => (
              <SimilarGroup key={group[0]?.profile.id} group={group}>
                {(entry) => (
                  <ShortlistCard
                    key={entry.profile.id}
                    roleId={role.id}
                    entry={entry}
                    intro={latest.get(entry.profile.id)}
                    canRequest={live && canRequestIntro(latest.get(entry.profile.id))}
                    building={building}
                    onIntro={(intro) => setIntros((list) => [...list, intro])}
                  />
                )}
              </SimilarGroup>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
