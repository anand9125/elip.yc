"use client";

import { Building2, Download, Gauge, Receipt, Rss } from "lucide-react";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi, type Schemas } from "@/lib/api/client";
import { companyError } from "@/lib/api/companies";
import { HIRE_STATUS_LABEL, money, todayIso } from "@/lib/company/fees";
import { formatDate } from "@/lib/format";

type Org = Schemas["AdminOrganizationOut"];
type Hire = Schemas["HireOut"];
type Refund = Schemas["RefundOut"];
type Claim = Schemas["ClaimOut"];
type Spend = Schemas["SpendOut"];
type Ingestion = Schemas["IngestionOut"];

type Result = { error?: unknown } | { data: unknown };

/**
 * One admin action: a button, then a panel that says what will happen (and
 * takes a reason when one is needed) before anything is sent. Every action is
 * written to `audit_log` by the API.
 */
function Confirmed({
  label,
  explain,
  reason,
  extra,
  variant = "outline",
  run,
  onDone,
  testid,
}: {
  label: string;
  explain: string;
  reason?: "required" | "optional";
  extra?: (value: string, set: (v: string) => void) => React.ReactNode;
  variant?: "outline" | "destructive" | "default";
  run: (reason: string, extra: string) => Promise<Result>;
  onDone: () => void;
  testid?: string;
}) {
  const [open, setOpen] = React.useState(false);
  const [text, setText] = React.useState("");
  const [more, setMore] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  if (!open)
    return (
      <Button size="sm" variant={variant} onClick={() => setOpen(true)} data-testid={testid}>
        {label}
      </Button>
    );
  async function go() {
    setBusy(true);
    setError(null);
    const got = await run(text.trim(), more);
    setBusy(false);
    if ("error" in got && got.error) {
      setError(companyError(got.error));
      return;
    }
    setOpen(false);
    setText("");
    onDone();
  }
  return (
    <div className="bg-secondary/60 flex w-full flex-col gap-2 rounded-2xl border p-3 text-sm" data-testid="confirm-panel">
      <p>{explain}</p>
      {extra?.(more, setMore)}
      {reason && (
        <label className="flex flex-col gap-1 text-xs font-medium">
          Reason {reason === "optional" && <span className="text-muted-foreground font-normal">(optional; the company sees it)</span>}
          <Input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} name="reason" />
        </label>
      )}
      {error && <ErrorNote message={error} />}
      <div className="flex gap-2">
        <Button size="sm" variant={variant === "destructive" ? "destructive" : "default"} onClick={() => void go()} disabled={busy || (reason === "required" && !text.trim())} data-testid="confirm-go">
          {label}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

const STATES = ["pending", "approved", "rejected", "closed"] as const;

function Organizations({ onOrgs }: { onOrgs: (o: Org[]) => void }) {
  const [state, setState] = React.useState<(typeof STATES)[number]>("pending");
  const [orgs, setOrgs] = React.useState<Org[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const load = React.useCallback(async () => {
    const api = browserApi();
    // The list answers one state at a time (pending by default); names for every state feed the hires list.
    const lists = await Promise.all(
      STATES.map((st) => api.GET("/api/companies/admin/organizations", { params: { query: { state: st } } })),
    );
    const shown = lists[STATES.indexOf(state)]!;
    if (shown.data) setOrgs(shown.data);
    else setError(companyError(shown.error));
    onOrgs(lists.flatMap((l) => l.data ?? []));
  }, [state, onOrgs]);
  useLoad(load);
  const api = browserApi();
  return (
    <section className="flex flex-col gap-3" aria-labelledby="orgs-h" data-testid="admin-orgs">
      <h2 id="orgs-h" className="flex items-center gap-2 font-semibold">
        <Building2 className="size-4" aria-hidden /> Organizations
      </h2>
      <div role="tablist" aria-label="Organization state" className="flex flex-wrap gap-1">
        {STATES.map((s) => (
          <Button key={s} size="sm" role="tab" aria-selected={state === s} variant={state === s ? "default" : "outline"} onClick={() => setState(s)}>
            {s[0]!.toUpperCase() + s.slice(1)}
          </Button>
        ))}
      </div>
      {error && <ErrorNote message={error} onRetry={() => void load()} />}
      {!orgs ? (
        <Loading />
      ) : orgs.length === 0 ? (
        <p className="text-muted-foreground text-sm">None {state}.</p>
      ) : (
        <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border">
          {orgs.map((o) => (
            <li key={o.id} className="bg-card flex flex-col gap-2 p-4" data-testid="admin-org" data-org={o.name}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-medium break-words">
                  {o.name} <span className="text-muted-foreground font-normal">· {o.domain ?? "no domain"}</span>
                </p>
                <Badge variant={o.state === "approved" ? "success" : o.state === "rejected" ? "destructive" : "secondary"}>{o.state}</Badge>
              </div>
              <p className="text-muted-foreground text-xs">
                Asked {when(o.created_at)}
                {o.note && ` · “${o.note}”`}
                {o.decision_reason && ` · decision: ${o.decision_reason}`}
                {o.allow_any_email_domain && " · any email domain allowed"}
              </p>
              <div className="flex flex-wrap gap-2">
                {o.state !== "approved" && o.state !== "closed" && (
                  <Confirmed
                    label="Approve"
                    variant="default"
                    testid="approve"
                    explain={`${o.name} gets access at once: its members can post roles, see shortlists and ask for introductions. They are emailed.`}
                    reason="optional"
                    run={(reason) =>
                      api.POST("/api/companies/admin/organizations/{organization_id}/approve", {
                        params: { path: { organization_id: o.id } },
                        body: { reason: reason || null },
                      })
                    }
                    onDone={() => void load()}
                  />
                )}
                {o.state === "pending" && (
                  <Confirmed
                    label="Reject"
                    variant="destructive"
                    testid="reject"
                    explain={`${o.name} is told no, with your reason. They can ask again later.`}
                    reason="required"
                    run={(reason) =>
                      api.POST("/api/companies/admin/organizations/{organization_id}/reject", {
                        params: { path: { organization_id: o.id } },
                        body: { reason },
                      })
                    }
                    onDone={() => void load()}
                  />
                )}
                <Confirmed
                  label={o.allow_any_email_domain ? "Only allow its own domain" : "Allow other email domains"}
                  testid="domains"
                  explain={
                    o.allow_any_email_domain
                      ? `Invitations from ${o.name} will again be limited to @${o.domain ?? "its domain"} addresses.`
                      : `${o.name}'s owners may invite people whose email is not @${o.domain ?? "its domain"} (agencies, contractors).`
                  }
                  run={() =>
                    api.PATCH("/api/companies/admin/organizations/{organization_id}", {
                      params: { path: { organization_id: o.id } },
                      body: { allow_any_email_domain: !o.allow_any_email_domain },
                    })
                  }
                  onDone={() => void load()}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Hires({ orgName }: { orgName: (id: string | null | undefined) => string }) {
  const [hires, setHires] = React.useState<Hire[] | null>(null);
  const [refunds, setRefunds] = React.useState<Refund[]>([]);
  const [claims, setClaims] = React.useState<Claim[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const load = React.useCallback(async () => {
    const api = browserApi();
    const [h, r, c] = await Promise.all([
      api.GET("/api/admin/hires"),
      api.GET("/api/admin/hires/refunds", { params: { query: { status: "pending" } } }),
      api.GET("/api/admin/hires/claims"),
    ]);
    if (h.data) setHires(h.data);
    else setError(companyError(h.error));
    setRefunds(r.data ?? []);
    setClaims((c.data ?? []).filter((x) => x.status === "pending"));
  }, []);
  useLoad(load);
  const api = browserApi();
  const hireById = new Map((hires ?? []).map((h) => [h.id, h]));
  return (
    <section className="flex flex-col gap-3" aria-labelledby="hires-h" data-testid="admin-hires">
      <h2 id="hires-h" className="flex items-center gap-2 font-semibold">
        <Receipt className="size-4" aria-hidden /> Hires, refunds and claims
      </h2>
      {error && <ErrorNote message={error} onRetry={() => void load()} />}
      {refunds.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-medium">Refund requests to decide</h3>
          <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border">
            {refunds.map((r) => {
              const h = hireById.get(r.hire_id);
              return (
                <li key={r.id} className="bg-card flex flex-col gap-2 p-3 text-sm" data-testid="admin-refund">
                  <p>
                    {orgName(h?.organization_id)} · {h ? money(h.fee_amount, h.currency) : ""} · left {r.left_on} ({r.reason}), asked {r.reported_on}.
                    The rules found it eligible.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Confirmed
                      label="Refund"
                      variant="default"
                      explain="The fee is refunded in full and the company's balance goes down by it."
                      reason="optional"
                      run={(reason) =>
                        api.POST("/api/admin/hires/refunds/{request_id}/decide", {
                          params: { path: { request_id: r.id } },
                          body: { approve: true, reason: reason || null },
                        })
                      }
                      onDone={() => void load()}
                    />
                    <Confirmed
                      label="Turn down"
                      variant="destructive"
                      explain="The fee stands. The company sees your reason."
                      reason="required"
                      run={(reason) =>
                        api.POST("/api/admin/hires/refunds/{request_id}/decide", {
                          params: { path: { request_id: r.id } },
                          body: { approve: false, reason },
                        })
                      }
                      onDone={() => void load()}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {claims.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-medium">Prior-contact claims to decide</h3>
          <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border">
            {claims.map((c) => (
              <li key={c.id} className="bg-card flex flex-col gap-2 p-3 text-sm" data-testid="admin-claim">
                <p>
                  {orgName(c.organization_id)} says the person {c.kind === "applied" ? "applied to them" : "discussed the role with them"} on{" "}
                  {formatDate(c.contact_on)} (filed {formatDate(c.filed_on)}).
                </p>
                {c.evidence_text && <p className="bg-secondary/50 rounded-md p-2">“{c.evidence_text}”</p>}
                {c.evidence_file_name && (
                  <a
                    href={`/api/admin/hires/claims/${encodeURIComponent(c.id)}/evidence`}
                    download
                    className="text-primary inline-flex w-fit items-center gap-1.5 text-sm underline underline-offset-4"
                    data-testid="claim-evidence"
                  >
                    <Download className="size-4" aria-hidden /> Download the evidence ({c.evidence_file_name})
                  </a>
                )}
                <div className="flex flex-wrap gap-2">
                  <Confirmed
                    label="Accept the claim"
                    variant="default"
                    explain="No fee for hiring this person at this company; a fee already raised is waived."
                    reason="optional"
                    run={(reason) =>
                      api.POST("/api/admin/hires/claims/{claim_id}/decide", {
                        params: { path: { claim_id: c.id } },
                        body: { approve: true, reason: reason || null },
                      })
                    }
                    onDone={() => void load()}
                  />
                  <Confirmed
                    label="Reject the claim"
                    variant="destructive"
                    explain="The introduction stands and carries the fee. The company sees your reason."
                    reason="required"
                    run={(reason) =>
                      api.POST("/api/admin/hires/claims/{claim_id}/decide", {
                        params: { path: { claim_id: c.id } },
                        body: { approve: false, reason },
                      })
                    }
                    onDone={() => void load()}
                  />
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
      {!hires ? (
        <Loading />
      ) : hires.length === 0 ? (
        <p className="text-muted-foreground text-sm">No hires reported yet.</p>
      ) : (
        <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border">
          {hires.map((h) => (
            <li key={h.id} className="bg-card flex flex-col gap-2 p-3 text-sm" data-testid="admin-hire" data-hire={h.id}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p>
                  <span className="font-medium">{orgName(h.organization_id)}</span> · {h.role_title ?? "role"} ·{" "}
                  {money(h.fee_amount, h.currency)}
                  {h.invoice && ` · ${h.invoice.number}, due ${formatDate(h.invoice.due_on)}`}
                  {h.anonymised && " · person deleted"}
                </p>
                <Badge variant={h.status === "paid" ? "success" : "secondary"} data-testid="admin-hire-status">
                  {HIRE_STATUS_LABEL[h.status] ?? h.status}
                </Badge>
              </div>
              <div className="flex flex-wrap gap-2">
                {h.status === "invoiced" && (
                  <Confirmed
                    label="Mark paid"
                    variant="default"
                    testid="mark-paid"
                    explain={`Record that the bank transfer of ${money(h.fee_amount, h.currency)} arrived.`}
                    extra={(v, set) => (
                      <label className="flex flex-col gap-1 text-xs font-medium">
                        Paid on
                        <Input type="date" value={v || todayIso()} max={todayIso()} onChange={(e) => set(e.target.value)} />
                      </label>
                    )}
                    run={(_r, paidOn) =>
                      api.POST("/api/admin/hires/{hire_id}/paid", {
                        params: { path: { hire_id: h.id } },
                        body: { paid_on: paidOn || todayIso() },
                      })
                    }
                    onDone={() => void load()}
                  />
                )}
                {h.status === "invoiced" && (
                  <Confirmed
                    label="Void"
                    variant="destructive"
                    explain="The invoice is cancelled and the fee comes off the company's balance. Use it for a hire reported by mistake."
                    reason="required"
                    run={(reason) =>
                      api.POST("/api/admin/hires/{hire_id}/void", { params: { path: { hire_id: h.id } }, body: { reason } })
                    }
                    onDone={() => void load()}
                  />
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

type SpendRow = Spend["rows"][number];

/** One line per session, biggest first; its purposes one click away. */
function SpendBySession({ rows }: { rows: SpendRow[] }) {
  const sessions = new Map<string, SpendRow[]>();
  for (const r of rows) sessions.set(r.session, [...(sessions.get(r.session) ?? []), r]);
  const total = (list: SpendRow[]) => list.reduce((sum, r) => sum + r.cost_usd, 0);
  const ordered = [...sessions.entries()].sort((x, y) => total(y[1]) - total(x[1]));
  return (
    <ul className="flex flex-col divide-y rounded-2xl border text-sm" data-testid="spend-sessions">
      {ordered.map(([session, list]) => (
        <li key={session} className="bg-card first:rounded-t-lg last:rounded-b-lg">
          <details>
            <summary className="hover:bg-secondary/60 flex cursor-pointer items-center justify-between gap-3 px-3 py-2">
              <span className="font-medium">{session}</span>
              <span className="text-muted-foreground tabular-nums">
                {list.reduce((n, r) => n + r.calls, 0)} calls · ${total(list).toFixed(2)}
              </span>
            </summary>
            <table className="w-full text-sm">
              <caption className="sr-only">Spend of {session} by purpose</caption>
              <thead className="text-muted-foreground text-left text-xs">
                <tr>
                  <th scope="col" className="px-3 py-1.5 font-medium">Purpose</th>
                  <th scope="col" className="px-3 py-1.5 text-right font-medium">Calls</th>
                  <th scope="col" className="px-3 py-1.5 text-right font-medium">USD</th>
                </tr>
              </thead>
              <tbody className="divide-y border-t">
                {list.map((r) => (
                  <tr key={r.purpose}>
                    <td className="px-3 py-1.5 break-all">{r.purpose}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{r.calls}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{r.cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </li>
      ))}
    </ul>
  );
}

function SpendView() {
  const [spend, setSpend] = React.useState<Spend | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const load = React.useCallback(async () => {
    const { data, error: e } = await browserApi().GET("/api/admin/spend");
    if (data) setSpend(data);
    else setError(companyError(e));
  }, []);
  useLoad(load);
  return (
    <section className="flex flex-col gap-3" aria-labelledby="spend-h" data-testid="admin-spend">
      <h2 id="spend-h" className="flex items-center gap-2 font-semibold">
        <Gauge className="size-4" aria-hidden /> OpenAI spend
      </h2>
      {error && <ErrorNote message={error} onRetry={() => void load()} />}
      {!spend ? (
        !error && <Loading />
      ) : (
        <>
          <p className="text-sm" data-testid="spend-total">
            ${spend.total_usd.toFixed(2)} spent of the ${spend.limit_usd.toFixed(2)} limit · ${spend.left_usd.toFixed(2)} left
          </p>
          <SpendBySession rows={spend.rows} />
        </>
      )}
    </section>
  );
}

function IngestionView() {
  const [data, setData] = React.useState<Ingestion | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const load = React.useCallback(async () => {
    const { data: d, error: e } = await browserApi().GET("/api/admin/ingestion");
    if (d) setData(d);
    else setError(companyError(e));
  }, []);
  useLoad(load);
  return (
    <section className="flex flex-col gap-3" aria-labelledby="ingest-h" data-testid="admin-ingestion">
      <h2 id="ingest-h" className="flex items-center gap-2 font-semibold">
        <Rss className="size-4" aria-hidden /> Job ingestion
      </h2>
      {error && <ErrorNote message={error} onRetry={() => void load()} />}
      {!data ? (
        !error && <Loading />
      ) : (
        <>
          <p className="text-sm">
            {data.open_jobs.toLocaleString("en-US")} open jobs · {data.new_last_day} new in the last day · {data.new_last_week} in the last week ·{" "}
            {data.closed_last_week} closed in the last week
          </p>
          <ul className="grid gap-2 sm:grid-cols-2">
            {data.sources.map((s) => (
              <li key={`${s.kind}-${s.status}`} className="bg-card rounded-2xl border p-3 text-sm">
                <span className="font-medium">{s.kind}</span>{" "}
                <Badge variant={s.status === "failing" ? "destructive" : "secondary"}>{s.status}</Badge>
                <span className="text-muted-foreground block text-xs">
                  {s.count} sources · last run {s.last_run_at ? when(s.last_run_at, true) : "never"}
                </span>
              </li>
            ))}
          </ul>
          {data.failing.length > 0 && (
            <details className="text-sm">
              <summary className="cursor-pointer">{data.failing.length} failing sources</summary>
              <ul className="mt-2 flex flex-col gap-1">
                {data.failing.map((f, i) => (
                  <li key={i} className="break-words">
                    {f.kind}/{f.board_token ?? "?"}: <span className="text-muted-foreground">{f.last_error}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

export function AdminConsole() {
  const [orgs, setOrgs] = React.useState<Org[]>([]);
  const names = React.useMemo(() => new Map(orgs.map((o) => [o.id, o.name])), [orgs]);
  const orgName = React.useCallback((id: string | null | undefined) => (id ? (names.get(id) ?? "An organization") : "An organization"), [names]);
  return (
    <div className="grid items-start gap-10 xl:grid-cols-2 xl:gap-x-12">
      <Organizations onOrgs={setOrgs} />
      <Hires orgName={orgName} />
      <SpendView />
      <IngestionView />
    </div>
  );
}
