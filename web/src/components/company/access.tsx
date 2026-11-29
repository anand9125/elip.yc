"use client";

import { AlertTriangle, Building2, Clock, Loader2, XCircle } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { when } from "@/components/company/states";
import { NextSteps, WithAside } from "@/components/shell/page";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi } from "@/lib/api/client";
import { accessStage, companyError, type CompanyMe } from "@/lib/api/companies";

export const textareaClass =
  "border-input bg-card placeholder:text-muted-foreground w-full min-w-0 rounded-md border px-3 py-2 text-base focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1";

function StateCard({
  icon: Icon,
  title,
  children,
  testid,
}: {
  icon: typeof Clock;
  title: string;
  children: React.ReactNode;
  testid: string;
}) {
  return (
    <section className="bg-card flex flex-col gap-3 rounded-xl border p-5 sm:p-6" data-testid={testid}>
      <div className="flex items-center gap-3">
        <span aria-hidden className="bg-accent text-accent-foreground grid size-10 shrink-0 place-items-center rounded-full">
          <Icon className="size-5" />
        </span>
        <h2 className="text-lg font-semibold">{title}</h2>
      </div>
      <div className="text-muted-foreground flex flex-col gap-2 text-sm">{children}</div>
    </section>
  );
}

export function RequestAccessForm() {
  const router = useRouter();
  const [name, setName] = React.useState("");
  const [domain, setDomain] = React.useState("");
  const [note, setNote] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    if (!name.trim() || !domain.trim()) {
      setError("Enter the company name and its website domain.");
      return;
    }
    setBusy(true);
    const { error: e } = await browserApi().POST("/api/companies/access-requests", {
      body: { name: name.trim(), domain: domain.trim(), note: note.trim() || null },
    });
    setBusy(false);
    if (e) {
      setError(companyError(e));
      return;
    }
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="bg-card flex flex-col gap-4 rounded-xl border p-5 sm:p-6" data-testid="access-form" noValidate>
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-semibold">Ask for company access</h2>
        <p className="text-muted-foreground text-sm">
          Describe a role in your own words and get a shortlist of people who fit, with the reason for each. We are
          opening access to a few companies at a time, so a person checks every request.
        </p>
      </div>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Company name
        <Input value={name} onChange={(e) => setName(e.target.value)} autoComplete="organization" required />
      </label>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Website domain
        <Input
          value={domain}
          onChange={(e) => setDomain(e.target.value)}
          placeholder="acme.com"
          inputMode="url"
          autoCapitalize="none"
          required
        />
        <span className="text-muted-foreground text-xs font-normal">Colleagues with an address at this domain can be invited.</span>
      </label>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        A note for us <span className="text-muted-foreground font-normal">(optional)</span>
        <textarea
          className={textareaClass}
          rows={3}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Who you hire for, and roughly how many people this year."
        />
      </label>
      {error && (
        <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
          <AlertTriangle className="size-4 shrink-0" /> {error}
        </p>
      )}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <Button type="submit" disabled={busy}>
          {busy && <Loader2 className="animate-spin" />} Ask for access
        </Button>
        <p className="text-muted-foreground text-xs">Have an invitation? Open the link in the email instead.</p>
      </div>
    </form>
  );
}

/** What the company side looks like before an organization is approved. */
const ACCESS_STEPS = [
  "A person reads your request, usually within a working day.",
  "We email you the answer. Approved: your team can describe roles here.",
  "Each role you publish gets a shortlist of people who fit, with the reasons.",
  "You pay one fee only when you hire someone we introduced.",
];

export function AccessScreen({ me }: { me: CompanyMe }) {
  return (
    <WithAside
      aside={
        <>
          <NextSteps steps={ACCESS_STEPS} />
          <p>
            <Link href="/pricing" className="text-primary underline underline-offset-4">
              See the fee terms
            </Link>
          </p>
        </>
      }
    >
      <AccessState me={me} />
    </WithAside>
  );
}

function AccessState({ me }: { me: CompanyMe }) {
  const stage = accessStage(me);
  const org = me.organization;
  if (stage === "none" || !org) return <RequestAccessForm />;
  if (stage === "pending")
    return (
      <StateCard icon={Clock} title="Your request is in" testid="access-pending">
        <p>
          Thanks. We have your request for <strong className="text-foreground">{org.name}</strong> ({org.domain}).
        </p>
        <p>
          We are opening access to a few companies at a time, and a person reads every request. We will email you and
          tell you here when it is approved. There is nothing else to do for now.
        </p>
        <p className="text-xs">Asked on {when(org.created_at)}.</p>
      </StateCard>
    );
  if (stage === "rejected")
    return (
      <StateCard icon={XCircle} title="We can't open access for now" testid="access-rejected">
        <p>
          We looked at the request for <strong className="text-foreground">{org.name}</strong> and could not approve it.
        </p>
        {org.decision_reason && (
          <p className="bg-secondary text-foreground rounded-md p-3" data-testid="reject-reason">
            {org.decision_reason}
          </p>
        )}
        <p>If something has changed, reply to the email we sent and we will look again.</p>
      </StateCard>
    );
  return (
    <StateCard icon={Building2} title="This organization is closed" testid="access-closed">
      <p>{org.name} no longer has company access. Your job search side is unchanged.</p>
    </StateCard>
  );
}

/** `/company/join?token=`: shows the invitation and joins only on a click. */
export function JoinInvitation({ token }: { token: string | null }) {
  const router = useRouter();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(token ? null : "This invitation link is not valid. Ask for a new one.");

  async function join() {
    if (!token) return;
    setBusy(true);
    setError(null);
    const { error: e } = await browserApi().POST("/api/companies/invitations/accept", { body: { token } });
    setBusy(false);
    if (e) {
      setError(companyError(e));
      return;
    }
    router.replace("/company/roles");
    router.refresh();
  }

  return (
    <StateCard icon={Building2} title="Join your team" testid="join">
      <p>A colleague invited you to their organization. Joining lets you see its roles, shortlists and introductions.</p>
      <p>Your own job search stays private: your colleagues never see your profile.</p>
      {error && (
        <p role="alert" className="text-destructive flex items-center gap-2">
          <AlertTriangle className="size-4 shrink-0" /> {error}
        </p>
      )}
      {token && (
        <div>
          <Button onClick={() => void join()} disabled={busy}>
            {busy && <Loader2 className="animate-spin" />} Join the organization
          </Button>
        </div>
      )}
    </StateCard>
  );
}
