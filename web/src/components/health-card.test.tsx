import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { HealthCard } from "@/components/health-card";
import { fetchHealth } from "@/lib/health";

const checkedAt = "2026-11-28T10:00:00.000Z";
const apiUrl = "http://localhost:8100";

describe("HealthCard", () => {
  it("shows a healthy API", () => {
    render(
      <HealthCard
        result={{
          state: "reachable",
          apiUrl,
          checkedAt,
          health: { status: "ok", database: "ok", name: "elip-yc", version: "0.1.0", environment: "development" },
        }}
      />,
    );
    expect(screen.getByText("elip-yc")).toBeInTheDocument();
    expect(screen.getByText("ok", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("The API and its database are up.")).toBeInTheDocument();
    expect(screen.getByText("0.1.0")).toBeInTheDocument();
    expect(screen.getByText("Checked 2026-11-28 10:00:00 UTC")).toBeInTheDocument();
  });

  it("shows a degraded API", () => {
    render(
      <HealthCard
        result={{
          state: "reachable",
          apiUrl,
          checkedAt,
          health: { status: "degraded", database: "down", name: "elip-yc", version: "0.1.0", environment: "development" },
        }}
      />,
    );
    expect(screen.getByText("degraded")).toBeInTheDocument();
    expect(screen.getByText("down")).toBeInTheDocument();
    expect(screen.getByText("The API is up but its database is not.")).toBeInTheDocument();
  });

  it("says what to do when the API is unreachable", () => {
    render(<HealthCard result={{ state: "unreachable", apiUrl, checkedAt, message: "fetch failed" }} />);
    expect(screen.getByText("unreachable")).toBeInTheDocument();
    expect(screen.getByText("fetch failed")).toBeInTheDocument();
    expect(screen.getByText("make api")).toBeInTheDocument();
  });
});

describe("fetchHealth", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const body = { status: "ok", database: "ok", name: "elip-yc", version: "0.1.0", environment: "test" };

  it("calls /health through the generated client", async () => {
    const fetchMock = vi.fn(async (request: Request) => {
      expect(new URL(request.url).pathname).toBe("/health");
      return Response.json(body);
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await fetchHealth("http://api.test");
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(result).toMatchObject({ state: "reachable", apiUrl: "http://api.test", health: body });
  });

  it("treats a 503 with a health body as reachable but degraded", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ ...body, status: "degraded", database: "down" }, { status: 503 })),
    );
    const result = await fetchHealth("http://api.test");
    expect(result.state).toBe("reachable");
    expect(result.state === "reachable" && result.health.database).toBe("down");
  });

  it("returns unreachable instead of throwing when the request fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    );
    const result = await fetchHealth("http://api.test");
    expect(result).toMatchObject({ state: "unreachable", message: "fetch failed" });
  });
});
