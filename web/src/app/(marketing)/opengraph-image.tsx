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
          <svg width="72" height="72" viewBox="0 0 32 32">
            <path fill="#111111" fillRule="evenodd" d="M4 16a8 8 0 1 0 16 0a8 8 0 1 0 -16 0Z M12 16a8 8 0 1 0 16 0a8 8 0 1 0 -16 0Z" />
          </svg>
          <span style={{ fontSize: 56, fontWeight: 700 }}>{productName}</span>
        </div>
        <div style={{ fontSize: 84, fontWeight: 700, lineHeight: 1.05, maxWidth: 950 }}>Only the jobs worth your morning.</div>
        <div style={{ fontSize: 32, color: "#666666" }}>Free for job seekers. Companies pay only on a hire.</div>
      </div>
    ),
    size,
  );
}
