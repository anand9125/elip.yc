import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RichText } from "./rich-text";

describe("RichText", () => {
  it("renders simple formatting", () => {
    const { container } = render(<RichText text={"**Adyen**, *stretch*\n\n- one\n- two\n\n1. first\nSee https://example.com/job."} />);
    expect(container.querySelector("strong")?.textContent).toBe("Adyen");
    expect(container.querySelector("em")?.textContent).toBe("stretch");
    expect(container.querySelectorAll("ul li")).toHaveLength(2);
    expect(container.querySelectorAll("ol li")).toHaveLength(1);
    const link = container.querySelector("a");
    expect(link?.getAttribute("href")).toBe("https://example.com/job");
    expect(link?.getAttribute("rel")).toContain("noopener");
  });

  it("never renders HTML from a reply or a posting", () => {
    const { container } = render(<RichText text={'<img src=x onerror="alert(1)"><script>alert(2)</script> [x](javascript:alert(3))'} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
    expect(container.textContent).toContain("<img src=x");
  });

  it("shows the caret while streaming", () => {
    const { getByTestId } = render(<RichText text="Hel" caret />);
    expect(getByTestId("caret")).toBeTruthy();
  });
});
