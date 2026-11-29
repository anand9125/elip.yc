import { describe, expect, it } from "vitest";

import { formatDate } from "./format";

describe("formatDate", () => {
  it("shows a calendar day as that day, whatever the time zone", () => {
    expect(formatDate("2026-11-02")).toBe(new Date(Date.UTC(2026, 10, 2)).toLocaleDateString(undefined, { dateStyle: "medium", timeZone: "UTC" }));
  });
  it("shows a timestamp with or without the time", () => {
    const iso = "2026-11-29T14:02:04Z";
    expect(formatDate(iso)).toBe(new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }));
    expect(formatDate(iso, true)).toContain(new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }));
  });
  it("is empty for nothing and leaves junk alone", () => {
    expect(formatDate(null)).toBe("");
    expect(formatDate("soon")).toBe("soon");
  });
});
