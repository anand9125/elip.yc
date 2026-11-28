"use client";

import { AlertTriangle, ChevronRight, FileText, Loader2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { jobsById, listMine, type JobRecord, type StoredApplication, type StoredDraft } from "@/lib/api/tailoring";

type State =
  | { kind: "loading" }
  | { kind: "error" }
  | { kind: "ready"; drafts: StoredDraft[]; applications: StoredApplication[]; jobs: Map<string, JobRecord> };

/** The person's tailored resumes, newest first, on the Resume route. */
export function TailoredList() {
  const [state, setState] = React.useState<State>({ kind: "loading" });
  React.useEffect(() => {
    void (async () => {
      const mine = await listMine();
      if (!mine) {
        setState({ kind: "error" });
        return;
      }
      const jobs = await jobsById(mine.drafts.map((d) => d.job_id));
      setState({ kind: "ready", ...mine, jobs });
    })();
  }, []);

  return (
    <section id="tailored" aria-labelledby="tailored-title" className="flex scroll-mt-6 flex-col gap-3 border-t pt-8" data-testid="tailored-list">
      <div>
        <h2 id="tailored-title" className="text-lg font-semibold">
          Tailored resumes
        </h2>
        <p className="text-muted-foreground text-sm">A copy of your resume reworded for one job. You approve every change.</p>
      </div>
      {state.kind === "loading" && (
        <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
          <Loader2 className="size-4 animate-spin" /> Loading…
        </p>
      )}
      {state.kind === "error" && (
        <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
          <AlertTriangle className="size-4" /> Your tailored resumes could not be loaded. Reload to try again.
        </p>
      )}
      {state.kind === "ready" && state.drafts.length === 0 && (
        <p className="text-muted-foreground text-sm">
          None yet. Open a match and press “Tailor my resume”, or ask in{" "}
          <Link href="/chat" className="text-primary underline underline-offset-4">
            Chat
          </Link>
          .
        </p>
      )}
      {state.kind === "ready" && state.drafts.length > 0 && (
        <ul className="flex flex-col divide-y rounded-lg border">
          {state.drafts.map((d) => {
            const job = state.jobs.get(d.job_id);
            const applied = state.applications.some((a) => a.tailored_resume_id === d.id);
            return (
              <li key={d.id}>
                <Link href={`/resume/tailored/${d.id}`} className="bg-card hover:bg-secondary/50 focus-visible:outline-ring flex items-center gap-3 p-3 text-sm focus-visible:outline-2" data-testid="tailored-item">
                  <FileText className="text-muted-foreground size-4 shrink-0" aria-hidden />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{job?.title ?? "A job"}</span>
                    <span className="text-muted-foreground block truncate text-xs">
                      {job?.company.name ? `${job.company.name} · ` : ""}
                      {new Date(d.created_at).toLocaleDateString(undefined, { dateStyle: "medium" })}
                    </span>
                  </span>
                  <StatusBadge draft={d} applied={applied} />
                  <ChevronRight className="text-muted-foreground size-4" aria-hidden />
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function StatusBadge({ draft, applied }: { draft: StoredDraft; applied: boolean }) {
  if (applied) return <Badge variant="success">Applied</Badge>;
  if (draft.status === "approved") return <Badge variant="success">Approved</Badge>;
  if (draft.status === "rejected") return <Badge variant="secondary">Discarded</Badge>;
  if (draft.draft_status === "failed") return <Badge variant="destructive">Failed</Badge>;
  if (draft.draft_status !== "done") return <Badge variant="outline">Writing…</Badge>;
  return <Badge variant="outline">To review</Badge>;
}
