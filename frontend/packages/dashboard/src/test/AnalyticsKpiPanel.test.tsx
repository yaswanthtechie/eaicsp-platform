import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import i18n from "../i18n";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import AnalyticsKpiPanel from "../components/AnalyticsKpiPanel";
import type { AnalyticsKpi } from "../api/kpis";

const apiMocks = vi.hoisted(() => ({
  fetchKpiDashboard: vi.fn(),
  mapKpiResponse: vi.fn(),
}));

vi.mock("../api/kpis", () => ({
  fetchKpiDashboard: apiMocks.fetchKpiDashboard,
  mapKpiResponse: apiMocks.mapKpiResponse,
}));

const kpiData: AnalyticsKpi[] = [
  {
    title: "Order Fill Rate",
    value: 94.8,
    format: "percent",
  },
  {
    title: "Inventory Stockouts",
    value: 14,
    format: "number",
  },
  {
    title: "Open Purchase Orders",
    value: 42,
    format: "number",
  },
  {
    title: "On-Time Delivery",
    value: 92.4,
    format: "percent",
  },
];

describe("AnalyticsKpiPanel", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.resetAllMocks();

    apiMocks.fetchKpiDashboard.mockResolvedValue({});
    apiMocks.mapKpiResponse.mockReturnValue(kpiData);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows the dashboard heading", async() => {
    render(<AnalyticsKpiPanel />);

    expect(
      screen.getByText("Supply Chain Performance"),
    ).toBeInTheDocument();

    // Wait for the asynchronous KPI request to finish.
    expect(
      await screen.findByText("Order Fill Rate"),
    ).toBeInTheDocument();
  });

  it("shows all four KPI cards after loading", async () => {
    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByText("Order Fill Rate"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Inventory Stockouts"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Open Purchase Orders"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("On-Time Delivery"),
    ).toBeInTheDocument();
  });

  it("formats percentage and number values correctly", async () => {
    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByRole("article", {
        name: "Order Fill Rate: 94.8%",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("article", {
        name: "Inventory Stockouts: 14",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("article", {
        name: "Open Purchase Orders: 42",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("article", {
        name: "On-Time Delivery: 92.4%",
      }),
    ).toBeInTheDocument();
  });

  it("calls the KPI API when the component loads", async () => {
    render(<AnalyticsKpiPanel />);

    await waitFor(() => {
      expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(1);
    });

    expect(apiMocks.mapKpiResponse).toHaveBeenCalledWith({});

    expect(
      await screen.findByText("Order Fill Rate"),
    ).toBeInTheDocument();
  });

  it("shows the empty state when no KPI data is returned", async () => {
    apiMocks.mapKpiResponse.mockReturnValue([]);

    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByText("No analytics KPI data available."),
    ).toBeInTheDocument();
  });

  it("shows an accessible error when the API request fails", async () => {
    apiMocks.fetchKpiDashboard.mockRejectedValue(
      new Error("KPI service unavailable"),
    );

    render(<AnalyticsKpiPanel />);

    expect(await screen.findByRole("alert")).toBeInTheDocument();

    expect(
      screen.getByText("The service is temporarily unavailable. Please try again later."),
    ).toBeInTheDocument();
  });

  it("retries the API request when Retry is clicked", async () => {
    apiMocks.fetchKpiDashboard
      .mockRejectedValueOnce(new Error("Temporary failure"))
      .mockResolvedValueOnce({});

    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByText("Unable to load analytics KPIs."),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Retry" }),
    );

    await waitFor(() => {
      expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(2);
    });

    expect(
      await screen.findByText("Order Fill Rate"),
    ).toBeInTheDocument();
  });

  it("refreshes KPI data when the Refresh button is clicked", async () => {
    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByText("Order Fill Rate"),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", {
        name: "Refresh",
      }),
    );

    await waitFor(() => {
      expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(2);
    });
  });

  it("keeps existing KPI values visible when refresh fails", async () => {
    apiMocks.fetchKpiDashboard
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(new Error("Service unavailable"));

    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByRole("article", {
        name: "Order Fill Rate: 94.8%",
      }),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Refresh" }),
    );

    await waitFor(() => {
      expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(2);
    });

    expect(
      screen.getByRole("article", {
        name: "Order Fill Rate: 94.8%",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("article", {
        name: "Inventory Stockouts: 14",
      }),
    ).toBeInTheDocument();

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Retry" }),
    ).toBeInTheDocument();
  });

  it("shows previously saved KPI values with an error when the API fails", async () => {
    localStorage.setItem(
      "analytics-kpi-snapshot:v1",
      JSON.stringify({kpis: kpiData, savedAt: "2026-12-01T10:30:00.000Z"}),
    );

    apiMocks.fetchKpiDashboard.mockRejectedValue(
      new Error("Service unavailable"),
    );

    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByRole("article", {
        name: "Order Fill Rate: 94.8%",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getAllByText("Last saved value"),
    ).toHaveLength(4);

    expect(await screen.findByRole("alert")).toBeInTheDocument();

    expect(
      screen.getByRole("button", { name: "Retry" }),
    ).toBeInTheDocument();
  });

  it("keeps the last saved value label after Refresh fails", async () => {
    localStorage.setItem(
      "analytics-kpi-snapshot:v1",
      JSON.stringify({
        kpis: kpiData,
        savedAt: "2026-12-01T10:30:00.000Z",
      }),
    );

    apiMocks.fetchKpiDashboard
      .mockRejectedValueOnce(new Error("Service unavailable"))
      .mockRejectedValueOnce(new Error("Service unavailable"));

    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByRole("article", {
        name: "Order Fill Rate: 94.8%",
      }),
    ).toBeInTheDocument();

    expect(screen.getAllByText("Last saved value")).toHaveLength(4);

    expect(await screen.findByRole("alert")).toBeInTheDocument();

    expect(
      screen.getByRole("button", { name: "Retry" }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));

    await waitFor(() => {
      expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(2);
    });

    expect(screen.getAllByText("Last saved value")).toHaveLength(4);

    expect(
      screen.getByRole("article", {
        name: "Order Fill Rate: 94.8%",
      }),
    ).toBeInTheDocument();

    expect(screen.getByRole("alert")).toBeInTheDocument();

    expect(
      screen.getByRole("button", { name: "Retry" }),
    ).toBeInTheDocument();
  });

  it("handles invalid saved snapshot data without crashing", async () => {
    localStorage.setItem(
      "analytics-kpi-snapshot:v1",
      JSON.stringify([{ invalid: true }]),
    );

    apiMocks.fetchKpiDashboard.mockRejectedValue(
      new Error("The service is temporarily unavailable. Please try again later."),
    );

    render(<AnalyticsKpiPanel />);

    expect(await screen.findByRole("alert")).toBeInTheDocument();

    expect(
      screen.getByText("The service is temporarily unavailable. Please try again later."),
    ).toBeInTheDocument();
  });

  it("displays 'No data' and does not display '0%' when current_rate is null", async () => {
    const kpiDataWithNullRate: AnalyticsKpi[] = [
      {
        title: "Order Fill Rate",
        value: null,
        format: "percent",
        status: "no_data",
      },
      {
        title: "Inventory Stockouts",
        value: 14,
        format: "number",
      },
      {
        title: "Open Purchase Orders",
        value: 42,
        format: "number",
      },
      {
        title: "On-Time Delivery",
        value: null,
        format: "percent",
        status: "no_data",
      },
    ];

    apiMocks.mapKpiResponse.mockReturnValue(kpiDataWithNullRate);

    render(<AnalyticsKpiPanel />);

    expect(
      await screen.findByRole("article", {
        name: "Order Fill Rate: N/A",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("article", {
        name: "On-Time Delivery: N/A",
      }),
    ).toBeInTheDocument();

    expect(screen.queryByText("0%")).not.toBeInTheDocument();
    expect(screen.getAllByText("N/A")).toHaveLength(2);
  });

  it("has no accessibility violations", async () => {
    const { container } = render(<AnalyticsKpiPanel />);

    await screen.findByText("Order Fill Rate");

    const results = await axe(container);

    expect(results.violations).toEqual([]);
  });

  it("does not refetch KPI data when the language changes", async () => {
    const initialLanguage = i18n.language;

    try {
      await i18n.changeLanguage("en");

      render(<AnalyticsKpiPanel />);

      await waitFor(() => {
        expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(1);
      });

      await act(async () => {
        await i18n.changeLanguage("hi");
      });

      expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(1);

      await act(async () => {
        await i18n.changeLanguage("en");
      });

      expect(apiMocks.fetchKpiDashboard).toHaveBeenCalledTimes(1);
    } finally {
      await act(async () => {
        await i18n.changeLanguage(initialLanguage);
      });
    }
  });

  it("translates a visible error when the language changes", async () => {
    apiMocks.fetchKpiDashboard.mockRejectedValue(new Error("boom"));

    try {
      await act(async () => {
        await i18n.changeLanguage("en");
      });

      render(<AnalyticsKpiPanel />);

      expect(await screen.findByRole("alert")).toHaveTextContent(
        i18n.t("analyticsKpi.loadError", { lng: "en" }),
      );

      await act(async () => {
        await i18n.changeLanguage("hi");
      });

      expect(screen.getByRole("alert")).toHaveTextContent(
        i18n.t("analyticsKpi.loadError", { lng: "hi" }),
      );
    } finally {
      await act(async () => {
        await i18n.changeLanguage("en");
      });
    }
  });
});
