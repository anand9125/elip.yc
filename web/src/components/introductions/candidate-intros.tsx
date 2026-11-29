"use client";

import { Check, Handshake, Loader2, X } from "lucide-react";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { browserApi } from "@/lib/api/client";
import { CANDIDATE_STATE_LABEL, companyError, type CandidateIntroduction } from "@/lib/api/companies";

const textareaClass =
  "border-input bg-card placeholder:text-muted-foreground w-full min-w-0 rounded-md border px-3 py-2 text-base focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1";

export type Decide = (decision: "accept" | "decline", reason: string | null) => Promise<string | null>;

/** The request as the person sees it, and the two answers, each confirmed before it happens. */
export function IntroRequest({
  intro,
  decide,
  initial = null,
}: {
  intro: CandidateIntroduction;
  decide: Decide;
  /** The answer the email link chose: preselected, still to be confirmed. */
  initial?: "accept" | "decline" | null;
}) {
  const [mode, setMode] = React.useState<"accept" | "decline" | null>(initial);
  const [reason, setReason] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const open = intro.status === "requested";
  const reasons = intro.reasons ?? [];

  async function go(decision: "accept" | "decline") {
    setBusy(true);
    setError(null);
    const e = await decide(decision, decision === "decline" ? reason.trim() || null : null);
    setBusy(false);
    if (e) setError(e);
    else setMode(null);
  }

  const variant = intro.status === "accepted" ? "success" : intro.status === "requested" ? "default" : "secondary";
  return (
    <article className="bg-card flex flex-col gap-4 rounded-xl border p-4 sm:p-5" data-testid="candidate-intro">
      <header className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h2 className="font-semibold break-words">
            {intro.company} would like to meet you
          </h2>
          <p className="text-muted-foreground text-sm">About their {intro.role_title} role</p>
        </div>
        <Badge variant={variant} data-testid="candidate-intro-state">
          {CANDIDATE_STATE_LABEL[intro.status] ?? intro.status}
        </Badge>
      </header>
      {reasons.length > 0 && (
        <div className="flex flex-col gap-1">
          <h3 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">Why you were picked</h3>
          <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
            {reasons.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </div>
      )}
      {intro.appeal && (
        <div className="flex flex-col gap-1">
          <h3 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">Why it might appeal to you</h3>
          <p className="text-sm">{intro.appeal}</p>
        </div>
      )}
      {intro.note && (
        <blockquote className="border-primary/40 border-l-2 pl-3 text-sm" data-testid="intro-note">
          <span className="text-muted-foreground block text-xs">Their note</span>“{intro.note}”
        </blockquote>
      )}
      <p className="text-muted-foreground text-xs">
        Asked {when(intro.requested_at)}
        {open && intro.expires_at && ` · ends ${when(intro.expires_at)} if you do not answer`}
        {intro.decided_at && !open && ` · answered ${when(intro.decided_at)}`}
      </p>

      {open && (
        <div className="flex flex-col gap-3 border-t pt-3">
          <p className="text-sm">
            {intro.company} does not have your name, email or phone number. If you say yes, we share your name, email
            and phone with them, for this role only, and they get in touch. If you say no, they see only that you
            declined, never your reason.
          </p>
          {mode === null && (
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => setMode("accept")}>
                <Check /> Yes, introduce me…
              </Button>
              <Button variant="outline" onClick={() => setMode("decline")}>
                <X /> No, thanks…
              </Button>
            </div>
          )}
          {mode === "accept" && (
            <div className="bg-secondary/60 flex flex-col gap-3 rounded-2xl border p-3" data-testid="confirm-accept">
              <p className="text-sm font-medium">
                Share your name, email and phone with {intro.company} for the {intro.role_title} role?
              </p>
              <div className="flex flex-wrap gap-2">
                <Button onClick={() => void go("accept")} disabled={busy}>
                  {busy && <Loader2 className="animate-spin" />} Yes, share my details
                </Button>
                <Button variant="ghost" onClick={() => setMode(null)} disabled={busy}>
                  Not now
                </Button>
              </div>
            </div>
          )}
          {mode === "decline" && (
            <div className="bg-secondary/60 flex flex-col gap-3 rounded-2xl border p-3" data-testid="confirm-decline">
              <label className="flex flex-col gap-1.5 text-sm font-medium">
                Why not? <span className="text-muted-foreground font-normal">(optional, only for us: it helps us pick better)</span>
                <textarea className={textareaClass} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
              <div className="flex flex-wrap gap-2">
                <Button variant="destructive" onClick={() => void go("decline")} disabled={busy}>
                  {busy && <Loader2 className="animate-spin" />} Decline
                </Button>
                <Button variant="ghost" onClick={() => setMode(null)} disabled={busy}>
                  Not now
                </Button>
              </div>
            </div>
          )}
          {error && <ErrorNote message={error} />}
        </div>
      )}
      {intro.status === "accepted" && (
        <p className="text-sm" data-testid="accepted-note">
          You are introduced. {intro.company} has your name, email and phone for this role and will be in touch.
        </p>
      )}
      {intro.status === "declined" && (
        <p className="text-muted-foreground text-sm">
          You said no. {intro.company} sees only that you declined.
          {intro.decline_reason && <> Your reason, kept private: “{intro.decline_reason}”</>}
        </p>
      )}
    </article>
  );
}

export function CandidateIntroductions() {
  const [items, setItems] = React.useState<CandidateIntroduction[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const load = React.useCallback(() => {
    setError(null);
    void browserApi()
      .GET("/api/introductions")
      .then(({ data, error: e }) => (data ? setItems(data) : setError(companyError(e))));
  }, []);
  useLoad(load);

  const decideFor =
    (id: string): Decide =>
    async (decision, reason) => {
      const api = browserApi();
      const path = { params: { path: { intro_id: id } } };
      const res =
        decision === "accept"
          ? await api.POST("/api/introductions/{intro_id}/accept", path)
          : await api.POST("/api/introductions/{intro_id}/decline", { ...path, body: { reason } });
      if (!res.data) return companyError(res.error);
      const updated = res.data;
      setItems((list) => list?.map((x) => (x.id === id ? updated : x)) ?? null);
      return null;
    };

  if (error) return <ErrorNote message={error} onRetry={load} />;
  if (!items) return <Loading />;
  if (items.length === 0)
    return (
      <section className="mx-auto flex max-w-lg flex-col items-center gap-4 py-10 text-center" data-testid="candidate-intros-empty">
        <span aria-hidden className="bg-accent text-accent-foreground grid size-12 place-items-center rounded-full">
          <Handshake className="size-6" />
        </span>
        <h2 className="text-lg font-semibold">No introduction requests</h2>
        <p className="text-muted-foreground text-sm">
          When a company hiring through us would like to meet you, the request appears here and in your notifications.
          Companies never see your name or contact details unless you say yes.
        </p>
      </section>
    );
  const open = items.filter((i) => i.status === "requested");
  const rest = items.filter((i) => i.status !== "requested");
  return (
    <div className="flex flex-col gap-4">
      {open.map((i) => (
        <IntroRequest key={i.id} intro={i} decide={decideFor(i.id)} />
      ))}
      {rest.length > 0 && (
        <>
          <h2 className="text-muted-foreground pt-2 text-sm font-medium">Earlier</h2>
          {rest.map((i) => (
            <IntroRequest key={i.id} intro={i} decide={decideFor(i.id)} />
          ))}
        </>
      )}
    </div>
  );
}
