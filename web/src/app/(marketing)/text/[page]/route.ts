import { PAGES, PAGE_LIST, type Page } from "@/components/marketing/content";
import { pageText } from "@/components/marketing/to-text";
import { siteUrl } from "@/lib/config";

export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return PAGE_LIST.map((p) => ({ page: p.slug }));
}

/** The plain-text version of a public page, for agents. */
export async function GET(_req: Request, ctx: RouteContext<"/text/[page]">) {
  const { page } = await ctx.params;
  const found = PAGES[page as Page["slug"]];
  if (!found) return new Response("Not found\n", { status: 404 });
  return new Response(pageText(found, siteUrl), { headers: { "content-type": "text/plain; charset=utf-8" } });
}
