"use client";

import { useSyncExternalStore } from "react";

import { readTheme, subscribeTheme, type Theme } from "@/lib/theme";

/** The saved theme choice; "system" on the server and before hydration. */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribeTheme, readTheme, () => "system");
}
