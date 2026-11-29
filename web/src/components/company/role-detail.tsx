"use client";

import { Check, Loader2, Pencil } from "lucide-react";
import * as React from "react";

import { StatusBadge } from "@/components/company/roles-list";
import { PublicPageLink, RoleApplications } from "@/components/company/applications";
import { Shortlist } from "@/components/company/shortlist";
import { ErrorNote, Loading, useLoad } from "@/components/company/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi } from "@/lib/api/client";
import {
  companyError,
  EMPLOYMENT_TYPES,
  orUnknown,
  parseAmount,
  parseList,
  roleActions,
  salaryText,
  type RoleActionInfo,
  type RoleFields,
  type RoleView,
} from "@/lib/api/companies";
import { CURRENCIES, INDUSTRIES, label, ROLE_TYPES, SENIORITIES, WORK_MODES } from "@/lib/vocab";

const textareaClass =
  "border-input bg-card placeholder:text-muted-foreground w-full min-w-0 rounded-md border px-3 py-2 text-base focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1";
const selectClass =
  "border-input bg-card h-11 w-full min-w-0 rounded-md border px-3 text-base focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1";

type Draft = {
  title: string;
  seniority: string;
  work_mode: string;
  employment_type: string;
  locations: string;
  country_codes: string;
  salary_min: string;
  salary_max: string;
  salary_currency: string;
  role_type: string;
  industry: string;
  skills: string;
  summary: string;
};

function toDraft(f: RoleFields): Draft {
  return {
    title: f.title ?? "",
    seniority: f.seniority ?? "",
    work_mode: f.work_mode ?? "",
    employment_type: f.employment_type ?? "",
    locations: (f.locations ?? []).join(", "),
    country_codes: (f.country_codes ?? []).join(", "),
    salary_min: f.salary_min != null ? String(f.salary_min) : "",
    salary_max: f.salary_max != null ? String(f.salary_max) : "",
    salary_currency: f.salary_currency ?? "",
    role_type: f.role_type ?? "",
    industry: f.industry ?? "",
    skills: (f.skills ?? []).join(", "),
    summary: f.summary ?? "",
  };
}

/** The draft back to the API's shape; empty means unknown (null). */
export function fromDraft(d: Draft): RoleFields {
  const orNull = <T extends string>(v: string) => (v ? (v as T) : null);
  return {
    title: d.title.trim() || null,
    seniority: orNull<NonNullable<RoleFields["seniority"]>>(d.seniority),
    work_mode: orNull<NonNullable<RoleFields["work_mode"]>>(d.work_mode),
    employment_type: orNull<NonNullable<RoleFields["employment_type"]>>(d.employment_type),
    locations: parseList(d.locations),
    country_codes: parseList(d.country_codes).map((c) => c.toUpperCase()),
    salary_min: parseAmount(d.salary_min),
    salary_max: parseAmount(d.salary_max),
    salary_currency: orNull<NonNullable<RoleFields["salary_currency"]>>(d.salary_currency),
    role_type: orNull<NonNullable<RoleFields["role_type"]>>(d.role_type),
    industry: orNull<NonNullable<RoleFields["industry"]>>(d.industry),
    skills: parseList(d.skills),
    summary: d.summary.trim() || null,
  };
}

function Field({ label: text, unknown, children }: { label: string; unknown: boolean; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1.5 text-sm font-medium">
      <span className="flex items-center gap-2">
        {text}
        {unknown && (
          <span className="text-muted-foreground bg-secondary rounded px-1.5 py-0.5 text-[11px] font-normal" data-testid="unknown">
            Unknown
          </span>
        )}
      </span>
      {children}
    </label>
  );
}

function Choice({
  value,
  onChange,
  options,
  name,
}: {
  value: string;
  onChange: (v: string) => void;
  options: readonly string[];
  name: string;
}) {
  return (
    <select className={selectClass} value={value} onChange={(e) => onChange(e.target.value)} aria-label={name}>
      <option value="">Unknown</option>
      {options.map((o) => (
        <option key={o} value={o}>
          {label(o)}
        </option>
      ))}
    </select>
  );
}

