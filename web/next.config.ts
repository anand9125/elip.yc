import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // A self-contained server bundle, used by the Dockerfile.
  output: "standalone",
};

export default nextConfig;
