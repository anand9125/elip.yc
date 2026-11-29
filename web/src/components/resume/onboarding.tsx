"use client";

import { ArrowRight, Check, ChevronLeft, Loader2, Plus, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { AuthPanel } from "@/components/auth/auth-panel";
import { browserApi, errorMessage } from "@/lib/api/client";
import type { ProfileData } from "@/lib/api/people";
import { cn } from "@/lib/utils";
import { SENIORITIES, WORK_MODES, label } from "@/lib/vocab";
import { describe } from "@/components/preferences/preferences-editor";

import { ResumeFlow, clean, toData, type ResumeStage, type ReviewContext } from "./resume-flow";

/**
 * The first run, for someone with no resume yet, in the same frame as
 * sign-in: the picture on one side, one small step on the other, the steps
 * along the bottom. Add the resume; see that it was read and what was found;
 * check the role and skills taken from it, a few things about you, the search
 * and the pay; then on to the first conversation. Every choice is saved to
 * the profile or as a preference the matcher reads (see `finish`).
 * The full profile form stays on the Resume page for later.
 */
const STEPS = ["Create your account", "Add your resume", "Your profile"];

const field = "border-input bg-card focus-visible:outline-ring h-12 w-full min-w-0 rounded-xl border px-3.5 text-base transition-colors focus-visible:outline-2 focus-visible:outline-offset-1";
const fromResume = <span className="text-muted-foreground text-sm font-normal">From your resume</span>;
const primary = "group bg-foreground text-background hover:bg-foreground/85 inline-flex h-13 w-full items-center justify-center gap-2 rounded-full px-7 text-base font-medium transition-[background-color,scale] duration-200 active:scale-[0.98] disabled:opacity-60";

function Stepper({ current }: { current: number }) {
  return (
    <ol className="flex items-center gap-3" aria-label="Setup steps">
      {STEPS.map((text, i) => {
        const done = i < current;
        const now = i === current;
        return (
          <React.Fragment key={text}>
            {i > 0 && <li aria-hidden className={cn("h-px min-w-4 flex-1 transition-colors duration-500", done || now ? "bg-foreground" : "bg-border")} />}
            <li className="flex items-center gap-2 text-sm" aria-current={now ? "step" : undefined}>
              <span
                className={cn(
                  "grid size-7 shrink-0 place-items-center rounded-full border text-xs font-medium tabular-nums transition-colors duration-500",
                  done || now ? "bg-foreground text-background border-foreground" : "text-muted-foreground",
                )}
              >
                {done ? <Check className="size-3.5" aria-hidden /> : i + 1}
              </span>
              <span className={cn(now ? "font-medium" : "sr-only")}>
                {text}
                {done && <span className="sr-only"> (done)</span>}
              </span>
            </li>
          </React.Fragment>
        );
      })}
    </ol>
  );
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Step 2, once the file is in: that it was read, what was found, and the way on. */
function ReadStep({ ctx, onContinue }: { ctx: ReviewContext; onContinue: () => void }) {
  const input = React.useRef<HTMLInputElement>(null);
  const p = ctx.profile as ProfileData;
  const found = [count(p.experiences?.length ?? 0, "role", "roles"), count(p.education?.length ?? 0, "school", "schools"), count(p.skills?.length ?? 0, "skill", "skills")].join(" · ");
  return (
    <div className="stagger flex flex-col gap-5">
      <div className="bg-foreground text-background flex items-center gap-4 rounded-2xl px-5 py-4" data-testid="resume-read">
        <span className="bg-background text-foreground grid size-8 shrink-0 place-items-center rounded-full" aria-hidden>
          <Check className="size-4" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{ctx.resume?.file_name ?? "Your resume"}</span>
          <span className="block text-sm opacity-70">Read. {found}.</span>
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <input
          ref={input}
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          className="sr-only"
          aria-label="Choose a different resume file"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) ctx.replace(file);
            e.target.value = "";
          }}
        />
        <button type="button" onClick={() => input.current?.click()} className="group inline-flex min-h-11 items-center gap-2.5 rounded-full font-medium">
          <span className="group-hover:bg-foreground group-hover:text-background grid size-8 place-items-center rounded-full border transition-colors duration-200" aria-hidden>
            <Plus className="size-4" />
          </span>
          Use a different resume
        </button>
        <span className="text-muted-foreground">PDF or Word (.docx), up to 5 MB</span>
      </div>
      {ctx.replaceError && (
        <p role="alert" className="text-destructive text-sm">
          {ctx.replaceError}
        </p>
      )}

      <button type="button" onClick={onContinue} className={cn(primary, "mt-3")}>
        Continue
        <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
      </button>
    </div>
  );
}

