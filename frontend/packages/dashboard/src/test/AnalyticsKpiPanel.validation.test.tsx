import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/auth", () => ({
  getAuthSession: () => ({
    access_token: "test-access-token",
  }),
}));

describe("AnalyticsKpiPanel API validation", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("shows an error and warns once when a required KPI field is missing", async () => {
    vi.stubEnv("VITE_USE_MOCK_KPIS", "false");
    vi.stubEnv("VITE_KPI_API_BASE_URL", "");

    const api = await import("../api/kpis");
    const { default: AnalyticsKpiPanel } = await import(
      "../components/AnalyticsKpiPanel"
    );

    const invalidFillRate = Object.fromEntries(
      Object.entries(api.MOCK_KPI_RESPONSE.kpis.fill_rate).filter(
        ([key]) => key !== "current_rate",
      ),
    );

    const invalidResponse = {
      ...api.MOCK_KPI_RESPONSE,
      kpis: {
        ...api.MOCK_KPI_RESPONSE.kpis,
        fill_rate: invalidFillRate,
      },
    };

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: vi.fn().mockResolvedValue(invalidResponse),
      }),
    );

    const warning = vi.spyOn(console, "warn").mockImplementation(() => {});

    render(<AnalyticsKpiPanel />);

    expect(await screen.findByRole("alert")).toBeInTheDocument();

    expect(
      screen.getByText(
        "The KPI service response does not match the expected contract.",
      ),
    ).toBeInTheDocument();

    expect(warning).toHaveBeenCalledTimes(1);
    expect(warning).toHaveBeenCalledWith(
      "KPI dashboard response failed validation.",
    );
  });
});
