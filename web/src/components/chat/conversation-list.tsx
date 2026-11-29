"use client";

import { AlertTriangle, Loader2, RotateCcw } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import type { ConversationView } from "@/lib/chat/model";
import { cn } from "@/lib/utils";

type ListState = { kind: "loading" } | { kind: "ready"; items: ConversationView[] } | { kind: "error"; message: string };

function when(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  return d.toDateString() === today.toDateString()
    ? d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function ConversationList({
  state,
  activeId,
  onRetry,
  route = "/chat",
}: {
  state: ListState;
  activeId: string | null;
  onRetry: () => void;
  route?: string;
}) {
  if (state.kind === "loading") {
    return (
      <p role="status" className="text-muted-foreground flex items-center gap-2 p-4 text-sm">
        <Loader2 className="size-4 animate-spin" /> Loading…
      </p>
    );
  }
  if (state.kind === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 p-4 text-sm">
        <p className="text-destructive flex items-center gap-2">
          <AlertTriangle className="size-4" /> {state.message}
        </p>
        <Button size="sm" variant="outline" onClick={onRetry}>
          <RotateCcw /> Try again
        </Button>
      </div>
    );
  }
  if (state.items.length === 0) {
    return <p className="text-muted-foreground p-4 text-sm">No conversations yet. Your first one will show here.</p>;
  }
  return (
    <nav aria-label="Your conversations" className="min-h-0 flex-1 overflow-y-auto p-2">
      <ul className="flex flex-col gap-0.5" data-testid="conversation-list">
        {state.items.map((c) => {
          const active = c.id === activeId;
          return (
            <li key={c.id}>
              <Link
                href={`${route}/${c.id}`}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "focus-visible:outline-ring flex flex-col gap-0.5 rounded-xl px-3 py-2.5 text-sm transition-colors duration-150 focus-visible:outline-2",
                  active ? "bg-foreground text-background [&_span]:text-inherit" : "hover:bg-secondary",
                )}
              >
                <span className="truncate font-medium">{c.title || "New conversation"}</span>
                <span className="text-muted-foreground text-xs">{when(c.updated_at)}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
