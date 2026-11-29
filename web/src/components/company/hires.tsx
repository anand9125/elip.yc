"use client";

import { FileDown, Loader2, Receipt, Scale, Undo2 } from "lucide-react";
import * as React from "react";

import { ErrorNote, Loading, when, useLoad } from "@/components/company/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi, CSRF_COOKIE, CSRF_HEADER, readCookie, type Schemas } from "@/lib/api/client";
import { anonymousHeader, companyError, type CompanyIntroduction } from "@/lib/api/companies";
import {
  claimDeadline,
  feeHeading,
  feeSteps,
  HIRE_STATUS_LABEL,
  money,
  percent,
  REFUND_REASONS,
  todayIso,
  type Hire,
  type Preview,
  type Terms,
} from "@/lib/company/fees";
import { formatDate } from "@/lib/format";

type Refund = Schemas["RefundOut"];
type Claim = Schemas["ClaimOut"];
type Account = Schemas["AccountOut"];

const fieldClass = "flex flex-col gap-1.5 text-sm font-medium";
const selectClass =
  "border-input bg-card h-10 w-full min-w-0 rounded-md border px-3 text-base sm:text-sm focus-visible:outline-ring focus-visible:outline-2";

function personName(intro: CompanyIntroduction | undefined): string {
  if (!intro) return "Someone";
  if (intro.contact?.name) return intro.contact.name;
  return intro.profile ? anonymousHeader(intro.profile).title : "Account deleted";
}

function TermsBox({ terms }: { terms: Terms }) {
  return (
    <details className="bg-card rounded-xl border p-4 text-sm" data-testid="terms">
      <summary className="cursor-pointer font-medium">How the fee works</summary>
      <ul className="mt-3 flex list-disc flex-col gap-1.5 pl-5">
        <li>
          The fee is {percent(terms.fee_rate)} of the hire&apos;s first-year base salary (base only), raised as an invoice
          when you report the hire. No tax is added.
        </li>
        <li>It is due {terms.invoice_due_days} days after the offer was signed. Payment is by bank transfer.</li>
        <li>
          An introduction carries the fee for {terms.introduction_validity_months} months, for any role at your company.
        </li>
        <li>
          Full refund if the hire resigns, or is let go for performance or conduct, within {terms.refund_window_months}{" "}
          months of starting, and you tell us within {terms.refund_report_days} days of their leaving day. Lay-offs and
          other reasons are not refunded.
        </li>
        <li>
          Already in touch before we introduced you? Claim prior contact within {terms.claim_window_business_days} working
          days of the introduction, for contact in the {terms.prior_contact_months} months before it. An accepted claim
          waives the fee.
        </li>
        <li>Report a hire within {terms.hire_report_days} days of the offer being signed.</li>
      </ul>
    </details>
  );
}

