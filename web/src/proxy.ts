import { NextResponse, type NextRequest } from "next/server";

import { SESSION_COOKIE, signInUrl } from "@/lib/api/client";

/**
 * An optimistic check before any signed-in page renders: no session cookie
 * means straight to sign-in, with the page to come back to. The real check
 * (is the session valid?) is the API's, made in the app layout.
 *
 * It also passes the requested path on as `x-pathname`, so the layout can
 * send an expired session back to the same page.
 */
export function proxy(request: NextRequest) {
  const path = request.nextUrl.pathname + request.nextUrl.search;
  if (!request.cookies.has(SESSION_COOKIE)) {
    return NextResponse.redirect(new URL(signInUrl(path), request.url));
  }
  const headers = new Headers(request.headers);
  headers.set("x-pathname", path);
  return NextResponse.next({ request: { headers } });
}

export const config = {
  // Every page except sign-in, the API rewrite, Next's own files and static files.
  // P3-S8: a public job page (`/jobs/<slug>`) is open; its `/apply` page is not.
  matcher: ["/((?!sign-in|introductions/respond|jobs/[^/]+/?$|api/|_next/|favicon.ico|.*\\.[a-zA-Z0-9]+$).*)"],
};
