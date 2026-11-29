"use client";

import * as React from "react";

import { cn } from "@/lib/utils";

export const CODE_LENGTH = 6;

type CodeInputProps = {
  value: string;
  onChange: (value: string) => void;
  /** Called once all six digits are in. */
  onComplete?: (code: string) => void;
  disabled?: boolean;
  invalid?: boolean;
  /** The code was accepted: the boxes turn solid, one after another. */
  success?: boolean;
  autoFocus?: boolean;
  describedBy?: string;
};

/**
 * Six one-digit boxes. Typing moves to the next box, Backspace on an empty
 * box goes back, arrow keys move, and pasting a code (from any box) fills
 * them all. Only digits are kept.
 */
export function CodeInput({
  value,
  onChange,
  onComplete,
  disabled,
  invalid,
  success,
  autoFocus,
  describedBy,
}: CodeInputProps) {
  const refs = React.useRef<Array<HTMLInputElement | null>>([]);
  const digits = Array.from({ length: CODE_LENGTH }, (_, i) => value[i] ?? "");

  const focus = (index: number) => {
    const box = refs.current[Math.max(0, Math.min(CODE_LENGTH - 1, index))];
    box?.focus();
    box?.select();
  };

  const commit = (next: string, focusIndex: number) => {
    const clean = next.replace(/\D/g, "").slice(0, CODE_LENGTH);
    onChange(clean);
    focus(focusIndex);
    if (clean.length === CODE_LENGTH) onComplete?.(clean);
  };

  const fill = (index: number, text: string) => {
    const incoming = text.replace(/\D/g, "");
    if (!incoming) return;
    // A whole code (paste or autofill) replaces everything.
    if (incoming.length >= CODE_LENGTH) {
      commit(incoming.slice(0, CODE_LENGTH), CODE_LENGTH - 1);
      return;
    }
    // Digits stay contiguous: typing past the end appends.
    const start = Math.min(index, value.length);
    const next = (value.slice(0, start) + incoming + value.slice(start + incoming.length)).slice(
      0,
      CODE_LENGTH,
    );
    commit(next, start + incoming.length);
  };

  return (
    <div
      role="group"
      aria-label="Sign-in code"
      aria-describedby={describedBy}
      className={cn("flex gap-2 sm:gap-3", invalid && "shake")}
    >
      {digits.map((digit, index) => (
        <input
          key={index}
          ref={(el) => {
            refs.current[index] = el;
          }}
          aria-label={`Digit ${index + 1} of ${CODE_LENGTH}`}
          aria-invalid={invalid || undefined}
          inputMode="numeric"
          autoComplete={index === 0 ? "one-time-code" : "off"}
          pattern="[0-9]*"
          maxLength={index === 0 ? CODE_LENGTH : 1}
          autoFocus={autoFocus && index === 0}
          disabled={disabled}
          value={digit}
          style={success ? { transitionDelay: `${index * 70}ms` } : undefined}
          className={cn(
            "border-input bg-card h-14 w-full min-w-0 flex-1 rounded-xl border text-center text-2xl font-medium tabular-nums transition-[border-color,scale] duration-200 focus:scale-[1.04] sm:h-16",
            "focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1 disabled:opacity-50",
            invalid && "border-destructive",
            digit && "digit-pop border-foreground",
            success && "bg-foreground text-background disabled:opacity-100",
          )}
          onChange={(event) => {
            const text = event.target.value;
            if (text === "") {
              const next = value.slice(0, index) + value.slice(index + 1);
              onChange(next);
              return;
            }
            // A whole code (autofill) fills every box; otherwise the newest digit wins.
            fill(index, text.replace(/\D/g, "").length >= CODE_LENGTH ? text : text.slice(-1));
          }}
          onPaste={(event) => {
            event.preventDefault();
            fill(index, event.clipboardData.getData("text"));
          }}
          onKeyDown={(event) => {
            if (event.key === "Backspace" && !digit && index > 0) {
              event.preventDefault();
              onChange(value.slice(0, index - 1) + value.slice(index));
              focus(index - 1);
            } else if (event.key === "ArrowLeft") {
              event.preventDefault();
              focus(index - 1);
            } else if (event.key === "ArrowRight") {
              event.preventDefault();
              focus(index + 1);
            }
          }}
          onFocus={(event) => event.target.select()}
        />
      ))}
    </div>
  );
}
