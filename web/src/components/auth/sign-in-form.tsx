"use client";

import { ArrowLeft, ArrowRight, Loader2, Mail } from "lucide-react";
import * as React from "react";

import { CODE_LENGTH, CodeInput } from "@/components/auth/code-input";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi, errorMessage } from "@/lib/api/client";
import { cn } from "@/lib/utils";

const GOOGLE_ERRORS: Record<string, string> = {
  google_cancelled: "Google sign-in was cancelled. Try again, or use a code by email.",
  google_failed: "Google sign-in did not complete. Try again, or use a code by email.",
  account_disabled: "This account is disabled.",
};

/** A heading that arrives word by word (see .rise in globals.css). */
function Rise({ text }: { text: string }) {
  return (
    <h1 className="rise font-display text-5xl leading-none tracking-[-0.03em] text-balance">
      {text.split(" ").map((w, i) => (
        <React.Fragment key={i}>
          <span style={{ "--i": i } as React.CSSProperties}>{w}</span>{" "}
        </React.Fragment>
      ))}
    </h1>
  );
}

type Step = { name: "email" } | { name: "code"; email: string };

function useCountdown() {
  const [secondsLeft, setSecondsLeft] = React.useState(0);
  React.useEffect(() => {
    if (secondsLeft <= 0) return;
    const timer = window.setTimeout(() => setSecondsLeft((s) => s - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [secondsLeft]);
  return [secondsLeft, setSecondsLeft] as const;
}

function retryAfter(error: unknown): number | undefined {
  const details = (error as { error?: { details?: { retry_after_seconds?: unknown } } })?.error
    ?.details;
  const value = details?.retry_after_seconds;
  return typeof value === "number" ? value : undefined;
}

export function SignInForm({
  next,
  googleEnabled,
  initialError,
  heading = "Sign in",
  help = "We will email you a six-digit code. No password needed. New here? The same code creates your account.",
}: {
  next: string;
  googleEnabled: boolean;
  initialError?: string;
  /** The words above the email field; the sign-in page fits them to who is arriving. */
  heading?: string;
  help?: string;
}) {
  const [step, setStep] = React.useState<Step>({ name: "email" });
  const [email, setEmail] = React.useState("");
  const [code, setCode] = React.useState("");
  const [error, setError] = React.useState<string | undefined>(
    initialError ? (GOOGLE_ERRORS[initialError] ?? "Sign-in did not complete. Try again.") : undefined,
  );
  const [notice, setNotice] = React.useState<string | undefined>();
  const [busy, setBusy] = React.useState(false);
  const [done, setDone] = React.useState(false);
  const [resendIn, setResendIn] = useCountdown();
  const verifying = React.useRef(false);

  const requestCode = async (address: string): Promise<boolean> => {
    setBusy(true);
    setError(undefined);
    setNotice(undefined);
    try {
      const { data, error: apiError } = await browserApi().POST("/api/auth/email/request", {
        body: { email: address },
      });
      if (data) {
        setResendIn(data.resend_after_seconds);
        return true;
      }
      const wait = retryAfter(apiError);
      if (wait) setResendIn(wait);
      setError(errorMessage(apiError, "We could not send a code. Try again."));
      return false;
    } catch {
      setError("We could not reach the server. Check your connection and try again.");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const onEmailSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const address = email.trim();
    if (!address || !address.includes("@")) {
      setError("Enter your email address.");
      return;
    }
    if (await requestCode(address)) {
      setCode("");
      setStep({ name: "code", email: address });
    }
  };

  const verify = async (value: string) => {
    if (step.name !== "code" || verifying.current) return;
    if (value.length !== CODE_LENGTH) {
      setError(`Enter all ${CODE_LENGTH} digits.`);
      return;
    }
    verifying.current = true;
    setBusy(true);
    setError(undefined);
    setNotice(undefined);
    try {
      const { data, error: apiError } = await browserApi().POST("/api/auth/email/verify", {
        body: { email: step.email, code: value },
      });
      if (data) {
        setDone(true);
        setNotice("Signed in. Taking you there…");
        window.location.assign(next);
        return;
      }
      setError(errorMessage(apiError, "That code did not work. Try again."));
      setCode("");
    } catch {
      setError("We could not reach the server. Check your connection and try again.");
    } finally {
      verifying.current = false;
      setBusy(false);
    }
  };

  const resend = async () => {
    if (step.name !== "code") return;
    if (await requestCode(step.email)) {
      setCode("");
      setNotice(`A new code is on its way to ${step.email}.`);
    }
  };

  const googleHref = `/api/auth/google/start?next=${encodeURIComponent(next)}`;

  return (
    <div className="flex w-full flex-col gap-6">
      {step.name === "email" ? (
        <div key="email" className="stagger step-in flex flex-col gap-6">
          <div className="flex flex-col gap-4">
            <Rise text={heading} />
            <p className="text-muted-foreground text-base leading-relaxed">{help}</p>
          </div>
          <form className="flex flex-col gap-4" onSubmit={onEmailSubmit} noValidate>
            <div className="flex flex-col gap-2">
              <label htmlFor="email" className="text-sm font-medium">
                Email
              </label>
              <Input
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                inputMode="email"
                autoFocus
                placeholder="you@example.com"
                className="h-12 text-base"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? "sign-in-error" : undefined}
                disabled={busy}
              />
            </div>
            <Button type="submit" size="lg" className="group h-12 rounded-full transition-[background-color,scale] duration-200 active:scale-[0.98]" disabled={busy}>
              {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Mail aria-hidden />}
              Email me a code
              <ArrowRight className="-mr-1 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
            </Button>
          </form>
          {googleEnabled && (
            <>
              <div className="text-muted-foreground flex items-center gap-3 text-xs">
                <span className="bg-border h-px flex-1" />
                or
                <span className="bg-border h-px flex-1" />
              </div>
              <a href={googleHref} className={cn(buttonVariants({ variant: "outline", size: "lg" }), "h-12 rounded-full")}>
                Continue with Google
              </a>
            </>
          )}
        </div>
      ) : (
        <div key="code" className="stagger step-in flex flex-col gap-6">
          <div className="flex flex-col gap-4">
            <Rise text="Check your email" />
            <p className="text-muted-foreground text-base leading-relaxed" id="code-help">
              We sent a six-digit code to <span className="text-foreground font-medium">{step.email}</span>.
              It expires in 10 minutes.
            </p>
          </div>
          <form
            className="flex flex-col gap-4"
            onSubmit={(event) => {
              event.preventDefault();
              void verify(code);
            }}
          >
            <CodeInput
              value={code}
              onChange={(value) => {
                setCode(value);
                if (error) setError(undefined);
              }}
              onComplete={(value) => void verify(value)}
              disabled={busy || done}
              invalid={Boolean(error)}
              success={done}
              autoFocus
              describedBy={error ? "code-help sign-in-error" : "code-help"}
            />
            <Button type="submit" size="lg" className="h-12 rounded-full" disabled={busy || code.length !== CODE_LENGTH}>
              {busy && <Loader2 className="animate-spin" aria-hidden />}
              Sign in
            </Button>
          </form>
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <Button
              variant="ghost"
              size="sm"
              className="-ml-3"
              onClick={() => {
                setStep({ name: "email" });
                setError(undefined);
                setNotice(undefined);
              }}
            >
              <ArrowLeft aria-hidden />
              Use another email
            </Button>
            <Button
              variant="link"
              size="sm"
              disabled={busy || resendIn > 0}
              onClick={() => void resend()}
              aria-live="polite"
            >
              {resendIn > 0 ? `Resend code in ${resendIn}s` : "Resend code"}
            </Button>
          </div>
        </div>
      )}
      <div aria-live="assertive" className="min-h-5 text-sm">
        {error && (
          <p id="sign-in-error" role="alert" className="text-destructive">
            {error}
          </p>
        )}
        {!error && notice && (
          <p role="status" className="text-success">
            {notice}
          </p>
        )}
      </div>
    </div>
  );
}