const year = (d?: string | null) => (d ? d.slice(0, 4) : "");

type Step = "read" | "role" | "about" | "search" | "pay";
type WorkMode = (typeof WORK_MODES)[number];

/** "From your resume" until the person changes the value, then "Changed by you". */
function Source({ changed }: { changed: boolean }) {
  return <span className="text-muted-foreground text-sm font-normal">{changed ? "Changed by you" : "From your resume"}</span>;
}

function StepTitle({ title, onBack, backLabel }: { title: string; onBack: () => void; backLabel: string }) {
  return (
    <div className="flex items-center gap-3">
      <button type="button" onClick={onBack} aria-label={backLabel} className="hover:bg-secondary grid size-10 shrink-0 place-items-center rounded-xl border transition-colors duration-200">
        <ChevronLeft className="size-5" aria-hidden />
      </button>
      <h1 className="font-display text-4xl leading-none tracking-[-0.03em] text-balance sm:text-5xl">{title}</h1>
    </div>
  );
}

/** A choice that is on or off: solid with a tick when on, outlined with a plus when off. */
function Toggle({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        "inline-flex min-h-11 items-center gap-2 rounded-xl border px-4 text-sm font-medium transition-[background-color,color,border-color,scale] duration-200 active:scale-[0.96]",
        on ? "bg-foreground text-background border-foreground" : "bg-card hover:bg-secondary border-foreground/20",
      )}
    >
      {on ? <Check className="size-4" aria-hidden /> : <Plus className="size-4" aria-hidden />}
      {children}
    </button>
  );
}

