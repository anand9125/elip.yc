"use client";

import { Download, Loader2, Trash2, X } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi, errorMessage, markLeaving, type Schemas } from "@/lib/api/client";
import { cn } from "@/lib/utils";

type DigestSettings = Schemas["DigestSettingsView"];
type Visibility = Schemas["ProfileVisibility"];

/** The signed-in person's profile id: undefined while loading, null when they have none. */
function useProfileId(): string | null | undefined {
  const [id, setId] = React.useState<string | null | undefined>(undefined);
  React.useEffect(() => {
    void browserApi()
      .GET("/api/people/profile")
      .then(({ data }) => setId(data?.id ?? null));
  }, []);
  return id;
}

function NeedsProfile({ what }: { what: string }) {
  return (
    <p className="text-muted-foreground text-sm">
      Add your{" "}
      <Link href="/resume" className="text-primary underline underline-offset-4">
        resume
      </Link>{" "}
      first. {what}
    </p>
  );
}

function Loading() {
  return (
    <p className="text-muted-foreground flex items-center gap-2 text-sm" role="status">
      <Loader2 className="size-4 animate-spin" /> Loading…
    </p>
  );
}

function Saved({ show }: { show: boolean }) {
  return (
    <span role="status" aria-live="polite" className={cn("text-success text-sm", !show && "sr-only")}>
      {show ? "Saved" : ""}
    </span>
  );
}

function useFlash(): [boolean, () => void] {
  const [on, setOn] = React.useState(false);
  const timer = React.useRef<number | undefined>(undefined);
  const flash = React.useCallback(() => {
    setOn(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOn(false), 2000);
  }, []);
  return [on, flash];
}

function Toggle({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50",
        checked ? "bg-primary border-primary" : "bg-secondary",
      )}
    >
      <span
        aria-hidden
        className={cn(
          "bg-card inline-block size-4 rounded-full shadow transition-transform",
          checked ? "translate-x-6" : "translate-x-1",
        )}
      />
    </button>
  );
}

function hourLabel(hour: number): string {
  const suffix = hour < 12 ? "am" : "pm";
  const h = hour % 12 === 0 ? 12 : hour % 12;
  return `${h}:00 ${suffix}`;
}

