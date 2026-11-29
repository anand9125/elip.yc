"use client";

import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCheck,
  Download,
  ExternalLink,
  Loader2,
  MapPin,
  RotateCcw,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";

import { ApplyPanel } from "@/components/applications/apply";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { browserApi, errorMessage } from "@/lib/api/client";
import type { ProfileRecord } from "@/lib/api/people";
import {
  fileUrl,
  listMine,
  startDraft,
  type JobRecord,
  type ApplicationView,
  type TailoredEdit,
  type TailoredResumeView,
} from "@/lib/api/tailoring";
import { diffWords, side, type DiffSegment } from "@/lib/diff";
import { cn } from "@/lib/utils";
import { label } from "@/lib/vocab";

const POLL_MS = 1500;
const POLL_LIMIT_MS = 4 * 60_000;

type State =
  | { kind: "loading" }
  | { kind: "missing" }
  | { kind: "error"; message: string }
  | { kind: "ready"; view: TailoredResumeView };

export function TailoringReview({ id }: { id: string }) {
  const router = useRouter();
  const [state, setState] = React.useState<State>({ kind: "loading" });
  const [job, setJob] = React.useState<JobRecord | null>(null);
  const [profile, setProfile] = React.useState<ProfileRecord | null>(null);
  const [busy, setBusy] = React.useState<Set<number>>(() => new Set());
  const [action, setAction] = React.useState<null | "all" | "approve" | "reject" | "retry" | "apply">(null);
  const [actionError, setActionError] = React.useState<string | null>(null);
  const [application, setApplication] = React.useState<ApplicationView | null>(null);
  const [slow, setSlow] = React.useState(false);
  const headingRef = React.useRef<HTMLHeadingElement>(null);

  const load = React.useCallback(async () => {
    const { data, error, response } = await browserApi().GET("/api/delivery/tailored-resumes/{tailored_resume_id}", {
      params: { path: { tailored_resume_id: id } },
    });
    if (data) setState({ kind: "ready", view: data });
    else if (response.status === 404 || response.status === 422) setState({ kind: "missing" });
    else setState({ kind: "error", message: errorMessage(error, "This draft could not be loaded.") });
    return data ?? null;
  }, [id]);

  React.useEffect(() => {
    void (async () => {
      const view = await load();
      if (!view) return;
      const [jobRes, profileRes] = await Promise.all([
        browserApi().GET("/api/jobs/{job_id}", { params: { path: { job_id: view.job_id } } }),
        browserApi().GET("/api/people/profile"),
      ]);
      setJob(jobRes.data ?? null);
      setProfile(profileRes.data ?? null);
    })();
  }, [load]);

  // Poll until the edits are written.
  const drafting = state.kind === "ready" && (state.view.draft_status === "pending" || state.view.draft_status === "running");
  React.useEffect(() => {
    if (!drafting) return;
    const started = Date.now();
    const timer = window.setInterval(async () => {
      if (Date.now() - started > POLL_LIMIT_MS) setSlow(true);
      const view = await load();
      if (view && view.draft_status !== "pending" && view.draft_status !== "running") {
        window.clearInterval(timer);
        headingRef.current?.focus();
      }
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [drafting, load]);

  // An approved draft: has it been used for an application already?
  const approved = state.kind === "ready" && state.view.status === "approved";
  React.useEffect(() => {
    if (!approved) return;
    void listMine().then((mine) => setApplication(mine?.applications.find((a) => a.tailored_resume_id === id) ?? null));
  }, [approved, id]);

  if (state.kind === "loading") {
    return (
      <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
        <Loader2 className="size-4 animate-spin" /> Loading the draft…
      </p>
    );
  }
  if (state.kind === "missing") {
    return (
      <div className="mx-auto flex max-w-lg flex-col items-center gap-3 py-10 text-center">
        <h2 className="text-lg font-semibold">No such draft</h2>
        <p className="text-muted-foreground text-sm">It may have been replaced by a newer draft for the same job.</p>
        <Link href="/resume#tailored" className={buttonVariants()}>
          Your tailored resumes
        </Link>
      </div>
    );
  }
  if (state.kind === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-3 text-sm">
        <p className="text-destructive flex items-center gap-2">
          <AlertTriangle className="size-4" /> {state.message}
        </p>
        <Button variant="outline" size="sm" onClick={() => void load()}>
          <RotateCcw /> Try again
        </Button>
      </div>
    );
  }

  const view = state.view;
  const edits = view.edits ?? [];
  const dropped = view.dropped_edits ?? [];
  const open = view.status === "draft";
  const left = edits.filter((e) => e.accepted == null).length;
  const accepted = edits.filter((e) => e.accepted === true).length;

  async function decide(index: number, accept: boolean) {
    setActionError(null);
    setBusy((b) => new Set(b).add(index));
    const { data, error } = await browserApi().PUT("/api/delivery/tailored-resumes/{tailored_resume_id}/edits/{edit_index}", {
      params: { path: { tailored_resume_id: id, edit_index: index } },
      body: { accept },
    });
    setBusy((b) => {
      const next = new Set(b);
      next.delete(index);
      return next;
    });
    if (data) setState({ kind: "ready", view: data });
    else setActionError(errorMessage(error, "That decision was not saved. Try again."));
  }

  async function acceptAll() {
    setAction("all");
    for (const [i, e] of edits.entries()) {
      if (e.accepted == null) await decide(i, true);
    }
    setAction(null);
  }

  async function finish(kind: "approve" | "reject") {
    setAction(kind);
    setActionError(null);
    const path =
      kind === "approve"
        ? ("/api/delivery/tailored-resumes/{tailored_resume_id}/approve" as const)
        : ("/api/delivery/tailored-resumes/{tailored_resume_id}/reject" as const);
    const { data, error } = await browserApi().POST(path, { params: { path: { tailored_resume_id: id } } });
    setAction(null);
    if (data) {
      setState({ kind: "ready", view: data });
      headingRef.current?.focus();
    } else setActionError(errorMessage(error, kind === "approve" ? "The resume could not be built. Try again." : "The draft could not be discarded."));
  }

  async function retry() {
    setAction("retry");
    const started = await startDraft(view.job_id);
    setAction(null);
    if (started.ok) router.replace(`/resume/tailored/${started.id}`);
    else setActionError(started.message);
  }

  async function apply() {
    // Open the posting first, in the click itself, so the browser does not block it.
    if (job?.url && job.origin !== "hosted") window.open(job.url, "_blank", "noopener,noreferrer");
    setAction("apply");
    setActionError(null);
    const { data, error } = await browserApi().POST("/api/delivery/applications", { body: { tailored_resume_id: id } });
    setAction(null);
    if (data) setApplication(data);
    else setActionError(errorMessage(error, "The application was not recorded. Try again."));
  }

  return (
    <div className="flex flex-col gap-6" data-testid="tailoring-review" data-status={view.status} data-draft-status={view.draft_status}>
      <Link href="/resume#tailored" className="text-muted-foreground hover:text-foreground flex w-fit items-center gap-1 text-sm">
        <ArrowLeft className="size-4" /> Your tailored resumes
      </Link>

      <JobHeader job={job} />

      <div className="flex flex-col gap-1">
        <h2 ref={headingRef} tabIndex={-1} className="text-lg font-semibold focus:outline-none">
          {view.status === "approved"
            ? "Approved"
            : view.status === "rejected"
              ? "Discarded"
              : drafting
                ? "Writing your edits…"
                : view.draft_status === "failed"
                  ? "The draft failed"
                  : "Review each change"}
        </h2>
        <StatusLine view={view} left={left} accepted={accepted} total={edits.length} />
      </div>

      {drafting && (
        <div role="status" className="bg-card flex items-start gap-3 rounded-lg border p-4 text-sm" data-testid="drafting">
          <Loader2 className="text-primary mt-0.5 size-4 shrink-0 animate-spin" />
          <div>
            <p className="font-medium">Reading the posting against your resume.</p>
            <p className="text-muted-foreground">
              Each change is checked against what your resume says before you see it. This usually takes under a minute.
            </p>
            {slow && <p className="text-muted-foreground mt-2">This is taking longer than usual. You can leave and come back: the draft keeps going.</p>}
          </div>
        </div>
      )}

      {view.draft_status === "failed" && (
        <div role="alert" className="border-destructive/30 bg-destructive/10 flex flex-col items-start gap-3 rounded-lg border p-4 text-sm" data-testid="draft-failed">
          <p className="flex items-center gap-2 font-medium">
            <AlertTriangle className="text-destructive size-4" /> The edits could not be written.
          </p>
          {view.draft_error && <p className="text-muted-foreground">{view.draft_error}</p>}
          <Button size="sm" onClick={() => void retry()} disabled={action !== null}>
            {action === "retry" ? <Loader2 className="animate-spin" /> : <RotateCcw />} Try again
          </Button>
        </div>
      )}

      {view.draft_status === "done" && dropped.length > 0 && <TruthCheck dropped={dropped} />}

      {view.draft_status === "done" && edits.length === 0 && (
        <p className="bg-secondary/60 rounded-lg border p-4 text-sm" data-testid="no-edits">
          No changes suggested for this job. {open ? "You can still approve it to download your resume as it is." : ""}
        </p>
      )}

      {edits.length > 0 && (
        <>
          {open && view.draft_status === "done" && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm" data-testid="decisions-left" aria-live="polite">
                {left === 0 ? "Every change is decided." : `${left} of ${edits.length} ${edits.length === 1 ? "change" : "changes"} left to decide.`}
              </p>
              <Button size="sm" variant="outline" onClick={() => void acceptAll()} disabled={left === 0 || action !== null}>
                {action === "all" ? <Loader2 className="animate-spin" /> : <CheckCheck />} Accept all
              </Button>
            </div>
          )}
          <ol className="flex flex-col gap-4" aria-label="Changes">
            {edits.map((edit, i) => (
              <EditCard
                key={i}
                index={i}
                edit={edit}
                where={sectionName(edit, profile)}
                open={open}
                busy={busy.has(i) || action === "approve" || action === "reject"}
                onDecide={(accept) => void decide(i, accept)}
              />
            ))}
          </ol>
        </>
      )}

      {actionError && (
        <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
          <AlertTriangle className="size-4" /> {actionError}
        </p>
      )}

      {open && view.draft_status === "done" && (
        <div className="bg-card flex flex-col gap-3 rounded-xl border p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between md:sticky md:bottom-4">
          <p className="text-muted-foreground text-sm">
            {left > 0
              ? `Approving now leaves out the ${left} undecided ${left === 1 ? "change" : "changes"}.`
              : `Your resume will be built with the ${accepted} ${accepted === 1 ? "change" : "changes"} you accepted.`}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="ghost" onClick={() => void finish("reject")} disabled={action !== null}>
              {action === "reject" ? <Loader2 className="animate-spin" /> : <Trash2 />} Discard draft
            </Button>
            <Button onClick={() => void finish("approve")} disabled={action !== null} data-testid="approve">
              {action === "approve" ? <Loader2 className="animate-spin" /> : <Check />} Approve and build
            </Button>
          </div>
        </div>
      )}

      {view.status === "approved" && (
        <section aria-label="Use this resume" className="bg-card flex flex-col gap-4 rounded-xl border p-4 sm:p-5" data-testid="approved">
          <p className="text-sm">
            Built with {accepted} accepted {accepted === 1 ? "change" : "changes"}
            {view.decided_at ? ` on ${new Date(view.decided_at).toLocaleDateString(undefined, { dateStyle: "medium" })}` : ""}.
          </p>
          <div className="flex flex-wrap gap-2">
            <a href={fileUrl(id)} download className={buttonVariants()} data-testid="download">
              <Download /> Download PDF
            </a>
            {job?.origin === "hosted" ? null : application ? (
              <p className="text-success flex items-center gap-2 text-sm font-medium" data-testid="applied">
                <Check className="size-4" /> Marked as applied
                {application.submitted_at ? ` on ${new Date(application.submitted_at).toLocaleDateString(undefined, { dateStyle: "medium" })}` : ""}.
                {job?.url && (
                  <a href={job.url} target="_blank" rel="noreferrer noopener" className="text-primary font-normal underline underline-offset-4">
                    Open the posting
                  </a>
                )}
              </p>
            ) : (
              <Button variant="outline" onClick={() => void apply()} disabled={action !== null || !job} data-testid="apply">
                {action === "apply" ? <Loader2 className="animate-spin" /> : <ExternalLink />}
                {job?.url ? "Open the posting and mark applied" : "Mark applied"}
              </Button>
            )}
          </div>
          {!application && job?.url && job.origin !== "hosted" && (
            <p className="text-muted-foreground text-xs">The posting opens in a new tab. Apply there with the PDF; we note that you applied.</p>
          )}
          {/* P3-S8: a job hosted here takes the application in the product, with this resume offered first. */}
          {job?.origin === "hosted" && <ApplyPanel jobId={job.id} />}
        </section>
      )}

      {view.status === "rejected" && (
        <p className="bg-secondary/60 rounded-lg border p-4 text-sm" data-testid="rejected">
          You discarded this draft. It stays here, read only.{" "}
          <button type="button" className="text-primary underline underline-offset-4" onClick={() => void retry()} disabled={action !== null}>
            Start a new draft for this job
          </button>
        </p>
      )}
    </div>
  );
}

function JobHeader({ job }: { job: JobRecord | null }) {
  if (!job) {
    return <div className="bg-card h-20 animate-pulse rounded-xl border" aria-hidden />;
  }
  const place = [job.locations?.slice(0, 2).join(" · "), job.work_mode ? label(job.work_mode) : null].filter(Boolean).join(" — ");
  return (
    <header className="bg-card flex flex-col gap-1 rounded-xl border p-4 sm:p-5" data-testid="job-header">
      <span className="text-muted-foreground text-sm">{job.company.name}</span>
      <h1 className="text-lg font-semibold sm:text-xl">{job.title}</h1>
      {place && (
        <span className="text-muted-foreground flex items-center gap-1 text-sm">
          <MapPin className="size-3.5" aria-hidden /> {place}
        </span>
      )}
      {job.url && /^https?:\/\//.test(job.url) && (
        <a href={job.url} target="_blank" rel="noreferrer noopener" className="text-primary mt-1 flex w-fit items-center gap-1 text-sm underline underline-offset-4">
          <ExternalLink className="size-3.5" /> View posting
        </a>
      )}
    </header>
  );
}

