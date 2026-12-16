import { getAuthSession } from "./auth";
import type {
  KpiDashboardResponse,
} from "./generated/analytics-kpis";
import {
  zKpiDashboardResponse,
} from "./generated/analytics-kpis/zod.gen";

export type { KpiDashboardResponse };

export interface KpiQueryFilters {
  warehouse_id?: string | null;
  category?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  window_days?: number | null;
}

export interface AnalyticsKpi {
  title: string;
  value: number | null;
  format: "percent" | "number";
  status?: "on_target" | "normal" | "warning" | "critical" | "no_data";
}

export const MOCK_KPI_RESPONSE: KpiDashboardResponse = {
  contract_version: "v1",
  generated_at: "2026-10-15T09:00:00Z",
  cached: false,
  cache_ttl_seconds: 300,
  filters_applied: {
    warehouse_id: null,
    category: null,
    start_date: null,
    end_date: null,
    window_days: 30,
  },
  kpis: {
    fill_rate: {
      current_rate: 94.8,
      target_rate: 95,
      total_lines_ordered: 2500,
      lines_fulfilled: 2370,
      status: "warning",
      trend: "up",
      change_percentage: 1.2,
    },
    stockouts: {
      total_stockouts: 14,
      critical_skus: 5,
      at_risk_skus: 22,
      status: "warning",
      trend: "improving",
      by_warehouse: [],
    },
    open_purchase_orders: {
      total_open_orders: 42,
      total_value_usd: 125000,
      pending_approval: 8,
      by_status: {
        draft: 5,
        approved: 12,
        acknowledged: 10,
        in_transit: 15,
      },
    },
    on_time_delivery: {
      current_rate: 92.4,
      target_rate: 95,
      total_shipments: 1250,
      delivered_on_time: 1155,
      delayed: 95,
      status: "warning",
      trend: "down",
      change_percentage: -0.8,
    },
  },
};

const USE_MOCK_KPIS =
  import.meta.env.VITE_USE_MOCK_KPIS !== "false";

const KPI_API_BASE_URL =
  import.meta.env.VITE_KPI_API_BASE_URL ?? "";

const KPI_REQUEST_TIMEOUT_MS = 8000;

export class KpiApiError extends Error {
  readonly status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "KpiApiError";
    this.status = status;
  }
}

export function mapKpiResponse(
  response: KpiDashboardResponse,
): AnalyticsKpi[] {
  return [
    {
      title: "Order Fill Rate",
      value: response.kpis.fill_rate.current_rate,
      format: "percent",
      status: response.kpis.fill_rate.status,
    },
    {
      title: "Inventory Stockouts",
      value: response.kpis.stockouts.total_stockouts,
      format: "number",
      status: response.kpis.stockouts.status,
    },
    {
      title: "Open Purchase Orders",
      value: response.kpis.open_purchase_orders.total_open_orders,
      format: "number",
    },
    {
      title: "On-Time Delivery",
      value: response.kpis.on_time_delivery.current_rate,
      format: "percent",
      status: response.kpis.on_time_delivery.status,
    },
  ];
}

export async function fetchKpiDashboard(
  filters?: KpiQueryFilters,
): Promise<KpiDashboardResponse> {
  if (USE_MOCK_KPIS) {
    return MOCK_KPI_RESPONSE;
  }

  const session = getAuthSession();

  if (!session) {
    throw new KpiApiError(
      "Sign in with a real dashboard session to load live KPIs.",
      401,
    );
  }

  const baseUrl = KPI_API_BASE_URL.replace(/\/+$/, "");
  const queryParams = new URLSearchParams();

  if (filters?.warehouse_id) {
    queryParams.set("warehouse_id", filters.warehouse_id);
  }
  if (filters?.category) {
    queryParams.set("category", filters.category);
  }
  if (filters?.start_date) {
    queryParams.set("start_date", filters.start_date);
  }
  if (filters?.end_date) {
    queryParams.set("end_date", filters.end_date);
  }
  if (filters?.window_days !== undefined && filters.window_days !== null && filters.window_days >= 1) {
    queryParams.set("window_days", String(filters.window_days));
  }

  const queryString = queryParams.toString();
  const requestUrl = `${baseUrl}/api/v1/analytics/kpis${queryString ? `?${queryString}` : ""}`;

  const controller = new AbortController();
  const timeoutId = setTimeout(
    () => controller.abort(),
    KPI_REQUEST_TIMEOUT_MS,
  );

  let response: Response;

  try {
    response = await fetch(
      requestUrl,
      {
        headers: {
          Authorization: `Bearer ${session.access_token}`,
          Accept: "application/json",
        },
        signal: controller.signal,
      },
    );
  } catch (error: unknown) {
    const timedOut =
      error instanceof DOMException &&
      error.name === "AbortError";
    
    throw new KpiApiError(
      timedOut
        ? "The KPI service took too long to respond."
        : "The KPI service is unavailable. Check the connection and retry.",
    );
  } finally {
    window.clearTimeout(timeoutId);
  }

  if (!response.ok) {
    throw new KpiApiError(
      response.status >= 500
        ? "The KPI service is temporarily unavailable."
        : `Unable to load KPIs (HTTP ${response.status}).`,
      response.status,
    );
  }

  let payload: unknown;

  try {
    payload = await response.json();
  } catch {
    throw new KpiApiError(
      "The KPI service returned invalid JSON.",
    );
  }

  const parsed = zKpiDashboardResponse.safeParse(payload);

  if (!parsed.success) {
    console.warn("KPI dashboard response failed validation.");

    throw new KpiApiError(
      "The KPI service response does not match the expected contract.",
    );
  }

  return parsed.data;
}
