"use client";

import { Handshake, Mail, Phone, User } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { IntroBadge } from "@/components/company/shortlist";
import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { browserApi } from "@/lib/api/client";
import { anonymousHeader, companyError, type CompanyIntroduction, type RoleView } from "@/lib/api/companies";

type Group = { role: RoleView; intros: CompanyIntroduction[] };

/** Contact details: shown only on an accepted introduction, and only here. */
function Contact({ intro }: { intro: CompanyIntroduction }) {
  if (intro.status !== "accepted" || !intro.contact) return null;
  const c = intro.contact;
  return (
    <div className="bg-success/5 border-success/30 flex flex-col gap-1.5 rounded-lg border p-3 text-sm" data-testid="contact">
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
          <Phone className="size-4" aria-hidden />
          <a className="text-primary underline underline-offset-4" href={`tel:${c.phone.replace(/\s/g, "")}`}>
            {c.phone}
          </a>
        </p>
      )}
      <p className="text-muted-foreground text-xs">
        Introduced on {when(intro.introduced_at ?? intro.decided_at)}. They expect to hear from you; these details are for
        this role only.
      </p>
    </div>
  );
}

function IntroRow({ intro }: { intro: CompanyIntroduction }) {
  const header = intro.profile ? anonymousHeader(intro.profile) : { title: "Account deleted", meta: "" };
  const title = intro.status === "accepted" && intro.contact?.name ? intro.contact.name : header.title;
  return (
    <li className="bg-card flex flex-col gap-3 p-4" data-testid="company-intro">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <p className="font-medium break-words">{title}</p>
          {intro.status === "accepted" && intro.contact?.name ? (
            <p className="text-muted-foreground text-sm">{header.title}</p>
          ) : (
            header.meta && <p className="text-muted-foreground text-sm">{header.meta}</p>
          )}
        </div>
        <IntroBadge intro={intro} />
      </div>
      <p className="text-muted-foreground text-xs">
        Asked {when(intro.requested_at)}
        {intro.status === "requested" && intro.expires_at && ` · ends ${when(intro.expires_at)} without an answer`}
        {intro.status === "declined" && intro.decided_at && ` · declined ${when(intro.decided_at)}`}
      </p>
      {intro.note && <p className="text-sm">Your note: “{intro.note}”</p>}
      <Contact intro={intro} />
      {intro.status === "accepted" && intro.profile && (
        <Link
          href={`/company/hires?introduction=${intro.id}`}
          className="text-primary w-fit text-sm font-medium underline underline-offset-4"
          data-testid="report-hire-link"
        >
          Report a hire
        </Link>
      )}
    </li>
  );
}

export function CompanyIntroductions() {
  const [groups, setGroups] = React.useState<Group[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const load = React.useCallback(async () => {
    setError(null);
    const api = browserApi();
    const roles = await api.GET("/api/companies/roles");
    if (!roles.data) {
      setError(companyError(roles.error));
      return;
    }
    // One call for every role of the organization (P3-S8), grouped here.
    const all = await api.GET("/api/companies/introductions");
    if (!all.data) {
      setError(companyError(all.error));
      return;
    }
    const sorted = [...all.data].sort((a, b) => b.requested_at.localeCompare(a.requested_at));
    const lists = roles.data.items.map((role) => ({ role, intros: sorted.filter((i) => i.role_id === role.id) }));
    setGroups(lists.filter((g) => g.intros.length > 0));
  }, []);

  useLoad(load);

  if (error) return <ErrorNote message={error} onRetry={() => void load()} />;
  if (!groups) return <Loading />;
  if (groups.length === 0)
    return (
      <section className="mx-auto flex max-w-lg flex-col items-center gap-4 py-10 text-center" data-testid="intros-empty">
        <span aria-hidden className="bg-accent text-accent-foreground grid size-12 place-items-center rounded-full">
          <Handshake className="size-6" />
        </span>
        <h2 className="text-lg font-semibold">No introductions yet</h2>
        <p className="text-muted-foreground text-sm">
          Open a role&apos;s shortlist and ask to be introduced to someone. Their answer appears here, and if they say
          yes, so do their name and contact details.
        </p>
        <Link href="/company/roles" className="text-primary text-sm underline underline-offset-4">
          Go to Roles
        </Link>
      </section>
    );

  return (
    <div className="flex flex-col gap-6">
      {groups.map(({ role, intros }) => (
        <section key={role.id} className="flex flex-col gap-2" data-testid="intro-group">
          <h2 className="flex items-center justify-between gap-3 font-semibold">
            <Link href={`/company/roles/${role.id}`} className="hover:underline">
              {role.fields.title || "Untitled role"}
            </Link>
            <span className="text-muted-foreground text-xs font-normal">{intros.length} requested</span>
          </h2>
          <ul className="flex flex-col divide-y overflow-hidden rounded-lg border">
            {intros.map((i) => (
              <IntroRow key={i.id} intro={i} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
