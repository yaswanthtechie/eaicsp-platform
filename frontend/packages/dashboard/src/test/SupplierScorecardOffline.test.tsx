import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { saveSupplierScorecardSnapshot } from "../utils/supplierScorecardSnapshot";

// The real API layer runs here; only fetch is stubbed.
vi.mock("../api/auth", () => ({
  getAuthSession: () => ({ access_token: "test-token" }),
  refreshAuthSession: vi.fn(),
}));

vi.stubEnv("VITE_USE_MOCK_SUPPLIER_SCORECARD", "false");

const { default: SupplierScorecard } = await import(
  "../pages/SupplierScorecard"
);

type SupplierScorecardRow =
  import("../api/supplierScorecard").SupplierScorecardRow;

const saved: SupplierScorecardRow[] = [
  {
    supplier_id: "SUP-00007",
    supplier_name: "ALPHA SANCTIONS CORP",
    on_time_delivery_percent: null,
    risk: null,
    risk_error: null,
  },
];

function renderPage() {
  render(
    <MemoryRouter>
      <SupplierScorecard />
    </MemoryRouter>,
  );
}

describe("Supplier Scorecard with the real API layer", () => {

  beforeEach(() => {
    vi.stubEnv("VITE_USE_MOCK_SUPPLIER_SCORECARD", "false");
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    localStorage.clear();
  });

  it("shows the saved data when the network is down", async () => {
    saveSupplierScorecardSnapshot(saved);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    renderPage();

    expect(await screen.findByText("ALPHA SANCTIONS CORP")).toBeInTheDocument();
  });

  it("shows the saved data when the server returns 503", async () => {
    saveSupplierScorecardSnapshot(saved);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 503 })));

    renderPage();

    expect(await screen.findByText("ALPHA SANCTIONS CORP")).toBeInTheDocument();
  });

  it("shows an error, not saved data, when the server returns 403", async () => {
    saveSupplierScorecardSnapshot(saved);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 403 })));

    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("The request failed (HTTP 403).");
    expect(screen.queryByText("ALPHA SANCTIONS CORP")).not.toBeInTheDocument();
  });
});