function FieldsEditor({ role, onSaved }: { role: RoleView; onSaved: (r: RoleView) => void }) {
  const [draft, setDraft] = React.useState<Draft>(() => toDraft(role.fields));
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [saved, setSaved] = React.useState(false);
  const set = (key: keyof Draft) => (value: string) => {
    setSaved(false);
    setDraft((d) => ({ ...d, [key]: value }));
  };
  const text = (key: keyof Draft) => ({
    value: draft[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement>) => set(key)(e.target.value),
    placeholder: "Unknown",
  });

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().PATCH("/api/companies/roles/{role_id}", {
      params: { path: { role_id: role.id } },
      body: { fields: fromDraft(draft) },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setSaved(true);
    onSaved(data);
  }

  const closed = role.status === "closed";
  return (
    <form onSubmit={save} className="flex flex-col gap-4" data-testid="role-fields" noValidate>
      <fieldset disabled={closed || busy} className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Field label="Title" unknown={!draft.title}>
            <Input {...text("title")} />
          </Field>
        </div>
        <Field label="Seniority" unknown={!draft.seniority}>
          <Choice name="Seniority" value={draft.seniority} onChange={set("seniority")} options={SENIORITIES} />
        </Field>
        <Field label="Work mode" unknown={!draft.work_mode}>
          <Choice name="Work mode" value={draft.work_mode} onChange={set("work_mode")} options={WORK_MODES} />
        </Field>
        <Field label="Employment" unknown={!draft.employment_type}>
          <Choice name="Employment" value={draft.employment_type} onChange={set("employment_type")} options={EMPLOYMENT_TYPES} />
        </Field>
        <Field label="Kind of work" unknown={!draft.role_type}>
          <Choice name="Kind of work" value={draft.role_type} onChange={set("role_type")} options={ROLE_TYPES} />
        </Field>
        <Field label="Industry" unknown={!draft.industry}>
          <Choice name="Industry" value={draft.industry} onChange={set("industry")} options={INDUSTRIES} />
        </Field>
        <Field label="Locations (comma separated)" unknown={!draft.locations.trim()}>
          <Input {...text("locations")} />
        </Field>
        <Field label="Countries (two-letter codes)" unknown={!draft.country_codes.trim()}>
          <Input {...text("country_codes")} />
        </Field>
        <Field label="Pay currency" unknown={!draft.salary_currency}>
          <Choice name="Pay currency" value={draft.salary_currency} onChange={set("salary_currency")} options={CURRENCIES} />
        </Field>
        <Field label="Pay from (per year)" unknown={!draft.salary_min.trim()}>
          <Input {...text("salary_min")} inputMode="numeric" />
        </Field>
        <Field label="Pay up to (per year)" unknown={!draft.salary_max.trim()}>
          <Input {...text("salary_max")} inputMode="numeric" />
        </Field>
        <div className="sm:col-span-2">
          <Field label="Skills (comma separated)" unknown={!draft.skills.trim()}>
            <Input {...text("skills")} />
          </Field>
        </div>
        <div className="sm:col-span-2">
          <Field label="Summary" unknown={!draft.summary.trim()}>
            <textarea
              className={textareaClass}
              rows={3}
              value={draft.summary}
              placeholder="Unknown"
              onChange={(e) => set("summary")(e.target.value)}
            />
          </Field>
        </div>
      </fieldset>
      {error && <ErrorNote message={error} />}
      {!closed && (
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={busy}>
            {busy ? <Loader2 className="animate-spin" /> : <Pencil />} Save details
          </Button>
          {saved && (
            <span className="text-success flex items-center gap-1 text-sm" role="status">
              <Check className="size-4" /> Saved
            </span>
          )}
          {role.status === "open" && (
            <span className="text-muted-foreground text-xs">Saving a live role refreshes its shortlist.</span>
          )}
        </div>
      )}
    </form>
  );
}

function Actions({ role, onChanged }: { role: RoleView; onChanged: (r: RoleView) => void }) {
  const [pending, setPending] = React.useState<RoleActionInfo | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const actions = roleActions(role.status);

  async function run(info: RoleActionInfo) {
    setBusy(true);
    setError(null);
    const path = { params: { path: { role_id: role.id } } };
    const api = browserApi();
    const res =
      info.action === "publish"
        ? await api.POST("/api/companies/roles/{role_id}/publish", path)
        : info.action === "pause"
          ? await api.POST("/api/companies/roles/{role_id}/pause", path)
          : await api.POST("/api/companies/roles/{role_id}/close", path);
    setBusy(false);
    if (!res.data) {
      setError(companyError(res.error));
      return;
    }
    setPending(null);
    onChanged(res.data);
  }

  if (actions.length === 0)
    return <p className="text-muted-foreground text-sm">This role is closed. It stays here for your records.</p>;

  return (
    <div className="flex flex-col gap-3" data-testid="role-actions">
      {!pending && (
        <div className="flex flex-wrap gap-2">
          {actions.map((a) => (
            <Button
              key={a.action}
              variant={a.action === "publish" ? "default" : "outline"}
              onClick={() => setPending(a)}
            >
              {a.label}…
            </Button>
          ))}
        </div>
      )}
      {pending && (
        <div className="bg-secondary/60 flex flex-col gap-3 rounded-lg border p-4" role="group" aria-label={pending.label} data-testid="action-confirm">
          <p className="text-sm">{pending.explain}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant={pending.destructive ? "destructive" : "default"} onClick={() => void run(pending)} disabled={busy}>
              {busy && <Loader2 className="animate-spin" />} {pending.confirm}
            </Button>
            <Button variant="ghost" onClick={() => setPending(null)} disabled={busy}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {error && <ErrorNote message={error} />}
    </div>
  );
}

function Summary({ f }: { f: RoleFields }) {
  const rows: Array<[string, string]> = [
    ["Level", orUnknown(f.seniority ? label(f.seniority) : null)],
    ["Work mode", orUnknown(f.work_mode ? label(f.work_mode) : null)],
    ["Where", orUnknown(f.locations)],
    ["Pay", salaryText(f)],
  ];
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
      {rows.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <dt className="text-muted-foreground text-xs">{k}</dt>
          <dd className={v === "Unknown" ? "text-muted-foreground italic" : "truncate"}>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function RoleDetail({ roleId }: { roleId: string }) {
  const [role, setRole] = React.useState<RoleView | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [tab, setTab] = React.useState<"shortlist" | "applications" | "details">(() => {
    if (typeof window === "undefined") return "shortlist";
    const t = new URLSearchParams(window.location.search).get("tab");
    return t === "applications" || t === "details" ? t : "shortlist";
  });
  const [version, setVersion] = React.useState(0);

  const load = React.useCallback(() => {
    setError(null);
    void browserApi()
      .GET("/api/companies/roles/{role_id}", { params: { path: { role_id: roleId } } })
      .then(({ data, error: e }) => {
        if (data) {
          setRole(data);
          if (data.status === "draft") setTab("details");
        } else setError(companyError(e, "We could not load this role."));
      });
  }, [roleId]);
  useLoad(load);

  if (error) return <ErrorNote message={error} onRetry={load} />;
  if (!role) return <Loading />;

  const changed = (r: RoleView) => {
    setRole(r);
    setVersion((v) => v + 1);
  };

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="min-w-0 text-lg font-semibold break-words" data-testid="role-title">
            {role.fields.title || "Untitled role"}
          </h2>
          <StatusBadge status={role.status} />
        </div>
        <Summary f={role.fields} />
        <Actions role={role} onChanged={changed} />
        <PublicPageLink key={`${role.id}-${role.status}`} role={role} />
      </section>

      <div role="tablist" aria-label="Role" className="flex gap-1 border-b">
        {(
          [
            ["shortlist", "Shortlist"],
            ["applications", "Applications"],
            ["details", "Details"],
          ] as const
        ).map(([key, text]) => (
          <button
            key={key}
            role="tab"
            type="button"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={
              tab === key
                ? "border-primary text-foreground -mb-px border-b-2 px-3 py-2 text-sm font-medium"
                : "text-muted-foreground hover:text-foreground px-3 py-2 text-sm"
            }
          >
            {text}
          </button>
        ))}
      </div>

      {tab === "details" ? (
        <div className="flex flex-col gap-6">
          <p className="text-muted-foreground text-sm">
            These are the details we picked out of your description. Check and change any of them; anything we could not
            find says Unknown.
          </p>
          <FieldsEditor key={role.id} role={role} onSaved={setRole} />
          <details className="text-sm">
            <summary className="text-muted-foreground cursor-pointer">Your original description</summary>
            <p className="bg-secondary/50 mt-2 rounded-md p-3 whitespace-pre-wrap">{role.description}</p>
          </details>
        </div>
      ) : tab === "applications" ? (
        <RoleApplications key={role.id} role={role} />
      ) : (
        <Shortlist key={`${role.id}-${role.status}-${version}`} role={role} />
      )}
    </div>
  );
}
