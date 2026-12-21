import { describe, expect, it } from "vitest";
import {
  DEFAULT_DASHBOARD_FILTERS,
  parseDashboardUrlState,
  updateDashboardUrl,
  validateDashboardFilters,
  parseAlertUrlState,
  updateAlertUrl,
} from "../utils/dashboardUrlState";

describe("dashboard URL state", () => {
  it("restores filters and KPI state from the URL", () => {
    const state = parseDashboardUrlState(
      "?warehouse=WH-BLR-01&category=Stationery&startDate=2026-08-01&endDate=2026-08-31&selectedKpi=Low%20Stock&lowStock=true",
    );

    expect(state.filters).toEqual({
      warehouse: "WH-BLR-01",
      category: "Stationery",
      startDate: "2026-08-01",
      endDate: "2026-08-31",
    });
    expect(state.lowStockOnly).toBe(true);
    expect(state.selectedKpi).toBe("Low Stock");
  });

  it("uses defaults for invalid dates and KPI values", () => {
    const state = parseDashboardUrlState(
      "?startDate=2026-02-31&endDate=not-a-date&selectedKpi=invalid&lowStock=yes",
    );

    expect(state.filters).toEqual(DEFAULT_DASHBOARD_FILTERS);
    expect(state.selectedKpi).toBe("");
    expect(state.lowStockOnly).toBe(false);
  });

  it("rejects unknown warehouse and category values", () => {
    const filters = validateDashboardFilters(
      {
        warehouse: "UNKNOWN",
        category: "UnknownCategory",
        startDate: "",
        endDate: "",
      },
      ["WH-BLR-01"],
      ["Stationery"],
    );

    expect(filters.warehouse).toBe("All");
    expect(filters.category).toBe("All");
  });

  it("rejects unknown values when available option lists are empty", () => {
    const filters = validateDashboardFilters(
      {
        warehouse: "UNKNOWN",
        category: "UnknownCategory",
        startDate: "",
        endDate: "",
      },
      [],
      [],
    );

    expect(filters.warehouse).toBe("All");
    expect(filters.category).toBe("All");
  });

  it("preserves unrelated query parameters such as role", () => {
    window.history.replaceState(
    {},
    "",
    "/?role=warehouse_manager&category=All",
  );

  updateDashboardUrl(
    { filters: { warehouse: "WH-BLR-01" } },
    "replace",
  );

  const params = new URLSearchParams(window.location.search);

  expect(params.get("role")).toBe("warehouse_manager");
  expect(params.get("warehouse")).toBe("WH-BLR-01");
});

describe("alert URL state", () => {
  it("restores alert ID and severity from the URL", () => {
    const state = parseAlertUrlState(
      "?alert=alert-123&alertSeverity=critical",
    );

    expect(state).toEqual({
      alert: "alert-123",
      alertSeverity: "critical",
    });
  });

  it("uses defaults for invalid alert IDs and severity values", () => {
    const longAlertId = "a".repeat(257);

    const state = parseAlertUrlState(
      `?alert=${longAlertId}&alertSeverity=invalid`,
    );

    expect(state).toEqual({
      alert: "",
      alertSeverity: "all",
    });
  });

  it("uses defaults when the alert ID is missing", () => {
    expect(parseAlertUrlState("?alertSeverity=warning")).toEqual({
      alert: "",
      alertSeverity: "warning",
    });
  });

  it("updates alert parameters and preserves unrelated parameters", () => {
    window.history.replaceState(
      {},
      "",
      "/?role=warehouse_manager&category=Stationery",
    );

    updateAlertUrl(
      {
        alert: "alert-123",
        alertSeverity: "critical",
      },
      "replace",
    );

    const params = new URLSearchParams(window.location.search);

    expect(params.get("role")).toBe("warehouse_manager");
    expect(params.get("category")).toBe("Stationery");
    expect(params.get("alert")).toBe("alert-123");
    expect(params.get("alertSeverity")).toBe("critical");
  });

  it("removes alert parameters when reset to defaults", () => {
    window.history.replaceState(
      {},
      "",
      "/?alert=alert-123&alertSeverity=critical&role=ceo",
    );

    updateAlertUrl(
      {
        alert: "",
        alertSeverity: "all",
      },
      "replace",
    );

    const params = new URLSearchParams(window.location.search);

    expect(params.has("alert")).toBe(false);
    expect(params.has("alertSeverity")).toBe(false);
    expect(params.get("role")).toBe("ceo");
  });
});
});
