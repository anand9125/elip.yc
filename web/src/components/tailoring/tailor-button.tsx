"use client";

import { Loader2, WandSparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { startDraft } from "@/lib/api/tailoring";

/** "Tailor my resume" for one job: starts a draft and opens its review screen. */
export function TailorButton({ jobId, size = "sm", variant = "outline" }: { jobId: string; size?: "sm" | "default"; variant?: "outline" | "default" | "ghost" }) {
  const router = useRouter();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  return (
    <span className="inline-flex flex-col gap-1">
      <Button
        size={size}
        variant={variant}
        disabled={busy}
        data-testid="tailor"
        onClick={async () => {
          setBusy(true);
          setError(null);
          const started = await startDraft(jobId);
          if (started.ok) router.push(`/resume/tailored/${started.id}`);
          else {
            setBusy(false);
            setError(started.message);
          }
        }}
      >
        {busy ? <Loader2 className="animate-spin" /> : <WandSparkles />} Tailor my resume
      </Button>
      {error && (
        <span role="alert" className="text-destructive text-xs">
          {error}
        </span>
      )}
    </span>
  );
}
