import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import i18n from "../i18n";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ClientKpiTiles from "../components/ClientKpiTiles";
import {
  fetchClientKpis,
  ClientKpiApiError,
  type ClientKpiDashboardResponse,
} from "../api/clientKpis";

vi.mock("../api/clientKpis", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/clientKpis")>();

  return {
    ...actual,
    fetchClientKpis: vi.fn(),
  };
});

const mockedFetchClientKpis = vi.mocked(fetchClientKpis);

const mockResponse: ClientKpiDashboardResponse = {
  stock_cover: {
    status: "success",
    data: {
      under_7_days_count: 2,
      skus: [
        {
          sku_id: "SKU-000001",
          warehouse_id: "WH-BLR-01",
          name: "Product Alpha",
          warehouse_name: "Bangalore Warehouse",
          days_of_cover: 3,
        },
        {
          sku_id: "SKU-000002",
          warehouse_id: "WH-BLR-01",
          name: "Product Beta",
          warehouse_name: "Bangalore Warehouse",
          days_of_cover: 5,
        },
      ],
    },
  },
  supplier_on_time: {
    status: "success",
    data: {
      this_month_percent: 94,
      last_month_percent: 91,
    },
  },
  units_sold: {
    status: "success",
    data: {
      last_7_days: 1240,
      previous_7_days: 1100,
    },
  },
  data_trust: {
    is_trusted: true,
    message: null,
  },
};

describe("C9 - Client KPI Tiles", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedFetchClientKpis.mockResolvedValue(mockResponse);
  });

  it("displays the three client KPI values", async () => {
    render(<ClientKpiTiles />);

    expect(
      await screen.findByRole("heading", { name: "Client Performance" }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: /SKUs with less than 7 days of stock/i,
      }),
    ).toHaveTextContent("2");

    expect(screen.getByText("94%")).toBeInTheDocument();
    expect(screen.getByText(/Last month:\s*91%/)).toBeInTheDocument();
    expect(screen.getByText("1,240")).toBeInTheDocument();
    expect(screen.getByText(/Previous 7 days:\s*1,100/)).toBeInTheDocument();

    expect(
      screen.getByText("+3.0 percentage points vs last month"),
    ).toBeInTheDocument();

    expect(screen.getByText("+140 units compared with previous 7 days")).toBeInTheDocument();
  });

  it("does not refetch KPI data when the language changes", async () => {
    render(<ClientKpiTiles />);

    expect(
      await screen.findByRole("heading", { name: "Client Performance" }),
    ).toBeInTheDocument();

    expect(mockedFetchClientKpis).toHaveBeenCalledTimes(1);

    await act(async () => {
      await i18n.changeLanguage("hi");
    });

    expect(
      await screen.findByRole("heading", { name: "क्लाइंट प्रदर्शन" }),
    ).toBeInTheDocument();

    expect(mockedFetchClientKpis).toHaveBeenCalledTimes(1);

    await act(async () => {
      await i18n.changeLanguage("en");
    });
  });

  it("expands the stock-cover tile and displays SKU and warehouse names", async () => {
    render(<ClientKpiTiles />);

    const stockCoverButton = await screen.findByRole("button", {
      name: /SKUs with less than 7 days of stock/i,
    });

    fireEvent.click(stockCoverButton);

    expect(stockCoverButton).toHaveAttribute("aria-expanded", "true");

    const table = screen.getByRole("table");

    expect(table).toHaveTextContent("SKU-000001");
    expect(table).toHaveTextContent("Product Alpha");
    expect(table).toHaveTextContent("Bangalore Warehouse");
    expect(table).toHaveTextContent("3.0 days");

    expect(table).toHaveTextContent("SKU-000002");
    expect(table).toHaveTextContent("Product Beta");
    expect(table).toHaveTextContent("5.0 days");
  });

  it("displays a warning when the latest client data is untrusted", async () => {
    mockedFetchClientKpis.mockResolvedValue({
      ...mockResponse,
      data_trust: {
        is_trusted: false,
        message: "Latest client data failed validation.",
      },
    });

    render(<ClientKpiTiles />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Data quality warning",
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Latest client data failed validation.",
    );

    expect(screen.getByText("94%")).toBeInTheDocument();
  });

  it("displays an endpoint error and retries successfully", async () => {
    mockedFetchClientKpis
      .mockRejectedValueOnce(
        new ClientKpiApiError("Client KPI endpoint unavailable.", 503),
      )
      .mockResolvedValueOnce(mockResponse);

    render(<ClientKpiTiles />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The service is temporarily unavailable. Please try again later.",
    );

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(
      await screen.findByRole("heading", { name: "Client Performance" }),
    ).toBeInTheDocument();

    expect(mockedFetchClientKpis).toHaveBeenCalledTimes(2);
    expect(screen.getByText("94%")).toBeInTheDocument();
  });

  it("keeps other KPI tiles visible when stock-cover data fails", async () => {
    mockedFetchClientKpis.mockResolvedValue({
      ...mockResponse,
      stock_cover: {
        status: "error",
        errorCode: "stockCoverUnavailable",
      },
    });

    render(<ClientKpiTiles />);

    await waitFor(() => {
      expect(screen.getByText("94%")).toBeInTheDocument();
    });

    expect(
      screen.getByText("Stock cover data is unavailable or invalid."),
    ).toBeInTheDocument();
    expect(screen.getByText("Units sold (last 7 days)")).toBeInTheDocument();
    expect(screen.getByText("1,240")).toBeInTheDocument();
  });

  it("shows empty states when KPI data is empty", async () => {
    mockedFetchClientKpis.mockResolvedValue({
      ...mockResponse,
      stock_cover: {
        status: "empty",
        data: {
          under_7_days_count: 0,
          skus: [],
        },
      },
      supplier_on_time: {
        status: "empty",
        data: {
          this_month_percent: null,
          last_month_percent: null,
        },
      },
      units_sold: {
        status: "empty",
        data: {
          last_7_days: null,
          previous_7_days: null,
        },
      },
    });

    render(<ClientKpiTiles />);

    expect(
      await screen.findByText("No SKUs need attention."),
    ).toBeInTheDocument();

    expect(screen.getByText("No supplier delivery data available.")).toBeInTheDocument();

    expect(screen.getByText("No sales data available.")).toBeInTheDocument();
  });

  it("keeps stock and sales visible when supplier data fails", async () => {
    mockedFetchClientKpis.mockResolvedValue({
      ...mockResponse,
      supplier_on_time: {
        status: "error",
        errorCode: "supplierOnTimeUnavailable",
      },
    });

    render(<ClientKpiTiles />);

    expect(
      await screen.findByText("Supplier on-time data is unavailable or invalid."),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: /SKUs with less than 7 days of stock/i,
      }),
    ).toHaveTextContent("2");

    expect(screen.getByText("1,240")).toBeInTheDocument();
  });

  it("keeps stock and supplier visible when sales data fails", async () => {
    mockedFetchClientKpis.mockResolvedValue({
      ...mockResponse,
      units_sold: {
        status: "error",
        errorCode: "salesUnavailable",
      },
    });

    render(<ClientKpiTiles />);

    expect(
      await screen.findByText("Sales data is unavailable or invalid."),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: /SKUs with less than 7 days of stock/i,
      }),
    ).toHaveTextContent("2");

    expect(screen.getByText("94%")).toBeInTheDocument();
  });
});