function StatusLine({ view, left, accepted, total }: { view: TailoredResumeView; left: number; accepted: number; total: number }) {
  if (view.draft_status !== "done") return null;
  if (view.status === "draft") {
    return (
      <p className="text-muted-foreground text-sm">
        {total === 0 ? "Nothing to decide." : `Accept the changes you agree with. Nothing is used until you approve. ${left === total ? "" : `${accepted} accepted so far.`}`}
      </p>
    );
  }
  return <p className="text-muted-foreground text-sm">This draft is decided and read only.</p>;
}

function TruthCheck({ dropped }: { dropped: NonNullable<TailoredResumeView["dropped_edits"]> }) {
  return (
    <details className="bg-card rounded-lg border p-3 text-sm" data-testid="truth-check">
      <summary className="flex cursor-pointer items-center gap-2">
        <ShieldCheck className="text-success size-4 shrink-0" />
        The truth check removed {dropped.length} {dropped.length === 1 ? "change" : "changes"} that said more than your resume does.
      </summary>
      <ul className="mt-3 flex flex-col gap-2 pl-6">
        {dropped.map((d, i) => (
          <li key={i} className="flex flex-col gap-0.5">
            <span className="line-through opacity-70">{d.after}</span>
            <span className="text-muted-foreground text-xs">{d.reason}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function sectionName(edit: TailoredEdit, profile: ProfileRecord | null): string {
  if (edit.section === "summary") return "Summary";
  if (edit.section === "skills") return "Skills";
  const exp = edit.experience_index != null ? profile?.experiences?.[edit.experience_index] : undefined;
  return exp ? `Experience: ${exp.title} at ${exp.company}` : "Experience";
}

function Segments({ segments, kind }: { segments: DiffSegment[]; kind: "before" | "after" }) {
  return (
    <>
      {side(segments, kind).map((s, i) => {
        if (s.kind === "same") return <span key={i}>{s.text}</span>;
        // Mark the words, not the space after them.
        const core = s.text.trimEnd();
        const tail = s.text.slice(core.length);
        return s.kind === "removed" ? (
          <React.Fragment key={i}>
            <del className="bg-destructive/15 text-foreground decoration-destructive/60 rounded-sm px-0.5">{core}</del>
            {tail}
          </React.Fragment>
        ) : (
          <React.Fragment key={i}>
            <ins className="bg-success/15 text-foreground rounded-sm px-0.5 no-underline">{core}</ins>
            {tail}
          </React.Fragment>
        );
      })}
    </>
  );
}

function EditCard({
  index,
  edit,
  where,
  open,
  busy,
  onDecide,
}: {
  index: number;
  edit: TailoredEdit;
  where: string;
  open: boolean;
  busy: boolean;
  onDecide: (accept: boolean) => void;
}) {
  const segments = React.useMemo(() => diffWords(edit.before, edit.after), [edit.before, edit.after]);
  const decided = edit.accepted != null;
  const titleId = `edit-${index}-title`;
  return (
    <li
      aria-labelledby={titleId}
      className={cn(
        "bg-card flex flex-col gap-3 rounded-xl border p-4 sm:p-5",
        edit.accepted === true && "border-success/40",
        edit.accepted === false && "opacity-75",
      )}
      data-testid="edit"
      data-decision={edit.accepted == null ? "undecided" : edit.accepted ? "accepted" : "rejected"}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={titleId} className="text-sm font-semibold">
          {index + 1}. {where}
        </h3>
        {decided && (
          <Badge variant={edit.accepted ? "success" : "secondary"}>
            {edit.accepted ? <Check /> : <X />} {edit.accepted ? "Accepted" : "Rejected"}
          </Badge>
        )}
      </div>
      <div className="grid gap-3 text-sm md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <span className="text-muted-foreground text-xs font-medium tracking-wide uppercase">Before</span>
          <p className="bg-secondary/40 rounded-md p-3 leading-relaxed break-words" data-testid="before">
            <Segments segments={segments} kind="before" />
          </p>
        </div>
        <div className="flex flex-col gap-1">
          <span className="text-muted-foreground text-xs font-medium tracking-wide uppercase">After</span>
          <p className="bg-secondary/40 rounded-md p-3 leading-relaxed break-words" data-testid="after">
            <Segments segments={segments} kind="after" />
          </p>
        </div>
      </div>
      <p className="text-sm">
        <span className="font-medium">Why: </span>
        {edit.reason}
      </p>
      {open && (
        <div className="flex flex-wrap gap-2" role="group" aria-label={`Decide change ${index + 1}`}>
          <Button size="sm" variant={edit.accepted === true ? "default" : "outline"} aria-pressed={edit.accepted === true} disabled={busy} onClick={() => onDecide(true)}>
            <Check /> Accept
          </Button>
          <Button size="sm" variant={edit.accepted === false ? "default" : "outline"} aria-pressed={edit.accepted === false} disabled={busy} onClick={() => onDecide(false)}>
            <X /> Reject
          </Button>
        </div>
      )}
    </li>
  );
}
