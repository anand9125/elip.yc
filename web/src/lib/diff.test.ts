import { describe, expect, it } from "vitest";

import { diffWords, side } from "./diff";

const join = (segs: { text: string }[]) => segs.map((s) => s.text).join("");

describe("diffWords", () => {
  it("marks the words that changed and keeps both sides exact", () => {
    const before = "Led the rebuild of the merchant settlement ledger in Go, cutting reconciliation breaks by 70 percent.";
    const after = "Cut reconciliation breaks by 70 percent by leading the rebuild of the merchant settlement ledger in Go.";
    const segs = diffWords(before, after);
    expect(join(side(segs, "before"))).toBe(before);
    expect(join(side(segs, "after"))).toBe(after);
    const added = segs.filter((s) => s.kind === "added").map((s) => s.text).join("|");
    expect(added).toContain("Cut");
    expect(segs.some((s) => s.kind === "same" && s.text.includes("rebuild of the merchant settlement ledger in"))).toBe(true);
  });

  it("returns one same segment when nothing changed", () => {
    expect(diffWords("Python, Go", "Python, Go")).toEqual([{ kind: "same", text: "Python, Go", beforeText: "Python, Go" }]);
  });

  it("handles a reordered skills list", () => {
    const segs = diffWords("Python, PostgreSQL, Go, Kubernetes", "Go, Kubernetes, Python, PostgreSQL");
    expect(join(side(segs, "before"))).toBe("Python, PostgreSQL, Go, Kubernetes");
    expect(join(side(segs, "after"))).toBe("Go, Kubernetes, Python, PostgreSQL");
  });

  it("handles empty text on either side", () => {
    expect(diffWords("", "New words")).toEqual([{ kind: "added", text: "New words" }]);
    expect(diffWords("Old words", "")).toEqual([{ kind: "removed", text: "Old words" }]);
  });

  it("treats a single changed word as just that word", () => {
    const segs = diffWords("Built payment APIs in Python.", "Built payment services in Python.");
    expect(segs.map(({ kind, text }) => ({ kind, text }))).toEqual([
      { kind: "same", text: "Built payment " },
      { kind: "removed", text: "APIs " },
      { kind: "added", text: "services " },
      { kind: "same", text: "in Python." },
    ]);
  });

  it("does not match the spaces of a moved phrase", () => {
    const segs = diffWords("Rebuilt the ledger in Go, cutting breaks.", "Cut breaks by rebuilding the ledger in Go.");
    const before = side(segs, "before");
    // No removed run is split by a lone matched space.
    expect(before.every((s) => s.kind !== "same" || s.text.trim() !== "")).toBe(true);
  });

  it("keeps each side exact when only the spacing differs", () => {
    const segs = diffWords("Python,  Go", "Python, Go");
    expect(join(side(segs, "before"))).toBe("Python,  Go");
    expect(join(side(segs, "after"))).toBe("Python, Go");
  });
});
