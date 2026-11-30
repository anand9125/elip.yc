"use client";

import { Briefcase, ChevronRight, Plus } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { browserApi } from "@/lib/api/client";
import { companyError, ROLE_STATUS_LABEL, type RoleStatus, type RoleView } from "@/lib/api/companies";
import { cn } from "@/lib/utils";

export function StatusBadge({ status }: { status: RoleStatus }) {
  const variant = status === "open" ? "success" : status === "closed" ? "outline" : "secondary";
  return (
    <Badge variant={variant} data-testid="role-status">
      {ROLE_STATUS_LABEL[status]}
    </Badge>
  );
}

export function RolesList() {
  const [roles, setRoles] = React.useState<RoleView[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const load = React.useCallback(() => {
    setError(null);
    void browserApi()
      .GET("/api/companies/roles")
      .then(({ data, error: e }) => (data ? setRoles(data.items) : setError(companyError(e))));
  }, []);
  useLoad(load);

  if (error) return <ErrorNote message={error} onRetry={load} />;
  if (!roles) return <Loading />;

  const newButton = (
    <Link href="/company/roles/new" className={cn(buttonVariants(), "w-full sm:w-auto")}>
      <Plus /> New role
    </Link>
  );

  if (roles.length === 0)
    return (
      <section className="mx-auto flex max-w-lg flex-col items-center gap-4 py-10 text-center" data-testid="roles-empty">
        <span aria-hidden className="bg-accent text-accent-foreground grid size-12 place-items-center rounded-full">
          <Briefcase className="size-6" />
        </span>
        <h2 className="text-lg font-semibold">No roles yet</h2>
        <p className="text-muted-foreground text-sm">
          Answer a few questions about the role, or paste a job description. Once you publish it we build a shortlist
          of people who fit.
        </p>
        <div className="flex flex-col items-center gap-2 sm:flex-row">
          <Link href="/hire" className={cn(buttonVariants(), "w-full sm:w-auto")} data-testid="guided-role">
            Answer a few questions
          </Link>
          <Link href="/company/roles/new" className={cn(buttonVariants({ variant: "outline" }), "w-full sm:w-auto")}>
            <Plus /> New role
          </Link>
        </div>
      </section>
    );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex justify-end">{newButton}</div>
      <ul className="flex flex-col divide-y rounded-2xl border" aria-label="Roles">
        {roles.map((r) => (
          <li key={r.id} className="bg-card first:rounded-t-lg last:rounded-b-lg" data-testid="role-row">
            <Link href={`/company/roles/${r.id}`} className="hover:bg-secondary/60 flex items-center gap-3 p-4">
              <span className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="truncate font-medium">{r.fields.title || "Untitled role"}</span>
                <span className="text-muted-foreground text-xs">Updated {when(r.updated_at)}</span>
              </span>
              <StatusBadge status={r.status} />
              <ChevronRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

const textareaClass =
  "border-input bg-card placeholder:text-muted-foreground w-full min-w-0 rounded-md border px-3 py-2 text-base focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1";

export function NewRoleForm({ onCreated }: { onCreated: (role: RoleView) => void }) {
  const [text, setText] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (text.trim().length < 20) {
      setError("Write a little more: at least a couple of sentences about the role.");
      return;
    }
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/companies/roles", { body: { description: text.trim() } });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    onCreated(data);
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" data-testid="new-role" noValidate>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Describe the role in your own words or paste a job description
        <textarea
          className={textareaClass}
          rows={12}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="We need a senior backend engineer in Bengaluru, hybrid, to own our payments APIs. Python and PostgreSQL. Budget 40–55 lakh."
        />
      </label>
      <p className="text-muted-foreground text-sm">
        We pick out the title, level, location, pay and skills. You check and change every one before anything is
        published. Nothing is shown to anyone yet.
      </p>
      {error && <ErrorNote message={error} />}
      <div>
        <button type="submit" className={cn(buttonVariants(), "w-full sm:w-auto")} disabled={busy}>
          {busy ? "Reading the description…" : "Continue"}
        </button>
      </div>
    </form>
  );
}
