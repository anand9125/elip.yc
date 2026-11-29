"use client";

import { CheckCircle2, FileText, Loader2, Send, Undo2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { TailorButton } from "@/components/tailoring/tailor-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { browserApi, type Schemas } from "@/lib/api/client";
import { companyError } from "@/lib/api/companies";

export type CandidateApplication = Schemas["CandidateApplication"];
type Options = Schemas["ApplyOptions"];

export const APPLICATION_STATUS: Record<CandidateApplication["review_status"], string> = {
  new: "Sent, not opened yet",
  reviewing: "Being reviewed",
  interview: "They want to interview you",
  rejected: "Not moving forward",
  offer: "Offer",
};

export function applicationStatus(a: CandidateApplication): string {
  if (a.state === "withdrawn") return "Withdrawn";
  if (a.review_status === "new" && a.opened_at) return "Opened";
  return APPLICATION_STATUS[a.review_status];
}

/** Which resume to send: an approved tailored one for this job first, else the primary. */
export function defaultChoice(o: Pick<Options, "tailored_resumes" | "primary_resume">): string | null {
  const tailored = o.tailored_resumes ?? [];
  if (tailored.length) return tailored[0]!.id;
  return o.primary_resume ? "primary" : null;
}

/**
 * Apply to a job a company hosts here. The consent text is shown before the
 * button; nothing is sent until it is pressed.
 */
export function ApplyPanel({ jobId, onApplied }: { jobId: string; onApplied?: (a: CandidateApplication) => void }) {
  const [options, setOptions] = React.useState<Options | null>(null);
  const [choice, setChoice] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [applied, setApplied] = React.useState<CandidateApplication | null>(null);

  const load = React.useCallback(async () => {
    setError(null);
    const { data, error: e } = await browserApi().GET("/api/applications/options", { params: { query: { job_id: jobId } } });
    if (!data) {
      setError(companyError(e, "We could not check this job."));
      return;
    }
    setOptions(data);
    setChoice(defaultChoice(data));
    setApplied(data.application ?? null);
  }, [jobId]);
  useLoad(load);

  async function apply() {
    if (!choice) return;
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/applications", {
      body: { job_id: jobId, tailored_resume_id: choice === "primary" ? null : choice },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setApplied(data);
    onApplied?.(data);
  }

  if (error && !options) return <ErrorNote message={error} onRetry={() => void load()} />;
  if (!options) return <Loading label="Checking this job…" />;

  if (applied && applied.state === "submitted")
    return (
      <div className="bg-success/5 border-success/30 flex flex-col gap-2 rounded-2xl border p-3 text-sm" data-testid="applied">
        <p className="flex items-center gap-2 font-medium">
          <CheckCircle2 className="text-success size-4" aria-hidden /> You applied on {when(applied.submitted_at)}.
        </p>
        <p>
          Status: <strong data-testid="application-status">{applicationStatus(applied)}</strong>
        </p>
        <Link href="/applications" className="text-primary w-fit underline underline-offset-4">
          See your applications
        </Link>
      </div>
    );

  if (!options.can_apply)
    return (
      <p className="bg-secondary/60 rounded-2xl border p-3 text-sm" data-testid="cannot-apply">
        {options.message ?? "You cannot apply to this job right now."}
        {options.reason === "no_resume" || options.reason === "no_profile" ? (
          <>
            {" "}
            <Link href="/resume" className="text-primary underline underline-offset-4">
              Add your resume
            </Link>
          </>
        ) : null}
      </p>
    );

  const tailored = options.tailored_resumes ?? [];
  return (
    <div className="flex flex-col gap-3 rounded-2xl border p-3 text-sm" data-testid="apply-panel">
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium">Which resume to send</legend>
        {tailored.map((t) => (
          <label key={t.id} className="flex items-start gap-2">
            <input type="radio" name={`resume-${jobId}`} value={t.id} checked={choice === t.id} onChange={() => setChoice(t.id)} className="mt-1" />
            <span>
              <span className="font-medium">Your resume tailored for this job</span>
              {t.decided_at && <span className="text-muted-foreground block text-xs">Approved {when(t.decided_at)}</span>}
            </span>
          </label>
        ))}
        {options.primary_resume && (
          <label className="flex items-start gap-2">
            <input type="radio" name={`resume-${jobId}`} value="primary" checked={choice === "primary"} onChange={() => setChoice("primary")} className="mt-1" />
            <span>
              <span className="font-medium">Your resume as it is</span>
              <span className="text-muted-foreground block text-xs">
                <FileText className="mr-1 inline size-3" aria-hidden />
                {options.primary_resume.file_name ?? "resume"}
              </span>
            </span>
          </label>
        )}
        {tailored.length === 0 && (
          <div className="flex flex-col items-start gap-1.5">
            <p className="text-muted-foreground text-xs">
              Want a version for this job? Tailor your resume and approve the changes; it will show here.
            </p>
            <TailorButton jobId={jobId} />
          </div>
        )}
      </fieldset>
      <p className="bg-secondary/60 rounded-md p-2 text-xs" data-testid="consent-text">
        {options.consent_text}
      </p>
      {error && <ErrorNote message={error} />}
      <Button size="sm" className="w-fit" onClick={() => void apply()} disabled={busy || !choice} data-testid="apply-submit">
        {busy ? <Loader2 className="animate-spin" /> : <Send />} Apply to {options.company}
      </Button>
    </div>
  );
}

function ApplicationRow({ a, onChanged }: { a: CandidateApplication; onChanged: (n: CandidateApplication) => void }) {
  const [confirming, setConfirming] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function withdraw() {
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/applications/{application_id}/withdraw", {
      params: { path: { application_id: a.id } },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setConfirming(false);
    onChanged(data);
  }

  return (
    <li id={`application-${a.id}`} className="bg-card flex scroll-mt-20 flex-col gap-2 p-4" data-testid="my-application">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <p className="text-muted-foreground text-sm">{a.company}</p>
          <p className="font-medium break-words">
            {a.slug ? (
              <Link href={`/jobs/${a.slug}`} className="hover:underline">
                {a.role_title}
              </Link>
            ) : (
              a.role_title
            )}
          </p>
        </div>
        <Badge variant={a.state === "withdrawn" || a.review_status === "rejected" ? "secondary" : a.review_status === "offer" ? "success" : "default"} data-testid="my-application-status">
          {applicationStatus(a)}
        </Badge>
      </div>
      <p className="text-muted-foreground text-xs">
        Applied {when(a.submitted_at)} with {a.resume_source === "tailored" ? "your tailored resume" : "your resume"}
        {a.opened_at && ` · opened ${when(a.opened_at)}`}
        {a.withdrawn_at && ` · withdrawn ${when(a.withdrawn_at)}`}
      </p>
      {a.can_withdraw &&
        (confirming ? (
          <div className="bg-secondary/60 flex flex-col gap-2 rounded-2xl border p-3 text-sm">
            <p>{a.company} will no longer see this application or your contact details. You can apply again later.</p>
            <div className="flex gap-2">
              <Button size="sm" variant="destructive" onClick={() => void withdraw()} disabled={busy}>
                Withdraw
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(false)} disabled={busy}>
                Keep it
              </Button>
            </div>
          </div>
        ) : (
          <Button size="sm" variant="outline" className="w-fit" onClick={() => setConfirming(true)}>
            <Undo2 /> Withdraw
          </Button>
        ))}
      {!a.can_withdraw && a.state === "submitted" && a.opened_at && (
        <p className="text-muted-foreground text-xs">{a.company} has opened it, so it can no longer be withdrawn.</p>
      )}
      {error && <ErrorNote message={error} />}
    </li>
  );
}

export function MyApplications() {
  const [items, setItems] = React.useState<CandidateApplication[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const load = React.useCallback(async () => {
    setError(null);
    const { data, error: e } = await browserApi().GET("/api/applications");
    if (data) setItems(data);
    else setError(companyError(e, "We could not load your applications."));
  }, []);
  useLoad(load);
  if (error) return <ErrorNote message={error} onRetry={() => void load()} />;
  if (!items) return <Loading />;
  if (items.length === 0)
    return (
      <section className="mx-auto flex max-w-lg flex-col items-center gap-3 py-10 text-center" data-testid="applications-empty">
        <h2 className="text-lg font-semibold">No applications yet</h2>
        <p className="text-muted-foreground text-sm">
          Jobs marked “hiring through us” in your matches take applications here, with the resume you choose. You will see
          when the company opens yours and what they decide.
        </p>
        <Link href="/matches" className="text-primary text-sm underline underline-offset-4">
          Go to Matches
        </Link>
      </section>
    );
  return (
    <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border">
      {items.map((a) => (
        <ApplicationRow key={a.id} a={a} onChanged={(n) => setItems((all) => all?.map((x) => (x.id === n.id ? n : x)) ?? null)} />
      ))}
    </ul>
  );
}
