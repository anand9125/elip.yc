"use client";

import { AlertTriangle, Loader2 } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

/**
 * While a list loads: card-shaped placeholders the size of the rows to come
 * (no jump when they arrive). With a `label` (a slow step), the words say what
 * is happening instead.
 */
export function Loading({ label, rows = 3 }: { label?: string; rows?: number }) {
  if (label)
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm" role="status">
        <Loader2 className="size-4 motion-safe:animate-spin" aria-hidden /> {label}
      </p>
    );
  return (
    <div role="status" className="flex flex-col gap-3">
      <span className="sr-only">Loading…</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} aria-hidden className="bg-card flex flex-col gap-2 rounded-xl border p-4">
          <div className="bg-muted h-4 w-1/3 rounded motion-safe:animate-pulse" />
          <div className="bg-muted h-3 w-2/3 rounded motion-safe:animate-pulse" />
        </div>
      ))}
    </div>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="text-destructive flex flex-wrap items-center gap-3 text-sm">
      <span className="flex items-center gap-2">
        <AlertTriangle className="size-4 shrink-0" aria-hidden /> {message}
      </span>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

/** The product's one date format (lib/format.ts). */
export const when = formatDate;

/** Run `load` when it changes (on mount, and when its inputs change), from a task rather than the effect body. */
export function useLoad(load: () => void | Promise<void>) {
  React.useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);
}
