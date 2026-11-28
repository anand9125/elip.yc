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
/** The public pages (L5), open to everyone. `/companies/join` stays signed-in. */
const PUBLIC_PAGES = new Set(["/home", "/companies", "/pricing", "/questions", "/terms", "/privacy"]);
const isPublic = (pathname: string) =>
  PUBLIC_PAGES.has(pathname) || pathname.startsWith("/text/") || pathname.startsWith("/opengraph-image");

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const path = pathname + request.nextUrl.search;
  if (isPublic(pathname)) return NextResponse.next();
  if (!request.cookies.has(SESSION_COOKIE)) {
    // A signed-out visitor at "/" gets the home page; signed-in people go on to the app.
    if (pathname === "/") return NextResponse.rewrite(new URL("/home", request.url));
    return NextResponse.redirect(new URL(signInUrl(path), request.url));
  }
  const headers = new Headers(request.headers);
  headers.set("x-pathname", path);
  return NextResponse.next({ request: { headers } });
}

export const config = {
  // Every page except sign-in, the API rewrite, Next's own files and static files.
  matcher: ["/((?!sign-in|introductions/respond|api/|_next/|favicon.ico|.*\\.[a-zA-Z0-9]+$).*)"],
};
