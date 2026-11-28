import { describe, expect, it } from "vitest";

import { placeLine, runDetails } from "./matches-view";

const counts = { eligible: 0, retrieved: 0, reranked: 0, judged: 0, judge_cache_hits: 0, kept: 0, ruled_out: 0, removed_by_dealbreaker: 0, removed_by_location: 0, unreachable_in_retrieval: 0, collapsed_duplicates: 0, capped_per_company: 0, held_back: 0 };

describe("runDetails", () => {
  it("says only the counts that are not zero, in plain words", () => {
    const run = { counts: { ...counts, removed_by_location: 1200, collapsed_duplicates: 1, held_back: 3 } } as Parameters<typeof runDetails>[0];
    expect(runDetails(run)).toEqual([
      "1,200 jobs were in places you cannot work from.",
      "1 duplicate posting was counted once.",
      "3 good matches were held back so one company does not fill your list.",
    ]);
    expect(runDetails({ counts } as Parameters<typeof runDetails>[0])).toEqual([]);
  });
});

describe("placeLine", () => {
  it("does not repeat the work mode", () => {
    expect(placeLine(["Remote"], "Remote")).toBe("Remote");
    expect(placeLine(["Berlin", "London", "Paris"], "Hybrid")).toBe("Berlin · London — Hybrid");
    expect(placeLine([], "Remote")).toBe("Remote");
    expect(placeLine(["Mumbai"], null)).toBe("Mumbai");
  });
});
