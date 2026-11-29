"use client";

import { AlertTriangle, Bell, CheckCheck, Loader2, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { UNREAD_EVENT } from "@/components/notifications/bell";
import { Button } from "@/components/ui/button";
import { browserApi, errorMessage, type Schemas } from "@/lib/api/client";
import { cn } from "@/lib/utils";
import { formatDate } from "@/lib/format";

type Notification = Schemas["NotificationView"];

type DigestPayload = {
  digest_id?: string;
  date?: string;
  count?: number;
  message?: string;
  matches?: Array<{ match_id: string; title?: string; company?: string }>;
};

function changed() {
  window.dispatchEvent(new Event(UNREAD_EVENT));
}

/** Where a notification leads. A digest with matches opens those matches. */
export function notificationHref(n: Notification): string | null {
  // P3-S7: introduction requests open the person's Introductions page; answers open the company's.
  if (n.kind === "introduction_requested") return "/introductions";
  if (n.kind === "introduction_accepted" || n.kind === "introduction_declined") return "/company/introductions";
  // P3-S8: applications. Members' notifications carry the role; the candidate's do not.
  if (n.kind.startsWith("application_")) {
    const p = n.payload as { role_id?: string; application_id?: string };
    if (p.role_id) return `/company/roles/${p.role_id}?tab=applications`;
    return p.application_id ? `/applications#application-${p.application_id}` : "/applications";
  }
  // L4: company access decisions, and admin decisions on refunds and claims.
  if (n.kind.startsWith("organization.")) return "/company";
  if (n.kind === "hire_refund_decided" || n.kind === "prior_contact_claim_decided") return "/company/hires";
  if (n.kind === "match_run_done") return "/matches";
  if (n.kind !== "digest") return null;
  const p = n.payload as DigestPayload;
  const ids = (p.matches ?? []).map((m) => m.match_id).filter(Boolean);
  if (ids.length === 0) return null;
  const query = new URLSearchParams({ digest: p.date ?? "", only: ids.join(",") });
  return `/matches?${query.toString()}`;
}

function describe(n: Notification): { title: string; body: string | null } {
  if (n.kind === "digest") {
    const p = n.payload as DigestPayload;
    const count = p.count ?? p.matches?.length ?? 0;
    const title = count === 0 ? "No matches today" : (p.message ?? `${count} new matches today`);
    const names = (p.matches ?? [])
      .slice(0, 3)
      .map((m) => [m.title, m.company].filter(Boolean).join(" at "))
      .filter(Boolean);
    const body =
      count === 0
        ? "We looked this morning and found nothing new worth your time. We will look again tomorrow."
        : names.join(" · ") + (count > names.length ? ` and ${count - names.length} more` : "");
    return { title, body };
  }
  const { message, role_title, name, reason } = n.payload as { message?: unknown; role_title?: unknown; name?: unknown; reason?: unknown };
  const body =
    n.kind === "introduction_requested" && typeof role_title === "string"
      ? `About their ${role_title} role. Open to answer.`
      : n.kind === "organization.rejected" && typeof reason === "string"
        ? `Reason: ${reason}`
        : null;
  // Older rows written before every kind carried a message (L4).
  const fallback: Record<string, string> = {
    "organization.approved": `${typeof name === "string" ? name : "Your company"} is approved`,
    "organization.rejected": `Company access for ${typeof name === "string" ? name : "your company"} was not approved`,
  };
  return { title: typeof message === "string" ? message : (fallback[n.kind] ?? "Update"), body };
}

function when(iso: string): string {
  return formatDate(iso, true);
}

export function NotificationList() {
  const router = useRouter();
  const [items, setItems] = React.useState<Notification[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    void browserApi()
      .GET("/api/delivery/notifications", { params: { query: { limit: 50 } } })
      .then(({ data, error: e }) => (data ? setItems(data) : setError(errorMessage(e))));
  }, []);

  async function markRead(n: Notification) {
    if (n.read_at) return;
    const now = new Date().toISOString();
    setItems((list) => list?.map((x) => (x.id === n.id ? { ...x, read_at: now } : x)) ?? null);
    await browserApi().POST("/api/delivery/notifications/{notification_id}/read", {
      params: { path: { notification_id: n.id } },
    });
    changed();
  }

  async function markAll() {
    const now = new Date().toISOString();
    setItems((list) => list?.map((x) => ({ ...x, read_at: x.read_at ?? now })) ?? null);
    await browserApi().POST("/api/delivery/notifications/read-all");
    changed();
  }

  if (error)
    return (
      <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
        <AlertTriangle className="size-4" /> {error}
      </p>
    );
  if (!items)
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm" role="status">
        <Loader2 className="size-4 animate-spin" /> Loading…
      </p>
    );
  if (items.length === 0)
    return (
      <div className="mx-auto flex max-w-lg flex-col items-center gap-3 py-10 text-center">
        <span aria-hidden className="bg-accent text-accent-foreground grid size-12 place-items-center rounded-full">
          <Bell className="size-6" />
        </span>
        <h2 className="text-lg font-semibold">No notifications yet</h2>
        <p className="text-muted-foreground text-sm">
          Each morning’s matches will appear here, and in your email if you have it on.
        </p>
      </div>
    );

  const unread = items.filter((n) => !n.read_at).length;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-muted-foreground text-sm" role="status">
          {unread === 0 ? "All read." : `${unread} unread`}
        </p>
        <Button size="sm" variant="outline" onClick={() => void markAll()} disabled={unread === 0}>
          <CheckCheck /> Mark all as read
        </Button>
      </div>
      <ul className="flex flex-col divide-y rounded-2xl border" aria-label="Notifications">
        {items.map((n) => {
          const { title, body } = describe(n);
          const href = notificationHref(n);
          const content = (
            <>
              <span
                aria-hidden
                className={cn("mt-1.5 size-2 shrink-0 rounded-full", n.read_at ? "bg-transparent" : "bg-primary")}
              />
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className={cn("text-sm", !n.read_at && "font-semibold")}>
                  {n.kind === "digest" && <Sparkles className="text-primary mr-1 inline size-3.5 align-[-2px]" aria-hidden />}
                  {title}
                  {!n.read_at && <span className="sr-only"> (unread)</span>}
                </span>
                {body && <span className="text-muted-foreground text-sm break-words">{body}</span>}
                <span className="text-muted-foreground text-xs">{when(n.created_at)}</span>
              </span>
            </>
          );
          return (
            <li key={n.id} className="bg-card flex flex-col gap-2 p-3 sm:flex-row sm:items-start" data-testid="notification">
              {href ? (
                <Link
                  href={href}
                  className="hover:bg-secondary/60 -m-1 flex flex-1 gap-3 rounded-md p-1"
                  onClick={(e) => {
                    e.preventDefault();
                    void markRead(n).finally(() => router.push(href));
                  }}
                >
                  {content}
                </Link>
              ) : (
                <div className="flex flex-1 gap-3">{content}</div>
              )}
              {!n.read_at && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="self-end sm:self-start"
                  onClick={() => void markRead(n)}
                  aria-label={`Mark as read: ${title}`}
                >
                  Mark as read
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      <p className="text-muted-foreground text-xs">
        Change when the morning email comes in{" "}
        <Link href="/settings#digest" className="text-primary underline underline-offset-4">
          Settings
        </Link>
        .
      </p>
    </div>
  );
}
