"use client";

import { Ban, Loader2, Pencil, Plus, Star, Trash2 } from "lucide-react";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi, errorMessage, type Schemas } from "@/lib/api/client";
import type { PreferenceData, PreferenceRecord } from "@/lib/api/people";
import { cn } from "@/lib/utils";
import {
  COMPANY_SIZES,
  CURRENCIES,
  DIMENSIONS,
  INDUSTRIES,
  ROLE_TYPES,
  SENIORITIES,
  WORK_MODES,
  dimensionLabel,
  label,
  type Dimension,
  type Kind,
} from "@/lib/vocab";

type Operator = Schemas["PreferenceOperator"];

const LISTS: Partial<Record<Dimension, readonly string[]>> = {
  work_mode: WORK_MODES,
  industry: INDUSTRIES,
  role_type: ROLE_TYPES,
  company_size: COMPANY_SIZES,
  seniority: SENIORITIES,
};

const RELOCATE_YES = "Willing to relocate for the right role";
const RELOCATE_NO = "Not willing to relocate";

export function isRelocation(p: PreferenceData) {
  return p.dimension === "other" && typeof p.value === "string" && /relocat/i.test(p.value);
}

// The same reading as the matcher (backend/app/matching/reach.py, _NO_RELOCATE):
// a relocation note with a negation means "will not relocate", whoever wrote it.
const NO_RELOCATE = /\b(not|no|won'?t|never|don'?t|staying|stay)\b/i;

/** "yes" or "no" for a relocation note: from this form or from memory ("will not relocate"). */
export function relocationAnswer(p: PreferenceData): "yes" | "no" {
  return NO_RELOCATE.test(`${typeof p.value === "string" ? p.value : ""} ${p.statement ?? ""}`) ? "no" : "yes";
}

/** Add, change and remove dealbreakers and preferences for one profile. */
export function PreferencesEditor({ profileId }: { profileId: string }) {
  const [items, setItems] = React.useState<PreferenceRecord[] | null>(null);
  const [editing, setEditing] = React.useState<PreferenceRecord | "new" | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const load = React.useCallback(async () => {
    const { data, error: err } = await browserApi().GET("/api/people/profiles/{profile_id}/preferences", {
      params: { path: { profile_id: profileId }, query: { limit: 100 } },
    });
    if (data) setItems(data.items);
    else setError(errorMessage(err, "Your preferences could not be loaded."));
  }, [profileId]);

  React.useEffect(() => {
    let cancelled = false;
    void (async () => {
      const { data, error: err } = await browserApi().GET("/api/people/profiles/{profile_id}/preferences", {
        params: { path: { profile_id: profileId }, query: { limit: 100 } },
      });
      if (cancelled) return;
      if (data) setItems(data.items);
      else setError(errorMessage(err, "Your preferences could not be loaded."));
    })();
    return () => {
      cancelled = true;
    };
  }, [profileId]);

  async function save(body: PreferenceData, existing: PreferenceRecord | null) {
    const api = browserApi();
    const result = existing
      ? await api.PUT("/api/people/profiles/{profile_id}/preferences/{preference_id}", {
          params: { path: { profile_id: profileId, preference_id: existing.id } },
          body,
        })
      : await api.POST("/api/people/profiles/{profile_id}/preferences", {
          params: { path: { profile_id: profileId } },
          body,
        });
    if (result.error) return errorMessage(result.error, "That could not be saved.");
    setEditing(null);
    await load();
    return null;
  }

  async function remove(item: PreferenceRecord) {
    const { error: err } = await browserApi().DELETE("/api/people/profiles/{profile_id}/preferences/{preference_id}", {
      params: { path: { profile_id: profileId, preference_id: item.id } },
    });
    if (err) setError(errorMessage(err, "That could not be removed."));
    await load();
  }

  if (items === null) {
    return error ? (
      <p role="alert" className="text-destructive text-sm">
        {error}
      </p>
    ) : (
      <p className="text-muted-foreground flex items-center gap-2 text-sm" role="status">
        <Loader2 className="size-4 animate-spin" /> Loading your preferences…
      </p>
    );
  }

  const relocation = items.find(isRelocation) ?? null;
  const rules = items.filter((p) => !isRelocation(p));
  const dealbreakers = rules.filter((p) => p.kind === "dealbreaker");
  const preferences = rules.filter((p) => p.kind === "preference");

  return (
    <div className="flex flex-col gap-6" data-testid="preferences-editor">
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}

      <RelocationQuestion current={relocation} onSave={(body) => save(body, relocation)} />

      <RuleList
        title="Dealbreakers"
        note="A job that breaks one of these is never shown as a match. It goes to “Set aside”, with the rule."
        empty="No dealbreakers yet."
        items={dealbreakers}
        onEdit={setEditing}
        onRemove={remove}
      />
      <RuleList
        title="Preferences"
        note="These move a job up or down. They never rule a job out."
        empty="No preferences yet."
        items={preferences}
        onEdit={setEditing}
        onRemove={remove}
      />

      {editing ? (
        <RuleForm
          key={editing === "new" ? "new" : editing.id}
          initial={editing === "new" ? null : editing}
          onCancel={() => setEditing(null)}
          onSave={(body) => save(body, editing === "new" ? null : editing)}
        />
      ) : (
        <Button variant="outline" className="h-auto min-h-10 self-start py-2 whitespace-normal" onClick={() => setEditing("new")}>
          <Plus /> Add a dealbreaker or preference
        </Button>
      )}
    </div>
  );
}

