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

  it("numbers a list 1, 2, 3 even with blank lines between the items", () => {
    const { container } = render(<RichText text={"Options:\n\n1. Adyen\n\n2. Stripe\n   in Dublin\n\n3. Wise\n\nPick one."} />);
    const lists = container.querySelectorAll("ol");
    expect(lists).toHaveLength(1);
    expect(lists[0]!.getAttribute("start")).toBe("1");
    const items = [...lists[0]!.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toEqual(["Adyen", "Stripe in Dublin", "Wise"]);
    expect(container.querySelectorAll("p")[1]?.textContent).toBe("Pick one.");
  });

  it("keeps the model's first number when a list is resumed", () => {
    const { container } = render(<RichText text={"4. four\n5. five"} />);
    expect(container.querySelector("ol")?.getAttribute("start")).toBe("4");
  });

  it("renders bullet lists with any marker as one list", () => {
    const { container } = render(<RichText text={"- one\n* two\n• three"} />);
    expect(container.querySelectorAll("ul")).toHaveLength(1);
    expect(container.querySelectorAll("ul li")).toHaveLength(3);
  });

  it("draws a Markdown table as a real, scrollable table", () => {
    const text = "Here:\n\n| Company | Role | Fit |\n|---|:---|---:|\n| **Adyen** | Staff engineer | fit |\n| Wise | EM \\| platform | stretch |\n\nDone.";
    const { container, getByTestId } = render(<RichText text={text} />);
    const wrapper = getByTestId("chat-table");
    expect(wrapper.className).toContain("overflow-x-auto");
    expect([...container.querySelectorAll("th")].map((th) => th.textContent)).toEqual(["Company", "Role", "Fit"]);
    const rows = container.querySelectorAll("tbody tr");
    expect(rows).toHaveLength(2);
    expect(rows[0]!.querySelector("strong")?.textContent).toBe("Adyen");
    expect(rows[1]!.querySelectorAll("td")[1]?.textContent).toBe("EM | platform");
    expect(container.textContent).not.toContain("|---");
  });

  it("leaves pipes alone when there is no table rule", () => {
    const { container } = render(<RichText text={"a | b"} />);
    expect(container.querySelector("table")).toBeNull();
    expect(container.textContent).toBe("a | b");
  });

  it("turns [text](https://…) into a safe link and nothing else", () => {
    const { container } = render(<RichText text={"Apply at [the posting](https://jobs.example.com/1), not [here](http://x.test/a) or [bad](data:text/html,hi)."} />);
    const links = container.querySelectorAll("a");
    expect(links).toHaveLength(2);
    expect(links[0]!.textContent).toBe("the posting");
    expect(links[0]!.getAttribute("href")).toBe("https://jobs.example.com/1");
    expect(links[0]!.getAttribute("target")).toBe("_blank");
    expect(container.textContent).toContain("[bad](data:text/html,hi)");
  });

  it("shows headings as bold lines without the hashes", () => {
    const { container } = render(<RichText text={"## Your matches\nThree today."} />);
    expect(container.querySelector("p.font-semibold")?.textContent).toBe("Your matches");
    expect(container.textContent).not.toContain("#");
  });

  it("shows the caret while streaming", () => {
    const { getByTestId } = render(<RichText text="Hel" caret />);
    expect(getByTestId("caret")).toBeTruthy();
  });
});
