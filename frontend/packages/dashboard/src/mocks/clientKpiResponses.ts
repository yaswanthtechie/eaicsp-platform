export interface StockCoverSku {
  sku_id: string;
  warehouse_id: string;
  name: string;
  warehouse_name: string;
  days_of_cover: number;
}

export interface ClientKpiResponse {
  contract_version: "v1";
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
      threshold_days: 7;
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
}

export const MOCK_CLIENT_KPI_RESPONSE: ClientKpiResponse = {
  contract_version: "v1",
  generated_at: "2026-12-11T10:00",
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
          sku_id: "SKU-000001",
          warehouse_id: "WH-BLR-01",
          days: 3,
        },
        {
          sku_id: "SKU-000002",
          warehouse_id: "WH-BLR-01",
          days: 5,
        },
        {
          sku_id: "SKU-000003",
          warehouse_id: "WH-BLR-01",
          days: 6,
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
