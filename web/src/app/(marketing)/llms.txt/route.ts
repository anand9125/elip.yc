import { indexText } from "@/components/marketing/to-text";
import { siteUrl } from "@/lib/config";

export const dynamic = "force-static";

export function GET() {
  return new Response(indexText(siteUrl), { headers: { "content-type": "text/plain; charset=utf-8" } });
}