function RelocationQuestion({
  current,
  onSave,
}: {
  current: PreferenceRecord | null;
  onSave: (body: PreferenceData) => Promise<string | null>;
}) {
  const value = current ? relocationAnswer(current) : null;
  const [busy, setBusy] = React.useState(false);
  async function choose(answer: "yes" | "no") {
    if (answer === value) return;
    setBusy(true);
    await onSave({
      kind: "preference",
      dimension: "other",
      operator: "matches",
      value: answer === "yes" ? RELOCATE_YES : RELOCATE_NO,
      weight: 0.5,
      statement: answer === "yes" ? "I would relocate for the right job." : "I do not want to relocate.",
    });
    setBusy(false);
  }
  return (
    <fieldset className="bg-card flex flex-col gap-3 rounded-2xl border p-4">
      <legend className="sr-only">Would you relocate?</legend>
      <p className="text-sm font-medium" aria-hidden>
        Would you move to another city or country for the right job?
      </p>
      <p className="text-muted-foreground -mt-2 text-sm">
        If not, on-site and hybrid jobs where you cannot work from are set aside.
      </p>
      <div className="flex flex-wrap gap-2">
        {(["yes", "no"] as const).map((answer) => (
          <label
            key={answer}
            className={cn(
              "cursor-pointer rounded-md border px-3 py-1.5 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
              value === answer ? "border-primary bg-accent font-medium" : "bg-card",
            )}
          >
            <input
              type="radio"
              name="relocate"
              className="sr-only"
              checked={value === answer}
              disabled={busy}
              onChange={() => void choose(answer)}
            />
            {answer === "yes" ? "Yes, I would relocate" : "No, I will not relocate"}
          </label>
        ))}
        {busy && <Loader2 className="text-muted-foreground size-4 animate-spin self-center" />}
      </div>
    </fieldset>
  );
}

function RuleList({
  title,
  note,
  empty,
  items,
  onEdit,
  onRemove,
}: {
  title: string;
  note: string;
  empty: string;
  items: PreferenceRecord[];
  onEdit: (item: PreferenceRecord) => void;
  onRemove: (item: PreferenceRecord) => void;
}) {
  return (
    <section className="flex flex-col gap-2" aria-label={title}>
      <h3 className="text-sm font-semibold">{title}</h3>
      <p className="text-muted-foreground text-sm">{note}</p>
      {items.length === 0 ? (
        <p className="text-muted-foreground text-sm italic">{empty}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((item) => (
            <RuleRow key={item.id} item={item} onEdit={() => onEdit(item)} onRemove={() => onRemove(item)} />
          ))}
        </ul>
      )}
    </section>
  );
}

