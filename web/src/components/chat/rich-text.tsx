/**
 * Message text with the Markdown a model sends, drawn safely: paragraphs,
 * line breaks, headings (as bold lines), bullet and numbered lists (numbered
 * correctly even with blank lines between items), tables, **bold**,
 * *italic*, `code`, plain http(s) links and [text](https://…) links.
 * Everything is a React text node: nothing from a reply or a job posting is
 * ever parsed as HTML, and only http(s) links become links.
 */
import * as React from "react";

export type Block =
  | { kind: "p"; lines: string[] }
  | { kind: "h"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; start: number; items: string[] }
  | { kind: "table"; header: string[]; rows: string[][] };

const BULLET = /^\s*[-*•+]\s+(.*)$/;
const NUMBERED = /^\s*(\d+)[.)]\s+(.*)$/;
const HEADING = /^\s*#{1,6}\s+(.*)$/;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const CONTINUATION = /^\s{2,}\S/;

function cells(line: string): string[] {
  const inner = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return inner.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
}

export function toBlocks(text: string): Block[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let blank = false; // a blank line since the last block line
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!;
    const last = blocks[blocks.length - 1];
    if (!line.trim()) {
      blank = true;
      continue;
    }
    // A table: a row of cells, then a rule of dashes, then rows.
    if (TABLE_ROW.test(line) && i + 1 < lines.length && TABLE_RULE.test(lines[i + 1]!)) {
      const header = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && TABLE_ROW.test(lines[i]!)) rows.push(cells(lines[i++]!));
      i -= 1;
      blocks.push({ kind: "table", header, rows });
      blank = false;
      continue;
    }
    const bullet = line.match(BULLET);
    const numbered = bullet ? null : line.match(NUMBERED);
    if (bullet) {
      if (last?.kind === "ul") last.items.push(bullet[1]!);
      else blocks.push({ kind: "ul", items: [bullet[1]!] });
    } else if (numbered) {
      // Blank lines between items keep one list, so it counts 1, 2, 3.
      if (last?.kind === "ol") last.items.push(numbered[2]!);
      else blocks.push({ kind: "ol", start: Number(numbered[1]) || 1, items: [numbered[2]!] });
    } else if ((last?.kind === "ul" || last?.kind === "ol") && (CONTINUATION.test(line) || !blank)) {
      // An indented line, or one right under an item, belongs to that item.
      last.items[last.items.length - 1] += " " + line.trim();
    } else if (HEADING.test(line)) {
      blocks.push({ kind: "h", text: line.match(HEADING)![1]! });
    } else if (last?.kind === "p" && !blank) {
      last.lines.push(line);
    } else {
      blocks.push({ kind: "p", lines: [line] });
    }
    blank = false;
  }
  return blocks;
}

const INLINE =
  /(\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`|\*[^*\s][^*\n]*\*|https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;
const MD_LINK = /^\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)$/;

function SafeLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer noopener" className="text-primary underline underline-offset-4 [overflow-wrap:anywhere]">
      {children}
    </a>
  );
}

export function inline(text: string, keyPrefix = ""): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let index = 0;
  let k = 0;
  for (const match of text.matchAll(INLINE)) {
    const token = match[0];
    const at = match.index ?? 0;
    if (at > index) out.push(text.slice(index, at));
    const key = `${keyPrefix}${k++}`;
    const md = token.match(MD_LINK);
    if (md)
      out.push(
        <SafeLink key={key} href={md[2]!}>
          {inline(md[1]!, `${key}-`)}
        </SafeLink>,
      );
    else if (token.startsWith("**") || token.startsWith("__")) out.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    else if (token.startsWith("`")) out.push(<code key={key} className="bg-secondary rounded px-1 font-mono text-[0.9em]">{token.slice(1, -1)}</code>);
    else if (token.startsWith("*")) out.push(<em key={key}>{token.slice(1, -1)}</em>);
    else
      out.push(
        <SafeLink key={key} href={token}>
          {token}
        </SafeLink>,
      );
    index = at + token.length;
  }
  if (index < text.length) out.push(text.slice(index));
  return out;
}

export function RichText({ text, caret = false }: { text: string; caret?: boolean }) {
  const blocks = toBlocks(text);
  const caretNode = caret ? <span aria-hidden data-testid="caret" className="bg-foreground/70 ml-0.5 inline-block h-[1.05em] w-[0.5ch] translate-y-[0.15em] animate-pulse" /> : null;
  if (blocks.length === 0) return caretNode;
  return (
    <div className="flex min-w-0 flex-col gap-2 [overflow-wrap:anywhere]">
      {blocks.map((block, i) => {
        const isLast = i === blocks.length - 1;
        if (block.kind === "p") {
          return (
            <p key={i}>
              {block.lines.map((line, j) => (
                <React.Fragment key={j}>
                  {j > 0 && <br />}
                  {inline(line, `${i}-${j}-`)}
                </React.Fragment>
              ))}
              {isLast && caretNode}
            </p>
          );
        }
        if (block.kind === "h") {
          return (
            <p key={i} className="font-semibold">
              {inline(block.text, `${i}-`)}
              {isLast && caretNode}
            </p>
          );
        }
        if (block.kind === "table") {
          return (
            <div key={i} className="max-w-full overflow-x-auto rounded-md border" data-testid="chat-table" tabIndex={0} role="region" aria-label="Table">
              <table className="w-max min-w-full border-collapse text-left text-xs">
                <thead className="bg-secondary/60">
                  <tr>
                    {block.header.map((cell, j) => (
                      <th key={j} scope="col" className="border-b px-2 py-1.5 font-semibold whitespace-nowrap">
                        {inline(cell, `${i}-h${j}-`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((row, r) => (
                    <tr key={r} className="border-b last:border-b-0">
                      {block.header.map((_, j) => (
                        <td key={j} className="max-w-[16rem] px-2 py-1.5 align-top">
                          {inline(row[j] ?? "", `${i}-${r}-${j}-`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
              {isLast && caretNode}
            </div>
          );
        }
        const items = block.items.map((item, j) => (
          <li key={j}>
            {inline(item, `${i}-${j}-`)}
            {isLast && j === block.items.length - 1 && caretNode}
          </li>
        ));
        return block.kind === "ul" ? (
          <ul key={i} className="flex list-disc flex-col gap-1 pl-5">
            {items}
          </ul>
        ) : (
          <ol key={i} start={block.start} className="flex list-decimal flex-col gap-1 pl-5">
            {items}
          </ol>
        );
      })}
    </div>
  );
}
