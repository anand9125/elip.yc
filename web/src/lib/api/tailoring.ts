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

export type TailoredResumeSummary = Schemas["TailoredResumeSummary"];
export type ApplicationSummary = Schemas["ApplicationSummary"];

/** The person's tailored resumes (newest first, job named) and applications. Null when either fails. */
export async function listMine(): Promise<{ drafts: TailoredResumeSummary[]; applications: ApplicationSummary[] } | null> {
  const api = browserApi();
  const [drafts, applications] = await Promise.all([api.GET("/api/delivery/tailored-resumes"), api.GET("/api/delivery/applications")]);
  if (!drafts.data || !applications.data) return null;
  return { drafts: drafts.data.items, applications: applications.data.items };
}

export const fileUrl = (id: string) => `/api/delivery/tailored-resumes/${encodeURIComponent(id)}/file`;