function ReportHire({
  intros,
  terms,
  initial,
  onDone,
}: {
  intros: CompanyIntroduction[];
  terms: Terms;
  initial: string | null;
  onDone: (h: Hire) => void;
}) {
  const [introId, setIntroId] = React.useState(initial && intros.some((i) => i.id === initial) ? initial : (intros[0]?.id ?? ""));
  const [offer, setOffer] = React.useState(todayIso());
  const [start, setStart] = React.useState("");
  const [salary, setSalary] = React.useState("");
  const [currency, setCurrency] = React.useState("INR");
  const [title, setTitle] = React.useState("");
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const body = () => ({
    introduction_id: introId,
    offer_signed_date: offer,
    start_date: start,
    base_salary: Number(salary.replace(/[,\s]/g, "")),
    currency: currency.trim().toUpperCase(),
  });
  const ready = introId && offer && start && Number(salary.replace(/[,\s]/g, "")) > 0 && currency.trim().length === 3;

  async function check() {
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/companies/hires/preview", { body: body() });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setPreview(data);
  }

  async function confirm() {
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/companies/hires", {
      body: { ...body(), hired_role_title: title.trim() || null },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setPreview(null);
    onDone(data);
  }

  if (intros.length === 0)
    return (
      <p className="text-muted-foreground text-sm" data-testid="no-hireable">
        Hires are reported against an accepted introduction or an application. You have none without a hire yet.
      </p>
    );

  const change = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPreview(null);
  };

  return (
    <form
      className="bg-card flex flex-col gap-4 rounded-xl border p-4 sm:p-5"
      data-testid="report-hire"
      onSubmit={(e) => {
        e.preventDefault();
        void (preview ? confirm() : check());
      }}
    >
      <h2 className="font-semibold">Report a hire</h2>
      <label className={fieldClass}>
        Who you hired
        <select className={selectClass} value={introId} onChange={(e) => change(setIntroId)(e.target.value)} name="introduction">
          {intros.map((i) => (
            <option key={i.id} value={i.id}>
              {personName(i)} · introduced {when(i.decided_at ?? i.introduced_at)}
            </option>
          ))}
        </select>
      </label>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className={fieldClass}>
          Offer signed on
          <Input type="date" value={offer} max={todayIso()} onChange={(e) => change(setOffer)(e.target.value)} name="offer" required />
        </label>
        <label className={fieldClass}>
          Start date
          <Input type="date" value={start} onChange={(e) => change(setStart)(e.target.value)} name="start" required />
        </label>
        <label className={fieldClass}>
          First-year base salary
          <Input inputMode="numeric" value={salary} onChange={(e) => change(setSalary)(e.target.value)} name="salary" placeholder="1850000" required />
        </label>
        <label className={fieldClass}>
          Currency
          <Input value={currency} maxLength={3} onChange={(e) => change(setCurrency)(e.target.value.toUpperCase())} name="currency" required />
        </label>
      </div>
      <label className={fieldClass}>
        Job title they were hired for <span className="text-muted-foreground font-normal">(optional, if not the role&apos;s)</span>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} name="title" />
      </label>
      {preview && (
        <div className="bg-secondary/60 flex flex-col gap-2 rounded-2xl border p-3 text-sm" data-testid="fee-preview">
          <p className="text-base font-semibold" data-testid="fee-amount">
            {feeHeading(preview)}
          </p>
          <ul className="flex list-disc flex-col gap-1 pl-5">
            {feeSteps(preview, terms).map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
          {preview.status !== "void" && preview.status !== "waived_prior_contact" && preview.fee_amount > 0 && (
            <p className="text-muted-foreground text-xs">Confirming records the hire and raises the invoice at once.</p>
          )}
        </div>
      )}
      {error && <ErrorNote message={error} />}
      <div className="flex flex-wrap gap-2">
        {preview ? (
          <>
            <Button type="submit" disabled={busy} data-testid="confirm-hire">
              {busy && <Loader2 className="animate-spin" />}{" "}
              {preview.fee_amount > 0 && preview.status !== "void" ? "Confirm the hire and raise the invoice" : "Record the hire"}
            </Button>
            <Button type="button" variant="ghost" onClick={() => setPreview(null)} disabled={busy}>
              Change something
            </Button>
          </>
        ) : (
          <Button type="submit" disabled={busy || !ready} data-testid="check-fee">
            {busy && <Loader2 className="animate-spin" />} Check the fee
          </Button>
        )}
      </div>
    </form>
  );
}

