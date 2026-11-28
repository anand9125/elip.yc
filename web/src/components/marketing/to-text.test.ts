import { describe, expect, it } from "vitest";

import { PAGE_LIST } from "./content";
import { indexText, pageText } from "./to-text";

describe("plain-text pages", () => {
  it("carry every heading and paragraph of the page", () => {
    for (const page of PAGE_LIST) {
      const text = pageText(page, "https://x.test");
      expect(text).toContain(page.headline);
      for (const s of page.sections) {
        expect(text).toContain(s.heading);
        for (const b of s.blocks) if (b.kind === "p") expect(text).toContain(b.text);
      }
    }
  });
  it("marks the legal pages as drafts", () => {
    for (const page of PAGE_LIST.filter((p) => p.draft)) expect(pageText(page, "")).toMatch(/Draft for legal review/);
  });
  it("lists every page in the index", () => {
    const text = indexText("https://x.test");
    for (const page of PAGE_LIST) expect(text).toContain(`/text/${page.slug}`);
  });
  it("never names the reference product", () => {
    for (const page of PAGE_LIST) expect(pageText(page, "")).not.toMatch(/elip/i);
  });
});