/** Step 3, first part: the title, roles and skills taken from the resume. */
function RoleStep({ draft, update, original, onBack, onContinue }: { draft: ProfileData; update: (patch: Partial<ProfileData>) => void; original: ProfileData; onBack: () => void; onContinue: () => void }) {
  const [skill, setSkill] = React.useState("");
  const [allSkills, setAllSkills] = React.useState(false);
  const skills = draft.skills ?? [];
  const shown = allSkills ? skills : skills.slice(0, 8);
  const roles = draft.experiences ?? [];
  const sameSkills = skills.map((s) => s.name).join("|") === (original.skills ?? []).map((s) => s.name).join("|");

  function addSkill() {
    const name = skill.trim();
    if (name && !skills.some((s) => s.name.toLowerCase() === name.toLowerCase())) update({ skills: [...skills, { name, years: null }] });
    setSkill("");
  }

  return (
    <div className="stagger flex flex-col gap-8">
      <StepTitle title="Your role and skills" onBack={onBack} backLabel="Back to your resume" />

      <label className="flex flex-col gap-3">
        <span className="flex items-baseline gap-2.5 font-medium">
          Current title <Source changed={(draft.current_title ?? "") !== (original.current_title ?? "")} />
        </span>
        <input className={field} value={draft.current_title ?? ""} onChange={(e) => update({ current_title: e.target.value })} placeholder="Backend Engineer" />
      </label>

      {roles.length > 0 && (
        <section aria-labelledby="ob-roles" className="flex flex-col gap-3">
          <h2 id="ob-roles" className="flex items-baseline gap-2.5 font-medium">
            Experience {fromResume}
          </h2>
          <ul className="flex flex-col gap-2">
            {roles.map((r, i) => (
              <li key={i} className="bg-card flex items-center gap-3 rounded-xl border px-3.5 py-3">
                <span aria-hidden className="font-display bg-secondary grid size-9 shrink-0 place-items-center rounded-lg border text-base">
                  {r.company.trim()[0]?.toUpperCase() ?? "?"}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold">{r.title}</span>
                  <span className="text-muted-foreground block truncate text-sm">{r.company}</span>
                </span>
                <span className="text-muted-foreground shrink-0 text-sm tabular-nums">
                  {year(r.start_date)}
                  {(r.start_date || r.is_current || r.end_date) && " to "}
                  {r.is_current ? "now" : year(r.end_date)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="ob-skills" className="flex flex-col gap-3">
        <h2 id="ob-skills" className="flex items-baseline gap-2.5 font-medium">
          Skills <Source changed={!sameSkills} />
        </h2>
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            addSkill();
          }}
        >
          <label htmlFor="ob-skill" className="sr-only">
            Add a skill
          </label>
          <input id="ob-skill" className={field} value={skill} onChange={(e) => setSkill(e.target.value)} placeholder="Add a skill" />
          <button type="submit" disabled={!skill.trim()} className="hover:bg-secondary h-12 shrink-0 rounded-xl border px-4 text-sm font-medium transition-colors duration-200 disabled:opacity-50">
            Add
          </button>
        </form>
        <ul className="flex flex-wrap gap-2" data-testid="ob-skills">
          {shown.map((s) => (
            <li key={s.name} className="msg-in bg-secondary inline-flex items-center gap-1 rounded-lg border py-1 pr-1 pl-3 text-sm">
              {s.name}
              <button
                type="button"
                aria-label={`Remove ${s.name}`}
                onClick={() => update({ skills: skills.filter((x) => x.name !== s.name) })}
                className="hover:bg-foreground hover:text-background grid size-7 place-items-center rounded-md transition-colors duration-150"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </li>
          ))}
          {!allSkills && skills.length > shown.length && (
            <li>
              <button type="button" onClick={() => setAllSkills(true)} className="hover:bg-secondary inline-flex h-9.5 items-center gap-1.5 rounded-lg border border-dashed px-3 text-sm transition-colors duration-200">
                <Plus className="size-3.5" aria-hidden /> {skills.length - shown.length} more
              </button>
            </li>
          )}
          {skills.length === 0 && <li className="text-muted-foreground text-sm">None found. Add the ones you want to be matched on.</li>}
        </ul>
      </section>

      <button type="button" onClick={onContinue} className={primary}>
        Continue
        <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
      </button>
    </div>
  );
}

const MAX_YEARS = 15;

/** Step 3, second part: how experienced, where, and where they like to work. */
function AboutStep({
  draft,
  update,
  original,
  modes,
  setModes,
  onBack,
  onContinue,
}: {
  draft: ProfileData;
  update: (patch: Partial<ProfileData>) => void;
  original: ProfileData;
  modes: WorkMode[];
  setModes: (m: WorkMode[]) => void;
  onBack: () => void;
  onContinue: () => void;
}) {
  const years = draft.years_experience ?? 0;
  const at = Math.min(MAX_YEARS, Math.max(0, Math.round(years)));
  return (
    <div className="stagger flex flex-col gap-9">
      <StepTitle title="About you" onBack={onBack} backLabel="Back to your role and skills" />

      <section aria-labelledby="ob-years" className="flex flex-col gap-3">
        <h2 id="ob-years" className="flex items-baseline gap-2.5 font-medium">
          Experience <Source changed={(draft.years_experience ?? null) !== (original.years_experience ?? null)} />
        </h2>
        <p className="font-display text-3xl tabular-nums" aria-hidden>
          {draft.years_experience == null ? "Not set" : `${at >= MAX_YEARS ? `${MAX_YEARS}+` : at} ${at === 1 ? "year" : "years"}`}
        </p>
        <input
          type="range"
          min={0}
          max={MAX_YEARS}
          step={1}
          value={at}
          aria-label="Years of experience"
          aria-valuetext={`${at >= MAX_YEARS ? `${MAX_YEARS} or more` : at} years`}
          onChange={(e) => update({ years_experience: Number(e.target.value) })}
          className="years-range w-full"
          style={{ "--fill": `${(at / MAX_YEARS) * 100}%` } as React.CSSProperties}
        />
        <div className="text-muted-foreground flex justify-between text-sm tabular-nums" aria-hidden>
          <span>0</span>
          <span>{MAX_YEARS}+</span>
        </div>
      </section>

      <section aria-labelledby="ob-level" className="flex flex-col gap-3">
        <h2 id="ob-level" className="flex items-baseline gap-2.5 font-medium">
          Level <Source changed={(draft.seniority ?? null) !== (original.seniority ?? null)} />
        </h2>
        <div className="flex flex-wrap gap-2">
          {SENIORITIES.map((s) => (
            <Toggle key={s} on={draft.seniority === s} onClick={() => update({ seniority: draft.seniority === s ? null : s })}>
              {label(s)}
            </Toggle>
          ))}
        </div>
      </section>

      <label className="flex flex-col gap-3">
        <span className="flex items-baseline gap-2.5 font-medium">
          Where you live <Source changed={(draft.location ?? "") !== (original.location ?? "")} />
        </span>
        <input className={field} value={draft.location ?? ""} onChange={(e) => update({ location: e.target.value })} autoComplete="address-level2" placeholder="Pune, India" />
      </label>

      <section aria-labelledby="ob-modes" className="flex flex-col gap-3">
        <h2 id="ob-modes" className="font-medium">
          Where you like to work
        </h2>
        <div className="flex flex-wrap gap-2">
          {WORK_MODES.map((m) => (
            <Toggle key={m} on={modes.includes(m)} onClick={() => setModes(modes.includes(m) ? modes.filter((x) => x !== m) : [...modes, m])}>
              {label(m)}
            </Toggle>
          ))}
        </div>
        <p className="text-muted-foreground text-sm leading-relaxed">A preference: it changes the order of your matches. Dealbreakers, which rule a job out, come next in the conversation.</p>
      </section>

      <button type="button" onClick={onContinue} className={primary}>
        Continue
        <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
      </button>
    </div>
  );
}

/** Where the setup ends. */
const AFTER_SETUP = "/chat/new";

const JOB_TYPES = ["Full-time", "Internship", "Part-time", "Contract"];
const STARTS = ["Immediately", "In 15 days", "In 1 month", "In 2 months", "In 3 months", "Later than that"];

/** Step 3, third part: the kind of job, whether companies can find them, and when they can start. */
function SearchStep({
  jobTypes,
  setJobTypes,
  visible,
  setVisible,
  start,
  setStart,
  onBack,
  onContinue,
}: {
  jobTypes: string[];
  setJobTypes: (v: string[]) => void;
  visible: boolean;
  setVisible: (v: boolean) => void;
  start: string | null;
  setStart: (v: string | null) => void;
  onBack: () => void;
  onContinue: () => void;
}) {
  return (
    <div className="stagger flex flex-col gap-9">
      <StepTitle title="Your search" onBack={onBack} backLabel="Back to about you" />

      <section aria-labelledby="ob-types" className="flex flex-col gap-3">
        <h2 id="ob-types" className="font-medium">
          Job type
        </h2>
        <div className="flex flex-wrap gap-2">
          {JOB_TYPES.map((t) => (
            <Toggle key={t} on={jobTypes.includes(t)} onClick={() => setJobTypes(jobTypes.includes(t) ? jobTypes.filter((x) => x !== t) : [...jobTypes, t])}>
              {t}
            </Toggle>
          ))}
        </div>
      </section>

      <section aria-labelledby="ob-find" className="flex flex-col gap-3">
        <h2 id="ob-find" className="font-medium">
          Can companies find you?
        </h2>
        <div className="flex flex-wrap gap-2">
          <Toggle on={visible} onClick={() => setVisible(true)}>
            Yes, show my profile
          </Toggle>
          <Toggle on={!visible} onClick={() => setVisible(false)}>
            No, keep it hidden
          </Toggle>
        </div>
        <p className="text-muted-foreground text-sm leading-relaxed">Either way, your name, email and phone are shared only when you accept an introduction.</p>
      </section>

      <section aria-labelledby="ob-start" className="flex flex-col gap-3">
        <h2 id="ob-start" className="font-medium">
          When can you start?
        </h2>
        <div className="flex flex-wrap gap-2">
          {STARTS.map((t) => (
            <Toggle key={t} on={start === t} onClick={() => setStart(start === t ? null : t)}>
              {t}
            </Toggle>
          ))}
        </div>
      </section>

      <button type="button" onClick={onContinue} className={primary}>
        Continue
        <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
      </button>
    </div>
  );
}

type Pay = { amount: number; period: "year" | "month"; currency: "INR" | "USD" };
/** The top of the slider and its step, for each currency and period. */
const PAY_RANGE = { INR: { year: [10_000_000, 100_000], month: [800_000, 10_000] }, USD: { year: [300_000, 5_000], month: [25_000, 500] } } as const;
const money = (amount: number, currency: Pay["currency"]) => new Intl.NumberFormat(currency === "INR" ? "en-IN" : "en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(amount);

function Segmented<T extends string>({ value, options, onChange, label: name }: { value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={name} className="bg-secondary inline-flex gap-1 rounded-xl border p-1">
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          aria-pressed={value === v}
          onClick={() => onChange(v)}
          className={cn("min-h-9 rounded-lg px-3.5 text-sm font-medium transition-colors duration-200", value === v ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground")}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** Step 3, last part: the least they would take. Saved as a yearly amount. */
function PayStep({ pay, setPay, onBack, onContinue, saving, error }: { pay: Pay; setPay: (p: Pay) => void; onBack: () => void; onContinue: () => void; saving: boolean; error: string | null }) {
  const [max, step] = PAY_RANGE[pay.currency][pay.period];
  const at = Math.min(max, pay.amount);
  return (
    <div className="stagger flex flex-col gap-8">
      <StepTitle title="Your pay" onBack={onBack} backLabel="Back to your search" />
      <p className="text-muted-foreground -mt-3 text-base leading-relaxed">The least you would take. Leave it unset if you would rather not say.</p>

      <div className="flex flex-wrap gap-2">
        <Segmented
          label="Period"
          value={pay.period}
          options={[
            ["year", "Yearly"],
            ["month", "Monthly"],
          ]}
          onChange={(period) => setPay({ ...pay, period, amount: 0 })}
        />
        <Segmented
          label="Currency"
          value={pay.currency}
          options={[
            ["INR", "INR"],
            ["USD", "USD"],
          ]}
          onChange={(currency) => setPay({ ...pay, currency, amount: 0 })}
        />
      </div>

      <div className="flex flex-col gap-3">
        <p className={cn("font-display text-5xl tracking-[-0.02em] tabular-nums", at === 0 && "text-muted-foreground")} aria-hidden>
          {at === 0 ? "Not set" : `${money(at, pay.currency)}${at >= max ? "+" : ""}`}
        </p>
        <input
          type="range"
          min={0}
          max={max}
          step={step}
          value={at}
          aria-label={`The least you would take, per ${pay.period}`}
          aria-valuetext={at === 0 ? "Not set" : `${money(at, pay.currency)} a ${pay.period}`}
          onChange={(e) => setPay({ ...pay, amount: Number(e.target.value) })}
          className="years-range w-full"
          style={{ "--fill": `${(at / max) * 100}%` } as React.CSSProperties}
        />
        <div className="text-muted-foreground flex justify-between text-sm tabular-nums" aria-hidden>
          <span>{money(0, pay.currency)}</span>
          <span>{money(max, pay.currency)}+</span>
        </div>
        <p className="text-muted-foreground text-sm leading-relaxed">A preference: it changes the order of your matches. To rule out anything below it, say so in the conversation that comes next.</p>
      </div>

      <div className="flex flex-col gap-3">
        {error && (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        )}
        <button type="button" onClick={onContinue} disabled={saving} className={primary}>
          {saving ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
          {saving ? "Saving" : "Start my search"}
          {!saving && <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />}
        </button>
        <p className="text-muted-foreground text-center text-sm">
          Everything else we read is on{" "}
          <Link href="/resume" className="text-foreground rounded-sm font-medium underline underline-offset-4">
            your Resume page
          </Link>
          , to correct any time.
        </p>
      </div>
    </div>
  );
}

const sentence = (items: string[]) => (items.length <= 1 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} or ${items.at(-1)}`);

/** Everything after the file is read. It keeps the choices while the person moves back and forth. */
function Review({ ctx, step, setStep }: { ctx: ReviewContext; step: Step; setStep: (s: Step) => void }) {
  const router = useRouter();
  const original = React.useMemo(() => toData(ctx.profile), [ctx.profile]);
  const [draft, setDraft] = React.useState<ProfileData>(original);
  const [modes, setModes] = React.useState<WorkMode[]>([]);
  const [jobTypes, setJobTypes] = React.useState<string[]>([]);
  const [visible, setVisible] = React.useState(ctx.profile.visibility !== "hidden");
  const [start, setStart] = React.useState<string | null>(null);
  const [pay, setPay] = React.useState<Pay>({ amount: 0, period: "year", currency: "INR" });
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  // What has already been saved, so trying again after an error does not save it twice.
  const saved = React.useRef(new Set<string>());
  const update = (patch: Partial<ProfileData>) => setDraft((d) => ({ ...d, ...patch }));

  /**
   * Where each choice goes:
   * - title, skills, years, level, location: the profile;
   * - can companies find you: the profile's visibility;
   * - where you like to work: a work-mode preference;
   * - the least you would take: a salary preference, as a yearly amount;
   * - job type and start date: preferences in words (the model has no field for them).
   */
  async function finish() {
    setSaving(true);
    setError(null);
    const api = browserApi();
    const path = { profile_id: ctx.profile.id };
    const fail = (apiError: unknown, what: string) => {
      setSaving(false);
      setError(errorMessage(apiError, `${what} could not be saved. Try again.`));
    };

    const profile = await api.PUT("/api/people/profile", { body: clean(draft) });
    if (!profile.data) return fail(profile.error, "Your profile");

    if (visible !== (ctx.profile.visibility !== "hidden") && !saved.current.has("visibility")) {
      const r = await api.PUT("/api/people/profiles/{profile_id}/visibility", { params: { path }, body: { visibility: visible ? "visible" : "hidden" } });
      if (r.error) return fail(r.error, "Whether companies can find you");
      saved.current.add("visibility");
    }

    const inWords = (text: string) => ({ kind: "preference" as const, dimension: "other" as const, operator: "matches" as const, value: text, weight: 0.6, statement: text });
    const workMode = { kind: "preference" as const, dimension: "work_mode" as const, operator: "in" as const, value: [...modes], weight: 0.6, statement: "" };
    const yearly = pay.period === "month" ? pay.amount * 12 : pay.amount;
    const salary = { kind: "preference" as const, dimension: "salary" as const, operator: "gte" as const, value: { amount: yearly, currency: pay.currency }, weight: 0.6, statement: "" };
    const rules = [
      modes.length > 0 && { key: "work_mode", what: "Where you like to work", body: { ...workMode, statement: describe(workMode) } },
      jobTypes.length > 0 && { key: "job_type", what: "Your job type", body: inWords(`Job type: ${sentence(jobTypes.map((t) => t.toLowerCase()))}`) },
      start && { key: "start", what: "When you can start", body: inWords(`Can start: ${start.toLowerCase()}`) },
      pay.amount > 0 && { key: "salary", what: "Your pay", body: { ...salary, statement: describe(salary) } },
    ].filter((r) => r !== false && r !== null && r !== "");
    for (const rule of rules) {
      if (!rule || saved.current.has(rule.key)) continue;
      const r = await api.POST("/api/people/profiles/{profile_id}/preferences", { params: { path }, body: rule.body });
      if (r.error) return fail(r.error, rule.what);
      saved.current.add(rule.key);
    }
    // On to the first conversation: what they want next, and what they will not take.
    router.push(AFTER_SETUP);
  }

  if (step === "role") return <RoleStep draft={draft} update={update} original={original} onBack={() => setStep("read")} onContinue={() => setStep("about")} />;
  if (step === "about")
    return <AboutStep draft={draft} update={update} original={original} modes={modes} setModes={setModes} onBack={() => setStep("role")} onContinue={() => setStep("search")} />;
  if (step === "search")
    return <SearchStep jobTypes={jobTypes} setJobTypes={setJobTypes} visible={visible} setVisible={setVisible} start={start} setStart={setStart} onBack={() => setStep("about")} onContinue={() => setStep("pay")} />;
  if (step === "pay") return <PayStep pay={pay} setPay={setPay} onBack={() => setStep("search")} onContinue={() => void finish()} saving={saving} error={error} />;
  return <ReadStep ctx={ctx} onContinue={() => setStep("role")} />;
}

const LINES: Record<Step, string> = { read: "First, your resume.", role: "Now, what we read.", about: "Next, about you.", search: "Then, your search.", pay: "Last, your pay." };

export function Onboarding() {
  const [stage, setStage] = React.useState<ResumeStage>("loading");
  const [step, setStep] = React.useState<Step>("read");
  const read = stage === "review";
  const profile = read && step !== "read";
  const reading = stage === "uploading" || stage === "parsing";
  const scroller = React.useRef<HTMLDivElement>(null);

  // Each step starts at its top.
  React.useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
  }, [step]);

  return (
    <main className="grid min-h-dvh gap-3 p-3 lg:h-dvh lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] lg:grid-rows-[minmax(0,1fr)]">
      {/* Not keyed by step: the film keeps playing while the line under it changes. */}
      <AuthPanel line={LINES[profile ? step : "read"]} italic={2} />

      <div className="flex min-h-0 flex-col">
        <header className="flex items-center justify-end px-2 py-2 sm:px-5 sm:py-3">
          <Link href="/chat" className="text-muted-foreground hover:text-foreground inline-flex min-h-11 items-center rounded-sm text-sm font-medium underline-offset-4 transition-colors hover:underline">
            Do this later
          </Link>
        </header>

        <div ref={scroller} className={cn("flex min-h-0 flex-1 justify-center overflow-y-auto px-2 pb-8 sm:px-5", profile ? "items-start pt-2" : "items-start pt-6 sm:items-center sm:pt-0")}>
          <div className="flex w-full max-w-md flex-col gap-8">
            {!profile && (
              <div className="stagger flex flex-col gap-4" key={read ? "read" : reading ? "reading" : "add"}>
                <h1 className="font-display text-5xl leading-none tracking-[-0.03em] text-balance">{reading ? "Reading it now" : "Add your resume"}</h1>
                <p className="text-muted-foreground max-w-[52ch] text-base leading-relaxed">
                  {read
                    ? "Your recruiter has read it. Next, check the role and skills it found."
                    : "Your recruiter reads it and sets up your search from it. You can correct what it finds on the next step."}
                </p>
              </div>
            )}
            {/* One ResumeFlow for the whole run; after the file is read it hands the drawing to us. */}
            <ResumeFlow onStage={setStage} review={(ctx) => <Review key={ctx.profile.id} ctx={ctx} step={step} setStep={setStep} />} />
          </div>
        </div>

        <footer className="px-2 pt-2 pb-3 sm:px-5">
          <Stepper current={profile ? 2 : 1} />
        </footer>
      </div>
    </main>
  );
}
