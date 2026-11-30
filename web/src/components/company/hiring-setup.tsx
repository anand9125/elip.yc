"use client";

import { ArrowLeft, ArrowRight, Check, Loader2, Plus, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Tilt } from "@/components/auth/tilt";
import { Ask, Question, Row, Segmented, Toggle, Value, field, money, primary } from "@/components/resume/onboarding";
import { Brand } from "@/components/shell/brand";
import { browserApi } from "@/lib/api/client";
import { EMPLOYMENT_TYPES, companyError, type RoleFields } from "@/lib/api/companies";
import { cn } from "@/lib/utils";
import { SENIORITIES, WORK_MODES, label } from "@/lib/vocab";

/**
 * The first run on the hiring side, and the guided way to add any role after
 * it. One question at a time on the left; on the right, "the role": the page
 * the shortlist will be built from, filling in as each answer is given.
 *
 * Someone with no organization starts with the company question, which sends
 * the access request. The role questions follow once the organization is
 * approved; a request still waiting for review goes to /company, which says so.
 * The answers are sent as the role's fields, so nothing has to be read back
 * out of free text, and the role is published at the end (or kept as a draft).
 */
type Step = "company" | "role" | "skills" | "place" | "pay";
type WorkMode = (typeof WORK_MODES)[number];
type Seniority = (typeof SENIORITIES)[number];
type Employment = (typeof EMPLOYMENT_TYPES)[number];
type Currency = "INR" | "USD";
type BriefRow = "company" | "role" | "owns" | "skills" | "level" | "works" | "place" | "type" | "pay";

type Answers = {
  company: string;
  domain: string;
  note: string;
  title: string;
  owns: string;
  skills: string[];
  /** What is typed in the must-have box but not added yet; Continue adds it. */
  skillDraft: string;
  seniority: Seniority | null;
  mode: WorkMode | null;
  countries: string[];
  city: string;
  employment: Employment;
  pay: { currency: Currency; period: "year" | "month"; min: number; max: number };
};

const LIT: Record<Step, BriefRow[]> = { company: ["company"], role: ["role", "owns"], skills: ["skills", "level"], place: ["works", "place", "type"], pay: ["pay"] };

/** Where the person can be based. "Anywhere" is no country at all. */
const COUNTRIES = [
  ["IN", "India"],
  ["US", "United States"],
  ["GB", "United Kingdom"],
  ["CA", "Canada"],
  ["DE", "Germany"],
  ["SG", "Singapore"],
  ["AE", "UAE"],
  ["AU", "Australia"],
] as const;
const ANYWHERE = "anywhere";
const countryName = (code: string) => COUNTRIES.find(([c]) => c === code)?.[1] ?? code;

/** The top of the pay sliders and their step, for each currency and period. */
const PAY_RANGE = { INR: { year: [10_000_000, 100_000], month: [800_000, 10_000] }, USD: { year: [400_000, 5_000], month: [35_000, 500] } } as const;
/** Mail hosts that are not a company's own domain, so they are not offered as one. */
const PUBLIC_MAIL = new Set(["gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com", "proton.me", "protonmail.com"]);

const payText = (a: Answers): string => {
  const { min, max, currency, period } = a.pay;
  if (!min && !max) return "";
  const range = min && max ? `${money(min, currency)} to ${money(max, currency)}` : max ? `Up to ${money(max, currency)}` : `From ${money(min, currency)}`;
  return `${range} a ${period}`;
};
const placeText = (a: Answers): string => {
  if (a.countries.includes(ANYWHERE)) return "Anywhere";
  const names = a.countries.map(countryName);
  return [a.city.trim(), names.join(", ")].filter(Boolean).join(" · ");
};

/** The role as fields the matcher reads. Pay is stored per year. */
function toFields(a: Answers): RoleFields {
  const anywhere = a.countries.includes(ANYWHERE);
  const codes = anywhere ? [] : a.countries;
  const city = a.city.trim();
  const yearly = (n: number) => (n ? (a.pay.period === "month" ? n * 12 : n) : null);
  const min = yearly(a.pay.min);
  const max = yearly(a.pay.max);
  return {
    title: a.title.trim(),
    seniority: a.seniority,
    work_mode: a.mode,
    employment_type: a.employment,
    locations: anywhere ? [] : city ? [`${city}, ${countryName(codes[0] ?? "")}`.replace(/, $/, ""), ...codes.slice(1).map(countryName)] : codes.map(countryName),
    country_codes: codes,
    salary_min: min,
    salary_max: max,
    salary_currency: min || max ? a.pay.currency : null,
    role_type: null,
    industry: null,
    skills: a.skills,
    summary: a.owns.trim(),
  };
}

