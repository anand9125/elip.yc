"use client";

import { Loader2, MailX } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { ErrorNote } from "@/components/company/states";
import { Button, buttonVariants } from "@/components/ui/button";

type State = "ready" | "busy" | "done" | "error";

/** The confirm step for the email's "Stop these emails" link (L3 made the link need one). */
export function UnsubscribeConfirm({ token }: { token: string | null }) {
  const [state, setState] = React.useState<State>(token ? "ready" : "error");

  async function confirm() {
    setState("busy");
    try {
      const res = await fetch(`/api/delivery/digest/unsubscribe?token=${encodeURIComponent(token ?? "")}`, {
        method: "POST",
        credentials: "omit",
      });
      setState(res.ok ? "done" : "error");
    } catch {
      setState("error");
    }
  }

  if (state === "done")
    return (
      <div className="flex flex-col gap-3" role="status" data-testid="unsubscribed">
        <p>Done. We will not send you the morning email any more.</p>
        <p className="text-muted-foreground text-sm">
          Your matches still appear in the app. You can turn the email back on in Settings at any time.
        </p>
        <Link href="/settings" className={buttonVariants({ variant: "outline", className: "w-fit" })}>
          Open Settings
        </Link>
      </div>
    );
  if (state === "error")
    return (
      <div className="flex flex-col gap-3" data-testid="unsubscribe-error">
        <ErrorNote message="This link is not valid." />
        <p className="text-muted-foreground text-sm">
          It may be incomplete. You can turn the morning email off in Settings, under Morning email.
        </p>
        <Link href="/settings" className={buttonVariants({ variant: "outline", className: "w-fit" })}>
          Open Settings
        </Link>
      </div>
    );
  return (
    <div className="flex flex-col gap-4" data-testid="unsubscribe-confirm">
      <p className="text-muted-foreground">
        You will stop getting your new matches by email each morning. Your matches, chat and settings stay as they
        are, and you can turn the email back on in Settings.
      </p>
      <Button className="w-fit" onClick={() => void confirm()} disabled={state === "busy"}>
        {state === "busy" ? <Loader2 className="animate-spin" /> : <MailX />} Stop the morning email
      </Button>
    </div>
  );
}
