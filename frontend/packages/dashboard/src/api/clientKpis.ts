import { getAuthSession } from "./auth";
import { fetchInventoryNames } from "./inventory";
import {
  MOCK_CLIENT_KPI_RESPONSE,
  type StockCoverSku,
} from "../mocks/clientKpiResponses";
import type {
  StockCoverKpi,
  SupplierOnTimeKpi,
  UnitsSoldKpi,
} from "./generated/analytics-client-kpis";
import {
  zLoadStatus,
  zStockCoverKpi,
  zSupplierOnTimeKpi,
  zUnitsSoldKpi,
} from "./generated/analytics-client-kpis/zod.gen";
import * as z from "zod";

export { type StockCoverSku };

const USE_MOCK_CLIENT_KPIS =
  import.meta.env.DEV &&
  import.meta.env.VITE_USE_MOCK_CLIENT_KPIS !== "false";

const CLIENT_KPI_API_BASE_URL =
  import.meta.env.VITE_CLIENT_KPI_API_BASE_URL ?? "";

const REQUEST_TIMEOUT_MS = 8000;

const GENERATED_AT_SCHEMA = z.iso.datetime({ offset: true });

export class ClientKpiApiError extends Error {
  readonly status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ClientKpiApiError";
    this.status = status;
  }
}

export type ClientKpiErrorCode =
  | "stockCoverUnavailable"
  | "stockCoverCountMismatch"
  | "stockCoverInconsistent"
  | "supplierOnTimeUnavailable"
  | "salesUnavailable";

export type KpiResult<T> =
  | { status: "success"; data: T }
  | { status: "empty"; data: T }
  | { status: "error"; errorCode: ClientKpiErrorCode };

export interface StockCoverData {
  under_7_days_count: number;
  skus: StockCoverSku[];
}

export interface SupplierOnTimeData {
  this_month_percent: number | null;
  last_month_percent: number | null;
}

export interface UnitsSoldData {
  last_7_days: number | null;
  previous_7_days: number | null;
}

export interface ClientDataTrust {
  is_trusted: boolean;
  message: string | null;
  errorCode?: "invalidLoadMetadata";
}

export interface ClientKpiDashboardResponse {
  stock_cover: KpiResult<StockCoverData>;
  supplier_on_time: KpiResult<SupplierOnTimeData>;
  units_sold: KpiResult<UnitsSoldData>;
  data_trust: ClientDataTrust | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value)
  );
}

function errorResult<T>(errorCode: ClientKpiErrorCode): KpiResult<T> {
  return {
    status: "error",
    errorCode,
  };
}

function validateStockCover(
  value: unknown,
): KpiResult<StockCoverData> {
  const parsed = zStockCoverKpi.safeParse(value);

  if (!parsed.success) {
    return errorResult("stockCoverUnavailable");
  }

  const stockCover: StockCoverKpi = parsed.data;

  if (stockCover.count_under_threshold !== stockCover.items.length) {
    return errorResult("stockCoverCountMismatch");
  }

  if (
    stockCover.items.some(
      (item) => item.days >= stockCover.threshold_days,
    )
  ) {
    return errorResult("stockCoverInconsistent");
  }

  const skus: StockCoverSku[] = stockCover.items.map((item) => ({
    sku_id: item.sku_id,
    warehouse_id: item.warehouse_id,
    name: item.sku_id,
    warehouse_name: item.warehouse_id,
    days_of_cover: item.days,
  }));

  const data: StockCoverData = {
    under_7_days_count: stockCover.count_under_threshold,
    skus,
  };

  return skus.length === 0
    ? { status: "empty", data }
    : { status: "success", data };
}

function validateSupplierOnTime(
  value: unknown,
): KpiResult<SupplierOnTimeData> {
  const parsed = zSupplierOnTimeKpi.safeParse(value);

  if (!parsed.success) {
    return errorResult("supplierOnTimeUnavailable");
  }

  const supplierOnTime: SupplierOnTimeKpi = parsed.data;

  const data: SupplierOnTimeData = {
    this_month_percent: supplierOnTime.this_month_pct,
    last_month_percent: supplierOnTime.last_month_pct,
  };

  return data.this_month_percent === null &&
    data.last_month_percent === null
    ? { status: "empty", data }
    : { status: "success", data };
}

function validateUnitsSold(
  value: unknown,
): KpiResult<UnitsSoldData> {
  const parsed = zUnitsSoldKpi.safeParse(value);

  if (!parsed.success) {
    return errorResult("salesUnavailable");
  }

  const unitsSold: UnitsSoldKpi = parsed.data;

  const data: UnitsSoldData = {
    last_7_days: unitsSold.last_7_days,
    previous_7_days: unitsSold.previous_7_days,
  };

  return data.last_7_days === null &&
    data.previous_7_days === null
    ? { status: "empty", data }
    : { status: "success", data };
}

