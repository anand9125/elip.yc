"use client";

import { AlertTriangle, CheckCircle2, Eye, FileUp, Loader2, Plus, Trash2, X } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { PreferencesEditor } from "@/components/preferences/preferences-editor";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi, errorMessage } from "@/lib/api/client";
import {
  fileProblem,
  uploadResume,
  type ProfileData,
  type ProfileRecord,
  type ResumeDetail,
} from "@/lib/api/people";
import { cn } from "@/lib/utils";

import { ResumeViewer } from "./resume-viewer";
import { SENIORITIES, label } from "@/lib/vocab";
import { myProfile } from "@/lib/api/people";

type Stage =
  | { kind: "loading" }
  | { kind: "empty" }
  | { kind: "uploading"; fileName: string; progress: number }
  | { kind: "parsing"; resume: ResumeDetail }
  | { kind: "failed"; resume: ResumeDetail }
  | { kind: "review"; resume: ResumeDetail | null; profile: ProfileRecord };

const POLL_MS = 1500;

/** Where the flow is, for a page that lays itself out around it. */
export type ResumeStage = Stage["kind"];

/** What a page gets when it draws the "read" stage itself (the first-run setup does). */
export type ReviewContext = { profile: ProfileRecord; resume: ResumeDetail | null; replace: (file: File) => void; replaceError: string | null };

