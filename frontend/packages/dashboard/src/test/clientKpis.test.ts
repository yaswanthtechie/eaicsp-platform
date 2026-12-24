import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/auth", () => ({
  getAuthSession: vi.fn(() => ({
    access_token: "test-access-token",
  })),
}));

vi.mock("../api/inventory", () => ({
  fetchInventoryNames: vi.fn(async () => ({
    products: {
      "SKU-000100": "Solis Whiteboard - Set of 4",
      "SKU-000276": "Brightline Gel Pen - Pack of 5",
      "SKU-000452": "Kestrel Wireless Mouse - Pack of 2",
    },
    warehouses: {
      "WH-BLR-01": "Bengaluru DC",
    },
  })),
}));

type TestPayload = {
  contract_version: string;
  generated_at: string;
  load: {
    run_id: string;
    load_date: string;
    loaded_at: string;
    trusted: boolean;
    reason: string | null;
  } | null;
  kpis: {
    stock_cover: {
      threshold_days: number;
      snapshot_date: string | null;
      count_under_threshold: number;
      items: {
        sku_id: string;
        warehouse_id: string;
        days: number;
      }[];
    };
    supplier_on_time: {
      this_month: string | null;
      this_month_pct: number | null;
      last_month: string | null;
      last_month_pct: number | null;
    };
    units_sold: {
      period_end: string | null;
      last_7_days: number | null;
      previous_7_days: number | null;
    };
  };
};

function createPayload(): TestPayload {
  return {
    contract_version: "v1",
    generated_at: "2026-12-11T10:00:00+00:00",
    load: {
      run_id: "6f1c2a9e-4b7d-4c1e-9a53-2f0d8e7b1c44",
      load_date: "2026-12-11",
      loaded_at: "2026-12-11T09:00:00",
      trusted: true,
      reason: null,
    },
    kpis: {
      stock_cover: {
        threshold_days: 7,
        snapshot_date: "2026-12-11",
        count_under_threshold: 3,
        items: [
          {
            sku_id: "SKU-000100",
            warehouse_id: "WH-BLR-01",
            days: 1,
          },
          {
            sku_id: "SKU-000276",
            warehouse_id: "WH-BLR-01",
            days: 1,
          },
          {
            sku_id: "SKU-000452",
            warehouse_id: "WH-BLR-01",
            days: 1,
          },
        ],
      },
      supplier_on_time: {
        this_month: "2026-12-01",
        this_month_pct: 94,
        last_month: "2026-11-01",
        last_month_pct: 91,
      },
      units_sold: {
        period_end: "2026-12-11",
        last_7_days: 1240,
        previous_7_days: 1100,
      },
    },
  };
}

function mockFetch(payload: unknown, status = 200) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: status >= 200 && status < 300,
      status,
      json: vi.fn().mockResolvedValue(payload),
    }),
  );
}

async function loadApi() {
  vi.stubEnv("VITE_USE_MOCK_CLIENT_KPIS", "false");
  vi.stubEnv("VITE_CLIENT_KPI_API_BASE_URL", "");

  vi.resetModules();

  const api = await import("../api/clientKpis");
  const inventory = await import("../api/inventory");

  return { api, inventory };
}