/** The same answers in words: what a candidate reads on the role's page. */
function toDescription(a: Answers): string {
  const lines = [
    a.title.trim(),
    "",
    `What you will own: ${a.owns.trim()}`,
    "",
    `Must have: ${a.skills.join(", ")}.`,
    a.seniority ? `Level: ${label(a.seniority)}.` : null,
    `Work: ${[a.mode ? label(a.mode) : null, placeText(a) || null, label(a.employment)].filter(Boolean).join(", ")}.`,
    payText(a) ? `Pay: ${payText(a)}.` : null,
  ];
  return lines.filter((l) => l !== null).join("\n");
}

/** The must-haves with whatever is still typed in the box added (commas separate several). */
function withDraft(a: Answers): Pick<Answers, "skills" | "skillDraft"> {
  const names = a.skillDraft
    .split(",")
    .map((s) => s.trim())
    .filter((s, i, all) => s && all.findIndex((x) => x.toLowerCase() === s.toLowerCase()) === i && !a.skills.some((x) => x.toLowerCase() === s.toLowerCase()));
  return { skills: [...a.skills, ...names], skillDraft: "" };
}

function missing(step: Step, a: Answers): Record<string, string | undefined> {
  if (step === "company")
    return {
      company: a.company.trim() ? undefined : "Add the company's name to continue.",
      domain: a.domain.trim() ? undefined : "Add the company's website domain to continue.",
    };
  if (step === "role")
    return {
      title: a.title.trim() ? undefined : "Add the role's title to continue.",
      owns: a.owns.trim() ? undefined : "Say what this person will own to continue.",
    };
  if (step === "skills") return { skills: a.skills.length > 0 ? undefined : "Add at least one must-have to continue." };
  if (step === "place")
    return {
      mode: a.mode ? undefined : "Choose how they will work to continue.",
      countries: a.countries.length > 0 ? undefined : "Choose where they can be based to continue.",
    };
  return {};
}

// ---------------------------------------------------------------- the brief

