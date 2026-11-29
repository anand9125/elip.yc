export type Theme = "light" | "dark" | "system";

export const THEME_KEY = "theme";

/**
 * The product is light unless the person says otherwise in Settings: "dark",
 * or "system" to follow the device. Nothing saved means light.
 *
 * Runs before first paint (inlined in the root layout) so there is no flash. */
export const themeScript = `(function(){try{var t=localStorage.getItem("${THEME_KEY}");var d=t==="dark"||(t==="system"&&matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.classList.toggle("dark",d)}catch(e){}})();`;

export function readTheme(): Theme {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === "dark" || value === "system" ? value : "light";
  } catch {
    return "light";
  }
}

export function applyTheme(theme: Theme): void {
  try {
    if (theme === "light") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Storage blocked: the choice lasts for this page only.
  }
  const dark =
    theme === "dark" ||
    (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
}

const listeners = new Set<() => void>();

export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Change the theme and tell every component showing it. */
export function setTheme(theme: Theme): void {
  applyTheme(theme);
  for (const listener of listeners) listener();
}