function RuleRow({ item, onEdit, onRemove }: { item: PreferenceRecord; onEdit: () => void; onRemove: () => void }) {
  const breaker = item.kind === "dealbreaker";
  return (
    <li
      data-testid={breaker ? "dealbreaker" : "preference"}
      className={cn(
        "bg-card flex flex-col gap-2 rounded-2xl border p-3 sm:flex-row sm:items-center",
        breaker ? "border-l-destructive border-l-4" : "border-l-primary border-l-4",
      )}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          {breaker ? (
            <Badge variant="destructive">
              <Ban /> Dealbreaker
            </Badge>
          ) : (
            <Badge variant="secondary">
              <Star /> Preference{item.weight < 1 ? `, ${weightWord(item.weight)}` : ""}
            </Badge>
          )}
          <span className="text-muted-foreground text-xs">{describe(item)}</span>
        </div>
        <p className="text-sm">“{item.statement}”</p>
      </div>
      <div className="flex gap-1">
        <Button variant="ghost" size="sm" onClick={onEdit} aria-label={`Change: ${item.statement}`}>
          <Pencil /> Change
        </Button>
        <Button variant="ghost" size="sm" onClick={onRemove} aria-label={`Remove: ${item.statement}`}>
          <Trash2 /> Remove
        </Button>
      </div>
    </li>
  );
}

function weightWord(weight: number) {
  return weight >= 0.75 ? "matters a lot" : weight >= 0.4 ? "matters" : "nice to have";
}

const OPERATOR_WORDS: Record<Operator, string> = {
  in: "only",
  not_in: "not",
  gte: "at least",
  lte: "at most",
  matches: "",
};

/** "Work mode: only remote, hybrid" from the structured rule. */
export function describe(p: PreferenceData): string {
  const op = OPERATOR_WORDS[p.operator];
  let value: string;
  if (Array.isArray(p.value)) value = p.value.map(label).join(", ");
  else if (typeof p.value === "string") value = p.dimension === "other" ? p.value : label(p.value);
  else if ("amount" in p.value) value = `${p.value.currency} ${p.value.amount.toLocaleString()} a year`;
  else value = [...(p.value.countries ?? []), ...(p.value.cities ?? [])].join(", ");
  return `${dimensionLabel(p.dimension)}: ${op ? `${op} ` : ""}${value}`;
}

// ---------------------------------------------------------------- the form

type Draft = {
  kind: Kind;
  dimension: Dimension;
  operator: Operator;
  list: string[];
  single: string;
  countries: string;
  cities: string;
  amount: string;
  currency: string;
  text: string;
  weight: number;
  statement: string;
};

function operatorsFor(dimension: Dimension): Array<{ value: Operator; label: string }> {
  if (dimension === "other") return [{ value: "matches", label: "In my words" }];
  if (dimension === "salary")
    return [
      { value: "gte", label: "At least" },
      { value: "lte", label: "At most" },
    ];
  const list = [
    { value: "in" as const, label: "Only these" },
    { value: "not_in" as const, label: "Not these" },
  ];
  if (dimension === "seniority")
    return [...list, { value: "gte", label: "At least" }, { value: "lte", label: "At most" }];
  return list;
}

function toDraft(p: PreferenceRecord | null): Draft {
  const base: Draft = {
    kind: "dealbreaker",
    dimension: "work_mode",
    operator: "in",
    list: [],
    single: "",
    countries: "",
    cities: "",
    amount: "",
    currency: "INR",
    text: "",
    weight: 0.6,
    statement: "",
  };
  if (!p) return base;
  const d: Draft = { ...base, kind: p.kind, dimension: p.dimension, operator: p.operator, weight: p.weight, statement: p.statement };
  if (Array.isArray(p.value)) d.list = p.value;
  else if (typeof p.value === "string") {
    if (p.dimension === "other") d.text = p.value;
    else d.single = p.value;
  } else if ("amount" in p.value) {
    d.amount = String(p.value.amount);
    d.currency = p.value.currency;
  } else {
    d.countries = (p.value.countries ?? []).join(", ");
    d.cities = (p.value.cities ?? []).join(", ");
  }
  return d;
}

