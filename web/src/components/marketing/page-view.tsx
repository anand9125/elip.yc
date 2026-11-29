import type { Metadata } from "next";
import Link from "next/link";

import { productName, siteUrl } from "@/lib/config";

import type { Action, Block, Page } from "./content";
import { PREVIEWS } from "./previews";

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

const primary =
  "bg-primary text-primary-foreground hover:bg-primary/90 inline-flex min-h-11 items-center justify-center rounded-md px-5 text-base font-medium";

export function PrimaryAction({ action }: { action: Action }) {
  return (
    <Link href={action.href} className={primary} data-testid="primary-action">
      {action.label}
    </Link>
  );
}

function BlockView({ b }: { b: Block }) {
  switch (b.kind) {
    case "p":
      return <p className="max-w-[65ch] text-base leading-relaxed">{b.text}</p>;
    case "list":
      return (
        <ul className="flex max-w-[65ch] list-disc flex-col gap-2 pl-5 leading-relaxed">
          {b.items.map((i) => (
            <li key={i}>{i}</li>
          ))}
        </ul>
      );
    case "steps":
      return (
        <ol className="grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
          {b.items.map((s, i) => (
            <li key={s.title} className="flex flex-col gap-1">
              <span className="text-primary font-mono text-sm" aria-hidden>
                {String(i + 1).padStart(2, "0")}
              </span>
              <h3 className="text-lg font-semibold">{s.title}</h3>
              <p className="text-muted-foreground leading-relaxed">{s.text}</p>
            </li>
          ))}
        </ol>
      );
    case "qa":
      return (
        <dl className="flex max-w-[70ch] flex-col divide-y border-y">
          {b.items.map((x) => (
            <div key={x.q} className="flex flex-col gap-2 py-5">
              <dt className="text-lg font-semibold">{x.q}</dt>
              <dd className="text-muted-foreground leading-relaxed">{x.a}</dd>
            </div>
          ))}
        </dl>
      );
    case "terms":
      return (
        <dl className="flex flex-col divide-y border-y">
          {b.rows.map((r) => (
            <div key={r.term} className="grid gap-1 py-4 sm:grid-cols-[14rem_1fr] sm:gap-6">
              <dt className="font-semibold">{r.term}</dt>
              <dd className="text-muted-foreground max-w-[65ch] leading-relaxed">{r.value}</dd>
            </div>
          ))}
        </dl>
      );
    case "preview": {
      const Preview = PREVIEWS[b.which];
      return (
        <figure className="flex w-full max-w-2xl flex-col gap-3">
          <Preview />
          <figcaption className="text-muted-foreground text-sm">{b.caption}</figcaption>
        </figure>
      );
    }
  }
}

export function PageView({ page }: { page: Page }) {
  const legal = Boolean(page.draft);
  return (
    <article className={legal ? "mx-auto max-w-3xl px-4 sm:px-6" : "mx-auto max-w-6xl px-4 sm:px-6"}>
      <header className={legal ? "pt-12 pb-8 sm:pt-16" : "pt-16 pb-14 sm:pt-24 sm:pb-20"}>
        {page.eyebrow && (
          <p
            className={
              legal
                ? "border-destructive/30 bg-destructive/10 text-destructive mb-6 w-fit rounded-md border px-3 py-1 text-sm font-medium"
                : "text-primary mb-4 text-sm font-medium"
            }
            data-testid={legal ? "draft-notice" : undefined}
          >
            {page.eyebrow}
          </p>
        )}
        <h1 className={legal ? "text-3xl font-semibold tracking-tight sm:text-4xl" : "max-w-[18ch] text-4xl leading-[1.08] font-semibold tracking-tight text-balance sm:text-6xl"}>
          {page.headline}
        </h1>
        <p className="text-muted-foreground mt-6 max-w-[58ch] text-lg leading-relaxed">{page.lede}</p>
        {(page.action || page.secondary) && (
          <div className="mt-8 flex flex-col items-start gap-4 sm:flex-row sm:items-center sm:gap-6">
            {page.action && <PrimaryAction action={page.action} />}
            {page.secondary && (
              <Link href={page.secondary.href} className="text-primary rounded-sm underline underline-offset-4">
                {page.secondary.label}
              </Link>
            )}
          </div>
        )}
      </header>
      <div className={legal ? "flex flex-col gap-10" : "flex flex-col gap-20"}>
        {page.sections.map((s) => {
          const heading = (
            <h2 id={`${s.id}-h`} className={legal ? "text-xl font-semibold" : "text-2xl font-semibold tracking-tight sm:text-3xl"}>
              {s.heading}
            </h2>
          );
          const previews = s.blocks.filter((b) => b.kind === "preview");
          // L4: on a wide screen a preview sits beside its words, not under them.
          if (!legal && previews.length > 0) {
            const words = s.blocks.filter((b) => b.kind !== "preview");
            return (
              <section
                key={s.id}
                id={s.id}
                aria-labelledby={`${s.id}-h`}
                className="grid scroll-mt-8 items-start gap-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-12"
              >
                <div className="flex flex-col gap-5">
                  {heading}
                  {words.map((b, i) => (
                    <BlockView key={i} b={b} />
                  ))}
                </div>
                <div className="flex flex-col gap-5">
                  {previews.map((b, i) => (
                    <BlockView key={i} b={b} />
                  ))}
                </div>
              </section>
            );
          }
          return (
            <section key={s.id} id={s.id} aria-labelledby={`${s.id}-h`} className="flex scroll-mt-8 flex-col gap-5">
              {heading}
              {s.blocks.map((b, i) => (
                <BlockView key={i} b={b} />
              ))}
            </section>
          );
        })}
      </div>
      {page.action && !legal && (
        <div className="mt-20 flex flex-col items-start gap-4 border-t pt-10">
          <p className="text-xl font-semibold">{page.slug === "companies" || page.slug === "pricing" ? "Ready to hire?" : "Ready when you are."}</p>
          <PrimaryAction action={page.action} />
        </div>
      )}
    </article>
  );
}
