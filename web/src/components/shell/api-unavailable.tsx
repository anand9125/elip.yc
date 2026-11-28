import { CloudOff } from "lucide-react";

import { RetryButton } from "@/components/shell/retry-button";

export function ApiUnavailable({ message }: { message: string }) {
  return (
    <main className="flex min-h-dvh items-center justify-center px-4">
      <div role="alert" className="flex max-w-sm flex-col items-center gap-3 text-center">
        <CloudOff className="text-muted-foreground size-8" aria-hidden />
        <h1 className="text-lg font-semibold">We cannot reach the server</h1>
        <p className="text-muted-foreground text-sm">
          Your work is safe. Try again in a moment.
        </p>
        <p className="text-muted-foreground font-mono text-xs">{message}</p>
        <RetryButton />
      </div>
    </main>
  );
}
