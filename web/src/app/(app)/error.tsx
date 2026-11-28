"use client";

import { TriangleAlert } from "lucide-react";
import { useEffect } from "react";

import { RetryButton } from "@/components/shell/retry-button";

export default function SectionError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16 text-center">
      <TriangleAlert className="text-destructive size-8" aria-hidden />
      <h2 className="text-lg font-semibold">This page did not load</h2>
      <p className="text-muted-foreground max-w-sm text-sm">
        Something went wrong on our side. Try again; if it keeps happening, reload the page.
      </p>
      <RetryButton onRetry={retry} />
    </div>
  );
}