function Brief({ a, step, org }: { a: Answers; step: Step; org: string | null }) {
  const lit = (row: BriefRow) => LIT[step].includes(row);
  const company = org ?? a.company.trim();
  const filled = [Boolean(company), Boolean(a.title.trim()), a.owns.trim().length > 0, a.skills.length > 0, Boolean(a.seniority), Boolean(a.mode), a.countries.length > 0, true, Boolean(payText(a))];
  const done = filled.filter(Boolean).length;
  return (
    <aside aria-label="The role so far" className="bg-secondary relative isolate hidden min-h-0 items-center justify-center overflow-hidden rounded-3xl p-8 [perspective:1400px] lg:flex xl:p-12">
      <svg aria-hidden viewBox="0 0 800 600" className="text-foreground absolute top-1/2 left-1/2 -z-10 w-[64rem] max-w-none -translate-x-1/2 -translate-y-1/2" fill="none">
        <circle cx="300" cy="300" r="250" stroke="currentColor" strokeOpacity="0.09" strokeWidth="1.5" className="transition-transform duration-1000 ease-out" style={{ transform: `translateX(${-90 + done * 10}px)` }} />
        <circle cx="500" cy="300" r="250" stroke="currentColor" strokeOpacity="0.09" strokeWidth="1.5" className="transition-transform duration-1000 ease-out" style={{ transform: `translateX(${90 - done * 10}px)` }} />
      </svg>
      <Tilt className="w-full max-w-md">
        <div className="relative w-full pb-5">
          <div aria-hidden className="bg-card absolute inset-x-8 top-8 bottom-0 rounded-3xl border opacity-60" />
          <div aria-hidden className="bg-card absolute inset-x-4 top-4 bottom-2.5 rounded-3xl border" />
          <div className="note-rise bg-card relative overflow-hidden rounded-3xl border shadow-[0_30px_60px_-36px_rgb(0_0_0/0.35)]" data-testid="role-brief">
            <div className="flex items-start justify-between gap-4 border-b px-6 pt-6 pb-5">
              <div className="min-w-0">
                <p className="text-muted-foreground text-xs font-medium tracking-wide uppercase">The role</p>
                <p className="font-display mt-1.5 text-3xl leading-[1.05] tracking-[-0.02em] text-balance [overflow-wrap:anywhere]">
                  {a.title.trim() ? <Value>{a.title.trim()}</Value> : <span className="text-muted-foreground">Not named yet</span>}
                </p>
              </div>
              <p className="text-muted-foreground mt-1 inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 text-xs">
                <span className="bg-foreground/30 size-1.5 rounded-full" aria-hidden />
                Draft
              </p>
            </div>

            <div className="flex items-center gap-3 border-b px-6 py-3">
              <div className="flex flex-1 gap-1" aria-hidden>
                {filled.map((f, i) => (
                  <span key={i} className={cn("h-1 flex-1 rounded-full transition-colors duration-500", f ? "bg-foreground" : "bg-foreground/12")} style={{ transitionDelay: `${i * 60}ms` }} />
                ))}
              </div>
              <p className="text-muted-foreground shrink-0 text-xs tabular-nums">
                <span className="text-foreground font-medium">{done}</span> of {filled.length} filled
              </p>
            </div>

            <dl className="flex flex-col gap-0.5 px-3 py-3">
              <Row name="Company" n={0} lit={lit("company")} filled={Boolean(company)}>
                <Value>{company}</Value>
              </Row>
              <Row name="Owns" n={1} lit={lit("owns")} filled={a.owns.trim().length > 0}>
                <span className="msg-in line-clamp-3 block font-medium">{a.owns.trim()}</span>
              </Row>
              <Row name="Must have" n={2} lit={lit("skills")} filled={a.skills.length > 0}>
                <span className="flex flex-wrap gap-1.5">
                  {a.skills.slice(0, 6).map((s) => (
                    <span key={s} className="msg-in bg-secondary rounded-md border px-2 py-0.5 text-xs font-medium">
                      {s}
                    </span>
                  ))}
                  {a.skills.length > 6 && <span className="text-muted-foreground px-1 py-0.5 text-xs">and {a.skills.length - 6} more</span>}
                </span>
              </Row>
              <Row name="Level" n={3} lit={lit("level")} filled={Boolean(a.seniority)}>
                <Value>{label(a.seniority)}</Value>
              </Row>
              <Row name="Works" n={4} lit={lit("works")} filled={Boolean(a.mode)}>
                <Value>{label(a.mode)}</Value>
              </Row>
              <Row name="Based in" n={5} lit={lit("place")} filled={a.countries.length > 0}>
                <Value>{placeText(a)}</Value>
              </Row>
              <Row name="Job type" n={6} lit={lit("type")} filled>
                <Value>{label(a.employment)}</Value>
              </Row>
              <Row name="Pay" n={7} lit={lit("pay")} filled={Boolean(payText(a))}>
                <Value>{payText(a)}</Value>
              </Row>
            </dl>

            <div className="bg-secondary/50 text-muted-foreground flex items-center gap-2.5 border-t px-6 py-3.5 text-sm">
              <span className="grid size-5 shrink-0 place-items-center rounded-full border" aria-hidden />
              <span>Nobody sees this role until you publish it.</span>
            </div>
          </div>
        </div>
      </Tilt>
    </aside>
  );
}

// ---------------------------------------------------------------- the questions

type StepProps = { a: Answers; set: (patch: Partial<Answers>) => void; errors: Record<string, string | undefined> };

function CompanyStep({ a, set, errors }: StepProps) {
  return (
    <>
      <Question lead="First, who is" tail="hiring?" help="Tell me the company. Then describe the role and I will find the people who fit, with the reason for each." />
      <Ask id="hs-company" label="Company name" error={errors.company}>
        <input className={field} aria-labelledby="hs-company-l" aria-invalid={errors.company ? true : undefined} value={a.company} onChange={(e) => set({ company: e.target.value })} autoComplete="organization" placeholder="Acme" />
      </Ask>
      <Ask id="hs-domain" label="Website domain" error={errors.domain} hint="Your company's website, for example acme.com. Colleagues with an address there can be invited later.">
        <input className={field} aria-labelledby="hs-domain-l" aria-invalid={errors.domain ? true : undefined} value={a.domain} onChange={(e) => set({ domain: e.target.value })} inputMode="url" autoCapitalize="none" placeholder="acme.com" />
      </Ask>
      <Ask id="hs-note" label="Who you hire for" optional>
        <textarea className={cn(field, "h-auto py-3")} rows={2} aria-labelledby="hs-note-l" value={a.note} onChange={(e) => set({ note: e.target.value })} placeholder="Engineers and designers, about ten people this year." />
      </Ask>
    </>
  );
}

