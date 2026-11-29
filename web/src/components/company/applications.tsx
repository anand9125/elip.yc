"use client";

import { Download, FileText, Inbox, Mail, Phone, User } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { browserApi, type Schemas } from "@/lib/api/client";
import { anonymousHeader, companyError, type RoleView } from "@/lib/api/companies";

export type CompanyApplication = Schemas["CompanyApplication"];
type Review = CompanyApplication["review_status"];

export const REVIEW_LABEL: Record<Review, string> = {
  new: "New",
  reviewing: "Reviewing",
  interview: "Interview",
  rejected: "Not moving forward",
  offer: "Offer",
};

/** What the candidate is told for each status, said before it is set. */
export const REVIEW_TELLS: Record<Exclude<Review, "new">, string> = {
  reviewing: "They are told you are reviewing their application.",
  interview: "They are told you want to interview them. Arrange the time with them directly.",
  rejected: "They are told you are not moving forward. This cannot be undone from here.",
  offer: "They are told you are making an offer. When they sign, report the hire.",
};

const NEXT: Array<Exclude<Review, "new">> = ["reviewing", "interview", "offer", "rejected"];

function ContactBox({ app }: { app: CompanyApplication }) {
  if (!app.contact) return null;
  const c = app.contact;
  return (
    <div className="bg-success/5 border-success/30 flex flex-col gap-1.5 rounded-2xl border p-3 text-sm" data-testid="application-contact">
      {c.name && (
        <p className="flex items-center gap-2 font-medium">
          <User className="size-4" aria-hidden /> {c.name}
        </p>
      )}
      {c.email && (
        <p className="flex min-w-0 items-center gap-2">
          <Mail className="size-4 shrink-0" aria-hidden />
          <a className="text-primary truncate underline underline-offset-4" href={`mailto:${c.email}`}>
            {c.email}
          </a>
        </p>
      )}
      {c.phone && (
        <p className="flex items-center gap-2">
          <Phone className="size-4" aria-hidden /> {c.phone}
        </p>
      )}
      <p className="text-muted-foreground text-xs">They shared these with you when they applied, for this role only.</p>
    </div>
  );
}

