/** Types and the one multipart call for the resume, profile and preference screens. */
import { browserApi, CSRF_COOKIE, CSRF_HEADER, quotaMessage, readCookie, signInUrl, type ApiError, type Schemas } from "./client";

export type ResumeDetail = Schemas["ResumeDetail"];
export type ResumeOut = Schemas["ResumeOut"];
export type ProfileRecord = Schemas["ProfileRecord"];
export type ProfileData = Schemas["ProfileData"];
export type PreferenceRecord = Schemas["PreferenceRecord"];
export type PreferenceData = Schemas["PreferenceData"];
export type MatchView = Schemas["MatchView"];
export type RunStatus = Schemas["RunStatus"];
export type FeedbackAction = Schemas["MatchFeedbackAction"];

export type UploadResult =
  | { ok: true; resume: ResumeOut; duplicate: boolean }
  | { ok: false; status: number; code: string; message: string };

const UPLOAD_MESSAGES: Record<string, string | undefined> = {
  unsupported_resume_type: "That file type is not supported. Upload a PDF or a Word (.docx) file.",
  resume_too_large: "That file is over 5 MB. Upload a smaller PDF or Word file.",
  resume_has_no_text:
    "We could not find any text in that file. It looks like a scan or a picture: upload a PDF or Word file with selectable text.",
};

/** Upload a resume with progress. openapi-fetch has no upload progress, so this is XHR. */
export function uploadResume(file: File, onProgress: (fraction: number) => void): Promise<UploadResult> {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/people/resumes");
    xhr.withCredentials = true;
    const token = readCookie(CSRF_COOKIE, document.cookie);
    if (token) xhr.setRequestHeader(CSRF_HEADER, token);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    xhr.onerror = () => resolve({ ok: false, status: 0, code: "network", message: "The upload failed. Check your connection and try again." });
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status === 401) {
        window.location.assign(signInUrl(window.location.pathname));
        return;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        const data = body as Schemas["UploadOut"];
        resolve({ ok: true, resume: data.resume, duplicate: data.duplicate });
        return;
      }
      const error = (body as ApiError | null)?.error;
      const code = error?.code ?? "error";
      resolve({
        ok: false,
        status: xhr.status,
        code,
        message: quotaMessage(code) ?? UPLOAD_MESSAGES[code] ?? error?.message ?? "The upload failed. Try again.",
      });
    };
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

export const ACCEPTED_TYPES = [
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
];
export const ACCEPTED_EXTENSIONS = [".pdf", ".docx"];

/** A client-side check before upload; the API checks again. */
export function fileProblem(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.some((ext) => name.endsWith(ext)) && !ACCEPTED_TYPES.includes(file.type)) {
    return UPLOAD_MESSAGES.unsupported_resume_type ?? "Unsupported file type.";
  }
  if (file.size > 5 * 1024 * 1024) return UPLOAD_MESSAGES.resume_too_large ?? "File too large.";
  if (file.size === 0) return "That file is empty.";
  return null;
}

export type MyProfile = Schemas["ProfileRecord"];

/**
 * The signed-in person's profile, or null when they have none yet. Asks with
 * `optional=true` (204 instead of 404), so a new person's screens log no failed
 * request. `failed` is a real error (the API is down, the session ended).
 */
export async function myProfile(): Promise<{ profile: MyProfile | null; failed: boolean; error?: unknown }> {
  const { data, error, response } = await browserApi().GET("/api/people/profile", { params: { query: { optional: true } } });
  if (data) return { profile: data, failed: false };
  if (response.status === 204 || response.status === 404) return { profile: null, failed: false };
  return { profile: null, failed: true, error };
}
