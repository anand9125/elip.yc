import type { NextConfig } from "next";

const apiUrl = process.env.API_URL ?? "http://localhost:8100";

const nextConfig: NextConfig = {
  // A self-contained server bundle, used by the Dockerfile.
  output: "standalone",
  // The dev badge sits over the sidebar's account button; errors still show.
  devIndicators: false,
  // No gzip from the Next server: compression buffers a streamed response, so
  // the agent's reply (server-sent events through the /api rewrite) would
  // arrive all at once at the end. A proxy in front can compress static files.
  compress: false,
  // The browser talks to the API on this origin, so the session cookie is
  // first-party and SameSite=Lax holds. Server code calls API_URL directly.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }];
  },
};

export default nextConfig;
