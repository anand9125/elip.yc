"use client";

import { Check, Loader2, Mail, UserMinus, X } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi } from "@/lib/api/client";
import {
  changeRoleRule,
  companyError,
  removeRule,
  type Invitation,
  type Member,
  type Organization,
} from "@/lib/api/companies";

const selectClass =
  "border-input bg-card h-9 rounded-md border px-2 text-sm focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1 disabled:opacity-50";
const textareaClass =
  "border-input bg-card placeholder:text-muted-foreground w-full min-w-0 rounded-md border px-3 py-2 text-base focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1 disabled:opacity-60";

type Props = { organizationId: string; myId: string; myRole: string; domain: string | null };

function Invite({ organizationId, domain, onSent }: { organizationId: string; domain: string | null; onSent: () => void }) {
  const [email, setEmail] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [sent, setSent] = React.useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!email.includes("@")) {
      setError("Enter an email address.");
      return;
    }
    setBusy(true);
    setError(null);
    setSent(null);
    const { data, error: e } = await browserApi().POST("/api/companies/organizations/{organization_id}/invitations", {
      params: { path: { organization_id: organizationId } },
      body: { email: email.trim() },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setSent(data.email);
    setEmail("");
    onSent();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2" data-testid="invite" noValidate>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Invite a colleague by email
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder={domain ? `name@${domain}` : "name@company.com"}
            autoComplete="off"
          />
          <Button type="submit" disabled={busy} className="sm:w-auto">
            {busy ? <Loader2 className="animate-spin" /> : <Mail />} Send invitation
          </Button>
        </div>
      </label>
      <p className="text-muted-foreground text-xs">
        The link works for 7 days{domain ? `, for an address at ${domain}` : ""}. Sending a new one replaces the old link.
      </p>
      {sent && (
        <p className="text-success flex items-center gap-1 text-sm" role="status">
          <Check className="size-4" /> Invitation sent to {sent}.
        </p>
      )}
      {error && <ErrorNote message={error} />}
    </form>
  );
}