function validateDataTrust(value: unknown): ClientDataTrust | null {
  if (value === null) {
    return null;
  }

  const parsed = zLoadStatus.safeParse(value);

  if (!parsed.success) {
    return {
      is_trusted: false,
      message: null,
      errorCode: "invalidLoadMetadata",
    };
  }

  return {
    is_trusted: parsed.data.trusted,
    message: parsed.data.reason,
  };
}

function buildDashboardResponse(
  payload: unknown,
): ClientKpiDashboardResponse {
  if (
    !isRecord(payload) ||
    !z.literal("v1").safeParse(payload.contract_version).success ||
    !GENERATED_AT_SCHEMA.safeParse(payload.generated_at).success ||
    !isRecord(payload.kpis) ||
    !("load" in payload)
  ) {
    throw new ClientKpiApiError(
      "Client KPI response has an invalid format or unsupported contract version.",
    );
  }

  const stockCover = validateStockCover(payload.kpis.stock_cover);
  const supplierOnTime = validateSupplierOnTime(
      payload.kpis.supplier_on_time,
    );
  const unitsSold = validateUnitsSold(payload.kpis.units_sold);
  const dataTrust = validateDataTrust(payload.load);

  if (stockCover.status === "error") {
    console.warn("Client KPI stock-cover data failed validation.");
  }

  if (supplierOnTime.status === "error") {
    console.warn("Client KPI supplier on-time data failed validation.");
  }

  if (unitsSold.status === "error") {
    console.warn("Client KPI units-sold data failed validation.");
  }

  if (payload.load !== null && dataTrust?.is_trusted === false) {
    console.warn("Client KPI load metadata failed validation.");
  }

  return {
    stock_cover: stockCover,
    supplier_on_time: supplierOnTime,
    units_sold: unitsSold,
    data_trust: dataTrust,
  };
}

async function enrichStockCoverNames(
  result: KpiResult<StockCoverData>,
): Promise<KpiResult<StockCoverData>> {
  if (result.status !== "success") {
    return result;
  }

  try {
    const inventoryNames = await fetchInventoryNames();

    return {
      ...result,
      data: {
        ...result.data,
        skus: result.data.skus.map((sku) => ({
          ...sku,
          name: inventoryNames.products[sku.sku_id] ?? sku.sku_id,
          warehouse_name:
            inventoryNames.warehouses[sku.warehouse_id] ??
            sku.warehouse_id,
        })),
      },
    };
  } catch {
    // Preserve KPI values and ID fallbacks if name lookup fails.
    return result;
  }
}

async function enrichDashboard(
  dashboard: ClientKpiDashboardResponse,
): Promise<ClientKpiDashboardResponse> {
  return {
    ...dashboard,
    stock_cover: await enrichStockCoverNames(dashboard.stock_cover),
  };
}

export async function fetchClientKpis(): Promise<ClientKpiDashboardResponse> {
  if (USE_MOCK_CLIENT_KPIS) {
    return enrichDashboard(
      buildDashboardResponse(MOCK_CLIENT_KPI_RESPONSE),
    );
  }

  const session = getAuthSession();

  if (!session) {
    throw new ClientKpiApiError(
      "Sign in to load client KPIs.",
      401,
    );
  }

  const baseUrl = CLIENT_KPI_API_BASE_URL.replace(/\/+$/, "");
  const requestUrl = `${baseUrl}/api/v1/analytics/client-kpis`;

  const controller = new AbortController();
  const timeoutId = window.setTimeout(
    () => controller.abort(),
    REQUEST_TIMEOUT_MS,
  );

  let response: Response;

  try {
    response = await fetch(requestUrl, {
      headers: {
        Authorization: `Bearer ${session.access_token}`,
        Accept: "application/json",
      },
      signal: controller.signal,
    });
  } catch (error: unknown) {
    const timedOut =
      error instanceof DOMException &&
      error.name === "AbortError";

    throw new ClientKpiApiError(
      timedOut
        ? "Client KPI request timed out."
        : "Client KPI service is unavailable. Check your connection and retry.",
    );
  } finally {
    window.clearTimeout(timeoutId);
  }

  if (!response.ok) {
    throw new ClientKpiApiError(
      response.status >= 500
        ? "Client KPI service is temporarily unavailable."
        : `Unable to load client KPIs (HTTP ${response.status}).`,
      response.status,
    );
  }

  let payload: unknown;

  try {
    payload = await response.json();
  } catch {
    throw new ClientKpiApiError(
      "Client KPI service returned invalid JSON.",
    );
  }

  return enrichDashboard(buildDashboardResponse(payload));
}