function RoleStep({ a, set, errors }: StepProps) {
  return (
    <>
      <Question lead="Who are you" tail="looking for?" help="The title, and what this person will own. A line or two is enough; say it the way you would to a colleague." />
      <Ask id="hs-title" label="The role's title" error={errors.title}>
        <input className={field} aria-labelledby="hs-title-l" aria-invalid={errors.title ? true : undefined} value={a.title} onChange={(e) => set({ title: e.target.value })} placeholder="Senior Backend Engineer" />
      </Ask>
      <Ask id="hs-owns" label="What they will own" error={errors.owns} hint="The outcome they are responsible for. This is what I weigh each person against.">
        <textarea
          className={cn(field, "h-auto py-3")}
          rows={4}
          aria-labelledby="hs-owns-l"
          aria-invalid={errors.owns ? true : undefined}
          value={a.owns}
          onChange={(e) => set({ owns: e.target.value })}
          placeholder="Our customer-facing APIs: design, reliability and speed, from day one."
        />
      </Ask>
    </>
  );
}

function SkillsStep({ a, set, errors }: StepProps) {
  const skill = a.skillDraft;
  const setSkill = (skillDraft: string) => set({ skillDraft });
  const add = () => set(withDraft(a));
  return (
    <>
      <Question lead="What must they" tail="bring?" help="The skills or experience they need on day one. Leave out the nice-to-haves; they narrow the list for no reason." />
      <Ask id="hs-skills" label="Must-haves" error={errors.skills}>
        <div className="flex gap-2">
          <input
            className={field}
            aria-label="Add a must-have"
            aria-invalid={errors.skills ? true : undefined}
            value={skill}
            onChange={(e) => setSkill(e.target.value)}
            onKeyDown={(e) => {
              // Enter adds it; it does not move to the next question.
              if (e.key === "Enter" && skill.trim()) {
                e.preventDefault();
                add();
              }
            }}
            placeholder="Python, API design, Postgres"
          />
          <button type="button" onClick={add} disabled={!skill.trim()} className="hover:bg-secondary h-13 shrink-0 rounded-2xl border px-5 text-base font-medium transition-colors duration-200 disabled:opacity-50">
            Add
          </button>
        </div>
        <ul className="flex flex-wrap gap-2" data-testid="hs-skills">
          {a.skills.map((s) => (
            <li key={s} className="msg-in bg-secondary inline-flex items-center gap-1 rounded-full border py-1 pr-1 pl-3.5 text-sm font-medium">
              {s}
              <button type="button" aria-label={`Remove ${s}`} onClick={() => set({ skills: a.skills.filter((x) => x !== s) })} className="hover:bg-foreground hover:text-background grid size-7 place-items-center rounded-full transition-colors duration-150">
                <X className="size-3.5" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      </Ask>
      <Ask id="hs-level" label="Level" optional>
        <div className="flex flex-wrap gap-2">
          {SENIORITIES.map((s) => (
            <Toggle key={s} on={a.seniority === s} onClick={() => set({ seniority: a.seniority === s ? null : s })}>
              {label(s)}
            </Toggle>
          ))}
        </div>
      </Ask>
    </>
  );
}

function PlaceStep({ a, set, errors }: StepProps) {
  const anywhere = a.countries.includes(ANYWHERE);
  const toggle = (code: string) => {
    if (code === ANYWHERE) return set({ countries: anywhere ? [] : [ANYWHERE], city: "" });
    const rest = a.countries.filter((c) => c !== ANYWHERE);
    set({ countries: rest.includes(code) ? rest.filter((c) => c !== code) : [...rest, code] });
  };
  return (
    <>
      <Question lead="Where will" tail="they work?" help="People who cannot take the role where it is are left off the list." />
      <Ask id="hs-mode" label="How they will work" error={errors.mode}>
        <div className="flex flex-wrap gap-2">
          {WORK_MODES.map((m) => (
            <Toggle key={m} on={a.mode === m} onClick={() => set({ mode: a.mode === m ? null : m })}>
              {label(m)}
            </Toggle>
          ))}
        </div>
      </Ask>
      <Ask id="hs-countries" label="Where they can be based" error={errors.countries}>
        <div className="flex flex-wrap gap-2">
          {COUNTRIES.map(([code, name]) => (
            <Toggle key={code} on={a.countries.includes(code)} onClick={() => toggle(code)}>
              {name}
            </Toggle>
          ))}
          <Toggle on={anywhere} onClick={() => toggle(ANYWHERE)}>
            Anywhere
          </Toggle>
        </div>
        {!anywhere && a.mode !== "remote" && (
          <input className={field} aria-label="City or office" value={a.city} onChange={(e) => set({ city: e.target.value })} placeholder="City or office, for example Pune" />
        )}
      </Ask>
      <Ask id="hs-type" label="Job type">
        <div className="flex flex-wrap gap-2">
          {EMPLOYMENT_TYPES.map((t) => (
            <Toggle key={t} on={a.employment === t} onClick={() => set({ employment: t })}>
              {label(t)}
            </Toggle>
          ))}
        </div>
      </Ask>
    </>
  );
}

function PaySlider({ name, value, max, step, currency, onChange }: { name: string; value: number; max: number; step: number; currency: Currency; onChange: (n: number) => void }) {
  const at = Math.min(max, value);
  return (
    <div className="flex flex-col gap-2">
      <p className="flex items-baseline justify-between gap-3">
        <span className="text-muted-foreground text-sm">{name}</span>
        <span className={cn("font-display text-4xl tracking-[-0.03em] tabular-nums", at === 0 && "text-muted-foreground")} aria-hidden>
          {at === 0 ? "Not set" : `${money(at, currency)}${at >= max ? "+" : ""}`}
        </span>
      </p>
      <input
        type="range"
        min={0}
        max={max}
        step={step}
        value={at}
        aria-label={name}
        aria-valuetext={at === 0 ? "Not set" : money(at, currency)}
        onChange={(e) => onChange(Number(e.target.value))}
        className="years-range w-full"
        style={{ "--fill": `${(at / max) * 100}%` } as React.CSSProperties}
      />
    </div>
  );
}

function PayStep({ a, set }: StepProps) {
  const pay = a.pay;
  const [max, step] = PAY_RANGE[pay.currency][pay.period];
  return (
    <>
      <Question lead="What does it" tail="pay?" help="A range brings better answers: people say yes faster when they know. Leave it unset if you would rather not say." />
      <Ask id="hs-pay" label="Pay range" optional hint="Shown on the role. People whose floor is above the top of the range are left off the list.">
        <div className="flex flex-wrap gap-2">
          <Segmented
            label="Period"
            value={pay.period}
            options={[
              ["year", "Yearly"],
              ["month", "Monthly"],
            ]}
            onChange={(period) => set({ pay: { ...pay, period, min: 0, max: 0 } })}
          />
          <Segmented
            label="Currency"
            value={pay.currency}
            options={[
              ["INR", "INR"],
              ["USD", "USD"],
            ]}
            onChange={(currency) => set({ pay: { ...pay, currency, min: 0, max: 0 } })}
          />
        </div>
        {/* The top never sits below the bottom: moving one past the other carries it along. */}
        <PaySlider name="From" value={pay.min} max={max} step={step} currency={pay.currency} onChange={(min) => set({ pay: { ...pay, min, max: pay.max && pay.max < min ? min : pay.max } })} />
        <PaySlider name="Up to" value={pay.max} max={max} step={step} currency={pay.currency} onChange={(top) => set({ pay: { ...pay, max: top, min: top && pay.min > top ? top : pay.min } })} />
      </Ask>
    </>
  );
}

// ---------------------------------------------------------------- the setup

export function HiringSetup({ organization, email }: { organization: string | null; email: string }) {
  const router = useRouter();
  // Someone already in an approved organization starts at the role.
  const [org, setOrg] = React.useState(organization);
  const steps = React.useMemo<Step[]>(() => (organization ? ["role", "skills", "place", "pay"] : ["company", "role", "skills", "place", "pay"]), [organization]);
  const [step, setStep] = React.useState<Step>(steps[0]!);
  const [a, setA] = React.useState<Answers>(() => {
    const host = email.split("@")[1]?.toLowerCase() ?? "";
    return { company: "", domain: PUBLIC_MAIL.has(host) ? "" : host, note: "", title: "", owns: "", skills: [], skillDraft: "", seniority: null, mode: null, countries: [], city: "", employment: "full_time", pay: { currency: "INR", period: "year", min: 0, max: 0 } };
  });
  const set = React.useCallback((patch: Partial<Answers>) => setA((x) => ({ ...x, ...patch })), []);
  const [tried, setTried] = React.useState<Step | null>(null);
  const [busy, setBusy] = React.useState<"publish" | "draft" | "company" | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [finale, setFinale] = React.useState(false);
  const [back, setBack] = React.useState(false);
  // The role, once made, so trying again after an error does not make a second one.
  const roleId = React.useRef<string | null>(null);
  const scroller = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
  }, [step]);

  const at = steps.indexOf(step);
  const last = at === steps.length - 1;
  const errors = tried === step ? missing(step, a) : {};
  const go = (to: Step) => {
    setBack(steps.indexOf(to) < at);
    setError(null);
    setStep(to);
  };

  /** The company question sends the access request; the role questions need it approved. */
  async function askForAccess(): Promise<boolean> {
    setBusy("company");
    setError(null);
    const { data, error: e } = await browserApi().POST("/api/companies/access-requests", { body: { name: a.company.trim(), domain: a.domain.trim(), note: a.note.trim() || null } });
    setBusy(null);
    if (!data) {
      // The request must come from an address at the company's own domain.
      const code = (e as { error?: { code?: string } } | null)?.error?.code;
      const host = email.split("@")[1]?.toLowerCase();
      if (code === "email_outside_domain" && host && !PUBLIC_MAIL.has(host)) {
        set({ domain: host });
        setError(`The domain has to match your work email, so I changed it to ${host}. Press Continue again.`);
      } else if (code === "email_outside_domain") setError("Sign in with your work email to ask for this company. The domain has to match your email address.");
      else setError(companyError(e));
      return false;
    }
    if (data.state !== "approved") {
      // A person reads the request first: /company says so and shows the answer when it comes.
      router.push("/company");
      return false;
    }
    setOrg(data.name);
    return true;
  }

  async function finish(publish: boolean) {
    setBusy(publish ? "publish" : "draft");
    setError(null);
    const api = browserApi();
    if (!roleId.current) {
      const made = await api.POST("/api/companies/roles", { body: { description: toDescription(a), fields: toFields(a) } });
      if (!made.data) {
        setBusy(null);
        return setError(companyError(made.error, "The role could not be saved. Try again."));
      }
      roleId.current = made.data.id;
    }
    if (!publish) return router.push(`/company/roles/${roleId.current}`);
    // Published: on to the conversation, which asks for the shortlist by itself.
    const to = `/company/chat/new?role=${encodeURIComponent(a.title.trim())}`;
    const live = await api.POST("/api/companies/roles/{role_id}/publish", { params: { path: { role_id: roleId.current } } });
    if (live.error) {
      setBusy(null);
      return setError(companyError(live.error, "The role is saved as a draft, but could not be published. Try again."));
    }
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return router.push(to);
    router.prefetch(to);
    setFinale(true);
    window.setTimeout(() => router.push(to), 1900);
  }

  async function next() {
    // Something typed but not added still counts: Continue adds it.
    if (step === "skills" && a.skillDraft.trim()) {
      const added = { ...a, ...withDraft(a) };
      setA(added);
      if (added.skills.length > 0) {
        setTried(null);
        return go(steps[at + 1]!);
      }
    }
    if (Object.values(missing(step, a)).some(Boolean)) {
      // Not yet: say what is missing, and say it again (with the shake) on each try.
      setTried(null);
      requestAnimationFrame(() => setTried(step));
      return;
    }
    setTried(null);
    if (step === "company" && !org && !(await askForAccess())) return;
    if (last) void finish(true);
    else go(steps[at + 1]!);
  }

  const props: StepProps = { a, set, errors };
  return (
    <main className="grid min-h-dvh gap-3 p-3 lg:h-dvh lg:grid-cols-[minmax(0,6fr)_minmax(0,5fr)] lg:grid-rows-[minmax(0,1fr)]">
      <div className="flex min-h-0 flex-col">
        <header className="flex items-center justify-between gap-4 px-2 py-2 sm:px-6 sm:py-4">
          <Brand href="/home" />
          <div className="flex items-center gap-5">
            <p className="text-muted-foreground text-sm tabular-nums" aria-live="polite">
              <span className="text-foreground font-medium">{at + 1}</span> of {steps.length}
            </p>
            <Link href={org ? "/company/roles" : "/chat"} className="text-muted-foreground hover:text-foreground inline-flex min-h-11 items-center rounded-sm text-sm font-medium underline-offset-4 transition-colors hover:underline">
              Do this later
            </Link>
          </div>
        </header>
        <div className="bg-border mx-2 h-0.5 overflow-hidden rounded-full sm:mx-6" role="progressbar" aria-label="Setup progress" aria-valuemin={1} aria-valuemax={steps.length} aria-valuenow={at + 1}>
          <div className="bg-foreground h-full rounded-full transition-[width] duration-700 ease-[cubic-bezier(0.16,1,0.3,1)]" style={{ width: `${((at + 1) / steps.length) * 100}%` }} />
        </div>

        <div ref={scroller} className="flex min-h-0 flex-1 justify-center overflow-y-auto px-2 py-8 sm:px-6 lg:items-center">
          <form
            noValidate
            className="flex w-full max-w-xl flex-col gap-9 lg:my-auto"
            data-testid="hiring-setup"
            onSubmit={(e) => {
              e.preventDefault();
              if (!busy) void next();
            }}
          >
            <div key={step} className="stagger steps flex flex-col gap-9" style={{ "--dx": back ? "-2.5rem" : "2.5rem" } as React.CSSProperties}>
              {step === "company" && <CompanyStep {...props} />}
              {step === "role" && <RoleStep {...props} />}
              {step === "skills" && <SkillsStep {...props} />}
              {step === "place" && <PlaceStep {...props} />}
              {step === "pay" && <PayStep {...props} />}
            </div>

            {error && (
              <p role="alert" className="shake flex items-center gap-2 text-sm font-medium" data-testid="hs-error">
                <span className="bg-foreground text-background grid size-5 shrink-0 place-items-center rounded-full text-xs" aria-hidden>
                  !
                </span>
                {error}
              </p>
            )}
            {last && (
              <p className="text-muted-foreground -mb-3 flex items-start gap-2.5 text-sm leading-relaxed">
                <Check className="mt-0.5 size-4 shrink-0" aria-hidden />
                Finding people publishes the role: people looking for this kind of work can see it, and your shortlist is ready in about a minute. Nobody is contacted until you ask for an introduction.
              </p>
            )}
            <div className="flex flex-wrap items-center gap-3">
              {at > 0 && (
                <button type="button" onClick={() => go(steps[at - 1]!)} aria-label="Back" className="hover:bg-secondary grid size-13 shrink-0 place-items-center rounded-full border transition-colors duration-200">
                  <ArrowLeft className="size-5" aria-hidden />
                </button>
              )}
              <button type="submit" disabled={busy !== null} className={primary}>
                {(busy === "publish" || busy === "company") && <Loader2 className="size-4 animate-spin" aria-hidden />}
                {busy === "publish" ? "Publishing" : busy === "company" ? "Checking" : last ? "Find my people" : "Continue"}
                {!busy && <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />}
              </button>
              {last ? (
                <button type="button" disabled={busy !== null} onClick={() => void finish(false)} className="hover:bg-secondary inline-flex h-13 items-center gap-2 rounded-full border px-6 text-base font-medium transition-colors duration-200 disabled:opacity-60">
                  {busy === "draft" ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Plus className="size-4" aria-hidden />}
                  Save as a draft
                </button>
              ) : (
                <span className="text-muted-foreground hidden text-sm sm:block">or press Enter</span>
              )}
            </div>
          </form>
        </div>
      </div>

      <Brief a={a} step={step} org={org} />

      {finale && (
        <div role="status" className="curtain bg-foreground text-background fixed inset-0 z-50 grid place-items-center px-6 text-center" data-testid="hs-finale">
          <p className="rise font-display text-[clamp(2.75rem,8vw,7rem)] leading-[0.96] tracking-[-0.03em] text-balance">
            {["Finding", "your"].map((w, i) => (
              <React.Fragment key={w}>
                <span style={{ "--i": i + 5 } as React.CSSProperties}>{w}</span>{" "}
              </React.Fragment>
            ))}
            <em className="rise">
              {["people", "now."].map((w, i) => (
                <React.Fragment key={w}>
                  <span style={{ "--i": i + 7 } as React.CSSProperties}>{w}</span>{" "}
                </React.Fragment>
              ))}
            </em>
          </p>
        </div>
      )}
    </main>
  );
}
