"use client";

import * as React from "react";

import { signOut } from "@/components/shell/sign-out";
import { Button } from "@/components/ui/button";
import { setTheme, type Theme } from "@/lib/theme";
import { useTheme } from "@/lib/use-theme";
import { cn } from "@/lib/utils";

const OPTIONS: Array<{ value: Theme; label: string }> = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "system", label: "Match device" },
];

export function ThemeChoice() {
  const theme = useTheme();
  return (
    <fieldset>
      <legend className="sr-only">Theme</legend>
      <div className="bg-secondary inline-flex flex-wrap gap-1 rounded-lg p-1">
        {OPTIONS.map((option) => (
          <label
            key={option.value}
            className={cn(
              "cursor-pointer rounded-md px-3 py-1.5 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
              theme === option.value ? "bg-card font-medium shadow-sm" : "text-muted-foreground",
            )}
          >
            <input
              type="radio"
              name="theme"
              value={option.value}
              checked={theme === option.value}
              onChange={() => {
                setTheme(option.value);
              }}
              className="sr-only"
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function SessionControls() {
  const [busy, setBusy] = React.useState<"here" | "everywhere" | null>(null);
  return (
    <div className="flex flex-wrap gap-3">
      <Button
        variant="outline"
        disabled={busy !== null}
        onClick={() => {
          setBusy("here");
          void signOut(false);
        }}
      >
        {busy === "here" ? "Signing out…" : "Sign out"}
      </Button>
      <Button
        variant="outline"
        className="text-destructive"
        disabled={busy !== null}
        onClick={() => {
          setBusy("everywhere");
          void signOut(true);
        }}
      >
        {busy === "everywhere" ? "Signing out…" : "Sign out everywhere"}
      </Button>
    </div>
  );
}
