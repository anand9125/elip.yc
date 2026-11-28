/**
 * Message text with simple formatting only: paragraphs, line breaks, bullet
 * and numbered lists, **bold**, *italic*, `code` and plain http(s) links.
 * Everything is a React text node: nothing from a reply or a job posting is
 * ever parsed as HTML.
 */
import * as React from "react";

type Block = { kind: "p"; lines: string[] } | { kind: "ul" | "ol"; items: string[] };

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;

export function toBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const line of text.replace(/\r\n?/g, "\n").split("\n")) {
    const last = blocks[blocks.length - 1];
    const bullet = line.match(BULLET);
    const numbered = bullet ? null : line.match(NUMBERED);
    if (bullet || numbered) {
      const kind = bullet ? "ul" : "ol";
      const content = (bullet ?? numbered)![1]!;
      if (last && last.kind === kind) last.items.push(content);
      else blocks.push({ kind, items: [content] });
    } else if (!line.trim()) {
      blocks.push({ kind: "p", lines: [] });
    } else {
      const clean = line.replace(/^#{1,6}\s+/, "");
      if (last && last.kind === "p" && last.lines.length > 0) last.lines.push(clean);
      else if (last && last.kind === "p") last.lines.push(clean);
      else blocks.push({ kind: "p", lines: [clean] });
    }
  }
  return blocks.filter((b) => (b.kind === "p" ? b.lines.length > 0 : b.items.length > 0));
}

const INLINE = /(\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`|\*[^*\s][^*\n]*\*|https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;

export function inline(text: string, keyPrefix = ""): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let index = 0;
  let k = 0;
  for (const match of text.matchAll(INLINE)) {
    const token = match[0];
    const at = match.index ?? 0;
    if (at > index) out.push(text.slice(index, at));
    const key = `${keyPrefix}${k++}`;
    if (token.startsWith("**") || token.startsWith("__")) out.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    else if (token.startsWith("`")) out.push(<code key={key} className="bg-secondary rounded px-1 font-mono text-[0.9em]">{token.slice(1, -1)}</code>);
    else if (token.startsWith("*")) out.push(<em key={key}>{token.slice(1, -1)}</em>);
    else
      out.push(
        <a key={key} href={token} target="_blank" rel="noreferrer noopener" className="text-primary break-all underline underline-offset-4">
          {token}
        </a>,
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
    <div className="flex flex-col gap-2 break-words">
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
        const List = block.kind;
        return (
          <List key={i} className={List === "ul" ? "flex list-disc flex-col gap-1 pl-5" : "flex list-decimal flex-col gap-1 pl-5"}>
            {block.items.map((item, j) => (
              <li key={j}>
                {inline(item, `${i}-${j}-`)}
                {isLast && j === block.items.length - 1 && caretNode}
              </li>
            ))}
          </List>
        );
      })}
    </div>
  );
}
