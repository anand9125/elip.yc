import { describe, expect, it } from "vitest";

import { isRelocation, relocationAnswer } from "./preferences-editor";

const note = (value: string, statement: string) => ({ kind: "dealbreaker" as const, dimension: "other" as const, operator: "matches" as const, value, statement, weight: 1 });

describe("relocation notes", () => {
  it("reads what memory stored from chat, not only this form's wording", () => {
    expect(relocationAnswer(note("will not relocate", "I will not relocate"))).toBe("no");
    expect(relocationAnswer(note("Not willing to relocate", "I do not want to relocate."))).toBe("no");
    expect(relocationAnswer(note("won't relocate", "I'm staying in Mumbai"))).toBe("no");
    expect(relocationAnswer(note("willing to relocate anywhere", "Happy to relocate anywhere"))).toBe("yes");
    expect(relocationAnswer(note("Willing to relocate for the right role", "I would relocate for the right job."))).toBe("yes");
  });

  it("is only an `other` note that talks about relocating", () => {
    expect(isRelocation(note("will not relocate", "x"))).toBe(true);
    expect(isRelocation({ ...note("x", "x"), dimension: "industry" as never })).toBe(false);
  });
});
