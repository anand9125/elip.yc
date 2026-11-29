import { describe, expect, it } from "vitest";

import { jsonLdScript } from "./public-jobs";

describe("jsonLdScript", () => {
  const posting = {
    "@type": "JobPosting",
    title: "Engineer</script><script>alert(1)</script>",
    description: "Pay > 0 & <!-- not a comment --> line\u2028break\u2029para",
  };

  it("never lets a posting close the script tag", () => {
    const body = jsonLdScript(posting);
    expect(body).not.toMatch(/<|>|&|\u2028|\u2029/);
    expect(body.toLowerCase()).not.toContain("</script");
    expect(body).toContain("\\u003c/script\\u003e");
  });

  it("parses back to the same data", () => {
    expect(JSON.parse(jsonLdScript(posting))).toEqual(posting);
  });
});
