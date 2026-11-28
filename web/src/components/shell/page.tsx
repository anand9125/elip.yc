import type { LucideIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function PageHeader({ title, description }: { title: string; description?: string }) {
  return (
    <div className="flex flex-col gap-1 border-b px-4 py-5 sm:px-8 sm:py-6">
      <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
      {description && <p className="text-muted-foreground max-w-prose text-sm">{description}</p>}
    </div>
  );
}

export function PageBody({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("flex flex-1 flex-col px-4 py-6 sm:px-8 sm:py-8", className)}>{children}</div>;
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