function fromDraft(d: Draft): PreferenceData | string {
  const splitList = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
  let value: PreferenceData["value"];
  if (d.dimension === "other") {
    if (!d.text.trim()) return "Say what you mean in a few words.";
    value = d.text.trim();
  } else if (d.dimension === "salary") {
    const amount = Number(d.amount.replaceAll(",", ""));
    if (!Number.isFinite(amount) || amount <= 0) return "Enter a yearly amount.";
    value = { amount: Math.round(amount), currency: d.currency };
  } else if (d.dimension === "location") {
    const countries = splitList(d.countries).map((c) => c.toUpperCase());
    const cities = splitList(d.cities);
    if (countries.some((c) => !/^[A-Z]{2}$/.test(c))) return "Countries are two-letter codes, like IN or US.";
    if (!countries.length && !cities.length) return "Add at least one country or city.";
    value = { countries, cities };
  } else if (d.operator === "gte" || d.operator === "lte") {
    if (!d.single) return "Choose a level.";
    value = d.single;
  } else {
    if (!d.list.length) return "Choose at least one.";
    value = d.list;
  }
  const body: PreferenceData = {
    kind: d.kind,
    dimension: d.dimension,
    operator: d.operator,
    value,
    weight: d.kind === "dealbreaker" ? 1 : d.weight,
    statement: d.statement.trim(),
  };
  if (!body.statement) body.statement = describe(body);
  return body;
}

