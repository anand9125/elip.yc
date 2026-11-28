import { productName } from "@/lib/config";

import { PAGE_LIST, type Block, type Page } from "./content";

const PREVIEW_TEXT: Record<Extract<Block, { kind: "preview" }>["which"], string> = {
  match:
    "Example match: Senior Backend Engineer at Northwind, Remote (India). Label: Strong fit. Why it fits: six years building payment APIs; has run Postgres at scale. What might be missing: no Kafka in production. Check before you apply: the team's overlap hours.",
  "set-aside":
    "Example set-aside list: Your dealbreaker \"No crypto companies\": Backend Engineer at Coinly (crypto exchange). Your dealbreaker \"Remote only\": Platform Engineer at Brightside (on site, 5 days a week); Staff Engineer at Fernhill (hybrid, 3 days in Pune).",
  diff: "Example resume edit, Experience at Razorpay. Before: \"Worked on payments backend.\" After: \"Built the payments ledger API that settles 2M transactions a day.\" Accept or reject.",
  shortlist:
    "Example shortlist entry: Backend engineer, 6 years, Bengaluru. Label: Strong fit. Why they fit: built a ledger from scratch; led a team of four. Why the role might appeal: a new ledger, built from scratch. Missing: no Go experience.",
};

function block(b: Block): string {
  switch (b.kind) {
    case "p":
      return b.text;
    case "list":
      return b.items.map((i) => `- ${i}`).join("\n");
    case "steps":
      return b.items.map((s, i) => `${i + 1}. ${s.title}: ${s.text}`).join("\n");
    case "qa":
      return b.items.map((x) => `Q: ${x.q}\nA: ${x.a}`).join("\n\n");
    case "terms":
      return b.rows.map((r) => `- ${r.term}: ${r.value}`).join("\n");
    case "preview":
      return `[${b.caption}] ${PREVIEW_TEXT[b.which]}`;
  }
}

/** The plain-text version of a page, for agents: the same content as the HTML. */
export function pageText(page: Page, origin: string): string {
  const parts = [`# ${page.headline}`, `${productName} — ${page.title}`, `URL: ${origin}${page.path}`];
  if (page.eyebrow) parts.push(page.eyebrow);
  parts.push(page.lede);
  if (page.action) parts.push(`Next step: ${page.action.label}: ${origin}${page.action.href}`);
  for (const s of page.sections) parts.push(`## ${s.heading}\n\n${s.blocks.map(block).join("\n\n")}`);
  return parts.join("\n\n") + "\n";
}

/** `/llms.txt`: what the product is and where each page's text lives. */
export function indexText(origin: string): string {
  const lines = [`# ${productName}`, "", `> ${PAGE_LIST[0]!.description}`, "", "## Pages", ""];
  for (const p of PAGE_LIST) lines.push(`- [${p.title}](${origin}/text/${p.slug}): ${p.description}`);
  return lines.join("\n") + "\n";
}
