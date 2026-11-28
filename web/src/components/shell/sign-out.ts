import { browserApi, markLeaving } from "@/lib/api/client";

/** End the session on the server, then go to sign-in whatever happened. */
export async function signOut(everywhere = false): Promise<void> {
  markLeaving();
  try {
    await browserApi().POST(everywhere ? "/api/auth/sign-out-everywhere" : "/api/auth/sign-out");
  } finally {
    // A full page load on purpose: it drops every piece of client state of the old session.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/sign-in");
  }
}