function RuleForm({
  initial,
  onSave,
  onCancel,
}: {
  initial: PreferenceRecord | null;
  onSave: (body: PreferenceData) => Promise<string | null>;
  onCancel: () => void;
}) {
  const [d, setD] = React.useState<Draft>(() => toDraft(initial));
  const [problem, setProblem] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const set = (patch: Partial<Draft>) => setD((x) => ({ ...x, ...patch }));
  const operators = operatorsFor(d.dimension);
  const vocabulary = LISTS[d.dimension];

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const body = fromDraft(d);
    if (typeof body === "string") {
      setProblem(body);
      return;
    }
    setBusy(true);
    setProblem(await onSave(body));
    setBusy(false);
  }

  return (
    <form onSubmit={submit} className="bg-card flex flex-col gap-4 rounded-2xl border p-4" aria-label={initial ? "Change rule" : "New rule"}>
      <fieldset className="flex flex-wrap gap-2">
        <legend className="mb-2 text-sm font-medium">Is it a dealbreaker?</legend>
        {(["dealbreaker", "preference"] as const).map((kind) => (
          <label
            key={kind}
            className={cn(
              "cursor-pointer rounded-md border px-3 py-1.5 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
              d.kind === kind ? (kind === "dealbreaker" ? "border-destructive bg-destructive/10 font-medium" : "border-primary bg-accent font-medium") : "",
            )}
          >
            <input type="radio" name="kind" className="sr-only" checked={d.kind === kind} onChange={() => set({ kind })} />
            {kind === "dealbreaker" ? "Dealbreaker: never show me these" : "Preference: I lean this way"}
          </label>
        ))}
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-2">
        <label className="flex flex-col gap-1.5 text-sm">
          <span className="text-muted-foreground">About</span>
          <select
            aria-label="Dimension"
            className="border-input bg-card h-11 rounded-md border px-3 text-base"
            value={d.dimension}
            onChange={(e) => {
              const dimension = e.target.value as Dimension;
              set({ dimension, operator: operatorsFor(dimension)[0]!.value, list: [], single: "" });
            }}
          >
            {DIMENSIONS.map((dim) => (
              <option key={dim.value} value={dim.value}>
                {dim.label}
              </option>
            ))}
          </select>
        </label>
        {operators.length > 1 && (
          <label className="flex flex-col gap-1.5 text-sm">
            <span className="text-muted-foreground">Rule</span>
            <select
              aria-label="Rule"
              className="border-input bg-card h-11 rounded-md border px-3 text-base"
              value={d.operator}
              onChange={(e) => set({ operator: e.target.value as Operator })}
            >
              {operators.map((op) => (
                <option key={op.value} value={op.value}>
                  {op.label}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {vocabulary && (d.operator === "in" || d.operator === "not_in") && (
        <fieldset>
          <legend className="text-muted-foreground mb-2 text-sm">Which</legend>
          <div className="flex flex-wrap gap-2">
            {vocabulary.map((v) => {
              const on = d.list.includes(v);
              return (
                <label
                  key={v}
                  className={cn(
                    "cursor-pointer rounded-md border px-2.5 py-1 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
                    on ? "border-primary bg-accent font-medium" : "",
                  )}
                >
                  <input
                    type="checkbox"
                    className="sr-only"
                    checked={on}
                    onChange={() => set({ list: on ? d.list.filter((x) => x !== v) : [...d.list, v] })}
                  />
                  {label(v)}
                </label>
              );
            })}
          </div>
        </fieldset>
      )}
      {d.dimension === "seniority" && (d.operator === "gte" || d.operator === "lte") && (
        <label className="flex flex-col gap-1.5 text-sm">
          <span className="text-muted-foreground">Level</span>
          <select className="border-input bg-card h-11 rounded-md border px-3 text-base" value={d.single} onChange={(e) => set({ single: e.target.value })}>
            <option value="">Choose a level</option>
            {SENIORITIES.map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
        </label>
      )}
      {d.dimension === "location" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="flex flex-col gap-1.5 text-sm">
            <span className="text-muted-foreground">Countries (two-letter codes, commas)</span>
            <Input value={d.countries} placeholder="IN, SG" onChange={(e) => set({ countries: e.target.value })} />
          </label>
          <label className="flex flex-col gap-1.5 text-sm">
            <span className="text-muted-foreground">Cities (commas)</span>
            <Input value={d.cities} placeholder="Bengaluru, Pune" onChange={(e) => set({ cities: e.target.value })} />
          </label>
        </div>
      )}
      {d.dimension === "salary" && (
        <div className="grid gap-4 sm:grid-cols-[1fr_8rem]">
          <label className="flex flex-col gap-1.5 text-sm">
            <span className="text-muted-foreground">Yearly base salary</span>
            <Input inputMode="numeric" value={d.amount} placeholder="4000000" onChange={(e) => set({ amount: e.target.value })} />
          </label>
          <label className="flex flex-col gap-1.5 text-sm">
            <span className="text-muted-foreground">Currency</span>
            <select className="border-input bg-card h-11 rounded-md border px-3 text-base" value={d.currency} onChange={(e) => set({ currency: e.target.value })}>
              {CURRENCIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
        </div>
      )}
      {d.dimension === "other" && (
        <label className="flex flex-col gap-1.5 text-sm">
          <span className="text-muted-foreground">What you want or will not take</span>
          <Input value={d.text} placeholder="No on-call rotations" onChange={(e) => set({ text: e.target.value })} />
        </label>
      )}

      {d.kind === "preference" && (
        <label className="flex flex-col gap-1.5 text-sm">
          <span className="text-muted-foreground">How much it matters</span>
          <select className="border-input bg-card h-11 rounded-md border px-3 text-base sm:max-w-xs" value={String(d.weight)} onChange={(e) => set({ weight: Number(e.target.value) })}>
            <option value="0.3">Nice to have</option>
            <option value="0.6">Matters</option>
            <option value="0.9">Matters a lot</option>
          </select>
        </label>
      )}

      <label className="flex flex-col gap-1.5 text-sm">
        <span className="text-muted-foreground">In your own words</span>
        <Input
          value={d.statement}
          placeholder="No fintech, please"
          aria-label="In your own words"
          onChange={(e) => set({ statement: e.target.value })}
        />
      </label>

      {problem && (
        <p role="alert" className="text-destructive text-sm">
          {problem}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>
          {busy && <Loader2 className="animate-spin" />} {initial ? "Save change" : "Add"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
