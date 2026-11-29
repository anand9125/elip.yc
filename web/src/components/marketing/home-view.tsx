import { ArrowRight, Plus } from "lucide-react";
import Link from "next/link";

import { productName } from "@/lib/config";

import { PAGES, type Block, type Section } from "./content";
import { MorningDemo } from "./morning-demo";
import { ActionLink, CheckRows, Closing, FillText, Headline, Screen, SecondaryLink, StepRows, h2, shell, textLink } from "./parts";
import { Wall } from "./wall";

/**
 * The home page: a note from a friend, in the morning. Black and white only,
 * a serif for the voice, and one working picture (the dealbreaker demo).
 * Every word still comes from `content.ts`, so `/text/home` says the same
 * thing; the demo and the wall are example data like the other previews.
 */
const page = PAGES.home;

const find = (id: string): Section | undefined => page.sections.find((s) => s.id === id);
const section = (id: string): Section => find(id)!;
const block = <K extends Block["kind"]>(s: Section, kind: K) => s.blocks.find((b): b is Extract<Block, { kind: K }> => b.kind === kind);

function Hero() {
  return (
    <header>
      <div className={`${shell} grid gap-x-12 gap-y-12 pt-14 pb-20 sm:pt-20 lg:grid-cols-[minmax(0,6fr)_minmax(0,7fr)] lg:pb-24`}>
        <div className="flex flex-col items-start lg:pt-6">
          <Headline text={page.headline} />
          <p className="text-foreground/80 mt-7 max-w-[46ch] text-lg leading-relaxed text-pretty sm:text-xl">{page.lede}</p>
          <div className="mt-9 flex flex-wrap items-center gap-x-7 gap-y-5">
            <ActionLink action={page.action!} />
            {page.secondary && <SecondaryLink action={page.secondary} />}
          </div>
        </div>
        <figure className="note-rise flex min-w-0 flex-col gap-3">
          <MorningDemo />
          <figcaption className="text-foreground/70 text-sm">A morning in {productName}. Example data; the switches really work.</figcaption>
        </figure>
      </div>
    </header>
  );
}

function HowItWorks() {
  const s = section("how");
  return (
    <section id={s.id} aria-labelledby={`${s.id}-h`} className={`${shell} scroll-mt-24`}>
      <h2 id={`${s.id}-h`} className={h2}>
        {s.heading}
      </h2>
      <div className="mt-12">
        <StepRows items={block(s, "steps")!.items} />
      </div>
    </section>
  );
}

/** Words beside the app screen it describes; `flip` swaps the sides on a wide screen. */
function Proof({ id, flip = false, onInk = false }: { id: string; flip?: boolean; onInk?: boolean }) {
  const s = section(id);
  return (
    <section id={s.id} aria-labelledby={`${s.id}-h`} className={`${shell} grid scroll-mt-24 items-center gap-x-16 gap-y-8 lg:grid-cols-2`}>
      <div className={`flex flex-col gap-5 ${flip ? "lg:order-2" : ""}`}>
        <h2 id={`${s.id}-h`} className={h2}>
          {s.heading}
        </h2>
        <p className={`${onInk ? "text-ink-muted" : "text-muted-foreground"} max-w-[50ch] text-lg leading-relaxed text-pretty sm:text-xl`}>{block(s, "p")?.text}</p>
      </div>
      <Screen preview={block(s, "preview")!} onInk={onInk} />
    </section>
  );
}

/** Shown only while the home content has a "pay" section. */
function WhoPays() {
  const pay = find("pay");
  if (!pay) return null;
  return (
    <section id={pay.id} aria-labelledby={`${pay.id}-h`} className={`${shell} flex scroll-mt-24 flex-col items-start gap-8`}>
      <h2 id={`${pay.id}-h`} className="text-muted-foreground text-lg font-medium">
        {pay.heading}
      </h2>
      <FillText text={block(pay, "p")!.text} />
      <Link href="/pricing" className={`${textLink} text-lg`}>
        Pricing, in full
        <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
      </Link>
    </section>
  );
}

function Privacy() {
  const privacy = section("privacy");
  return (
    <section id={privacy.id} aria-labelledby={`${privacy.id}-h`} className={`${shell} grid scroll-mt-24 gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)]`}>
      <h2 id={`${privacy.id}-h`} className={h2}>
        {privacy.heading}
      </h2>
      <CheckRows items={block(privacy, "list")!.items} />
    </section>
  );
}

function Questions() {
  const s = section("questions");
  return (
    <section id={s.id} aria-labelledby={`${s.id}-h`} className={`${shell} grid scroll-mt-24 gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)]`}>
      <div className="flex flex-col items-start gap-5">
        <h2 id={`${s.id}-h`} className={h2}>
          {s.heading}
        </h2>
        <Link href="/questions" className={textLink}>
          Every question, answered
          <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
        </Link>
      </div>
      <div className="border-b">
        {block(s, "qa")!.items.map((x) => (
          <details key={x.q} name="home-questions" className="reveal group border-t">
            <summary className="flex min-h-16 cursor-pointer list-none items-center justify-between gap-6 py-4 text-xl font-medium [&::-webkit-details-marker]:hidden">
              {x.q}
              <Plus className="text-muted-foreground size-5 shrink-0 transition-transform duration-200 group-open:rotate-45" aria-hidden />
            </summary>
            <p className="text-muted-foreground max-w-[62ch] pb-6 text-lg leading-relaxed">{x.a}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

export function HomeView() {
  return (
    <article className="flex flex-col gap-28 sm:gap-36">
      <div className="scroll-progress" aria-hidden />
      <Hero />
      <Wall />
      <HowItWorks />
      <div className="band-open bg-ink text-ink-foreground flex flex-col gap-24 py-24 sm:gap-32 sm:py-32">
        <Proof id="match" onInk />
        <Proof id="set-aside" flip onInk />
      </div>
      <Proof id="resume" />
      <WhoPays />
      <Privacy />
      <Questions />
      <Closing lead="Ready" tail="when you are." action={page.action!} />
    </article>
  );
}