function RefundForm({ hire, terms, onDone }: { hire: Hire; terms: Terms; onDone: (r: Refund) => void }) {
  const [open, setOpen] = React.useState(false);
  const [reason, setReason] = React.useState("resigned");
  const [leftOn, setLeftOn] = React.useState(todayIso());
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function send() {
    setBusy(true);
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/companies/hires/{hire_id}/refunds", {
      params: { path: { hire_id: hire.id } },
      body: { reason: reason as Schemas["RefundIn"]["reason"], left_on: leftOn },
    });
    setBusy(false);
    if (!data) {
      setError(companyError(e));
      return;
    }
    setOpen(false);
    onDone(data);
  }

  if (!open)
    return (
      <Button size="sm" variant="outline" onClick={() => setOpen(true)} data-testid="refund-open">
        <Undo2 /> They left: ask for a refund
      </Button>
    );
  return (
    <div className="bg-secondary/60 flex flex-col gap-3 rounded-2xl border p-3 text-sm" data-testid="refund-form">
      <p>
        A full refund is due when they resign or are let go for performance or conduct on or before{" "}
        <strong>{formatDate(hire.refund_deadline)}</strong>, and you tell us within {terms.refund_report_days} days of their last day.
        We check your request against these rules at once; an admin confirms an eligible one.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className={fieldClass}>
          Why they left
          <select className={selectClass} value={reason} onChange={(e) => setReason(e.target.value)} name="reason">
            {REFUND_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <label className={fieldClass}>
          Their last day
          <Input type="date" value={leftOn} max={todayIso()} onChange={(e) => setLeftOn(e.target.value)} name="left_on" />
        </label>
      </div>
      {error && <ErrorNote message={error} />}
      <div className="flex gap-2">
        <Button size="sm" onClick={() => void send()} disabled={busy || !leftOn} data-testid="refund-send">
          Send the refund request
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function RefundLine({ r }: { r: Refund }) {
  const label = r.status === "pending" ? "Eligible, waiting for an admin" : r.status === "refused" ? "Refused" : r.status === "approved" ? "Refunded" : r.status;
  return (
    <li className="flex flex-col gap-1 text-sm" data-testid="refund" data-status={r.status}>
      <span className="flex flex-wrap items-center gap-2">
        <Badge variant={r.status === "refused" || r.status === "rejected" ? "destructive" : "secondary"}>{label}</Badge>
        <span className="text-muted-foreground text-xs">
          Left {r.left_on} ({REFUND_REASONS.find((x) => x.value === r.reason)?.label ?? r.reason}), asked {r.reported_on}
        </span>
      </span>
      {r.refusal && <span data-testid="refund-refusal">{r.refusal}</span>}
      {r.decision_reason && <span className="text-muted-foreground">Admin: {r.decision_reason}</span>}
    </li>
  );
}

function HireCard({ hire, name, terms }: { hire: Hire; name: string; terms: Terms }) {
  const [refunds, setRefunds] = React.useState<Refund[]>([]);
  const load = React.useCallback(async () => {
    const { data } = await browserApi().GET("/api/companies/hires/{hire_id}/refunds", { params: { path: { hire_id: hire.id } } });
    if (data) setRefunds(data);
  }, [hire.id]);
  useLoad(load);
  const canRefund = (hire.status === "invoiced" || hire.status === "paid") && !refunds.some((r) => r.status === "pending");
  return (
    <li className="bg-card flex flex-col gap-3 p-4" data-testid="hire" data-hire={hire.id}>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <p className="font-medium break-words">{hire.anonymised ? "Account deleted" : name}</p>
          <p className="text-muted-foreground text-sm">{hire.hired_role_title || hire.role_title || "Role"}</p>
        </div>
        <Badge variant={hire.status === "paid" ? "success" : hire.status === "invoiced" ? "default" : "secondary"} data-testid="hire-status">
          {HIRE_STATUS_LABEL[hire.status] ?? hire.status}
        </Badge>
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
        <div>
          <dt className="text-muted-foreground text-xs">Fee</dt>
          <dd data-testid="hire-fee">{money(hire.fee_amount, hire.currency)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground text-xs">Offer signed</dt>
          <dd>{formatDate(hire.offer_signed_date)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground text-xs">Starts</dt>
          <dd>{formatDate(hire.start_date)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground text-xs">Refund window ends</dt>
          <dd>{hire.refund_deadline ? formatDate(hire.refund_deadline) : "—"}</dd>
        </div>
      </dl>
      {hire.closed_reason && <p className="text-muted-foreground text-sm">{hire.closed_reason}</p>}
      {hire.invoice && (
        <div className="flex flex-col gap-1 rounded-2xl border p-3 text-sm sm:flex-row sm:items-center sm:justify-between" data-testid="invoice">
          <span>
            Invoice <strong data-testid="invoice-number">{hire.invoice.number}</strong> · {money(hire.invoice.amount, hire.invoice.currency)} ·
            issued {formatDate(hire.invoice.issued_on)} · <span data-testid="invoice-due">due {formatDate(hire.invoice.due_on)}</span>
            {hire.paid_on && ` · paid ${formatDate(hire.paid_on)}`}
          </span>
          <a
            href={`/api/companies/hires/${hire.id}/invoice.pdf`}
            className="text-primary flex w-fit items-center gap-1 font-medium underline underline-offset-4"
            data-testid="invoice-pdf"
            download
          >
            <FileDown className="size-4" aria-hidden /> PDF
          </a>
        </div>
      )}
      {refunds.length > 0 && <ul className="flex flex-col gap-2">{refunds.map((r) => <RefundLine key={r.id} r={r} />)}</ul>}
      {canRefund && hire.refund_deadline && <RefundForm hire={hire} terms={terms} onDone={(r) => setRefunds((all) => [r, ...all])} />}
    </li>
  );
}

function ClaimForm({ intros, terms, onDone }: { intros: CompanyIntroduction[]; terms: Terms; onDone: (c: Claim) => void }) {
  const [introId, setIntroId] = React.useState(intros[0]?.id ?? "");
  const [kind, setKind] = React.useState("applied");
  const [contactOn, setContactOn] = React.useState("");
  const [text, setText] = React.useState("");
  const [file, setFile] = React.useState<File | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const intro = intros.find((i) => i.id === introId);
  const introducedOn = (intro?.decided_at ?? intro?.introduced_at ?? "").slice(0, 10);
  const deadline = introducedOn ? claimDeadline(introducedOn, terms) : null;
  const closed = deadline ? todayIso() > deadline : false;

  async function send() {
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.set("introduction_id", introId);
    form.set("kind", kind);
    form.set("contact_on", contactOn);
    if (text.trim()) form.set("evidence_text", text.trim());
    if (file) form.set("evidence_file", file);
    const headers: Record<string, string> = {};
    const token = readCookie(CSRF_COOKIE, document.cookie);
    if (token) headers[CSRF_HEADER] = token;
    const res = await fetch("/api/companies/hires/claims", { method: "POST", body: form, headers, credentials: "same-origin" });
    setBusy(false);
    const json = (await res.json().catch(() => null)) as unknown;
    if (!res.ok) {
      setError(companyError(json));
      return;
    }
    onDone(json as Claim);
    setText("");
    setFile(null);
  }

  if (intros.length === 0) return null;
  return (
    <div className="bg-card flex flex-col gap-3 rounded-xl border p-4 text-sm" data-testid="claim-form">
      <h3 className="flex items-center gap-2 font-semibold">
        <Scale className="size-4" aria-hidden /> Already in touch before the introduction?
      </h3>
      <p>
        If this person applied to you, or you discussed this role with them, in the {terms.prior_contact_months} months
        before we introduced you, file a prior-contact claim within {terms.claim_window_business_days} working days of the
        introduction. Add evidence (a note, a file, or both). An admin decides; an accepted claim means no fee for this
        person.
      </p>
      <label className={fieldClass}>
        Introduction
        <select className={selectClass} value={introId} onChange={(e) => setIntroId(e.target.value)}>
          {intros.map((i) => (
            <option key={i.id} value={i.id}>
              {personName(i)} · introduced {when(i.decided_at ?? i.introduced_at)}
            </option>
          ))}
        </select>
      </label>
      {deadline && (
        <p className={closed ? "text-destructive" : "text-muted-foreground"} data-testid="claim-deadline">
          {closed ? `The window closed on ${formatDate(deadline)}.` : `File by ${formatDate(deadline)}.`}
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <label className={fieldClass}>
          What happened
          <select className={selectClass} value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="applied">They applied to us</option>
            <option value="role_discussed">We discussed this role with them</option>
          </select>
        </label>
        <label className={fieldClass}>
          When
          <Input type="date" value={contactOn} max={introducedOn || undefined} onChange={(e) => setContactOn(e.target.value)} />
        </label>
      </div>
      <label className={fieldClass}>
        Evidence
        <textarea
          className="border-input bg-card w-full rounded-md border px-3 py-2 text-base sm:text-sm"
          rows={3}
          maxLength={5000}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. Applied through our careers page on 2 Oct; ATS reference 4411."
        />
      </label>
      <label className={fieldClass}>
        A file <span className="text-muted-foreground font-normal">(optional, up to 5 MB)</span>
        <input type="file" className="text-sm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </label>
      {error && <ErrorNote message={error} />}
      <Button size="sm" className="w-fit" onClick={() => void send()} disabled={busy || closed || !contactOn || (!text.trim() && !file)}>
        File the claim
      </Button>
    </div>
  );
}

export function HiresScreen({ initialIntroduction }: { initialIntroduction: string | null }) {
  const [terms, setTerms] = React.useState<Terms | null>(null);
  const [hires, setHires] = React.useState<Hire[] | null>(null);
  const [intros, setIntros] = React.useState<CompanyIntroduction[]>([]);
  const [claims, setClaims] = React.useState<Claim[]>([]);
  const [account, setAccount] = React.useState<Account | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const load = React.useCallback(async () => {
    setError(null);
    const api = browserApi();
    const [t, h, i, c, a] = await Promise.all([
      api.GET("/api/companies/hires/terms"),
      api.GET("/api/companies/hires"),
      api.GET("/api/companies/introductions"),
      api.GET("/api/companies/hires/claims"),
      api.GET("/api/companies/hires/account"),
    ]);
    if (!t.data || !h.data) {
      setError(companyError(t.error ?? h.error));
      return;
    }
    setTerms(t.data);
    setHires(h.data);
    setIntros(i.data ?? []);
    setClaims(c.data ?? []);
    setAccount(a.data ?? null);
  }, []);
  useLoad(load);

  if (error) return <ErrorNote message={error} onRetry={() => void load()} />;
  if (!terms || !hires) return <Loading />;

  const byIntro = new Map(intros.map((i) => [i.id, i]));
  const accepted = intros.filter((i) => i.status === "accepted" && i.profile);
  const hireable = accepted.filter((i) => !hires.some((h) => h.introduction_id === i.id));

  return (
    <div className="grid items-start gap-8 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:gap-10">
      <div className="flex min-w-0 flex-col gap-6">
      <TermsBox terms={terms} />
      <ReportHire
        key={hireable.map((i) => i.id).join()}
        intros={hireable}
        terms={terms}
        initial={initialIntroduction}
        onDone={() => void load()}
      />
      <section className="flex flex-col gap-2" aria-label="Hires">
        <h2 className="font-semibold">Hires</h2>
        {hires.length === 0 ? (
          <div className="text-muted-foreground flex items-center gap-2 text-sm" data-testid="hires-empty">
            <Receipt className="size-4" aria-hidden /> No hires reported yet. Each one you report shows here with its invoice.
          </div>
        ) : (
          <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border">
            {hires.map((h) => (
              <HireCard key={h.id} hire={h} name={personName(h.introduction_id ? byIntro.get(h.introduction_id) : undefined)} terms={terms} />
            ))}
          </ul>
        )}
      </section>
      </div>
      <div className="flex min-w-0 flex-col gap-6">
      <ClaimForm intros={accepted} terms={terms} onDone={(c) => setClaims((all) => [c, ...all])} />
      {claims.length > 0 && (
        <section className="flex flex-col gap-2" aria-label="Claims" data-testid="claims">
          <h2 className="font-semibold">Prior-contact claims</h2>
          <ul className="flex flex-col divide-y overflow-hidden rounded-2xl border text-sm">
            {claims.map((c) => (
              <li key={c.id} className="bg-card flex flex-wrap items-center gap-2 p-3">
                <Badge variant={c.status === "accepted" ? "success" : c.status === "rejected" ? "destructive" : "secondary"}>{c.status}</Badge>
                <span>
                  {personName(byIntro.get(c.introduction_id))} · {c.kind === "applied" ? "applied" : "role discussed"} on {formatDate(c.contact_on)} · filed{" "}
                  {formatDate(c.filed_on)}
                </span>
                {c.decision_reason && <span className="text-muted-foreground">Admin: {c.decision_reason}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {account && (
        <section className="flex flex-col gap-2" aria-label="Balance" data-testid="balance">
          <h2 className="font-semibold">Balance and history</h2>
          {account.balances.length === 0 ? (
            <p className="text-muted-foreground text-sm">Nothing billed yet.</p>
          ) : (
            <ul className="grid gap-2 sm:grid-cols-2">
              {account.balances.map((b) => (
                <li key={b.currency} className="bg-card rounded-2xl border p-3 text-sm">
                  <p className="font-medium">{b.currency}</p>
                  <p>Billed {money(b.billed, b.currency)} · paid {money(b.paid, b.currency)}</p>
                  <p className={b.outstanding > 0 ? "font-medium" : "text-muted-foreground"} data-testid="outstanding">
                    Outstanding {money(b.outstanding, b.currency)}
                  </p>
                </li>
              ))}
            </ul>
          )}
          {account.ledger.length > 0 && (
            <div className="overflow-x-auto rounded-2xl border">
              <table className="w-full text-sm">
                <thead className="bg-secondary/60 text-left text-xs">
                  <tr>
                    <th className="px-3 py-2 font-medium">Date</th>
                    <th className="px-3 py-2 font-medium">What</th>
                    <th className="px-3 py-2 text-right font-medium">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {account.ledger.map((l) => (
                    <tr key={l.id}>
                      <td className="px-3 py-2 whitespace-nowrap">{formatDate(l.occurred_on)}</td>
                      <td className="px-3 py-2">{l.note ?? l.kind}</td>
                      <td className="px-3 py-2 text-right whitespace-nowrap">{money(l.amount, l.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
      </div>
    </div>
  );
}