function timeZones(current: string): string[] {
  let zones: string[] = [];
  try {
    zones = (Intl as unknown as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf?.("timeZone") ?? [];
  } catch {
    zones = [];
  }
  const set = new Set(["UTC", ...zones, current]);
  return [...set].sort((a, b) => (a === "UTC" ? -1 : b === "UTC" ? 1 : a.localeCompare(b)));
}

// --- morning digest ------------------------------------------------------------------------

export function DigestSection() {
  const profileId = useProfileId();
  const [settings, setSettings] = React.useState<DigestSettings | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [saved, flash] = useFlash();

  React.useEffect(() => {
    if (!profileId) return;
    void browserApi()
      .GET("/api/delivery/profiles/{profile_id}/digest/settings", { params: { path: { profile_id: profileId } } })
      .then(({ data, error: e }) => (data ? setSettings(data) : setError(errorMessage(e))));
  }, [profileId]);

  if (profileId === null) return <NeedsProfile what="The morning email lists your new matches." />;
  if (error) return <p role="alert" className="text-destructive text-sm">{error}</p>;
  if (!profileId || !settings) return <Loading />;

  async function save(change: Partial<Pick<DigestSettings, "enabled" | "hour" | "timezone">>) {
    if (!profileId || !settings) return;
    setSettings({ ...settings, ...change });
    const { data, error: e } = await browserApi().PATCH("/api/delivery/profiles/{profile_id}/digest/settings", {
      params: { path: { profile_id: profileId } },
      body: change,
    });
    if (data) {
      setSettings(data);
      setError(null);
      flash();
    } else setError(errorMessage(e, "That could not be saved. Try again."));
  }

  const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (
    <div className="flex flex-col gap-4" data-testid="digest-settings">
      <div className="flex items-center gap-3">
        <Toggle checked={settings.enabled} onChange={(v) => void save({ enabled: v })} label="Morning email" />
        <span className="text-sm">
          {settings.enabled ? "On: we email your new matches each morning." : "Off: no morning email."}
        </span>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1 text-sm">
          <label htmlFor="digest-hour" className="font-medium">
            Time
          </label>
          <select
            id="digest-hour"
            className="border-input bg-card h-11 rounded-md border px-3 text-base disabled:opacity-50"
            value={settings.hour}
            disabled={!settings.enabled}
            onChange={(e) => void save({ hour: Number(e.target.value) })}
          >
            {Array.from({ length: 24 }, (_, h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </div>
        <div className="flex min-w-0 flex-col gap-1 text-sm">
          <label htmlFor="digest-zone" className="font-medium">
            Time zone
          </label>
          <select
            id="digest-zone"
            className="border-input bg-card h-11 w-full min-w-0 rounded-md border px-3 text-base disabled:opacity-50"
            value={settings.timezone}
            disabled={!settings.enabled}
            onChange={(e) => void save({ timezone: e.target.value })}
          >
            {timeZones(settings.timezone).map((z) => (
              <option key={z} value={z}>
                {z.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {settings.enabled && (
          <span className="text-muted-foreground">
            Next email: {new Date(settings.next_due_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}{" "}
            your time.
          </span>
        )}
        {browserZone && browserZone !== settings.timezone && settings.enabled && (
          <Button size="sm" variant="link" className="h-auto px-0" onClick={() => void save({ timezone: browserZone })}>
            Use this device’s time zone ({browserZone.replaceAll("_", " ")})
          </Button>
        )}
        <Saved show={saved} />
      </div>
    </div>
  );
}

// --- profile visibility ---------------------------------------------------------------------

const VISIBILITY: Array<{ value: Visibility; title: string; body: string }> = [
  {
    value: "visible",
    title: "Visible to companies",
    body: "Companies hiring on the platform can find your profile and ask to be introduced. They never see your email or phone until you accept.",
  },
  {
    value: "hidden",
    title: "Hidden",
    body: "No company can find or see your profile. You still get your own matches.",
  },
];

export function VisibilitySection() {
  const profileId = useProfileId();
  const [value, setValue] = React.useState<Visibility | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [saved, flash] = useFlash();

  React.useEffect(() => {
    if (!profileId) return;
    void browserApi()
      .GET("/api/people/profile")
      .then(({ data }) => data && setValue(data.visibility));
  }, [profileId]);

  if (profileId === null) return <NeedsProfile what="Visibility applies to your profile." />;
  if (!profileId || !value) return <Loading />;

  async function choose(next: Visibility) {
    if (!profileId) return;
    setValue(next);
    const { data, error: e } = await browserApi().PUT("/api/people/profiles/{profile_id}/visibility", {
      params: { path: { profile_id: profileId } },
      body: { visibility: next },
    });
    if (data) {
      setValue(data.visibility);
      setError(null);
      flash();
    } else setError(errorMessage(e, "That could not be saved. Try again."));
  }

  return (
    <fieldset className="flex flex-col gap-2" data-testid="visibility">
      <legend className="sr-only">Who can see your profile</legend>
      {VISIBILITY.map((option) => (
        <label
          key={option.value}
          className={cn(
            "flex cursor-pointer gap-3 rounded-lg border p-3 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
            value === option.value ? "border-primary bg-accent/40" : "bg-card",
          )}
        >
          <input
            type="radio"
            name="visibility"
            value={option.value}
            checked={value === option.value}
            onChange={() => void choose(option.value)}
            className="accent-primary mt-1"
          />
          <span className="flex flex-col gap-0.5 text-sm">
            <span className="font-medium">{option.title}</span>
            <span className="text-muted-foreground">{option.body}</span>
          </span>
        </label>
      ))}
      {error && <p role="alert" className="text-destructive text-sm">{error}</p>}
      <Saved show={saved} />
    </fieldset>
  );
}

// --- employer blocks ------------------------------------------------------------------------

export function BlocksSection() {
  const profileId = useProfileId();
  const [domains, setDomains] = React.useState<string[] | null>(null);
  const [draft, setDraft] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    if (!profileId) return;
    void browserApi()
      .GET("/api/people/profiles/{profile_id}/blocks", { params: { path: { profile_id: profileId } } })
      .then(({ data }) => setDomains(data?.domains ?? []));
  }, [profileId]);

  if (profileId === null) return <NeedsProfile what="Blocks hide your profile from the companies you name." />;
  if (!profileId || !domains) return <Loading />;

  async function add(event: React.FormEvent) {
    event.preventDefault();
    const domain = draft.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/.*$/, "");
    if (!domain) return;
    if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(domain)) {
      setError("Enter a company’s web domain, like acme.com.");
      return;
    }
    setBusy(true);
    const { data, error: e } = await browserApi().POST("/api/people/profiles/{profile_id}/blocks", {
      params: { path: { profile_id: profileId! } },
      body: { domain },
    });
    setBusy(false);
    if (data) {
      setDomains(data.domains);
      setDraft("");
      setError(null);
    } else setError(errorMessage(e, "That domain could not be blocked. Try again."));
  }

  async function remove(domain: string) {
    const { data, error: e } = await browserApi().DELETE("/api/people/profiles/{profile_id}/blocks/{domain}", {
      params: { path: { profile_id: profileId!, domain } },
    });
    if (data) setDomains(data.domains);
    else setError(errorMessage(e));
  }

  return (
    <div className="flex flex-col gap-3" data-testid="blocks">
      <form onSubmit={add} className="flex flex-col gap-2 sm:flex-row" aria-label="Block a company">
        <label className="sr-only" htmlFor="block-domain">
          Company domain
        </label>
        <Input
          id="block-domain"
          placeholder="acme.com"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-invalid={error ? true : undefined}
          autoComplete="off"
          inputMode="url"
        />
        <Button type="submit" variant="outline" disabled={busy || !draft.trim()} className="h-11">
          Block
        </Button>
      </form>
      {error && <p role="alert" className="text-destructive text-sm">{error}</p>}
      {domains.length === 0 ? (
        <p className="text-muted-foreground text-sm">No companies blocked.</p>
      ) : (
        <ul className="flex flex-col divide-y rounded-lg border" aria-label="Blocked companies">
          {domains.map((d) => (
            <li key={d} className="bg-card flex items-center justify-between gap-3 px-3 py-2 text-sm" data-testid="blocked-domain">
              <span className="min-w-0 break-all">
                {d} <span className="text-muted-foreground">and its subdomains</span>
              </span>
              <Button size="sm" variant="ghost" aria-label={`Unblock ${d}`} onClick={() => void remove(d)}>
                <X /> Unblock
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// --- your data ------------------------------------------------------------------------------

export function DataSection({ email }: { email: string }) {
  const [exporting, setExporting] = React.useState(false);
  const [exportError, setExportError] = React.useState<string | null>(null);
  const [confirming, setConfirming] = React.useState(false);
  const [typed, setTyped] = React.useState("");
  const [deleting, setDeleting] = React.useState(false);
  const [deleteError, setDeleteError] = React.useState<string | null>(null);
  const confirmRef = React.useRef<HTMLInputElement>(null);

  React.useEffect(() => {
    if (confirming) confirmRef.current?.focus();
  }, [confirming]);

  async function download() {
    setExporting(true);
    setExportError(null);
    try {
      const res = await fetch("/api/account/export", { credentials: "same-origin" });
      if (!res.ok) throw new Error(String(res.status));
      const blob = await res.blob();
      const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? "my-data.json";
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      document.body.append(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch {
      setExportError("The export could not be made. Try again.");
    } finally {
      setExporting(false);
    }
  }

  const matches = typed.trim().toLowerCase() === email.toLowerCase();

  async function remove(event: React.FormEvent) {
    event.preventDefault();
    if (!matches) return;
    setDeleting(true);
    const { data, error } = await browserApi().POST("/api/account/delete", { body: { confirm: typed } });
    if (data) {
      markLeaving();
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign("/sign-in?deleted=1");
      return;
    }
    setDeleting(false);
    setDeleteError(errorMessage(error, "Your account could not be deleted. Try again."));
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">Download your data</h3>
        <p className="text-muted-foreground text-sm">
          One JSON file with everything we hold about you: account, profile, resumes, preferences and their history,
          matches with reasons, feedback, conversations, emails and notifications.
        </p>
        <div>
          <Button variant="outline" onClick={() => void download()} disabled={exporting}>
            {exporting ? <Loader2 className="animate-spin" /> : <Download />}
            {exporting ? "Preparing…" : "Download my data"}
          </Button>
        </div>
        {exportError && <p role="alert" className="text-destructive text-sm">{exportError}</p>}
      </div>

      <div className="border-destructive/30 flex flex-col gap-2 rounded-lg border p-4">
        <h3 className="text-destructive text-sm font-medium">Delete your account</h3>
        <p className="text-muted-foreground text-sm">
          This removes your account, profile, resumes and their files, preferences, matches, conversations and
          notifications, and signs you out everywhere. It cannot be undone. Download your data first if you want a copy.
        </p>
        {!confirming ? (
          <div>
            <Button variant="outline" className="text-destructive" onClick={() => setConfirming(true)}>
              <Trash2 /> Delete my account…
            </Button>
          </div>
        ) : (
          <form onSubmit={remove} className="flex flex-col gap-3" aria-label="Confirm account deletion">
            <label htmlFor="confirm-delete" className="text-sm">
              Type your email, <span className="font-medium break-all">{email}</span>, to confirm.
            </label>
            <Input
              id="confirm-delete"
              ref={confirmRef}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              inputMode="email"
            />
            {deleteError && <p role="alert" className="text-destructive text-sm">{deleteError}</p>}
            <div className="flex flex-wrap gap-2">
              <Button type="submit" variant="destructive" disabled={!matches || deleting}>
                {deleting ? <Loader2 className="animate-spin" /> : <Trash2 />}
                {deleting ? "Deleting…" : "Delete everything"}
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  setConfirming(false);
                  setTyped("");
                  setDeleteError(null);
                }}
              >
                Cancel
              </Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
