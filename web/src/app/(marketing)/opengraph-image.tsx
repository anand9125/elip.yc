import { ImageResponse } from "next/og";

import { productName } from "@/lib/config";

export const alt = `${productName}: the few jobs a friend would send you`;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

/** The social card for the public pages: the mark, the name, one line. */
export default function Image() {
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between", padding: 80, background: "#fafafa", color: "#111111" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
          <span style={{ fontSize: 64, fontWeight: 600, letterSpacing: -2 }}>{`${productName.toLowerCase()}.`}</span>
        </div>
        <div style={{ fontSize: 84, fontWeight: 700, lineHeight: 1.05, maxWidth: 950 }}>Only the jobs worth your morning.</div>
        <div style={{ fontSize: 32, color: "#666666" }}>Free for job seekers. Companies pay only on a hire.</div>
      </div>
    ),
    size,
  );
}