export function ResumeFlow({
  onStage,
  review,
  onResume,
  dropAnywhere = false,
  shelf,
}: {
  /** Shown with the resume file: the copies tailored from it. */
  shelf?: React.ReactNode;
  /** While a file is wanted, take one dropped anywhere on the page, not only on the box. */
  dropAnywhere?: boolean;
  onStage?: (stage: ResumeStage) => void;
  /** Told the name of the file being sent or read, when there is one. */
  onResume?: (fileName: string | null) => void;
  /** Draw the stage after the resume is read, instead of the full review form. */
  review?: (ctx: ReviewContext) => React.ReactNode;
} = {}) {
  const [stage, setStage] = React.useState<Stage>({ kind: "loading" });
  React.useEffect(() => {
    onStage?.(stage.kind);
  }, [stage.kind, onStage]);
  const fileName = stage.kind === "uploading" ? stage.fileName : "resume" in stage ? (stage.resume?.file_name ?? null) : null;
  React.useEffect(() => {
    if (fileName) onResume?.(fileName);
  }, [fileName, onResume]);
  const [uploadError, setUploadError] = React.useState<string | null>(null);

  const loadProfile = React.useCallback(async (resume: ResumeDetail | null) => {
    const { profile: data } = await myProfile();
    if (data) setStage({ kind: "review", resume, profile: data });
    else setStage({ kind: "empty" });
  }, []);

  // On load: the primary resume, if any, decides where we are.
  React.useEffect(() => {
    let cancelled = false;
    void (async () => {
      const { data } = await browserApi().GET("/api/people/resumes", { params: { query: { limit: 20 } } });
      if (cancelled) return;
      const primary = data?.items.find((r) => r.is_primary) ?? data?.items[0];
      if (!primary) {
        await loadProfile(null);
        return;
      }
      const detail = await browserApi().GET("/api/people/resumes/{resume_id}", {
        params: { path: { resume_id: primary.id } },
      });
      if (cancelled || !detail.data) return;
      if (detail.data.parse_status === "done") await loadProfile(detail.data);
      else if (detail.data.parse_status === "failed") setStage({ kind: "failed", resume: detail.data });
      else setStage({ kind: "parsing", resume: detail.data });
    })();
    return () => {
      cancelled = true;
    };
  }, [loadProfile]);

  // While parsing: poll the resume until it is done or failed.
  const parsingId = stage.kind === "parsing" ? stage.resume.id : null;
  React.useEffect(() => {
    if (!parsingId) return;
    const timer = window.setInterval(async () => {
      const { data } = await browserApi().GET("/api/people/resumes/{resume_id}", {
        params: { path: { resume_id: parsingId } },
      });
      if (!data) return;
      if (data.parse_status === "done") {
        window.clearInterval(timer);
        await loadProfile(data);
      } else if (data.parse_status === "failed") {
        window.clearInterval(timer);
        setStage({ kind: "failed", resume: data });
      }
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [parsingId, loadProfile]);

  // The whole page is the drop zone while a file is wanted (the first run asks for this).
  const [dragging, setDragging] = React.useState(false);
  const wanted = dropAnywhere && (stage.kind === "empty" || stage.kind === "failed");
  const onFileRef = React.useRef<(file: File) => void>(() => {});
  React.useEffect(() => {
    if (!wanted) return;
    let depth = 0;
    const hasFile = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const enter = (e: DragEvent) => {
      if (!hasFile(e)) return;
      depth += 1;
      setDragging(true);
    };
    const leave = (e: DragEvent) => {
      if (!hasFile(e)) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0) setDragging(false);
    };
    const over = (e: DragEvent) => {
      if (hasFile(e)) e.preventDefault();
    };
    const drop = (e: DragEvent) => {
      if (!hasFile(e)) return;
      e.preventDefault();
      depth = 0;
      setDragging(false);
      const file = e.dataTransfer?.files[0];
      if (file) onFileRef.current(file);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", over);
      window.removeEventListener("drop", drop);
      setDragging(false);
    };
  }, [wanted]);

  // Kept current for the page-wide drop above (onFile is declared just below).
  React.useEffect(() => {
    onFileRef.current = (file) => void onFile(file);
  });

  async function onFile(file: File) {
    setUploadError(null);
    const problem = fileProblem(file);
    if (problem) {
      setUploadError(problem);
      return;
    }
    const previous = stage;
    setStage({ kind: "uploading", fileName: file.name, progress: 0 });
    const result = await uploadResume(file, (progress) =>
      setStage({ kind: "uploading", fileName: file.name, progress }),
    );
    if (!result.ok) {
      setUploadError(result.message);
      setStage(previous.kind === "uploading" ? { kind: "empty" } : previous);
      return;
    }
    const detail = await browserApi().GET("/api/people/resumes/{resume_id}", {
      params: { path: { resume_id: result.resume.id } },
    });
    if (!detail.data) return;
    if (detail.data.parse_status === "done") await loadProfile(detail.data);
    else if (detail.data.parse_status === "failed") setStage({ kind: "failed", resume: detail.data });
    else setStage({ kind: "parsing", resume: detail.data });
  }

  if (stage.kind === "loading") {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm" role="status">
        <Loader2 className="size-4 animate-spin" /> Loading your resume…
      </p>
    );
  }


  return (
    <div className="flex flex-col gap-8">
      {wanted && dragging && (
        <div aria-hidden className="drop-anywhere bg-background/92 pointer-events-none fixed inset-3 z-50 grid place-items-center rounded-3xl border-2 border-dashed border-foreground">
          <p className="font-display text-[clamp(2.5rem,7vw,6rem)] leading-none tracking-[-0.03em]">
            Drop it <em>anywhere.</em>
          </p>
        </div>
      )}
      {stage.kind === "review" ? (
        review ? (
          review({ profile: stage.profile, resume: stage.resume, replace: onFile, replaceError: uploadError })
        ) : (
          <ProfileReview stage={stage} onReplace={onFile} uploadError={uploadError} shelf={shelf} />
        )
      ) : (
        <div className="mx-auto flex w-full max-w-xl flex-col gap-4">
          {stage.kind !== "uploading" && stage.kind !== "parsing" && <UploadBox onFile={onFile} busy={false} error={uploadError} />}
          {stage.kind === "uploading" && (
            <div className="msg-in bg-card flex flex-col gap-5 rounded-3xl border p-6">
              <Progress label={`Uploading ${stage.fileName}`} value={stage.progress} />
            </div>
          )}
          {stage.kind === "parsing" && (
            <div role="status" className="msg-in bg-card relative flex items-start gap-4 overflow-hidden rounded-3xl border p-6 text-sm">
              {/* A line of light passing down the card while the file is read. */}
              <span aria-hidden className="scan-line bg-foreground/[0.06] absolute inset-x-0 top-0 h-16" />
              <span aria-hidden className="bg-secondary relative grid size-12 shrink-0 place-items-center rounded-2xl border">
                <Loader2 className="size-5 animate-spin" />
              </span>
              <div className="relative flex flex-col gap-1">
                <p className="text-base font-medium">Reading {stage.resume.file_name ?? "your resume"}…</p>
                <p className="text-muted-foreground leading-relaxed">
                  {stage.resume.parse_status === "pending" ? "Waiting to start." : "Pulling out your roles, education and skills."}{" "}
                  This usually takes under a minute.
                </p>
              </div>
            </div>
          )}
          {stage.kind === "failed" && (
            <div role="alert" className="border-destructive/30 bg-destructive/10 flex items-start gap-3 rounded-2xl border p-4 text-sm">
              <AlertTriangle className="text-destructive mt-0.5 size-4 shrink-0" />
              <div>
                <p className="font-medium">We could not read {stage.resume.file_name ?? "that resume"}.</p>
                <p className="text-muted-foreground">
                  {failureText(stage.resume.parse_error)} Upload it again, or try another file.
                </p>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function failureText(error: string | null | undefined): string {
  if (!error) return "Something went wrong while reading it.";
  if (/no text|unreadable|scan/i.test(error)) return "It looks like a scan or a picture, with no text we can read.";
  return "Something went wrong while reading it.";
}

function Progress({ label: text, value }: { label: string; value: number }) {
  const percent = Math.round(value * 100);
  return (
    <div className="flex flex-col gap-1.5 text-sm" role="status">
      <div className="flex justify-between">
        <span>{text}</span>
        <span className="text-muted-foreground tabular-nums">{percent}%</span>
      </div>
      <div className="bg-secondary h-1.5 overflow-hidden rounded-full" aria-hidden>
        <div className="bg-primary h-full rounded-full transition-[width] duration-300" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

function UploadBox({
  onFile,
  busy,
  error,
  compact = false,
}: {
  onFile: (file: File) => void;
  busy: boolean;
  error: string | null;
  compact?: boolean;
}) {
  const [over, setOver] = React.useState(false);
  const input = React.useRef<HTMLInputElement>(null);
  return (
    <div className="flex flex-col gap-2">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          const file = e.dataTransfer.files[0];
          if (file && !busy) onFile(file);
        }}
        data-testid="resume-dropzone"
        className={cn(
          "bg-card flex flex-col items-center gap-4 rounded-3xl border border-dashed text-center transition-[border-color,background-color,scale] duration-200",
          compact ? "p-4" : "px-6 py-12",
          over ? "border-foreground bg-secondary scale-[1.015]" : "border-foreground/25 hover:border-foreground/50",
        )}
      >
        {!compact && (
          <span aria-hidden className={cn("bg-secondary grid size-14 place-items-center rounded-2xl border transition-transform duration-300", over && "-translate-y-1")}>
            <FileUp className="size-6" />
          </span>
        )}
        <div className="text-sm">
          <p className={compact ? "font-medium" : "text-lg font-medium"}>{compact ? "Replace your resume" : "Drop your resume here"}</p>
          <p className="text-muted-foreground">PDF or Word (.docx), up to 5 MB.</p>
        </div>
        <input
          ref={input}
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          className="sr-only"
          aria-label="Choose a resume file"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onFile(file);
            e.target.value = "";
          }}
        />
        <Button variant={compact ? "outline" : "default"} className={compact ? undefined : "h-11 rounded-full px-6"} disabled={busy} onClick={() => input.current?.click()}>
          {busy ? <Loader2 className="animate-spin" /> : <FileUp />} Choose a file
        </Button>
      </div>
      {error && (
        <p role="alert" data-testid="upload-error" className="text-destructive flex items-start gap-2 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {error}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- review

type Drop = { field?: string; value?: string; reason?: string };

/** The resume file as a card: its name, what was read from it, and the way to replace it. */
function BaseResumeCard({ stage, draft, onReplace, error }: { stage: Extract<Stage, { kind: "review" }>; draft: ProfileData; onReplace: (file: File) => void; error: string | null }) {
  const input = React.useRef<HTMLInputElement>(null);
  const [viewing, setViewing] = React.useState(false);
  // The resume on file: the one just read, or (coming back later) the primary one.
  const [onFile, setOnFile] = React.useState<{ id: string; file_name: string | null; created_at: string } | null>(stage.resume);
  React.useEffect(() => {
    if (stage.resume) return;
    let stop = false;
    void browserApi()
      .GET("/api/people/resumes")
      .then((r) => {
        const items = r.data?.items ?? [];
        const found = items.find((x) => x.is_primary) ?? items[0];
        if (!stop && found) setOnFile(found);
      });
    return () => {
      stop = true;
    };
  }, [stage.resume]);
  const fileName = onFile?.file_name ?? stage.resume?.file_name ?? "Your resume";
  const n = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;
  const found = [n(draft.experiences?.length ?? 0, "role", "roles"), n(draft.education?.length ?? 0, "school", "schools"), n(draft.skills?.length ?? 0, "skill", "skills")].join(" · ");
  return (
    <div className="flex flex-col gap-2">
      <div className="note-rise bg-foreground text-background flex flex-wrap items-center gap-4 rounded-3xl p-5 sm:p-6" data-testid="base-resume">
        <span aria-hidden className="bg-background text-foreground grid h-16 w-12 shrink-0 place-items-center rounded-lg">
          <FileUp className="size-5" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className="truncate text-lg font-medium">{fileName}</span>
            <span className="border-background/40 rounded-full border px-2.5 py-0.5 text-xs font-medium">Default</span>
          </span>
          <span className="mt-0.5 block text-sm opacity-70">Read. {found}.</span>
        </span>
        <input
          ref={input}
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          className="sr-only"
          aria-label="Choose a resume file"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onReplace(file);
            e.target.value = "";
          }}
        />
        {onFile && (
          <button type="button" onClick={() => setViewing(true)} className="bg-background text-foreground hover:bg-background/85 inline-flex h-11 items-center gap-2 rounded-full px-5 text-sm font-medium transition-[background-color,scale] active:scale-[0.97]" data-testid="open-resume">
            <Eye className="size-4" aria-hidden /> Open
          </button>
        )}
        <button type="button" onClick={() => input.current?.click()} className="border-background/40 hover:bg-background/10 inline-flex h-11 items-center gap-2 rounded-full border px-5 text-sm font-medium transition-[background-color,scale] active:scale-[0.97]">
          <FileUp className="size-4" aria-hidden /> Replace
        </button>
        {viewing && onFile && <ResumeViewer resumeId={onFile.id} name={fileName} created={onFile.created_at} onClose={() => setViewing(false)} />}
      </div>
      {error && (
        <p role="alert" data-testid="upload-error" className="text-destructive flex items-start gap-2 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {error}
        </p>
      )}
    </div>
  );
}

function ProfileReview({
  stage,
  onReplace,
  uploadError,
  shelf,
}: {
  shelf?: React.ReactNode;
  stage: Extract<Stage, { kind: "review" }>;
  onReplace: (file: File) => void;
  uploadError: string | null;
}) {
  const [draft, setDraft] = React.useState<ProfileData>(() => toData(stage.profile));
  const [saved, setSaved] = React.useState<"idle" | "saving" | "saved" | "error">("idle");
  const [saveError, setSaveError] = React.useState<string | null>(null);
  const [showPrefs, setShowPrefs] = React.useState(false);
  const drops = (stage.resume?.grounding_drops ?? []) as Drop[];

  function update(patch: Partial<ProfileData>) {
    setDraft((d) => ({ ...d, ...patch }));
    setSaved("idle");
  }

  async function save() {
    setSaved("saving");
    setSaveError(null);
    const { data, error } = await browserApi().PUT("/api/people/profile", { body: clean(draft) });
    if (data) {
      setDraft(toData(data));
      setSaved("saved");
      setShowPrefs(true);
      // Lead straight on to what they want next.
      requestAnimationFrame(() => document.getElementById("preferences")?.scrollIntoView({ behavior: "smooth", block: "start" }));
    } else {
      setSaved("error");
      setSaveError(errorMessage(error, "Your profile could not be saved. Check the fields and try again."));
    }
  }

  return (
    <div className="flex flex-col gap-8">
      {/* The file itself, as a document on a shelf with the copies tailored from it. */}
      <section aria-labelledby="docs-title" className="flex flex-col gap-4">
        <h2 id="docs-title" className="font-display text-3xl tracking-[-0.02em]">
          Your resumes
        </h2>
        <BaseResumeCard stage={stage} draft={draft} onReplace={onReplace} error={uploadError} />
        {shelf}
      </section>

      <div className="flex flex-col gap-1 border-t pt-8">
        <h2 className="font-display text-3xl tracking-[-0.02em]">What I read</h2>
        <p className="text-muted-foreground max-w-prose">
          From {stage.resume?.file_name ?? "your resume"}. Correct anything that is wrong, then save. Your matches are built from this.
        </p>
      </div>

      {drops.length > 0 && (
        <section aria-labelledby="drops-title" className="bg-secondary/60 rounded-2xl border p-4 text-sm">
          <h3 id="drops-title" className="flex items-center gap-2 font-medium">
            <AlertTriangle className="size-4" /> Left out because we could not find it in your resume
          </h3>
          <p className="text-muted-foreground mt-1">
            The reader suggested these, but the words are not in the file, so we did not add them. Add any that
            are true by hand.
          </p>
          <ul className="mt-2 flex flex-wrap gap-2" data-testid="grounding-drops">
            {drops.map((d, i) => (
              <li key={i}>
                <Badge variant="outline" title={d.reason}>
                  {label(d.field?.replace(/\[\d+\]/g, "").split(".")[0] ?? "")}: {d.value}
                </Badge>
              </li>
            ))}
          </ul>
        </section>
      )}

      <Section title="About you">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name">
            <Input value={draft.contact?.full_name ?? ""} onChange={(e) => update({ contact: { ...draft.contact, full_name: e.target.value } })} />
          </Field>
          <Field label="Headline">
            <Input value={draft.headline ?? ""} onChange={(e) => update({ headline: e.target.value })} />
          </Field>
          <Field label="Current title">
            <Input value={draft.current_title ?? ""} onChange={(e) => update({ current_title: e.target.value })} />
          </Field>
          <Field label="Current company">
            <Input value={draft.current_company ?? ""} onChange={(e) => update({ current_company: e.target.value })} />
          </Field>
          <Field label="Where you live">
            <Input value={draft.location ?? ""} onChange={(e) => update({ location: e.target.value })} />
          </Field>
          <Field label="Country (two letters)">
            <Input
              value={draft.country ?? ""}
              maxLength={2}
              onChange={(e) => update({ country: e.target.value.toUpperCase() || null })}
            />
          </Field>
          <Field label="Years of experience">
            <Input
              type="number"
              min={0}
              max={60}
              step={0.5}
              value={draft.years_experience ?? ""}
              onChange={(e) => update({ years_experience: e.target.value === "" ? null : Number(e.target.value) })}
            />
          </Field>
          <Field label="Level">
            <select
              className="border-input bg-card h-11 rounded-md border px-3 text-base"
              value={draft.seniority ?? ""}
              onChange={(e) => update({ seniority: (e.target.value || null) as ProfileData["seniority"] })}
            >
              <option value="">Not set</option>
              {SENIORITIES.map((s) => (
                <option key={s} value={s}>
                  {label(s)}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Summary">
          <textarea
            className="border-input bg-card min-h-24 rounded-md border px-3 py-2 text-base"
            value={draft.summary ?? ""}
            onChange={(e) => update({ summary: e.target.value })}
          />
        </Field>
      </Section>

      <Section title="Experience">
        {(draft.experiences ?? []).length === 0 && <p className="text-muted-foreground text-sm">No roles found.</p>}
        <ol className="flex flex-col gap-4">
          {(draft.experiences ?? []).map((exp, i) => (
            <li key={i} className="bg-card flex flex-col gap-3 rounded-2xl border p-4" data-testid="experience">
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Title">
                  <Input value={exp.title} onChange={(e) => update({ experiences: replaceAt(draft.experiences, i, { ...exp, title: e.target.value }) })} />
                </Field>
                <Field label="Company">
                  <Input value={exp.company} onChange={(e) => update({ experiences: replaceAt(draft.experiences, i, { ...exp, company: e.target.value }) })} />
                </Field>
                <Field label="From (month)">
                  <Input
                    type="month"
                    value={exp.start_date?.slice(0, 7) ?? ""}
                    onChange={(e) => update({ experiences: replaceAt(draft.experiences, i, { ...exp, start_date: e.target.value ? `${e.target.value}-01` : null }) })}
                  />
                </Field>
                <Field label="To (month)">
                  <Input
                    type="month"
                    disabled={exp.is_current}
                    value={exp.end_date?.slice(0, 7) ?? ""}
                    onChange={(e) => update({ experiences: replaceAt(draft.experiences, i, { ...exp, end_date: e.target.value ? `${e.target.value}-01` : null }) })}
                  />
                </Field>
              </div>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={exp.is_current ?? false}
                  onChange={(e) => update({ experiences: replaceAt(draft.experiences, i, { ...exp, is_current: e.target.checked, end_date: e.target.checked ? null : exp.end_date }) })}
                />
                I work here now
              </label>
              {(exp.bullets ?? []).length > 0 && (
                <ul className="text-muted-foreground list-disc pl-5 text-sm">
                  {(exp.bullets ?? []).map((b, j) => (
                    <li key={j}>{b}</li>
                  ))}
                </ul>
              )}
              <Button variant="ghost" size="sm" className="self-start" onClick={() => update({ experiences: removeAt(draft.experiences, i) })}>
                <Trash2 /> Remove this role
              </Button>
            </li>
          ))}
        </ol>
        <Button
          variant="outline"
          className="self-start"
          onClick={() => update({ experiences: [...(draft.experiences ?? []), { company: "", title: "", bullets: [], is_current: false }] })}
        >
          <Plus /> Add a role
        </Button>
      </Section>

      <Section title="Education">
        <ul className="flex flex-col gap-3">
          {(draft.education ?? []).map((ed, i) => (
            <li key={i} className="bg-card grid gap-3 rounded-2xl border p-4 sm:grid-cols-[2fr_1fr_1fr_auto] sm:items-end" data-testid="education">
              <Field label="Institution">
                <Input value={ed.institution} onChange={(e) => update({ education: replaceAt(draft.education, i, { ...ed, institution: e.target.value }) })} />
              </Field>
              <Field label="Degree">
                <Input value={ed.degree ?? ""} onChange={(e) => update({ education: replaceAt(draft.education, i, { ...ed, degree: e.target.value || null }) })} />
              </Field>
              <Field label="Field">
                <Input value={ed.field ?? ""} onChange={(e) => update({ education: replaceAt(draft.education, i, { ...ed, field: e.target.value || null }) })} />
              </Field>
              <Button variant="ghost" size="icon" aria-label="Remove this school" onClick={() => update({ education: removeAt(draft.education, i) })}>
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
        <Button variant="outline" className="self-start" onClick={() => update({ education: [...(draft.education ?? []), { institution: "" }] })}>
          <Plus /> Add a school
        </Button>
      </Section>

      <Section title="Skills">
        <SkillsEditor
          skills={(draft.skills ?? []).map((s) => s.name)}
          onChange={(names) => update({ skills: names.map((name) => ({ name, years: draft.skills?.find((s) => s.name === name)?.years ?? null })) })}
        />
      </Section>

      <div className="bg-background/95 sticky bottom-0 -mx-4 flex flex-wrap items-center gap-3 border-t px-4 py-3 sm:-mx-8 sm:px-8">
        <Button onClick={save} disabled={saved === "saving"}>
          {saved === "saving" && <Loader2 className="animate-spin" />} Save profile
        </Button>
        {saved === "saved" && (
          <span role="status" className="text-success flex items-center gap-1.5 text-sm">
            <CheckCircle2 className="size-4" /> Saved
          </span>
        )}
        {saveError && (
          <span role="alert" className="text-destructive text-sm">
            {saveError}
          </span>
        )}
        {!showPrefs && (
          <Button variant="link" onClick={() => setShowPrefs(true)}>
            Next: what you want
          </Button>
        )}
      </div>

      {showPrefs && (
        <section aria-labelledby="next-prefs" className="flex flex-col gap-4 border-t pt-8" id="preferences">
          <div>
            <h2 id="next-prefs" className="text-lg font-semibold">
              Now, what do you want, and what will you not take?
            </h2>
            <p className="text-muted-foreground max-w-prose text-sm">
              Dealbreakers rule a job out. Preferences only change the order. You can change these any time in
              Settings.
            </p>
            <p className="mt-2 max-w-prose text-sm" data-testid="prefs-chat-option">
              Rather talk it through?{" "}
              <Link href="/chat/new" className="text-primary font-medium underline underline-offset-4">
                Tell your recruiter in Chat
              </Link>{" "}
              and it fills these in for you.
            </p>
          </div>
          <PreferencesEditor profileId={stage.profile.id} />
          <Link href="/matches" className={cn(buttonVariants(), "self-start")}>
            Go to matches
          </Link>
        </section>
      )}
    </div>
  );
}

function SkillsEditor({ skills, onChange }: { skills: string[]; onChange: (names: string[]) => void }) {
  const [text, setText] = React.useState("");
  function add() {
    const name = text.trim();
    if (name && !skills.some((s) => s.toLowerCase() === name.toLowerCase())) onChange([...skills, name]);
    setText("");
  }
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-wrap gap-2" data-testid="skills">
        {skills.map((s) => (
          <li key={s}>
            <span className="bg-secondary inline-flex items-center gap-1 rounded-md py-1 pr-1 pl-2.5 text-sm">
              {s}
              <button
                type="button"
                className="hover:bg-card grid size-6 place-items-center rounded"
                aria-label={`Remove ${s}`}
                onClick={() => onChange(skills.filter((x) => x !== s))}
              >
                <X className="size-3.5" />
              </button>
            </span>
          </li>
        ))}
      </ul>
      <form
        className="flex max-w-sm gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          add();
        }}
      >
        <Input placeholder="Add a skill" aria-label="Add a skill" value={text} onChange={(e) => setText(e.target.value)} />
        <Button type="submit" variant="outline">
          Add
        </Button>
      </form>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-4">
      <h3 className="font-display text-2xl tracking-[-0.01em]">{title}</h3>
      {children}
    </section>
  );
}

function Field({ label: text, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex min-w-0 flex-col gap-1.5 text-sm">
      <span className="text-muted-foreground">{text}</span>
      {children}
    </label>
  );
}

function replaceAt<T>(list: T[] | undefined, index: number, item: T): T[] {
  return (list ?? []).map((x, i) => (i === index ? item : x));
}

function removeAt<T>(list: T[] | undefined, index: number): T[] {
  return (list ?? []).filter((_, i) => i !== index);
}

export function toData(profile: ProfileRecord | ProfileData): ProfileData {
  const p = profile as ProfileData;
  return {
    contact: p.contact,
    headline: p.headline,
    summary: p.summary,
    years_experience: p.years_experience,
    seniority: p.seniority,
    current_title: p.current_title,
    current_company: p.current_company,
    location: p.location,
    country: p.country,
    work_authorization: p.work_authorization,
    experiences: p.experiences,
    education: p.education,
    skills: p.skills,
  };
}

/** Empty strings back to null, and incomplete rows dropped, before saving. */
export function clean(data: ProfileData): ProfileData {
  const blank = (v: string | null | undefined) => (v && v.trim() ? v.trim() : null);
  return {
    ...data,
    headline: blank(data.headline),
    summary: blank(data.summary),
    current_title: blank(data.current_title),
    current_company: blank(data.current_company),
    location: blank(data.location),
    country: blank(data.country),
    contact: { ...data.contact, full_name: blank(data.contact?.full_name) },
    experiences: (data.experiences ?? []).filter((e) => e.company.trim() && e.title.trim()),
    education: (data.education ?? []).filter((e) => e.institution.trim()),
  };
}
