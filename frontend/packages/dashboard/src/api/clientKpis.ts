import { getAuthSession } from "./auth";
import { fetchInventoryNames } from "./inventory";
import {
  MOCK_CLIENT_KPI_RESPONSE,
  type StockCoverSku,
} from "../mocks/clientKpiResponses";

export { type StockCoverSku };

const USE_MOCK_CLIENT_KPIS =
  import.meta.env.DEV &&
  import.meta.env.VITE_USE_MOCK_CLIENT_KPIS !== "false";

const CLIENT_KPI_API_BASE_URL =
  import.meta.env.VITE_CLIENT_KPI_API_BASE_URL ?? "";

const REQUEST_TIMEOUT_MS = 8000;

export class ClientKpiApiError extends Error {
  readonly status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ClientKpiApiError";
    this.status = status;
  }
}

export type KpiResult<T> =
  | { status: "success"; data: T }
  | { status: "empty"; data: T }
  | { status: "error"; message: string };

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

function isValidDate(value: unknown): value is string {
  return (
    typeof value === "string" &&
    value.trim().length > 0 &&
    Number.isFinite(Date.parse(value))
  );
}

function isPercent(value: unknown): value is number | null {
  return (
    value === null ||
    (typeof value === "number" &&
      Number.isFinite(value) &&
      value >= 0 &&
      value <= 100)
  );
}

function isCount(value: unknown): value is number | null {
  return (
    value === null ||
    (typeof value === "number" &&
      Number.isInteger(value) &&
      value >= 0)
  );
}

function isValidStockItem(
  value: unknown,
): value is {
  sku_id: string;
  warehouse_id: string;
  days: number;
} {
  return (
    isRecord(value) &&
    typeof value.sku_id === "string" &&
    /^SKU-\d{6}$/.test(value.sku_id) &&
    typeof value.warehouse_id === "string" &&
    /^WH-[A-Z]{3}-\d{2}$/.test(value.warehouse_id) &&
    typeof value.days === "number" &&
    Number.isFinite(value.days) &&
    value.days >= 0 &&
    value.days < 7
  );
}

function validateStockCover(value: unknown): KpiResult<StockCoverData> {
  if (!isRecord(value)) {
    return {
      status: "error",
      message: "Stock cover data is unavailable or invalid.",
    };
  }

  if (
    value.threshold_days !== 7 ||
    !isCount(value.count_under_threshold) ||
    typeof value.count_under_threshold !== "number" ||
    !Array.isArray(value.items)
  ) {
    return {
      status: "error",
      message: "Unable to load stock-cover SKU data.",
    };
  }

  const validItems = value.items.filter(isValidStockItem);

  if (validItems.length !== value.items.length) {
    return {
      status: "error",
      message: "Stock-cover SKU data contains invalid items.",
    };
  }

  if (value.count_under_threshold !== validItems.length) {
    return {
      status: "error",
      message: "Stock-cover count does not match the SKU list.",
    };
  }

  const skus: StockCoverSku[] = validItems.map((item) => ({
    sku_id: item.sku_id,
    warehouse_id: item.warehouse_id,
    name: item.sku_id,
    warehouse_name: item.warehouse_id,
    days_of_cover: item.days,
  }));

  const data: StockCoverData = {
    under_7_days_count: value.count_under_threshold,
    skus,
  };

  return skus.length === 0
    ? { status: "empty", data }
    : { status: "success", data };
}

function validateSupplierOnTime(
  value: unknown,
): KpiResult<SupplierOnTimeData> {
  if (!isRecord(value)) {
    return {
      status: "error",
      message: "Supplier on-time data is unavailable.",
    };
  }

  if (
    !isPercent(value.this_month_pct) ||
    !isPercent(value.last_month_pct)
  ) {
    return {
      status: "error",
      message: "Supplier on-time data is invalid.",
    };
  }

  const data: SupplierOnTimeData = {
    this_month_percent: value.this_month_pct,
    last_month_percent: value.last_month_pct,
  };

  return data.this_month_percent === null &&
    data.last_month_percent === null
    ? { status: "empty", data }
    : { status: "success", data };
}

function validateUnitsSold(value: unknown): KpiResult<UnitsSoldData> {
  if (!isRecord(value)) {
    return {
      status: "error",
      message: "Sales data is unavailable.",
    };
  }

  if (
    !isCount(value.last_7_days) ||
    !isCount(value.previous_7_days)
  ) {
    return {
      status: "error",
      message: "Sales data is invalid.",
    };
  }

  const data: UnitsSoldData = {
    last_7_days: value.last_7_days,
    previous_7_days: value.previous_7_days,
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

  if (
    !isRecord(value) ||
    typeof value.run_id !== "string" ||
    !value.run_id.trim() ||
    !isValidDate(value.load_date) ||
    !isValidDate(value.loaded_at) ||
    typeof value.trusted !== "boolean" ||
    !(value.reason === null || typeof value.reason === "string")
  ) {
    return {
      is_trusted: false,
      message:
        "The latest client data has invalid load metadata. KPI values may be incomplete or stale.",
    };
  }

  return {
    is_trusted: value.trusted,
    message: value.reason,
  };
}

function buildDashboardResponse(
  response: unknown,
): ClientKpiDashboardResponse {
  if (
    !isRecord(response) ||
    response.contract_version !== "v1" ||
    !isValidDate(response.generated_at) ||
    !isRecord(response.kpis) ||
    !("load" in response)
  ) {
    throw new ClientKpiApiError(
      "Client KPI response has an invalid format or unsupported contract version.",
    );
  }

  return {
    stock_cover: validateStockCover(response.kpis.stock_cover),
    supplier_on_time: validateSupplierOnTime(
      response.kpis.supplier_on_time,
    ),
    units_sold: validateUnitsSold(response.kpis.units_sold),
    data_trust: validateDataTrust(response.load),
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