describe("C9 - Client KPI API", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("fetches and maps a valid backend response with inventory names", async () => {
    mockFetch(createPayload());

    const { api } = await loadApi();
    const result = await api.fetchClientKpis();

    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/analytics/client-kpis",
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: "Bearer test-access-token",
        }),
      }),
    );

    expect(result.stock_cover.status).toBe("success");

    if (result.stock_cover.status !== "success") {
      throw new Error("Expected stock-cover success");
    }

    expect(result.stock_cover.data.skus).toEqual([
      {
        sku_id: "SKU-000100",
        warehouse_id: "WH-BLR-01",
        name: "Solis Whiteboard - Set of 4",
        warehouse_name: "Bengaluru DC",
        days_of_cover: 1,
      },
      {
        sku_id: "SKU-000276",
        warehouse_id: "WH-BLR-01",
        name: "Brightline Gel Pen - Pack of 5",
        warehouse_name: "Bengaluru DC",
        days_of_cover: 1,
      },
      {
        sku_id: "SKU-000452",
        warehouse_id: "WH-BLR-01",
        name: "Kestrel Wireless Mouse - Pack of 2",
        warehouse_name: "Bengaluru DC",
        days_of_cover: 1,
      },
    ]);

    expect(result.supplier_on_time).toEqual({
      status: "success",
      data: {
        this_month_percent: 94,
        last_month_percent: 91,
      },
    });

    expect(result.units_sold).toEqual({
      status: "success",
      data: {
        last_7_days: 1240,
        previous_7_days: 1100,
      },
    });

    expect(result.data_trust).toEqual({
      is_trusted: true,
      message: null,
    });
  });

  it("accepts valid Client KPI responses with unknown extra fields", async () => {
    const payload = {
      ...createPayload(),
      new_backend_field: "future field",
    };

    mockFetch(payload);

    const { api } = await loadApi();
    const result = await api.fetchClientKpis();

    expect(result.stock_cover.status).toBe("success");
    expect(result.supplier_on_time.status).toBe("success");
    expect(result.units_sold.status).toBe("success");
  });

  it("rejects an unsupported contract version", async () => {
    const payload = createPayload();
    payload.contract_version = "v2";
    mockFetch(payload);

    const { api } = await loadApi();

    await expect(api.fetchClientKpis()).rejects.toThrow(
      "invalid format or unsupported contract version",
    );
  });

  it("rejects a response missing the required load property", async () => {
    const payload = createPayload();
    delete (payload as { load?: TestPayload["load"] }).load;
    mockFetch(payload);

    const { api } = await loadApi();

    await expect(api.fetchClientKpis()).rejects.toThrow(
      "invalid format or unsupported contract version",
    );
  });

  it("warns when load metadata is malformed", async () => {
    const payload = createPayload();

    if (!payload.load) {
      throw new Error("Expected load metadata");
    }

    payload.load = {
      ...payload.load,
      run_id: "",
    };

    mockFetch(payload);

    const { api } = await loadApi();
    const result = await api.fetchClientKpis();

    expect(result.data_trust).toEqual({
      is_trusted: false,
      message: expect.stringContaining("invalid load metadata"),
    });

    expect(result.supplier_on_time.status).toBe("success");
  });

  it("does not show a trust warning when load is null", async () => {
    const payload = createPayload();
    payload.load = null;
    mockFetch(payload);

    const { api } = await loadApi();
    const result = await api.fetchClientKpis();

    expect(result.data_trust).toBeNull();
  });

  it("isolates invalid stock-cover items from other KPI sections", async () => {
    const payload = createPayload();
    payload.kpis.stock_cover.items[0].days = 8;
    mockFetch(payload);

    const { api } = await loadApi();
    const result = await api.fetchClientKpis();

    expect(result.stock_cover.status).toBe("error");
    expect(result.supplier_on_time.status).toBe("success");
    expect(result.units_sold.status).toBe("success");
  });

  it("rejects a stock-cover count that does not match the item list", async () => {
    const payload = createPayload();
    payload.kpis.stock_cover.count_under_threshold = 2;
    mockFetch(payload);

    const { api } = await loadApi();
    const result = await api.fetchClientKpis();

    expect(result.stock_cover).toEqual({
      status: "error",
      message: "Stock-cover count does not match the SKU list.",
    });
  });

  it("preserves null supplier and sales values as empty KPI results", async () => {
    const payload = createPayload();

    payload.kpis.supplier_on_time.this_month_pct = null;
    payload.kpis.supplier_on_time.last_month_pct = null;
    payload.kpis.units_sold.last_7_days = null;
    payload.kpis.units_sold.previous_7_days = null;

    mockFetch(payload);

    const { api } = await loadApi();
    const result = await api.fetchClientKpis();

    expect(result.supplier_on_time).toMatchObject({
      status: "empty",
      data: {
        this_month_percent: null,
        last_month_percent: null,
      },
    });

    expect(result.units_sold).toMatchObject({
      status: "empty",
      data: {
        last_7_days: null,
        previous_7_days: null,
      },
    });
  });

  it("throws a clear error when the backend returns HTTP 503", async () => {
    mockFetch({}, 503);

    const { api } = await loadApi();

    await expect(api.fetchClientKpis()).rejects.toMatchObject({
      name: "ClientKpiApiError",
      status: 503,
      message: "Client KPI service is temporarily unavailable.",
    });
  });

  it("handles invalid JSON returned by the backend", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: vi.fn().mockRejectedValue(new SyntaxError("Invalid JSON")),
      }),
    );

    const { api } = await loadApi();

    await expect(api.fetchClientKpis()).rejects.toThrow(
      "Client KPI service returned invalid JSON.",
    );
  });

  it("preserves KPI data when inventory name lookup fails", async () => {
    mockFetch(createPayload());

    const { api, inventory } = await loadApi();

    vi.mocked(inventory.fetchInventoryNames).mockRejectedValueOnce(
      new Error("Inventory service unavailable"),
    );

    const result = await api.fetchClientKpis();

    expect(result.stock_cover.status).toBe("success");

    if (result.stock_cover.status !== "success") {
      throw new Error("Expected stock-cover success");
    }

    expect(result.stock_cover.data.skus[0].name).toBe("SKU-000100");
    expect(result.stock_cover.data.skus[0].warehouse_name).toBe(
      "WH-BLR-01",
    );
  });
});
