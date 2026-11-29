import { ArrowRight, ArrowUpRight, Check } from "lucide-react";
import Link from "next/link";

import { productName } from "@/lib/config";

import type { Action, Block } from "./content";
import { PREVIEWS } from "./previews";

/** The pieces every public page is built from, so they all look like one site. */
export const shell = "mx-auto w-full max-w-6xl px-4 sm:px-6";
export const h2 = "font-display text-4xl leading-[1.05] tracking-[-0.02em] text-balance sm:text-5xl";
export const textLink = "group inline-flex items-center gap-1 rounded-sm font-medium underline decoration-foreground/30 underline-offset-4 hover:decoration-foreground";

/** The page's main button. */
export function ActionLink({ action }: { action: Action }) {
  return (
    <Link
      href={action.href}
      data-testid="primary-action"
      className="group bg-foreground text-background hover:bg-foreground/85 inline-flex min-h-13 items-center justify-center gap-2 rounded-full px-7 text-base font-medium whitespace-nowrap transition-[background-color,scale] duration-200 active:scale-[0.97]"
    >
      {action.label}
      <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
    </Link>
  );
}

export function SecondaryLink({ action }: { action: Action }) {
  return (
    <Link href={action.href} className={textLink}>
      {action.label}
      <ArrowUpRight className="size-4 transition-transform duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5" aria-hidden />
    </Link>
  );
}

/** The headline, arriving word by word, its last two words in the italic. */
export function Headline({ text, className = "max-w-[13ch] text-[clamp(2.75rem,8.4vw,6rem)]" }: { text: string; className?: string }) {
  const words = text.split(" ");
  const cut = Math.max(1, words.length - 2);
  const word = (w: string, i: number) => (
    <span key={i} style={{ "--i": i } as React.CSSProperties}>
      {w}
    </span>
  );
  return (
    <h1 className={`rise font-display leading-[0.96] tracking-[-0.03em] text-balance ${className}`}>
      {words.slice(0, cut).flatMap((w, i) => [word(w, i), " "])}
      <em className="rise">{words.slice(cut).flatMap((w, i) => [word(w, cut + i), " "])}</em>
    </h1>
  );
}

/** Steps are a real sequence, so they keep their numbers and read as a list, top to bottom. */
export function StepRows({ items }: { items: { title: string; text: string }[] }) {
  return (
    <ol className="border-b">
      {items.map((step, i) => (
        <li key={step.title} className="reveal grid gap-x-8 gap-y-2 border-t py-6 sm:grid-cols-[3rem_minmax(0,5fr)_minmax(0,6fr)] sm:items-baseline sm:py-7">
          <span className="font-display text-muted-foreground text-2xl italic tabular-nums" aria-hidden>
            {i + 1}
          </span>
          <h3 className="font-display text-2xl tracking-[-0.01em] sm:text-3xl">{step.title}</h3>
          <p className="text-muted-foreground max-w-[58ch] text-lg leading-relaxed">{step.text}</p>
        </li>
      ))}
    </ol>
  );
}

export function CheckRows({ items }: { items: string[] }) {
  return (
    <ul className="border-b">
      {items.map((item) => (
        <li key={item} className="reveal flex gap-4 border-t py-5 text-xl leading-relaxed">
          <Check className="mt-1.5 size-5 shrink-0" aria-hidden />
          <span>{item}</span>
        </li>
      ))}
    </ul>
  );
}

/** A statement whose words go from grey to black as it crosses the screen. */
export function FillText({ text, className = "font-display max-w-[26ch] text-[clamp(2rem,5.2vw,4.25rem)] leading-[1.06] tracking-[-0.025em] text-pretty" }: { text: string; className?: string }) {
  const words = text.split(" ");
  return (
    <p className={`fill ${className}`}>
      {words.flatMap((w, i) => {
        const s = 8 + (52 * i) / words.length;
        return [
          <span key={i} style={{ "--s": `${s.toFixed(1)}%`, "--e": `${(s + 8).toFixed(1)}%` } as React.CSSProperties}>
            {w}
          </span>,
          " ",
        ];
      })}
    </p>
  );
}

/** An app screen on a sheet of the page's paper, tipping up as it arrives. */
export function Screen({ preview, onInk = false }: { preview: Extract<Block, { kind: "preview" }>; onInk?: boolean }) {
  const Preview = PREVIEWS[preview.which];
  return (
    <figure className="tilt-in flex min-w-0 flex-col gap-3">
      <div className={onInk ? "bg-background text-foreground rounded-2xl p-3 sm:p-6" : "bg-secondary rounded-2xl p-3 sm:p-6"}>
        <Preview />
      </div>
      <figcaption className={`${onInk ? "text-ink-muted" : "text-muted-foreground"} text-sm`}>{preview.caption}</figcaption>
    </figure>
  );
}

/** The foot of every public page: one line, the button, and the name as large as the page. */
export function Closing({ lead, tail, action }: { lead: string; tail: string; action: Action }) {
  return (
    <div className="bg-secondary -mb-24 overflow-clip">
      <div className={`${shell} flex flex-col items-center gap-8 pt-28 text-center sm:pt-36`}>
        <p className="grow-in font-display max-w-[14ch] text-5xl leading-[1.02] tracking-[-0.03em] text-balance sm:text-7xl">
          {lead} <em>{tail}</em>
        </p>
        <ActionLink action={action} />
      </div>
      <p aria-hidden className="letters font-display mt-16 -mb-[0.16em] text-center text-[34vw] leading-[0.8] tracking-[-0.04em] select-none sm:mt-24">
        {[...productName].map((ch, i) => (
          <span key={i} style={{ "--i": i } as React.CSSProperties}>
            {ch}
          </span>
        ))}
      </p>
    </div>
  );
}
