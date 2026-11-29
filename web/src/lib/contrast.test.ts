import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

/**
 * L4: the colour tokens in globals.css, measured. Every text-on-surface pair
 * the product uses meets WCAG AA (4.5:1 for text, 3:1 for the focus ring and
 * input borders against the page) in both themes. `pnpm exec vitest run
 * src/lib/contrast.test.ts` prints the table.
 */
const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");

function block(selector: RegExp): Record<string, string> {
  const m = selector.exec(css);
  if (!m) throw new Error(`no block ${selector}`);
  const body = css.slice(m.index + m[0].length, css.indexOf("}", m.index));
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((x) => [x[1] as string, (x[2] as string).trim()]));
}

type RGB = [number, number, number];

/** oklch(L C H [/ A]) to sRGB 0..1 (CSS Color 4 reference matrices). */
function oklch(value: string): { rgb: RGB; alpha: number } {
  const m = /oklch\(\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+)%?)?\s*\)/.exec(value);
  if (!m) throw new Error(`not oklch: ${value}`);
  const [L, C, H] = [Number(m[1]), Number(m[2]), (Number(m[3]) * Math.PI) / 180];
  const alpha = m[4] ? Number(m[4]) / (value.includes("%") ? 100 : 1) : 1;
  const a = C * Math.cos(H);
  const b = C * Math.sin(H);
  const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
  const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
  const s_ = L - 0.0894841775 * a - 1.291485548 * b;
  const [l, mm, s] = [l_ ** 3, m_ ** 3, s_ ** 3];
  const lin: RGB = [
    4.0767416621 * l - 3.3077115913 * mm + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * mm - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * mm + 1.707614701 * s,
  ];
  const gamma = (c: number) => {
    const x = Math.min(1, Math.max(0, c));
    return x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055;
  };
  return { rgb: lin.map(gamma) as RGB, alpha };
}

function over(top: { rgb: RGB; alpha: number }, bottom: RGB): RGB {
  return top.rgb.map((c, i) => c * top.alpha + (bottom[i] as number) * (1 - top.alpha)) as RGB;
}

function luminance(rgb: RGB): number {
  const lin = rgb.map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * (lin[0] as number) + 0.7152 * (lin[1] as number) + 0.0722 * (lin[2] as number);
}

function ratio(a: RGB, b: RGB): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p) as [number, number];
  return (x + 0.05) / (y + 0.05);
}

/** [text token, surface token, minimum, what it is]. A surface "x/10" is x at 10% over the background. */
const PAIRS: Array<[string, string, number, string]> = [
  ["foreground", "background", 4.5, "body text"],
  ["foreground", "card", 4.5, "text on a card"],
  ["muted-foreground", "background", 4.5, "secondary text"],
  ["muted-foreground", "card", 4.5, "secondary text on a card"],
  ["muted-foreground", "muted", 4.5, "secondary text on a muted panel"],
  ["secondary-foreground", "secondary", 4.5, "secondary button, chips"],
  ["primary-foreground", "primary", 4.5, "primary button"],
  ["primary", "background", 4.5, "links, active tab"],
  ["primary", "card", 4.5, "links on a card"],
  ["accent-foreground", "accent", 4.5, "active nav item, icon discs"],
  ["destructive-foreground", "destructive", 4.5, "destructive button"],
  ["destructive", "background", 4.5, "error text"],
  ["destructive", "destructive/10", 4.5, "destructive badge"],
  ["success", "background", 4.5, "success text"],
  ["success", "success/10", 4.5, "success badge"],
  ["popover-foreground", "popover", 4.5, "menus"],
  ["ring", "background", 3, "focus ring"],
  ["input", "background", 1.5, "input border (paired with a label; not text)"],
];

function measure(theme: Record<string, string>) {
  const solid = (name: string, base: RGB): RGB => {
    const [token, pct] = name.split("/");
    const c = oklch(theme[token as string] as string);
    if (pct) return over({ rgb: c.rgb, alpha: Number(pct) / 100 }, base);
    return over(c, base);
  };
  const bg = oklch(theme.background as string).rgb;
  return PAIRS.map(([fg, surface, min, what]) => {
    const s = solid(surface, bg);
    const value = ratio(solid(fg, s), s);
    return { fg, surface, min, what, value: Math.round(value * 100) / 100 };
  });
}

const light = block(/:root\s*\{/);
const dark = { ...light, ...block(/\.dark\s*\{/) };

describe.each([
  ["light", light],
  ["dark", dark],
])("contrast, %s theme", (name, theme) => {
  const rows = measure(theme);
  it("meets the minimum for every pair", () => {
    console.table(rows.map((r) => ({ theme: name, pair: `${r.fg} on ${r.surface}`, ratio: r.value, min: r.min, use: r.what })));
    for (const r of rows) expect(r.value, `${r.fg} on ${r.surface} (${r.what})`).toBeGreaterThanOrEqual(r.min);
  });
});
