import type { Metadata } from "next";

import { productName, siteUrl } from "@/lib/config";

import { CANDIDATE_START, type Block, type Page, type Section } from "./content";
import { ActionLink, CheckRows, Closing, FillText, Headline, Screen, SecondaryLink, StepRows, h2, shell } from "./parts";

/** Page metadata from the same content: title, description, canonical, social card. */
export function pageMetadata(page: Page): Metadata {
  const title = page.slug === "home" ? { absolute: page.title } : page.title;
  return {
    title,
    description: page.description,
    alternates: { canonical: page.path, types: { "text/plain": `/text/${page.slug}` } },
    openGraph: {
      title: page.slug === "home" ? page.title : `${page.title} · ${productName}`,
      description: page.description,
      url: page.path,
      siteName: productName,
      type: "website",
      // A page-level openGraph replaces the parent's, so name the card (opengraph-image.tsx) here.
      images: [{ url: "/opengraph-image", width: 1200, height: 630, alt: `${productName}: the few jobs a friend would send you` }],
    },
    twitter: { card: "summary_large_image", title: page.title, description: page.description, images: ["/opengraph-image"] },
    metadataBase: new URL(siteUrl),
  };
}

/** Kept under its old name for callers outside the public pages. */
export { ActionLink as PrimaryAction } from "./parts";

const pick = <K extends Block["kind"]>(s: Section, kind: K) => s.blocks.find((b): b is Extract<Block, { kind: K }> => b.kind === kind);
const twoCol = `${shell} grid scroll-mt-24 gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)]`;

/** One section, laid out by what it holds. The same data renders as text in `/text/<page>`. */
function SectionView({ s }: { s: Section }) {
  const head = (
    <h2 id={`${s.id}-h`} className={h2}>
      {s.heading}
    </h2>
  );
  const label = { id: s.id, "aria-labelledby": `${s.id}-h` };
  const steps = pick(s, "steps");
  const preview = pick(s, "preview");
  const list = pick(s, "list");
  const qa = pick(s, "qa");
  const terms = pick(s, "terms");
  const para = pick(s, "p");

  if (steps)
    return (
      <section {...label} className={`${shell} scroll-mt-24`}>
        {head}
        <div className="mt-12">
          <StepRows items={steps.items} />
        </div>
      </section>
    );
  // An app screen gets the inverted band, words on one side and the screen on the other.
  if (preview)
    return (
      <div className="band-open bg-ink text-ink-foreground py-24 sm:py-32">
        <section {...label} className={`${shell} grid scroll-mt-24 items-center gap-x-16 gap-y-8 lg:grid-cols-2`}>
          <div className="flex flex-col gap-5">
            {head}
            {para && <p className="text-ink-muted max-w-[50ch] text-lg leading-relaxed text-pretty sm:text-xl">{para.text}</p>}
          </div>
          <Screen preview={preview} onInk />
        </section>
      </div>
    );
  if (list)
    return (
      <section {...label} className={twoCol}>
        {head}
        <CheckRows items={list.items} />
      </section>
    );
  if (qa)
    return (
      <section {...label} className={twoCol}>
        <div className="lg:sticky lg:top-28 lg:self-start">{head}</div>
        <dl className="border-b">
          {qa.items.map((x) => (
            <div key={x.q} className="reveal flex flex-col gap-3 border-t py-7">
              <dt className="font-display text-2xl tracking-[-0.01em] sm:text-3xl">{x.q}</dt>
              <dd className="text-muted-foreground max-w-[62ch] text-lg leading-relaxed">{x.a}</dd>
            </div>
          ))}
        </dl>
      </section>
    );
  if (terms)
    return (
      <section {...label} className={`${shell} scroll-mt-24`}>
        {head}
        <dl className="mt-12 border-b">
          {terms.rows.map((r) => (
            <div key={r.term} className="reveal grid gap-x-8 gap-y-2 border-t py-6 sm:grid-cols-[minmax(0,4fr)_minmax(0,7fr)] sm:items-baseline sm:py-7">
              <dt className="font-display text-2xl tracking-[-0.01em] sm:text-3xl">{r.term}</dt>
              <dd className="text-muted-foreground max-w-[62ch] text-lg leading-relaxed">{r.value}</dd>
            </div>
          ))}
        </dl>
      </section>
    );
  // A short statement inks itself in at display size; a long one is set to be read.
  if (para && para.text.length <= 220)
    return (
      <section {...label} className={`${shell} flex scroll-mt-24 flex-col items-start gap-8`}>
        <h2 id={`${s.id}-h`} className="text-muted-foreground text-lg font-medium">
          {s.heading}
        </h2>
        <FillText text={para.text} />
      </section>
    );
  return (
    <section {...label} className={twoCol}>
      {head}
      <div className="flex flex-col gap-5">
        {s.blocks.map((b, i) => (b.kind === "p" ? <p key={i} className="max-w-[62ch] text-xl leading-relaxed text-pretty">{b.text}</p> : null))}
      </div>
    </section>
  );
}