function MemberRow({
  member,
  members,
  props,
  onChanged,
}: {
  member: Member;
  members: Member[];
  props: Props;
  onChanged: (left: boolean) => void;
}) {
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [confirming, setConfirming] = React.useState(false);
  const self = member.user_id === props.myId;
  const roleRule = changeRoleRule(member, members, props.myRole);
  const remove = removeRule(member, members, props.myRole, props.myId);
  const reasonId = `reason-${member.user_id}`;

  async function setRole(role: "owner" | "member") {
    setBusy(true);
    setError(null);
    const { error: e } = await browserApi().PATCH("/api/companies/organizations/{organization_id}/members/{user_id}", {
      params: { path: { organization_id: props.organizationId, user_id: member.user_id } },
      body: { role },
    });
    setBusy(false);
    if (e) setError(companyError(e));
    else onChanged(false);
  }

  async function doRemove() {
    setBusy(true);
    setError(null);
    const { error: e } = await browserApi().DELETE("/api/companies/organizations/{organization_id}/members/{user_id}", {
      params: { path: { organization_id: props.organizationId, user_id: member.user_id } },
    });
    setBusy(false);
    if (e) setError(companyError(e));
    else onChanged(self);
  }

  const reason = roleRule.reason ?? remove.reason;
  return (
    <li className="bg-card flex flex-col gap-2 p-4" data-testid="member">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <p className="truncate font-medium">
            {member.email ?? "Unknown"} {self && <span className="text-muted-foreground text-sm font-normal">(you)</span>}
          </p>
          <p className="text-muted-foreground text-xs">Joined {when(member.joined_at)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {props.myRole === "owner" ? (
            <select
              className={selectClass}
              aria-label={`Role for ${member.email ?? "member"}`}
              value={member.role}
              disabled={roleRule.disabled || busy}
              aria-describedby={roleRule.reason ? reasonId : undefined}
              onChange={(e) => void setRole(e.target.value as "owner" | "member")}
            >
              <option value="owner">Owner</option>
              <option value="member">Member</option>
            </select>
          ) : (
            <Badge variant="secondary">{member.role === "owner" ? "Owner" : "Member"}</Badge>
          )}
          {(props.myRole === "owner" || self) && (
            <Button
              size="sm"
              variant="outline"
              disabled={remove.disabled || busy}
              aria-describedby={remove.reason ? reasonId : undefined}
              onClick={() => setConfirming(true)}
            >
              <UserMinus /> {self ? "Leave" : "Remove"}
            </Button>
          )}
        </div>
      </div>
      {reason && (props.myRole === "owner" || self) && (
        <p id={reasonId} className="text-muted-foreground text-xs" data-testid="member-rule">
          {reason}
        </p>
      )}
      {confirming && (
        <div className="bg-secondary/60 flex flex-col gap-2 rounded-md border p-3 text-sm">
          <p>
            {self
              ? "You will lose access to this organization's roles and introductions. Your job search side is unchanged."
              : `${member.email ?? "They"} will lose access to this organization's roles and introductions.`}
          </p>
          <div className="flex gap-2">
            <Button size="sm" variant="destructive" onClick={() => void doRemove()} disabled={busy}>
              {self ? "Leave organization" : "Remove from organization"}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {error && <ErrorNote message={error} />}
    </li>
  );
}

/** An open invitation; an owner can end it, and its link stops working at once. */
function InvitationRow({ invitation, organizationId, onDone }: { invitation: Invitation; organizationId: string; onDone: () => void }) {
  const [confirming, setConfirming] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function revoke() {
    setBusy(true);
    setError(null);
    const { error: e } = await browserApi().DELETE("/api/companies/organizations/{organization_id}/invitations/{invitation_id}", {
      params: { path: { organization_id: organizationId, invitation_id: invitation.id } },
    });
    setBusy(false);
    if (e) setError(companyError(e));
    else onDone();
  }

  return (
    <li className="bg-card flex flex-col gap-2 p-3" data-testid="invitation">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate">{invitation.email}</p>
          <p className="text-muted-foreground text-xs">Link ends {when(invitation.expires_at)}</p>
        </div>
        {!confirming && (
          <Button size="sm" variant="outline" onClick={() => setConfirming(true)}>
            <X /> Cancel invitation
          </Button>
        )}
      </div>
      {confirming && (
        <div className="bg-secondary/60 flex flex-col gap-2 rounded-md border p-3">
          <p>The link in the email to {invitation.email} stops working at once. They are not told. You can invite them again later.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="destructive" onClick={() => void revoke()} disabled={busy}>
              {busy && <Loader2 className="animate-spin" />} Cancel the invitation
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)} disabled={busy}>
              Keep it
            </Button>
          </div>
        </div>
      )}
      {error && <ErrorNote message={error} />}
    </li>
  );
}

export function Team(props: Props) {
  const router = useRouter();
  const [members, setMembers] = React.useState<Member[] | null>(null);
  const [invites, setInvites] = React.useState<Invitation[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const owner = props.myRole === "owner";

  const load = React.useCallback(async () => {
    const api = browserApi();
    const path = { params: { path: { organization_id: props.organizationId } } };
    const [m, i] = await Promise.all([
      api.GET("/api/companies/organizations/{organization_id}/members", path),
      owner ? api.GET("/api/companies/organizations/{organization_id}/invitations", path) : Promise.resolve(null),
    ]);
    if (!m.data) {
      setError(companyError(m.error));
      return;
    }
    setError(null);
    setMembers(m.data);
    if (i?.data) setInvites(i.data);
  }, [props.organizationId, owner]);

  useLoad(load);

  if (error && !members) return <ErrorNote message={error} onRetry={() => void load()} />;
  if (!members) return <Loading />;

  return (
    <div className="grid items-start gap-8 lg:grid-cols-2 lg:gap-10">
      <section className="flex flex-col gap-2">
        <h2 className="font-semibold">People</h2>
        <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border" aria-label="Members">
          {members.map((m) => (
            <MemberRow
              key={m.user_id}
              member={m}
              members={members}
              props={props}
              onChanged={(left) => {
                if (left) {
                  router.replace("/chat");
                  router.refresh();
                } else void load();
              }}
            />
          ))}
        </ul>
        <p className="text-muted-foreground text-xs">
          Owners invite people, change roles and edit the company profile. Members see roles, shortlists and
          introductions and can ask for introductions.
        </p>
      </section>
      <section className="flex flex-col gap-3">
        <h2 className="font-semibold">Invitations</h2>
        {owner ? (
          <>
            <Invite organizationId={props.organizationId} domain={props.domain} onSent={() => void load()} />
            {invites.length > 0 && (
              <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border text-sm" aria-label="Open invitations" data-testid="invitations">
                {invites.map((i) => (
                  <InvitationRow key={i.id} invitation={i} organizationId={props.organizationId} onDone={() => void load()} />
                ))}
              </ul>
            )}
          </>
        ) : (
          <p className="text-muted-foreground text-sm">Only owners can invite people. Ask an owner to invite your colleague.</p>
        )}
      </section>
    </div>
  );
}

export function CompanyProfile({ org, myRole }: { org: Organization; myRole: string }) {
  const router = useRouter();
  const [name, setName] = React.useState(org.name);
  const [description, setDescription] = React.useState(org.description ?? "");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [saved, setSaved] = React.useState(false);
  const owner = myRole === "owner";

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setError("The company needs a name.");
      return;
    }
    setBusy(true);
    setError(null);
    setSaved(false);
    const { error: e } = await browserApi().PATCH("/api/companies/organizations/{organization_id}", {
      params: { path: { organization_id: org.id } },
      body: { name: name.trim(), description: description.trim() || null },
    });
    setBusy(false);
    if (e) {
      setError(companyError(e));
      return;
    }
    setSaved(true);
    router.refresh();
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-4" data-testid="org-profile" noValidate>
      <fieldset disabled={!owner || busy} className="flex flex-col gap-4">
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          Company name
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="flex flex-col gap-1.5 text-sm">
          <span className="font-medium">Website domain</span>
          <p className="text-muted-foreground">{org.domain ?? "Unknown"}</p>
        </div>
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          About the company
          <textarea
            className={textareaClass}
            rows={5}
            maxLength={2000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="What you do, how big the team is, and what it is like to work there."
          />
        </label>
      </fieldset>
      {owner ? (
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={busy}>
            {busy && <Loader2 className="animate-spin" />} Save
          </Button>
          {saved && (
            <span className="text-success flex items-center gap-1 text-sm" role="status">
              <Check className="size-4" /> Saved
            </span>
          )}
        </div>
      ) : (
        <p className="text-muted-foreground text-sm">Only owners can edit the company profile.</p>
      )}
      {error && <ErrorNote message={error} />}
      <p className="text-muted-foreground text-xs">
        Company access approved. Requested on {when(org.created_at)}.
      </p>
    </form>
  );
}
