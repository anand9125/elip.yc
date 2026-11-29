import { redirect } from "next/navigation";

import { getSession, serverApi } from "@/lib/api/server";

// Depends on the session cookie, so it is decided on every request.
export const dynamic = "force-dynamic";

/**
 * "/" for someone with a session cookie (the proxy shows the home page to
 * everyone else). It only decides where to send them: the setup if they have
 * no resume yet, Chat otherwise. It sits outside the app's frame on purpose,
 * so the answer is a plain redirect and nothing is drawn on the way.
 */
export default async function Home() {
  const session = await getSession();
  // The cookie was there but the API no longer accepts it: the home page, not sign-in.
  if (session.state === "signed-out") redirect("/home");
  let target = "/chat";
  if (session.state === "signed-in") {
    try {
      const api = await serverApi();
      const { response } = await api.GET("/api/people/profile", {
        params: { query: { optional: true } },
        cache: "no-store",
        signal: AbortSignal.timeout(5000),
      });
      if (response.status === 204 || response.status === 404) target = "/welcome";
    } catch {
      // The API is down: Chat shows that plainly.
    }
  }
  redirect(target);
}
