/**
 * A word-level diff for the tailoring review: which words of `before` were
 * removed and which words of `after` were added. Words are compared without
 * the spaces after them, so a moved phrase does not leave a trail of matched
 * spaces. Each side, joined back, gives that side's text exactly.
 */

export type DiffSegment = { kind: "same" | "removed" | "added"; text: string; /** For "same": the text as `before` wrote it. */ beforeText?: string };

/** Each word with the whitespace after it; leading whitespace is its own token. */
export function tokenize(text: string): string[] {
  return text.match(/^\s+|\S+\s*/g) ?? [];
}

const key = (token: string) => token.trim();

export function diffWords(before: string, after: string): DiffSegment[] {
  const a = tokenize(before);
  const b = tokenize(after);
  const n = a.length;
  const m = b.length;
  // lengths[i][j] = length of the longest common subsequence of a[i:] and b[j:]
  const lengths: Uint16Array[] = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lengths[i]![j] = key(a[i]!) === key(b[j]!) ? lengths[i + 1]![j + 1]! + 1 : Math.max(lengths[i + 1]![j]!, lengths[i]![j + 1]!);
    }
  }
  const out: DiffSegment[] = [];
  const push = (kind: DiffSegment["kind"], text: string, beforeText?: string) => {
    const last = out[out.length - 1];
    if (last && last.kind === kind) {
      last.text += text;
      if (kind === "same") last.beforeText = (last.beforeText ?? "") + (beforeText ?? "");
    } else out.push(kind === "same" ? { kind, text, beforeText } : { kind, text });
  };
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (key(a[i]!) === key(b[j]!)) {
      push("same", b[j]!, a[i]!);
      i++;
      j++;
    } else if (lengths[i + 1]![j]! >= lengths[i]![j + 1]!) {
      push("removed", a[i++]!);
    } else {
      push("added", b[j++]!);
    }
  }
  while (i < n) push("removed", a[i++]!);
  while (j < m) push("added", b[j++]!);
  return out;
}

/** One side's segments, with "same" text as that side wrote it. */
export function side(segments: DiffSegment[], which: "before" | "after"): DiffSegment[] {
  const drop = which === "before" ? "added" : "removed";
  const out: DiffSegment[] = [];
  for (const s of segments) {
    if (s.kind === drop) continue;
    const text = which === "before" && s.kind === "same" ? (s.beforeText ?? s.text) : s.text;
    const last = out[out.length - 1];
    if (last && last.kind === s.kind) last.text += text;
    else out.push({ kind: s.kind, text });
  }
  return out;
}
