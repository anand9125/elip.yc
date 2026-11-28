import { fireEvent, render, screen } from "@testing-library/react";
import * as React from "react";
import { describe, expect, it, vi } from "vitest";

import { CodeInput } from "./code-input";

function Harness({ onComplete, initial = "" }: { onComplete?: (code: string) => void; initial?: string }) {
  const [value, setValue] = React.useState(initial);
  return (
    <>
      <CodeInput value={value} onChange={setValue} onComplete={onComplete} />
      <output data-testid="value">{value}</output>
    </>
  );
}

const boxes = () => screen.getAllByRole("textbox") as HTMLInputElement[];
const value = () => screen.getByTestId("value").textContent;

describe("CodeInput", () => {
  it("renders six labelled numeric boxes in a group", () => {
    render(<Harness />);
    expect(screen.getByRole("group", { name: "Sign-in code" })).toBeInTheDocument();
    expect(boxes()).toHaveLength(6);
    expect(boxes()[0]).toHaveAttribute("autocomplete", "one-time-code");
    expect(boxes()[0]).toHaveAttribute("inputmode", "numeric");
    expect(screen.getByLabelText("Digit 3 of 6")).toBeInTheDocument();
  });

  it("moves to the next box after each digit and completes", () => {
    const onComplete = vi.fn();
    render(<Harness onComplete={onComplete} />);
    "123456".split("").forEach((digit, i) => {
      fireEvent.change(boxes()[i]!, { target: { value: digit } });
      if (i < 5) expect(boxes()[i + 1]).toHaveFocus();
    });
    expect(value()).toBe("123456");
    expect(onComplete).toHaveBeenCalledExactlyOnceWith("123456");
  });

  it("ignores letters", () => {
    render(<Harness />);
    fireEvent.change(boxes()[0]!, { target: { value: "a" } });
    expect(value()).toBe("");
    expect(boxes()[0]).toHaveValue("");
  });

  it("fills every box from a pasted code, whatever box has focus", () => {
    const onComplete = vi.fn();
    render(<Harness onComplete={onComplete} />);
    fireEvent.paste(boxes()[3]!, { clipboardData: { getData: () => " 987 654 " } });
    expect(value()).toBe("987654");
    expect(boxes().map((b) => b.value)).toEqual(["9", "8", "7", "6", "5", "4"]);
    expect(boxes()[5]).toHaveFocus();
    expect(onComplete).toHaveBeenCalledWith("987654");
  });

  it("takes a partial paste from the focused box onward", () => {
    render(<Harness initial="12" />);
    fireEvent.paste(boxes()[2]!, { clipboardData: { getData: () => "34" } });
    expect(value()).toBe("1234");
    expect(boxes()[4]).toHaveFocus();
  });

  it("accepts a whole code autofilled into the first box", () => {
    const onComplete = vi.fn();
    render(<Harness onComplete={onComplete} />);
    fireEvent.change(boxes()[0]!, { target: { value: "246810" } });
    expect(value()).toBe("246810");
    expect(onComplete).toHaveBeenCalledWith("246810");
  });

  it("ignores a paste with no digits", () => {
    render(<Harness initial="1" />);
    fireEvent.paste(boxes()[1]!, { clipboardData: { getData: () => "hello" } });
    expect(value()).toBe("1");
  });

  it("goes back on Backspace in an empty box", () => {
    render(<Harness initial="123" />);
    boxes()[3]!.focus();
    fireEvent.keyDown(boxes()[3]!, { key: "Backspace" });
    expect(value()).toBe("12");
    expect(boxes()[2]).toHaveFocus();
  });

  it("clears a filled box without moving", () => {
    render(<Harness initial="123" />);
    fireEvent.change(boxes()[1]!, { target: { value: "" } });
    expect(value()).toBe("13");
  });

  it("moves with the arrow keys", () => {
    render(<Harness initial="123" />);
    boxes()[1]!.focus();
    fireEvent.keyDown(boxes()[1]!, { key: "ArrowRight" });
    expect(boxes()[2]).toHaveFocus();
    fireEvent.keyDown(boxes()[2]!, { key: "ArrowLeft" });
    fireEvent.keyDown(boxes()[1]!, { key: "ArrowLeft" });
    expect(boxes()[0]).toHaveFocus();
  });

  it("replaces a digit when typing into a filled box", () => {
    render(<Harness initial="111111" />);
    fireEvent.change(boxes()[2]!, { target: { value: "19" } });
    expect(value()).toBe("119111");
  });

  it("marks every box invalid and can be disabled", () => {
    render(<CodeInput value="" onChange={() => {}} invalid disabled />);
    for (const box of boxes()) {
      expect(box).toHaveAttribute("aria-invalid", "true");
      expect(box).toBeDisabled();
    }
  });
});
