"use client";

import { ArrowLeft, ArrowRight, Check, Loader2, Plus, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { describe } from "@/components/preferences/preferences-editor";
import { Tilt } from "@/components/auth/tilt";
import { Brand } from "@/components/shell/brand";
import { browserApi, errorMessage } from "@/lib/api/client";
import type { ProfileData } from "@/lib/api/people";
import { cn } from "@/lib/utils";
import { SENIORITIES, WORK_MODES, label } from "@/lib/vocab";

import { ResumeFlow, clean, toData, type ResumeStage, type ReviewContext } from "./resume-flow";

/**
 * The first run, for someone with no resume yet. One question at a time on
 * the left, in the recruiter's voice; on the right, "your brief": the page
 * the recruiter will work from, filling itself in as the resume is read and
 * each answer is given. The row being asked about is lit.
 *
 * Some answers are needed before the search can start (a title, a skill,
 * where you are, how you like to work, the kind of job) and the step says so
 * if they are missing; the rest are marked optional. Every answer is saved to
 * the profile or as a preference the matcher reads (see `finish`).
 */
const STEPS = ["resume", "role", "level", "place", "search", "pay"] as const;
type Step = (typeof STEPS)[number];
type WorkMode = (typeof WORK_MODES)[number];
type Pay = { amount: number; period: "year" | "month"; currency: "INR" | "USD" };
type BriefRow = "role" | "skills" | "experience" | "place" | "modes" | "jobTypes" | "start" | "pay" | "visible";

type Answers = {
  draft: ProfileData | null;
  /** Between jobs: the title is then their last one or the one they want, and no current company is saved. */
  notWorking: boolean;
  modes: WorkMode[];
  jobTypes: string[];
  visible: boolean;
  start: string | null;
  pay: Pay;
};
const EMPTY: Answers = { draft: null, notWorking: false, modes: [], jobTypes: [], visible: true, start: null, pay: { amount: 0, period: "year", currency: "INR" } };

/** Which rows of the brief each question fills. */
const LIT: Record<Step, BriefRow[]> = { resume: [], role: ["role", "skills"], level: ["experience"], place: ["place", "modes"], search: ["jobTypes", "start", "visible"], pay: ["pay"] };

const JOB_TYPES = ["Full-time", "Internship", "Part-time", "Contract"];
const STARTS = ["Immediately", "In 15 days", "In 1 month", "In 2 months", "In 3 months", "Later than that"];
const MAX_YEARS = 15;
/** The top of the pay slider and its step, for each currency and period. */
const PAY_RANGE = { INR: { year: [10_000_000, 100_000], month: [800_000, 10_000] }, USD: { year: [300_000, 5_000], month: [25_000, 500] } } as const;
/** Where the setup ends: a new conversation that starts the search by itself. */
const AFTER_SETUP = "/chat/new?first=1";

/** Rupees the way they are said: lakhs (L) and crores (Cr). Dollars in full. */
export function money(amount: number, currency: Pay["currency"]): string {
  if (currency === "INR") {
    const trim = (n: number) => String(Number(n.toFixed(2)));
    if (amount >= 10_000_000) return `₹${trim(amount / 10_000_000)} Cr`;
    if (amount >= 100_000) return `₹${trim(amount / 100_000)} L`;
    return `₹${new Intl.NumberFormat("en-IN").format(amount)}`;
  }
  return new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(amount);
}
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const sentence = (items: string[]) => (items.length <= 1 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} or ${items.at(-1)}`);
const year = (d?: string | null) => (d ? d.slice(0, 4) : "");
const yearsText = (n: number) => `${n >= MAX_YEARS ? `${MAX_YEARS}+` : n} ${n === 1 ? "year" : "years"}`;

export const field =
  "border-input bg-card focus-visible:outline-ring h-13 w-full min-w-0 rounded-2xl border px-4 text-lg transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 aria-invalid:border-foreground aria-invalid:border-2";
export const primary =
  "group bg-foreground text-background hover:bg-foreground/85 inline-flex h-13 items-center justify-center gap-2 rounded-full px-8 text-base font-medium transition-[background-color,scale] duration-200 active:scale-[0.98] disabled:opacity-60";

// ---------------------------------------------------------------- small parts

/** A choice that is on or off: solid with a tick when on, outlined with a plus when off. */
export function Toggle({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        "inline-flex min-h-12 items-center gap-2 rounded-full border px-5 text-base font-medium transition-[background-color,color,border-color,scale] duration-200 active:scale-[0.96]",
        on ? "bg-foreground text-background border-foreground" : "bg-card hover:bg-secondary border-foreground/20",
      )}
    >
      {on ? <Check className="size-4" aria-hidden /> : <Plus className="size-4" aria-hidden />}
      {children}
    </button>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label: name }: { value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={name} className="bg-secondary inline-flex gap-1 rounded-full border p-1">
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          aria-pressed={value === v}
          onClick={() => onChange(v)}
          className={cn("min-h-10 rounded-full px-4 text-sm font-medium transition-colors duration-200", value === v ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground")}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** A group of controls with its label, whether it is needed, and what is missing. */
export function Ask({ id, label: text, optional = false, error, hint, children }: { id: string; label: string; optional?: boolean; error?: string | null; hint?: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={`${id}-l`} className="flex flex-col gap-3">
      <h2 id={`${id}-l`} className="flex items-baseline gap-2.5 text-base font-medium">
        {text}
        {optional && <span className="text-muted-foreground text-sm font-normal">Optional</span>}
      </h2>
      {children}
      {error ? (
        <p role="alert" id={`${id}-e`} className="shake flex items-center gap-2 text-sm font-medium" data-testid="ob-error">
          <span className="bg-foreground text-background grid size-5 shrink-0 place-items-center rounded-full text-xs" aria-hidden>
            !
          </span>
          {error}
        </p>
      ) : (
        hint && <p className="text-muted-foreground text-sm leading-relaxed">{hint}</p>
      )}
    </section>
  );
}

/** The question, in the display serif, its closing words in italic. */
export function Question({ lead, tail, help }: { lead: string; tail: string; help: string }) {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="rise font-display text-[clamp(2.5rem,5vw,4.25rem)] leading-[0.98] tracking-[-0.03em] text-balance">
        {lead.split(" ").map((w, i) => (
          <React.Fragment key={i}>
            <span style={{ "--i": i } as React.CSSProperties}>{w}</span>{" "}
          </React.Fragment>
        ))}
        <em className="rise">
          {tail.split(" ").map((w, i) => (
            <React.Fragment key={i}>
              <span style={{ "--i": i + lead.split(" ").length } as React.CSSProperties}>{w}</span>{" "}
            </React.Fragment>
          ))}
        </em>
      </h1>
      <p className="text-muted-foreground max-w-[46ch] text-lg leading-relaxed">{help}</p>
    </div>
  );
}

// ---------------------------------------------------------------- the brief

/** `n`: the row's place in the brief, for the order rows fill in when the resume is read. `reading`: draw a line being written instead of a blank. */
export function Row({ name, n, lit, filled, reading = false, children }: { name: string; n: number; lit: boolean; filled: boolean; reading?: boolean; children: React.ReactNode }) {
  return (
    <div
      className={cn("grid grid-cols-[7rem_minmax(0,1fr)] items-baseline gap-3 rounded-xl px-3 py-2.5 transition-colors duration-500", lit && "bg-secondary")}
      data-lit={lit || undefined}
      style={{ "--n": n } as React.CSSProperties}
    >
      <dt className={cn("text-sm transition-colors duration-500", lit ? "text-foreground font-medium" : "text-muted-foreground")}>{name}</dt>
      <dd className="min-w-0 text-sm">
        {filled ? (
          children
        ) : reading ? (
          <span aria-hidden className="writing bg-foreground/12 block h-2.5 translate-y-[-0.1em] rounded-full" style={{ width: `${38 + ((n * 23) % 45)}%` }} />
        ) : (
          <span aria-hidden className={cn("block h-px w-12 translate-y-[-0.3em]", lit ? "bg-foreground/50" : "bg-foreground/15")} />
        )}
      </dd>
    </div>
  );
}

/** A value in the brief; it settles in again whenever it changes. */
export function Value({ children }: { children: React.ReactNode }) {
  return (
    <span key={typeof children === "string" ? children : undefined} className="msg-in block font-medium">
      {children}
    </span>
  );
}

/** The page the recruiter works from, as it stands right now. */
function Brief({ answers, step, stage, fileName }: { answers: Answers; step: Step; stage: ResumeStage; fileName: string | null }) {
  const d = answers.draft;
  const lit = (row: BriefRow) => LIT[step].includes(row);
  const reading = stage === "uploading" || stage === "parsing";
  const skills = d?.skills ?? [];
  const yearly = answers.pay.period === "month" ? answers.pay.amount * 12 : answers.pay.amount;
  const filled = [
    Boolean(d?.current_title?.trim()),
    skills.length > 0,
    d?.years_experience != null || Boolean(d?.seniority),
    Boolean(d?.location?.trim()),
    answers.modes.length > 0,
    answers.jobTypes.length > 0,
    Boolean(answers.start),
    Boolean(d),
    answers.pay.amount > 0,
  ];
  const done = filled.filter(Boolean).length;
  return (
    <aside aria-label="Your brief so far" className="bg-secondary relative isolate hidden min-h-0 items-center justify-center overflow-hidden rounded-3xl p-8 [perspective:1400px] lg:flex xl:p-12">
      {/* The mark, drawn large behind the brief: two circles that draw closer as the brief fills. */}
      <svg aria-hidden viewBox="0 0 800 600" className="text-foreground absolute top-1/2 left-1/2 -z-10 w-[64rem] max-w-none -translate-x-1/2 -translate-y-1/2" fill="none">
        <circle cx="300" cy="300" r="250" stroke="currentColor" strokeOpacity="0.09" strokeWidth="1.5" className="transition-transform duration-1000 ease-out" style={{ transform: `translateX(${-90 + done * 10}px)` }} />
        <circle cx="500" cy="300" r="250" stroke="currentColor" strokeOpacity="0.09" strokeWidth="1.5" className="transition-transform duration-1000 ease-out" style={{ transform: `translateX(${90 - done * 10}px)` }} />
      </svg>
      <Tilt className="w-full max-w-md">
      <div className="relative w-full pb-5">
        <div aria-hidden className="bg-card absolute inset-x-8 top-8 bottom-0 rounded-3xl border opacity-60" />
        <div aria-hidden className="bg-card absolute inset-x-4 top-4 bottom-2.5 rounded-3xl border" />
        <div className="note-rise bg-card relative overflow-hidden rounded-3xl border shadow-[0_30px_60px_-36px_rgb(0_0_0/0.35)]">
          {reading && <span aria-hidden className="scan-line bg-foreground/[0.05] absolute inset-x-0 top-0 h-24" />}
          <div className="relative flex items-start justify-between gap-4 border-b px-6 pt-6 pb-5">
            <div className="min-w-0">
              <p className="text-muted-foreground text-xs font-medium tracking-wide uppercase">Your brief</p>
              <p className="font-display mt-1.5 text-3xl leading-[1.05] tracking-[-0.02em] text-balance [overflow-wrap:anywhere]">
                {d ? <Value>{d.contact?.full_name?.trim() || "You"}</Value> : <span className="text-muted-foreground">{reading ? "Reading…" : "Not started"}</span>}
              </p>
            </div>
            <p className="text-muted-foreground mt-1 inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 text-xs">
              <span className={cn("size-1.5 rounded-full", d ? "bg-foreground" : "bg-foreground/30", reading && "stream-dot bg-foreground")} aria-hidden />
              {d ? "From your resume" : reading ? "Reading" : "Waiting"}
            </p>
          </div>

          {/* One segment for each row of the brief; a filled row fills its segment. */}
          <div className="relative flex items-center gap-3 border-b px-6 py-3">
            <div className="flex flex-1 gap-1" aria-hidden>
              {filled.map((f, i) => (
                <span key={i} className={cn("h-1 flex-1 rounded-full transition-colors duration-500", f ? "bg-foreground" : "bg-foreground/12")} style={{ transitionDelay: `${i * 60}ms` }} />
              ))}
            </div>
            <p className="text-muted-foreground shrink-0 text-xs tabular-nums">
              <span className="text-foreground font-medium">{done}</span> of {filled.length} filled
            </p>
          </div>

          <dl key={d ? "read" : "empty"} className={cn("relative flex flex-col gap-0.5 px-3 py-3", d && "cascade")}>
            <Row name="Role" n={0} reading={reading} lit={lit("role")} filled={Boolean(d?.current_title?.trim())}>
              <Value>{d?.current_title?.trim()}</Value>
              {answers.notWorking && <span className="text-muted-foreground msg-in block">Not working right now</span>}
            </Row>
            <Row name="Skills" n={1} reading={reading} lit={lit("skills")} filled={skills.length > 0}>
              <span className="flex flex-wrap gap-1.5">
                {skills.slice(0, 6).map((s) => (
                  <span key={s.name} className="msg-in bg-secondary rounded-md border px-2 py-0.5 text-xs font-medium">
                    {s.name}
                  </span>
                ))}
                {skills.length > 6 && <span className="text-muted-foreground px-1 py-0.5 text-xs">and {skills.length - 6} more</span>}
              </span>
            </Row>
            <Row name="Experience" n={2} reading={reading} lit={lit("experience")} filled={d?.years_experience != null || Boolean(d?.seniority)}>
              <Value>{[d?.years_experience != null ? yearsText(Math.round(d.years_experience)) : null, d?.seniority ? label(d.seniority) : null].filter(Boolean).join(" · ")}</Value>
            </Row>
            <Row name="Based in" n={3} reading={reading} lit={lit("place")} filled={Boolean(d?.location?.trim())}>
              <Value>{d?.location?.trim()}</Value>
            </Row>
            <Row name="Works" n={4} reading={reading} lit={lit("modes")} filled={answers.modes.length > 0}>
              <Value>{answers.modes.map((m) => label(m)).join(", ")}</Value>
            </Row>
            <Row name="Job type" n={5} reading={reading} lit={lit("jobTypes")} filled={answers.jobTypes.length > 0}>
              <Value>{answers.jobTypes.join(", ")}</Value>
            </Row>
            <Row name="Can start" n={6} reading={reading} lit={lit("start")} filled={Boolean(answers.start)}>
              <Value>{answers.start}</Value>
            </Row>
            <Row name="Companies" n={7} reading={reading} lit={lit("visible")} filled={Boolean(d)}>
              <Value>{answers.visible ? "Can find you" : "Cannot find you"}</Value>
            </Row>
            <Row name="At least" n={8} reading={reading} lit={lit("pay")} filled={answers.pay.amount > 0}>
              <Value>{`${money(yearly, answers.pay.currency)} a year`}</Value>
            </Row>
          </dl>

          <div className="bg-secondary/50 text-muted-foreground relative flex items-center gap-2.5 border-t px-6 py-3.5 text-sm">
            <span className={cn("grid size-5 shrink-0 place-items-center rounded-full", d ? "bg-foreground text-background" : "border")} aria-hidden>
              {d && <Check className="size-3" />}
            </span>
            <span className="truncate">{d ? (fileName ?? "Your resume") : reading ? "Reading your resume" : "Add your resume to begin"}</span>
          </div>
        </div>
      </div>
      </Tilt>
    </aside>
  );
}

// ---------------------------------------------------------------- the questions

/** After the file is in: that it was read, what was found, and the way on. */
function ReadCard({ ctx }: { ctx: ReviewContext }) {
  const input = React.useRef<HTMLInputElement>(null);
  const p = ctx.profile as ProfileData;
  const found = [count(p.experiences?.length ?? 0, "role", "roles"), count(p.education?.length ?? 0, "school", "schools"), count(p.skills?.length ?? 0, "skill", "skills")].join(" · ");
  return (
    <div className="flex flex-col gap-4">
      <div className="msg-in bg-foreground text-background flex items-center gap-4 rounded-2xl px-5 py-4" data-testid="resume-read">
        <span className="bg-background text-foreground grid size-9 shrink-0 place-items-center rounded-full" aria-hidden>
          <Check className="size-4" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-lg font-medium">{ctx.resume?.file_name ?? "Your resume"}</span>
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
    </div>
  );
}

type StepProps = { a: Answers; set: (patch: Partial<Answers>) => void; update: (patch: Partial<ProfileData>) => void; errors: Record<string, string | undefined> };

function RoleStep({ a, set, update, errors }: StepProps) {
  const [skill, setSkill] = React.useState("");
  const [all, setAll] = React.useState(false);
  const d = a.draft!;
  const skills = d.skills ?? [];
  const shown = all ? skills : skills.slice(0, 10);
  const roles = d.experiences ?? [];
  const title = (d.current_title ?? "").trim().toLowerCase();
  const picks = [...new Set(roles.map((r) => r.title.trim()).filter(Boolean))].filter((t) => t.toLowerCase() !== title).slice(0, 3);
  function add() {
    const name = skill.trim();
    if (name && !skills.some((s) => s.name.toLowerCase() === name.toLowerCase())) update({ skills: [...skills, { name, years: null }] });
    setSkill("");
  }
  return (
    <>
      <Question lead="Here is what" tail="I read." help="Your title and skills are what I match on first. Fix anything I got wrong; you do not need a job right now to have a title." />
      <Ask id="ob-title" label={a.notWorking ? "Your last title, or the one you want" : "Your title"} error={errors.title}>
        <input
          className={field}
          aria-labelledby="ob-title-l"
          aria-invalid={errors.title ? true : undefined}
          aria-describedby={errors.title ? "ob-title-e" : undefined}
          value={d.current_title ?? ""}
          onChange={(e) => update({ current_title: e.target.value })}
          placeholder="Backend Engineer"
          autoComplete="organization-title"
        />
        {/* Titles from the resume, one press to use. */}
        {picks.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">From your resume:</span>
            {picks.map((t) => (
              <button key={t} type="button" onClick={() => update({ current_title: t })} className="hover:bg-foreground hover:text-background min-h-9 rounded-full border border-foreground/20 px-3.5 font-medium transition-colors duration-200">
                {t}
              </button>
            ))}
          </div>
        )}
        <div>
          <Toggle on={a.notWorking} onClick={() => set({ notWorking: !a.notWorking })}>
            I am not working right now
          </Toggle>
        </div>
        <p className="text-muted-foreground -mt-1 text-sm leading-relaxed">
          {a.notWorking ? "That is fine. Use your last title, or the one you are going for; it is what I match on first." : "Your current title. If you are between jobs or still studying, say so and use the title you want."}
        </p>
        {roles.length > 0 && (
          <ul className="flex flex-col gap-1.5">
            {roles.slice(0, 3).map((r, i) => (
              <li key={i} className="text-muted-foreground flex items-baseline justify-between gap-3 text-sm">
                <span className="min-w-0 truncate">
                  <span className="text-foreground font-medium">{r.title}</span>, {r.company}
                </span>
                <span className="shrink-0 tabular-nums">
                  {year(r.start_date)}
                  {(r.start_date || r.is_current || r.end_date) && " to "}
                  {r.is_current ? "now" : year(r.end_date)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Ask>
      <Ask id="ob-skills" label="Your skills" error={errors.skills}>
        <div className="flex gap-2">
          <input
            className={field}
            aria-label="Add a skill"
            aria-invalid={errors.skills ? true : undefined}
            value={skill}
            onChange={(e) => setSkill(e.target.value)}
            onKeyDown={(e) => {
              // Enter adds the skill; it does not move to the next question.
              if (e.key === "Enter" && skill.trim()) {
                e.preventDefault();
                add();
              }
            }}
            placeholder="Add a skill"
          />
          <button type="button" onClick={add} disabled={!skill.trim()} className="hover:bg-secondary h-13 shrink-0 rounded-2xl border px-5 text-base font-medium transition-colors duration-200 disabled:opacity-50">
            Add
          </button>
        </div>
        <ul className="flex flex-wrap gap-2" data-testid="ob-skills">
          {shown.map((s) => (
            <li key={s.name} className="msg-in bg-secondary inline-flex items-center gap-1 rounded-full border py-1 pr-1 pl-3.5 text-sm font-medium">
              {s.name}
              <button
                type="button"
                aria-label={`Remove ${s.name}`}
                onClick={() => update({ skills: skills.filter((x) => x.name !== s.name) })}
                className="hover:bg-foreground hover:text-background grid size-7 place-items-center rounded-full transition-colors duration-150"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </li>
          ))}
          {!all && skills.length > shown.length && (
            <li>
              <button type="button" onClick={() => setAll(true)} className="hover:bg-secondary inline-flex h-9.5 items-center gap-1.5 rounded-full border border-dashed px-3.5 text-sm transition-colors duration-200">
                <Plus className="size-3.5" aria-hidden /> {skills.length - shown.length} more
              </button>
            </li>
          )}
        </ul>
      </Ask>
    </>
  );
}

function LevelStep({ a, update }: StepProps) {
  const d = a.draft!;
  const at = Math.min(MAX_YEARS, Math.max(0, Math.round(d.years_experience ?? 0)));
  return (
    <>
      <Question lead="How long have you" tail="been at it?" help="Roles are written for a level. This keeps the ones far above or below you out of your mornings." />
      <Ask id="ob-years" label="Years of experience">
        <p className="font-display text-6xl tracking-[-0.03em] tabular-nums" aria-hidden>
          {yearsText(at)}
        </p>
        <input
          type="range"
          min={0}
          max={MAX_YEARS}
          step={1}
          value={at}
          aria-labelledby="ob-years-l"
          aria-valuetext={`${at >= MAX_YEARS ? `${MAX_YEARS} or more` : at} years`}
          onChange={(e) => update({ years_experience: Number(e.target.value) })}
          className="years-range w-full"
          style={{ "--fill": `${(at / MAX_YEARS) * 100}%` } as React.CSSProperties}
        />
        <div className="text-muted-foreground flex justify-between text-sm tabular-nums" aria-hidden>
          <span>0</span>
          <span>{MAX_YEARS}+</span>
        </div>
      </Ask>
      <Ask id="ob-level" label="Your level" optional>
        <div className="flex flex-wrap gap-2">
          {SENIORITIES.map((s) => (
            <Toggle key={s} on={d.seniority === s} onClick={() => update({ seniority: d.seniority === s ? null : s })}>
              {label(s)}
            </Toggle>
          ))}
        </div>
      </Ask>
    </>
  );
}

function PlaceStep({ a, set, update, errors }: StepProps) {
  const d = a.draft!;
  return (
    <>
      <Question lead="Where are you," tail="and where do you work best?" help="I use where you live to find roles you can actually take." />
      <Ask id="ob-place" label="Where you live" error={errors.location}>
        <input
          className={field}
          aria-labelledby="ob-place-l"
          aria-invalid={errors.location ? true : undefined}
          aria-describedby={errors.location ? "ob-place-e" : undefined}
          value={d.location ?? ""}
          onChange={(e) => update({ location: e.target.value })}
          autoComplete="address-level2"
          placeholder="Pune, India"
        />
      </Ask>
      <Ask id="ob-modes" label="How you like to work" error={errors.modes} hint="A preference: it changes the order of your matches. Tell me in the conversation if one of these is a rule.">
        <div className="flex flex-wrap gap-2">
          {WORK_MODES.map((m) => (
            <Toggle key={m} on={a.modes.includes(m)} onClick={() => set({ modes: a.modes.includes(m) ? a.modes.filter((x) => x !== m) : [...a.modes, m] })}>
              {label(m)}
            </Toggle>
          ))}
        </div>
      </Ask>
    </>
  );
}

function SearchStep({ a, set, errors }: StepProps) {
  return (
    <>
      <Question lead="What kind of job" tail="are we looking for?" help="Pick every kind you would take." />
      <Ask id="ob-types" label="Job type" error={errors.jobTypes}>
        <div className="flex flex-wrap gap-2">
          {JOB_TYPES.map((t) => (
            <Toggle key={t} on={a.jobTypes.includes(t)} onClick={() => set({ jobTypes: a.jobTypes.includes(t) ? a.jobTypes.filter((x) => x !== t) : [...a.jobTypes, t] })}>
              {t}
            </Toggle>
          ))}
        </div>
      </Ask>
      <Ask id="ob-start" label="When you can start" optional>
        <div className="flex flex-wrap gap-2">
          {STARTS.map((t) => (
            <Toggle key={t} on={a.start === t} onClick={() => set({ start: a.start === t ? null : t })}>
              {t}
            </Toggle>
          ))}
        </div>
      </Ask>
      <Ask id="ob-find" label="Can companies find you?" hint="Either way, your name, email and phone are shared only when you accept an introduction.">
        <div className="flex flex-wrap gap-2">
          <Toggle on={a.visible} onClick={() => set({ visible: true })}>
            Yes, show my profile
          </Toggle>
          <Toggle on={!a.visible} onClick={() => set({ visible: false })}>
            No, keep it hidden
          </Toggle>
        </div>
      </Ask>
    </>
  );
}

function PayStep({ a, set }: StepProps) {
  const pay = a.pay;
  const [max, step] = PAY_RANGE[pay.currency][pay.period];
  const at = Math.min(max, pay.amount);
  return (
    <>
      <Question lead="What is the least" tail="you would take?" help="Leave it unset if you would rather not say. You can tell me later." />
      <Ask id="ob-pay" label="Pay" optional hint="A preference: it changes the order of your matches. To rule out anything below it, say so in the conversation that comes next.">
        <div className="flex flex-wrap gap-2">
          <Segmented
            label="Period"
            value={pay.period}
            options={[
              ["year", "Yearly"],
              ["month", "Monthly"],
            ]}
            onChange={(period) => set({ pay: { ...pay, period, amount: 0 } })}
          />
          <Segmented
            label="Currency"
            value={pay.currency}
            options={[
              ["INR", "INR"],
              ["USD", "USD"],
            ]}
            onChange={(currency) => set({ pay: { ...pay, currency, amount: 0 } })}
          />
        </div>
        <p className={cn("font-display mt-2 text-6xl tracking-[-0.03em] tabular-nums", at === 0 && "text-muted-foreground")} aria-hidden>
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
          onChange={(e) => set({ pay: { ...pay, amount: Number(e.target.value) } })}
          className="years-range w-full"
          style={{ "--fill": `${(at / max) * 100}%` } as React.CSSProperties}
        />
        <div className="text-muted-foreground flex justify-between text-sm tabular-nums" aria-hidden>
          <span>{money(0, pay.currency)}</span>
          <span>{money(max, pay.currency)}+</span>
        </div>
      </Ask>
    </>
  );
}

/** What is missing on a step, if anything. A step with nothing here can be left. */
function missing(step: Step, a: Answers): Record<string, string | undefined> {
  const d = a.draft;
  if (step === "role")
    return {
      title: d?.current_title?.trim() ? undefined : "Add a title to continue: your current one, your last one, or the one you want.",
      skills: (d?.skills ?? []).length > 0 ? undefined : "Add at least one skill to continue.",
    };
  if (step === "place")
    return {
      location: d?.location?.trim() ? undefined : "Add where you live to continue.",
      modes: a.modes.length > 0 ? undefined : "Choose at least one to continue.",
    };
  if (step === "search") return { jobTypes: a.jobTypes.length > 0 ? undefined : "Choose at least one kind of job to continue." };
  return {};
}

/** Everything after the file is read: the questions, one at a time, and the way between them. */
function Questions({ ctx, a, set, step, setStep }: { ctx: ReviewContext; a: Answers; set: (patch: Partial<Answers>) => void; step: Step; setStep: (s: Step) => void }) {
  const router = useRouter();
  const [tried, setTried] = React.useState<Step | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  // What has already been saved, so trying again after an error does not save it twice.
  const saved = React.useRef(new Set<string>());
  const [finale, setFinale] = React.useState(false);
  const [back, setBack] = React.useState(false);

  // The answers start from what the resume said.
  const started = a.draft !== null;
  React.useEffect(() => {
    if (!started) {
      const p = toData(ctx.profile);
      // No current company and no role marked current reads as between jobs; they can say otherwise.
      const working = Boolean(p.current_company?.trim()) || (p.experiences ?? []).some((e) => e.is_current);
      set({ draft: p, visible: ctx.profile.visibility !== "hidden", notWorking: !working });
    }
  }, [started, ctx.profile, set]);

  const update = React.useCallback((patch: Partial<ProfileData>) => set({ draft: { ...(a.draft ?? toData(ctx.profile)), ...patch } }), [a.draft, ctx.profile, set]);
  if (!a.draft) return null;

  const at = STEPS.indexOf(step);
  // Forward, the next question comes in from the right; going back, from the left.
  const go = (to: Step) => {
    setBack(STEPS.indexOf(to) < at);
    setStep(to);
  };
  const errors = tried === step ? missing(step, a) : {};
  const last = step === "pay";

  /**
   * Where each answer goes:
   * - title, skills, years, level, location: the profile (between jobs: no current company);
   * - can companies find you: the profile's visibility;
   * - how you like to work: a work-mode preference;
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

    const profile = await api.PUT("/api/people/profile", { body: clean(a.notWorking ? { ...a.draft!, current_company: null } : a.draft!) });
    if (!profile.data) return fail(profile.error, "Your profile");

    if (a.visible !== (ctx.profile.visibility !== "hidden") && !saved.current.has("visibility")) {
      const r = await api.PUT("/api/people/profiles/{profile_id}/visibility", { params: { path }, body: { visibility: a.visible ? "visible" : "hidden" } });
      if (r.error) return fail(r.error, "Whether companies can find you");
      saved.current.add("visibility");
    }

    const inWords = (text: string) => ({ kind: "preference" as const, dimension: "other" as const, operator: "matches" as const, value: text, weight: 0.6, statement: text });
    const workMode = { kind: "preference" as const, dimension: "work_mode" as const, operator: "in" as const, value: [...a.modes], weight: 0.6, statement: "" };
    const yearly = a.pay.period === "month" ? a.pay.amount * 12 : a.pay.amount;
    const salary = { kind: "preference" as const, dimension: "salary" as const, operator: "gte" as const, value: { amount: yearly, currency: a.pay.currency }, weight: 0.6, statement: "" };
    const rules = [
      a.modes.length > 0 ? { key: "work_mode", what: "How you like to work", body: { ...workMode, statement: describe(workMode) } } : null,
      a.jobTypes.length > 0 ? { key: "job_type", what: "Your job type", body: inWords(`Job type: ${sentence(a.jobTypes.map((t) => t.toLowerCase()))}`) } : null,
      a.start ? { key: "start", what: "When you can start", body: inWords(`Can start: ${a.start.toLowerCase()}`) } : null,
      a.pay.amount > 0 ? { key: "salary", what: "Your pay", body: { ...salary, statement: describe(salary) } } : null,
    ];
    for (const rule of rules) {
      if (!rule || saved.current.has(rule.key)) continue;
      const r = await api.POST("/api/people/profiles/{profile_id}/preferences", { params: { path }, body: rule.body });
      if (r.error) return fail(r.error, rule.what);
      saved.current.add(rule.key);
    }
    // On to the first conversation: what they want next, and what they will not take.
    // A black curtain with one line closes the setup first, unless motion is turned down.
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return router.push(AFTER_SETUP);
    router.prefetch(AFTER_SETUP);
    setFinale(true);
    window.setTimeout(() => router.push(AFTER_SETUP), 1900);
  }

  function next() {
    if (Object.values(missing(step, a)).some(Boolean)) {
      // Not yet: say what is missing, and say it again (with the shake) on each try.
      setTried(null);
      requestAnimationFrame(() => setTried(step));
      return;
    }
    setTried(null);
    if (last) void finish();
    else go(STEPS[at + 1]!);
  }

  const props: StepProps = { a, set, update, errors };
  return (
    <form
      noValidate
      className="flex flex-col gap-9"
      onSubmit={(e) => {
        e.preventDefault();
        if (!saving) next();
      }}
    >
      <div key={step} className="stagger steps flex flex-col gap-9" style={{ "--dx": back ? "-2.5rem" : "2.5rem" } as React.CSSProperties}>
        {step === "resume" && (
          <>
            <Question lead="Good. I have" tail="read it." help="Next, a few quick questions so I look for the right things. Most are already answered from your resume." />
            <ReadCard ctx={ctx} />
          </>
        )}
        {step === "role" && <RoleStep {...props} />}
        {step === "level" && <LevelStep {...props} />}
        {step === "place" && <PlaceStep {...props} />}
        {step === "search" && <SearchStep {...props} />}
        {step === "pay" && <PayStep {...props} />}
      </div>

      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
      {finale && (
        <div role="status" className="curtain bg-foreground text-background fixed inset-0 z-50 grid place-items-center px-6 text-center" data-testid="ob-finale">
          <p className="rise font-display text-[clamp(2.75rem,8vw,7rem)] leading-[0.96] tracking-[-0.03em] text-balance">
            {["Your", "search"].map((w, i) => (
              <React.Fragment key={w}>
                <span style={{ "--i": i + 5 } as React.CSSProperties}>{w}</span>{" "}
              </React.Fragment>
            ))}
            <em className="rise">
              {["starts", "now."].map((w, i) => (
                <React.Fragment key={w}>
                  <span style={{ "--i": i + 7 } as React.CSSProperties}>{w}</span>{" "}
                </React.Fragment>
              ))}
            </em>
          </p>
        </div>
      )}
      <div className="flex items-center gap-3">
        {at > 0 && (
          <button type="button" onClick={() => go(STEPS[at - 1]!)} aria-label="Back" className="hover:bg-secondary grid size-13 shrink-0 place-items-center rounded-full border transition-colors duration-200">
            <ArrowLeft className="size-5" aria-hidden />
          </button>
        )}
        <button type="submit" disabled={saving} className={primary}>
          {saving && <Loader2 className="size-4 animate-spin" aria-hidden />}
          {saving ? "Saving" : last ? "Start my search" : "Continue"}
          {!saving && <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />}
        </button>
        <span className="text-muted-foreground hidden text-sm sm:block">or press Enter</span>
      </div>
    </form>
  );
}

export function Onboarding() {
  const [stage, setStage] = React.useState<ResumeStage>("loading");
  const [step, setStep] = React.useState<Step>("resume");
  const [answers, setAnswers] = React.useState<Answers>(EMPTY);
  const [fileName, setFileName] = React.useState<string | null>(null);
  const set = React.useCallback((patch: Partial<Answers>) => setAnswers((a) => ({ ...a, ...patch })), []);
  const read = stage === "review";
  const reading = stage === "uploading" || stage === "parsing";
  const at = read ? STEPS.indexOf(step) : 0;
  const scroller = React.useRef<HTMLDivElement>(null);

  // Each question starts at its top.
  React.useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
  }, [step]);

  return (
    <main className="grid min-h-dvh gap-3 p-3 lg:h-dvh lg:grid-cols-[minmax(0,6fr)_minmax(0,5fr)] lg:grid-rows-[minmax(0,1fr)]">
      <div className="flex min-h-0 flex-col">
        <header className="flex items-center justify-between gap-4 px-2 py-2 sm:px-6 sm:py-4">
          <Brand href="/home" />
          <div className="flex items-center gap-5">
            <p className="text-muted-foreground text-sm tabular-nums" aria-live="polite">
              <span className="text-foreground font-medium">{at + 1}</span> of {STEPS.length}
            </p>
            <Link href="/chat" className="text-muted-foreground hover:text-foreground inline-flex min-h-11 items-center rounded-sm text-sm font-medium underline-offset-4 transition-colors hover:underline">
              Do this later
            </Link>
          </div>
        </header>
        {/* How far along, as one line that fills. */}
        <div className="bg-border mx-2 h-0.5 overflow-hidden rounded-full sm:mx-6" role="progressbar" aria-label="Setup progress" aria-valuemin={1} aria-valuemax={STEPS.length} aria-valuenow={at + 1}>
          <div className="bg-foreground h-full rounded-full transition-[width] duration-700 ease-[cubic-bezier(0.16,1,0.3,1)]" style={{ width: `${((at + 1) / STEPS.length) * 100}%` }} />
        </div>

        <div ref={scroller} className="flex min-h-0 flex-1 justify-center overflow-y-auto px-2 py-8 sm:px-6 lg:items-center">
          <div className="flex w-full max-w-xl flex-col gap-9 lg:my-auto">
            {!read && (
              <div key={reading ? "reading" : "add"} className="stagger">
                {reading ? (
                  <Question lead="Reading it" tail="now." help="I am pulling out your roles, education and skills. This usually takes under a minute." />
                ) : (
                  <Question lead="First, show me" tail="your resume." help="Drop it anywhere on this page. I read it and set up your search from it; you can correct what I find next." />
                )}
              </div>
            )}
            {/* One ResumeFlow for the whole run; after the file is read it hands the drawing to us. */}
            <ResumeFlow
              onStage={setStage}
              review={(ctx) => <Questions key={ctx.profile.id} ctx={ctx} a={answers} set={set} step={step} setStep={setStep} />}
              onResume={setFileName}
              dropAnywhere
            />
          </div>
        </div>
      </div>

      <Brief answers={answers} step={read ? step : "resume"} stage={stage} fileName={fileName} />
    </main>
  );
}