/** Terms and privacy: plain reading pages, marked as drafts. */
function LegalView({ page }: { page: Page }) {
  return (
    <article className="mx-auto max-w-3xl px-4 sm:px-6">
      <header className="pt-12 pb-10 sm:pt-20">
        {page.eyebrow && (
          <p className="mb-6 w-fit rounded-full border border-foreground px-3 py-1 text-sm font-medium" data-testid="draft-notice">
            {page.eyebrow}
          </p>
        )}
        <h1 className="font-display text-5xl leading-[1.02] tracking-[-0.03em] sm:text-6xl">{page.headline}</h1>
        <p className="text-muted-foreground mt-6 max-w-[58ch] text-lg leading-relaxed">{page.lede}</p>
      </header>
      <div className="flex flex-col gap-12">
        {page.sections.map((s) => (
          <section key={s.id} id={s.id} aria-labelledby={`${s.id}-h`} className="flex scroll-mt-24 flex-col gap-4">
            <h2 id={`${s.id}-h`} className="font-display text-2xl tracking-[-0.01em] sm:text-3xl">
              {s.heading}
            </h2>
            {s.blocks.map((b, i) =>
              b.kind === "p" ? (
                <p key={i} className="max-w-[65ch] text-lg leading-relaxed">
                  {b.text}
                </p>
              ) : b.kind === "list" ? (
                <ul key={i} className="flex max-w-[65ch] list-disc flex-col gap-2 pl-5 text-lg leading-relaxed">
                  {b.items.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              ) : b.kind === "terms" ? (
                <dl key={i} className="flex flex-col divide-y border-y">
                  {b.rows.map((r) => (
                    <div key={r.term} className="grid gap-1 py-4 sm:grid-cols-[14rem_1fr] sm:gap-6">
                      <dt className="font-semibold">{r.term}</dt>
                      <dd className="text-muted-foreground max-w-[65ch] leading-relaxed">{r.value}</dd>
                    </div>
                  ))}
                </dl>
              ) : null,
            )}
          </section>
        ))}
      </div>
    </article>
  );
}

export function PageView({ page }: { page: Page }) {
  if (page.draft) return <LegalView page={page} />;
  const hiring = page.slug === "companies" || page.slug === "pricing";
  return (
    <article className="flex flex-col gap-28 sm:gap-36">
      <div className="scroll-progress" aria-hidden />
      <header className={`${shell} flex flex-col items-start pt-16 sm:pt-24`}>
        <Headline text={page.headline} className="max-w-[16ch] text-[clamp(2.75rem,8.4vw,6.5rem)]" />
        <p className="text-foreground/80 mt-8 max-w-[52ch] text-lg leading-relaxed text-pretty sm:text-2xl sm:leading-relaxed">{page.lede}</p>
        {(page.action || page.secondary) && (
          <div className="mt-10 flex flex-wrap items-center gap-x-7 gap-y-5">
            {page.action && <ActionLink action={page.action} />}
            {page.secondary && <SecondaryLink action={page.secondary} />}
          </div>
        )}
      </header>
      {page.sections.map((s) => (
        <SectionView key={s.id} s={s} />
      ))}
      <Closing lead="Ready" tail={hiring ? "to hire?" : "when you are."} action={page.action ?? CANDIDATE_START} />
    </article>
  );
}
