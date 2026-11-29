import { describe, expect, it } from "vitest";

import { errorMessage, readCookie, signInUrl } from "./client";
import { safeNext } from "../paths";

describe("api helpers", () => {
  it("reads a cookie", () => {
    expect(readCookie("elip_csrf", "a=1; elip_csrf=abc%3D; b=2")).toBe("abc=");
    expect(readCookie("missing", "a=1")).toBeUndefined();
  });

  it("builds the sign-in URL with the page to return to", () => {
    expect(signInUrl("/matches")).toBe("/sign-in?next=%2Fmatches");
    expect(signInUrl("/settings?tab=a")).toBe("/sign-in?next=%2Fsettings%3Ftab%3Da");
    expect(signInUrl("/")).toBe("/sign-in");
    expect(signInUrl("/sign-in?next=/x")).toBe("/sign-in");
  });

  it("only follows same-site paths after sign-in", () => {
    expect(safeNext("/resume")).toBe("/resume");
    expect(safeNext(["/chat", "/x"])).toBe("/chat");
    expect(safeNext("https://evil.example")).toBe("/");
    expect(safeNext("//evil.example")).toBe("/");
    expect(safeNext("/\\evil")).toBe("/");
    expect(safeNext(undefined)).toBe("/");
    expect(safeNext("/sign-in")).toBe("/");
  });

  it("shows the API's message", () => {
    expect(errorMessage({ error: { code: "x", message: "Nope." } })).toBe("Nope.");
    expect(errorMessage(undefined, "Fallback")).toBe("Fallback");
  });
});

describe("daily limits", () => {
  it("turns a quota_<action> 429 into a plain sentence", async () => {
    const { errorMessage, quotaMessage } = await import("./client");
    expect(errorMessage({ error: { code: "quota_match_run", message: "x" } })).toMatch(/search again tomorrow/);
    expect(errorMessage({ error: { code: "quota_something_new", message: "x" } })).toMatch(/today's limit/);
    expect(quotaMessage("not_found")).toBeNull();
    expect(errorMessage({ error: { code: "not_found", message: "No such role." } })).toBe("No such role.");
  });
});
