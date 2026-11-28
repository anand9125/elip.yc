/** Resume tailoring calls (reports/P2-S3.md, routes under /api/delivery). */
import { browserApi, errorMessage, type Schemas } from "./client";

export type TailoredResumeView = Schemas["TailoredResumeView"];
export type TailoredEdit = Schemas["TailoredEdit"];
export type JobRecord = Schemas["JobRecord"];
export type ApplicationView = Schemas["ApplicationView"];

/** Start a draft for one job. Returns its id, or the reason it could not start. */
export async function startDraft(jobId: string): Promise<{ ok: true; id: string } | { ok: false; message: string }> {
  const { data, error } = await browserApi().POST("/api/delivery/tailored-resumes", { body: { job_id: jobId } });
  if (data) return { ok: true, id: data.id };
  return { ok: false, message: errorMessage(error, "The draft could not be started. Try again.") };
}

export type StoredDraft = {
  id: string;
  job_id: string;
  status: "draft" | "approved" | "rejected";
  draft_status: string;
  edits: TailoredEdit[];
  created_at: string;
  updated_at: string;
};
export type StoredApplication = { id: string; job_id: string; tailored_resume_id: string | null; status: string; submitted_at: string | null };

/**
 * The person's tailored resumes and applications. There is no list route yet
 * (change request in reports/P2-S7.md), so this reads the account export,
 * which holds every row of the person's own.
 */
export async function listMine(): Promise<{ drafts: StoredDraft[]; applications: StoredApplication[] } | null> {
  const { data } = await browserApi().GET("/api/account/export");
  if (!data) return null;
  const body = data as { tailored_resumes?: StoredDraft[]; applications?: StoredApplication[] };
  const drafts = [...(body.tailored_resumes ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at));
  return { drafts, applications: body.applications ?? [] };
}

/** A few jobs by id, for titles. Missing jobs are left out. */
export async function jobsById(ids: string[]): Promise<Map<string, JobRecord>> {
  const unique = [...new Set(ids)];
  const results = await Promise.all(
    unique.map((id) => browserApi().GET("/api/jobs/{job_id}", { params: { path: { job_id: id } } })),
  );
  const out = new Map<string, JobRecord>();
  results.forEach((r) => {
    if (r.data) out.set(r.data.id, r.data);
  });
  return out;
}

export const fileUrl = (id: string) => `/api/delivery/tailored-resumes/${encodeURIComponent(id)}/file`;
