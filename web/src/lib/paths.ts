/** Only same-site relative paths are followed after sign-in; anything else goes home. */
export function safeNext(value: string | string[] | undefined | null): string {
  const path = Array.isArray(value) ? value[0] : value;
  if (!path || !path.startsWith("/") || path.startsWith("//") || path.includes("\\")) return "/";
  if (path.startsWith("/sign-in")) return "/";
  return path;
}