function StatusControl({ app, onChanged }: { app: CompanyApplication; onChanged: (a: CompanyApplication) => void }) {
  const [pick, setPick] = React.useState<Exclude<Review, "new"> | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function confirm() {
    if (!pick) return;
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/companies/applications/{application_id}/status", {
      params: { path: { application_id: app.id } },
      body: { status: pick },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setPick(null);
    onChanged(data);
  }

  return (
    <div className="flex flex-col gap-2" data-testid="status-control">
      <p className="text-muted-foreground text-xs">Set the status:</p>
      <div className="flex flex-wrap gap-2">
        {NEXT.map((s) => (
          <Button
            key={s}
            size="sm"
            variant={app.review_status === s ? "default" : "outline"}
            aria-pressed={app.review_status === s}
            disabled={app.review_status === s || app.review_status === "rejected" || busy}
            onClick={() => setPick(s)}
          >
            {REVIEW_LABEL[s]}
          </Button>
        ))}
      </div>
      {pick && (
        <div className="bg-secondary/60 flex flex-col gap-2 rounded-2xl border p-3 text-sm" data-testid="status-confirm">
          <p>{REVIEW_TELLS[pick]}</p>
          <div className="flex gap-2">
            <Button size="sm" onClick={() => void confirm()} disabled={busy}>
              Set to {REVIEW_LABEL[pick]}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setPick(null)} disabled={busy}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {error && <ErrorNote message={error} />}
    </div>
  );
}

function ApplicationRow({ app, onChanged }: { app: CompanyApplication; onChanged: (a: CompanyApplication) => void }) {
  const [opened, setOpened] = React.useState<CompanyApplication | null>(app.contact ? app : null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const shown = opened ?? app;
  const header = shown.profile ? anonymousHeader(shown.profile) : { title: "Profile hidden", meta: "" };

  async function open() {
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().GET("/api/companies/applications/{application_id}", {
      params: { path: { application_id: app.id } },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setOpened(data);
    onChanged(data);
  }

  return (
    <li className="bg-card flex flex-col gap-3 p-4" data-testid="application" data-application={app.id}>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <p className="font-medium break-words">{shown.name ?? header.title}</p>
          <p className="text-muted-foreground text-sm">{shown.name ? header.title : header.meta}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {app.applied_directly && (
            <Badge variant="outline" data-testid="applied-directly">
              Applied directly
            </Badge>
          )}
          <Badge variant={shown.review_status === "offer" ? "success" : "secondary"} data-testid="review-status">
            {REVIEW_LABEL[shown.review_status]}
          </Badge>
        </div>
      </div>
      <p className="text-muted-foreground text-xs">
        Applied {when(app.submitted_at)} with {app.resume_source === "tailored" ? "a resume tailored to this role" : "their resume"}
        {shown.opened_at ? ` · opened ${when(shown.opened_at)}` : " · not opened yet"}
      </p>
      {!opened ? (
        <div className="flex flex-col gap-2">
          <Button size="sm" className="w-fit" onClick={() => void open()} disabled={busy}>
            <FileText /> Open the application
          </Button>
          <p className="text-muted-foreground text-xs">Opening it tells them you have read it, and they can no longer withdraw.</p>
        </div>
      ) : (
        <>
          <ContactBox app={opened} />
          {opened.resume_url && (
            <a
              href={opened.resume_url}
              className="text-primary flex w-fit items-center gap-1.5 text-sm font-medium underline underline-offset-4"
              data-testid="download-resume"
              download
            >
              <Download className="size-4" aria-hidden /> Download the resume they sent{opened.file_name ? ` (${opened.file_name})` : ""}
            </a>
          )}
          <StatusControl
            app={opened}
            onChanged={(a) => {
              setOpened(a);
              onChanged(a);
            }}
          />
          {opened.introduction_id && opened.review_status !== "rejected" && (
            <Link
              href={`/company/hires?introduction=${opened.introduction_id}`}
              className="text-primary w-fit text-sm font-medium underline underline-offset-4"
              data-testid="report-hire-link"
            >
              Report a hire
            </Link>
          )}
        </>
      )}
      {error && <ErrorNote message={error} />}
    </li>
  );
}

export function RoleApplications({ role }: { role: RoleView }) {
  const [items, setItems] = React.useState<CompanyApplication[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const load = React.useCallback(async () => {
    setError(null);
    const { data, error: e } = await browserApi().GET("/api/companies/roles/{role_id}/applications", {
      params: { path: { role_id: role.id } },
    });
    if (data) setItems(data.items);
    else setError(companyError(e, "We could not load the applications."));
  }, [role.id]);
  useLoad(load);

  if (error) return <ErrorNote message={error} onRetry={() => void load()} />;
  if (!items) return <Loading label="Loading applications…" />;
  if (items.length === 0)
    return (
      <div className="mx-auto flex max-w-lg flex-col items-center gap-3 py-8 text-center" data-testid="applications-empty">
        <span aria-hidden className="bg-accent text-accent-foreground grid size-12 place-items-center rounded-full">
          <Inbox className="size-6" />
        </span>
        <h3 className="text-lg font-semibold">No applications yet</h3>
        <p className="text-muted-foreground text-sm">
          {role.status === "open"
            ? "People can apply from your public job page and from their matches. Applications appear here with the resume they chose."
            : "Applications open when the role is published."}
        </p>
      </div>
    );
  return (
    <section className="flex flex-col gap-3" aria-label="Applications" data-testid="applications">
      <p className="text-muted-foreground text-xs">
        Each person agreed to share their resume and contact details with you for this role when they applied.
      </p>
      <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border">
        {items.map((a) => (
          <ApplicationRow key={a.id} app={a} onChanged={(n) => setItems((all) => all?.map((x) => (x.id === n.id ? n : x)) ?? null)} />
        ))}
      </ul>
    </section>
  );
}

/** The role's public page link, once it is published. */
export function PublicPageLink({ role }: { role: RoleView }) {
  const [url, setUrl] = React.useState<{ path: string; url: string } | null>(null);
  const load = React.useCallback(async () => {
    if (role.status === "draft") return;
    const { data } = await browserApi().GET("/api/companies/roles/{role_id}/public-page", {
      params: { path: { role_id: role.id } },
    });
    if (data) setUrl({ path: data.path, url: data.url });
  }, [role.id, role.status]);
  useLoad(load);
  if (!url) return null;
  return (
    <p className="text-sm" data-testid="public-page-link">
      Public job page:{" "}
      <a href={url.path} target="_blank" rel="noreferrer" className="text-primary break-all underline underline-offset-4">
        {url.url}
      </a>
      {role.status !== "open" && <span className="text-muted-foreground"> (shows as closed while the role is not open)</span>}
    </p>
  );
}
