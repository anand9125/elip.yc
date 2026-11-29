import type { LucideIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/**
 * Page widths, one set for the whole product (L4):
 * - `focus`: one task (apply, join): a centred column.
 * - `default`: lists and forms with a side column.
 * - `wide`: pages with two columns of content (a shortlist, hires, the team,
 *   the admin console).
 */
export type PageWidth = "focus" | "default" | "wide";

const WIDTH: Record<PageWidth, string> = {
  focus: "max-w-2xl mx-auto",
  default: "max-w-5xl",
  wide: "max-w-7xl",
};

export function PageHeader({
  title,
  description,
  width = "default",
  actions,
}: {
  title: string;
  description?: string;
  width?: PageWidth;
  /** The page's main action, at the right of the title on wide screens. */
  actions?: React.ReactNode;
}) {
  return (
    <div className="border-b px-4 py-5 sm:px-8 sm:py-6">
      <div className={cn("flex w-full flex-col gap-3 sm:flex-row sm:items-end sm:justify-between", WIDTH[width])}>
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-xl font-semibold tracking-tight text-balance sm:text-2xl">{title}</h1>
          {description && <p className="text-muted-foreground max-w-prose text-sm text-pretty">{description}</p>}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function PageBody({
  children,
  className,
  width = "default",
}: {
  children: React.ReactNode;
  className?: string;
  width?: PageWidth;
}) {
  return (
    <div className="flex flex-1 flex-col px-4 py-6 sm:px-8 sm:py-8">
      <div className={cn("flex w-full flex-1 flex-col", WIDTH[width], className)}>{children}</div>
    </div>
  );
}

type EmptyStateProps = {
  icon: LucideIcon;
  title: string;
  /** What will appear here. */
  children: React.ReactNode;
  /** What to do next. */
  action?: { href: string; label: string };
  note?: string;
};

/** A real empty state: what will be here, and the next step to get it. */
export function EmptyState({ icon: Icon, title, children, action, note }: EmptyStateProps) {
  return (
    <section
      aria-labelledby="empty-title"
      className="mx-auto flex w-full max-w-lg flex-1 flex-col items-center justify-center gap-4 py-10 text-center"
    >
      <span aria-hidden className="bg-accent text-accent-foreground grid size-12 place-items-center rounded-full">
        <Icon className="size-6" />
      </span>
      <h2 id="empty-title" className="text-lg font-semibold">
        {title}
      </h2>
      <div className="text-muted-foreground flex flex-col gap-2 text-sm">{children}</div>
      {action && (
        <Link href={action.href} className={cn(buttonVariants(), "mt-2")}>
          {action.label}
        </Link>
      )}
      {note && <p className="text-muted-foreground text-xs">{note}</p>}
    </section>
  );
}

/**
 * A form or list with a narrow column beside it on wide screens (what happens
 * next, where this shows). On a phone the side column comes after.
 */
export function WithAside({ children, aside }: { children: React.ReactNode; aside: React.ReactNode }) {
  return (
    <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_18rem] lg:gap-12">
      <div className="min-w-0">{children}</div>
      <aside className="text-muted-foreground flex flex-col gap-3 text-sm lg:border-l lg:pl-8">{aside}</aside>
    </div>
  );
}

/** Numbered steps for a side column: what happens after this screen. */
export function NextSteps({ title = "What happens next", steps }: { title?: string; steps: React.ReactNode[] }) {
  return (
    <section aria-label={title} className="flex flex-col gap-3">
      <h2 className="text-foreground text-sm font-semibold">{title}</h2>
      <ol className="flex flex-col gap-3">
        {steps.map((step, i) => (
          <li key={i} className="flex gap-3">
            <span aria-hidden className="bg-accent text-accent-foreground grid size-6 shrink-0 place-items-center rounded-full text-xs font-semibold">
              {i + 1}
            </span>
            <span className="pt-0.5">{step}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
