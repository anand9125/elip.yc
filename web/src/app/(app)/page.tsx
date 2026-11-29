import { redirect } from "next/navigation";

import { serverApi } from "@/lib/api/server";

/** Home: someone with no resume yet starts there; everyone else in Chat. */
export default async function Home() {
  let target = "/chat";
  try {
    const api = await serverApi();
    const { response } = await api.GET("/api/people/profile", {
      params: { query: { optional: true } },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (response.status === 204 || response.status === 404) target = "/resume";
  } catch {
    // The API is down: Chat shows that plainly.
  }
  redirect(target);
}
